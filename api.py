"""API HTTP/SSE em FastAPI para o pipeline multiagente de newsletter (Etapa 06)."""

from __future__ import annotations

import getpass
import json
import os
from collections.abc import AsyncIterator
from uuid import uuid4

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from mcp_server import publicar_edicao_newsletter
from redacao import (
    ContextoRedacao,
    _montar_prompt_redator,
    _montar_prompt_revisor,
    configurar_observabilidade,
    criar_equipe_redacao,
    formatar_newsletter_markdown,
)
from schemas import ParecerRevisao, RascunhoNewsletter

app = FastAPI(
    title="Redação Automatizada de Newsletter — API",
    version="0.1.0",
    description="Pipeline multiagente 100% open source com SSE e Human-in-the-Loop.",
)


class HealthResponse(BaseModel):
    """Payload de saúde e identidade do processo em execução."""

    status: str
    provider: str
    modelo: str
    usuario_execucao: str
    ambiente: str


class RequisicaoNewsletter(BaseModel):
    """Entrada do endpoint SSE `/newsletter/stream`."""

    tema: str = Field(..., min_length=1, description="Tema central da newsletter.")
    aprovacao_automatica: bool = Field(
        default=False,
        description="Se False, pausa no evento `aguardando_editor` (HITL).",
    )
    max_rodadas: int = Field(default=2, ge=1, le=4)
    revisao_rigorosa: bool = Field(default=False)
    dry_run: bool = Field(default=False)


class RascunhoPendente(BaseModel):
    """Estado salvo em memória aguardando `resume()` humano."""

    draft_id: str
    tema: str
    rascunho: RascunhoNewsletter
    parecer: ParecerRevisao


class RespostaAprovacao(BaseModel):
    """Confirmação devolvida pelo endpoint `POST /newsletter/aprovar/{draft_id}`."""

    status: str
    draft_id: str
    slug: str
    arquivo: str
    handoff_atualizado: str


_RASCUNHOS_PENDENTES: dict[str, RascunhoPendente] = {}


def _modelo_configurado(provider: str) -> str:
    """Resolve o nome do modelo ativo para exibição no `/health`."""
    mapa = {
        "ollama": ("OLLAMA_MODEL", "qwen3"),
        "google": ("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        "deepseek": ("DEEPSEEK_MODEL", "deepseek-chat"),
    }
    var_env, padrao = mapa.get(provider, ("OLLAMA_MODEL", "qwen3"))
    return os.getenv(var_env, padrao).strip() or padrao


def _formatar_evento_sse(evento: str, dados: dict[str, object]) -> str:
    """Formata um frame Server-Sent Events (SSE) UTF-8 válido."""
    corpo = json.dumps(dados, ensure_ascii=False)
    return f"event: {evento}\ndata: {corpo}\n\n"


def _efetivar_publicacao(
    tema: str, rascunho: RascunhoNewsletter, parecer: ParecerRevisao
) -> dict[str, object]:
    """Grava a edição em `edicoes/` e atualiza `handoff.md` via ferramenta MCP."""
    markdown = formatar_newsletter_markdown(rascunho)
    resumo = (
        f"Edição '{rascunho.titulo}' (v{rascunho.versao}, nota {parecer.nota}/10) "
        f"sobre '{tema}' aprovada via API."
    )
    bruto = publicar_edicao_newsletter(
        slug=tema,
        conteudo_markdown=markdown,
        resumo_handoff=resumo,
    )
    return dict(json.loads(bruto))


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Retorna saúde do serviço, provedor/modelo ativo e usuário do sistema."""
    load_dotenv()
    provider = os.getenv("LLM_PROVIDER", "ollama").strip().lower()
    return HealthResponse(
        status="ok",
        provider=provider,
        modelo=_modelo_configurado(provider),
        usuario_execucao=getpass.getuser(),
        ambiente=os.getenv("APP_ENV", "desenvolvimento").strip(),
    )


async def _gerar_eventos_newsletter(
    req: RequisicaoNewsletter,
) -> AsyncIterator[str]:
    """Executa o pipeline multiagente emitindo eventos SSE em tempo real."""
    tracer = configurar_observabilidade()
    equipe = criar_equipe_redacao(
        req.tema, revisao_rigorosa=req.revisao_rigorosa, dry_run=req.dry_run
    )

    with tracer.start_as_current_span("pipeline_redacao_newsletter") as span_pai:
        span_pai.set_attribute("redacao.tema", req.tema)
        span_pai.set_attribute("redacao.origem", "api_sse")

        with tracer.start_as_current_span("planejador_busca"):
            plano_busca = (
                await equipe.agente_planejador_busca.run(
                    f"Planeje consultas curtas em PT-BR e inglês para pesquisar: {req.tema}"
                )
            ).output
        yield _formatar_evento_sse("planejador_busca", plano_busca.model_dump())

        prompt_pesquisa = (
            f"Execute a pesquisa sobre '{req.tema}' usando `buscar_noticias_web` "
            f"com as consultas PT-BR e inglês do plano abaixo:\n"
            f"{plano_busca.model_dump_json(indent=2)}"
        )
        with tracer.start_as_current_span("pesquisador"):
            dossie = (await equipe.agente_pesquisador.run(prompt_pesquisa)).output
        yield _formatar_evento_sse("pesquisador", dossie.model_dump())

        ajustes: list[str] = []
        rascunho: RascunhoNewsletter | None = None
        parecer: ParecerRevisao | None = None
        contexto = ContextoRedacao(urls_autorizadas=[f.url for f in dossie.fontes])

        for rodada in range(1, req.max_rodadas + 1):
            prompt_red = _montar_prompt_redator(dossie, rodada, ajustes)
            with tracer.start_as_current_span(f"redator (v{rodada})"):
                rascunho = (
                    await equipe.agente_redator.run(prompt_red, deps=contexto)
                ).output
            yield _formatar_evento_sse(f"redator_v{rodada}", rascunho.model_dump())

            prompt_rev = _montar_prompt_revisor(
                dossie, rascunho, rodada, req.revisao_rigorosa
            )
            with tracer.start_as_current_span("revisor"):
                parecer = (await equipe.agente_revisor.run(prompt_rev)).output
            yield _formatar_evento_sse("revisor_feedback", parecer.model_dump())

            if parecer.aprovado and parecer.nota >= 8:
                break
            ajustes = list(parecer.ajustes_solicitados)

        assert rascunho is not None and parecer is not None
        if req.aprovacao_automatica:
            retorno = _efetivar_publicacao(req.tema, rascunho, parecer)
            yield _formatar_evento_sse("publicado", retorno)
            return

        draft_id = uuid4().hex[:12]
        _RASCUNHOS_PENDENTES[draft_id] = RascunhoPendente(
            draft_id=draft_id,
            tema=req.tema,
            rascunho=rascunho,
            parecer=parecer,
        )
        yield _formatar_evento_sse(
            "aguardando_editor",
            {
                "draft_id": draft_id,
                "tema": req.tema,
                "titulo": rascunho.titulo,
                "versao": rascunho.versao,
                "nota": parecer.nota,
                "aprovar_url": f"/newsletter/aprovar/{draft_id}",
            },
        )


@app.post("/newsletter/stream")
async def stream_newsletter(req: RequisicaoNewsletter) -> StreamingResponse:
    """Inicia o pipeline multiagente e transmite cada etapa via SSE."""
    return StreamingResponse(
        _gerar_eventos_newsletter(req),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.post("/newsletter/aprovar/{draft_id}", response_model=RespostaAprovacao)
def aprovar_newsletter(draft_id: str) -> RespostaAprovacao:
    """Endpoint de `resume()` humano: grava a edição em `edicoes/` e atualiza `handoff.md`."""
    pendente = _RASCUNHOS_PENDENTES.pop(draft_id, None)
    if pendente is None:
        raise HTTPException(
            status_code=404,
            detail=f"Rascunho '{draft_id}' não encontrado ou já publicado.",
        )
    retorno = _efetivar_publicacao(pendente.tema, pendente.rascunho, pendente.parecer)
    return RespostaAprovacao(
        status=str(retorno["status"]),
        draft_id=draft_id,
        slug=str(retorno["slug"]),
        arquivo=str(retorno["arquivo"]),
        handoff_atualizado=str(retorno["handoff_atualizado"]),
    )


if __name__ == "__main__":
    uvicorn.run("api:app", host="0.0.0.0", port=8000)
