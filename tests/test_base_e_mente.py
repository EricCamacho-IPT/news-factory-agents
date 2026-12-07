"""Testes unitários das etapas 01 (Base) e 02 (Mente)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError
from pydantic_ai import Agent, ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel

from config_modelo import criar_modelo
from memoria import (
    ler_guia_editorial,
    ler_handoff,
    ler_regras,
    ler_skill_revisao,
    registrar_handoff,
)
from schemas import (
    DossiePesquisa,
    FontePesquisa,
    ParecerRevisao,
    RascunhoNewsletter,
)


def test_criar_modelo_ollama_padrao_e_perfil(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3")
    monkeypatch.setenv("OLLAMA_MODEL_PESQUISADOR", "qwen3:1.7b")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")

    modelo_padrao = criar_modelo()
    modelo_pesquisador = criar_modelo("pesquisador")

    assert isinstance(modelo_padrao, OpenAIChatModel)
    assert modelo_padrao.model_name == "qwen3"
    assert isinstance(modelo_pesquisador, OpenAIChatModel)
    assert modelo_pesquisador.model_name == "qwen3:1.7b"


def test_criar_modelo_google(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "google")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("GEMINI_MODEL_REDATOR", "gemini-3.8-flash")
    monkeypatch.setenv("GOOGLE_API_KEY", "fake-google-key")
    monkeypatch.delenv("GEMINI_FALLBACK_MODELS", raising=False)
    monkeypatch.setenv("OLLAMA_FALLBACK_ENABLED", "0")

    modelo_unitario = criar_modelo("redator", usar_fallback=False)
    assert isinstance(modelo_unitario, GoogleModel)
    assert modelo_unitario.model_name == "gemini-3.8-flash"

    modelo_resiliente = criar_modelo("redator")
    assert isinstance(modelo_resiliente, FallbackModel)
    assert [m.model_name for m in modelo_resiliente.models] == [
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]


def test_criar_modelo_google_com_fallback_cross_provider_ollama(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "google")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite")
    monkeypatch.setenv("GOOGLE_API_KEY", "fake-google-key")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3")
    monkeypatch.setenv("OLLAMA_FALLBACK_ENABLED", "1")

    modelo = criar_modelo()
    assert isinstance(modelo, FallbackModel)
    assert [m.model_name for m in modelo.models] == [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "qwen3",
    ]


@pytest.mark.asyncio
async def test_fallback_model_recupera_de_503_automaticamente() -> None:
    chamadas: list[str] = []

    def _modelo_sobrecarregado(
        messages: list[ModelMessage], info: AgentInfo
    ) -> ModelResponse:
        del messages, info
        chamadas.append("primario")
        raise ModelHTTPError(
            status_code=503,
            model_name="gemini-3.8-flash",
            body={"error": {"code": 503, "status": "UNAVAILABLE"}},
        )

    def _modelo_secundario(
        messages: list[ModelMessage], info: AgentInfo
    ) -> ModelResponse:
        del messages
        chamadas.append("secundario")
        return ModelResponse(
            parts=[
                ToolCallPart(
                    info.output_tools[0].name,
                    {
                        "aprovado": True,
                        "nota": 9,
                        "pontos_fortes": ["Failover transparente"],
                        "ajustes_solicitados": [],
                        "requer_aprovacao_editorial": True,
                    },
                )
            ]
        )

    cadeia = FallbackModel(
        FunctionModel(_modelo_sobrecarregado, model_name="primario"),
        FunctionModel(_modelo_secundario, model_name="secundario"),
    )
    agente = Agent(cadeia, output_type=ParecerRevisao)

    resultado = await agente.run("Avalie o rascunho.")
    assert chamadas == ["primario", "secundario"]
    assert resultado.output.aprovado is True
    assert resultado.output.nota == 9


def test_criar_modelo_deepseek(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-chat")
    monkeypatch.setenv("DEEPSEEK_MODEL_REVISOR", "deepseek-reasoner")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-deepseek-key")
    monkeypatch.setenv("OLLAMA_FALLBACK_ENABLED", "0")

    modelo_unitario = criar_modelo("revisor", usar_fallback=False)
    assert isinstance(modelo_unitario, OpenAIChatModel)
    assert modelo_unitario.model_name == "deepseek-reasoner"

    modelo_resiliente = criar_modelo("revisor")
    assert isinstance(modelo_resiliente, FallbackModel)
    assert [m.model_name for m in modelo_resiliente.models] == [
        "deepseek-reasoner",
        "deepseek-chat",
    ]


def test_criar_modelo_sem_api_key_lanca_erro(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")

    with pytest.raises(ValueError, match="DEEPSEEK_API_KEY"):
        criar_modelo()


def test_criar_modelo_provedor_invalido(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "invalido")

    with pytest.raises(ValueError, match="LLM_PROVIDER inválido"):
        criar_modelo()


def test_schemas_serializacao_json() -> None:
    dossie = DossiePesquisa(
        tema="Agentes Open Source em 2026",
        fatos_principais=["Pydantic AI suporta Structured Output nativo."],
        fontes=[
            FontePesquisa(
                titulo="Documentação Pydantic AI",
                url="https://ai.pydantic.dev/",
                resumo_fato="Framework tipado para agentes em Python.",
            )
        ],
        angulo_sugerido="Como montar uma redação automatizada sem lock-in.",
    )
    rascunho = RascunhoNewsletter(
        titulo="Redação Automatizada 100% Open Source",
        subtitulo="Do dossiê à revisão editorial com contratos Pydantic.",
        introducao="Equipes editoriais já operam pipelines tipados localmente.",
        secoes=["O que mudou com MCP e Pydantic AI."],
        conclusao="Comece local com Ollama e escale sob demanda.",
        fontes_citadas=["https://ai.pydantic.dev/"],
        versao=1,
    )
    parecer = ParecerRevisao(
        aprovado=True,
        nota=9,
        pontos_fortes=["Fatos rastreáveis às fontes."],
        ajustes_solicitados=[],
        requer_aprovacao_editorial=False,
    )

    assert DossiePesquisa.model_validate_json(dossie.model_dump_json()) == dossie
    assert RascunhoNewsletter.model_validate_json(rascunho.model_dump_json()) == rascunho
    assert ParecerRevisao.model_validate_json(parecer.model_dump_json()) == parecer


def test_parecer_revisao_valida_intervalo_nota() -> None:
    with pytest.raises(ValidationError):
        ParecerRevisao(
            aprovado=False,
            nota=11,
            pontos_fortes=[],
            ajustes_solicitados=["Nota fora do intervalo"],
            requer_aprovacao_editorial=True,
        )


def test_memoria_leitura_gavetas_e_skill() -> None:
    assert "RULES.md" in ler_regras()
    assert "Guia Editorial" in ler_guia_editorial()
    assert "Revisão Editorial" in ler_skill_revisao()
    assert "Handoff" in ler_handoff()


def test_registrar_handoff_em_diretorio_temporario(tmp_path: Path) -> None:
    destino = registrar_handoff(
        titulo="Edição #01 publicada",
        resumo="Newsletter sobre agentes open source aprovada com nota 9.",
        pendencias=["Adicionar busca MCP"],
        base_dir=tmp_path,
    )

    conteudo = destino.read_text(encoding="utf-8")
    assert "Edição #01 publicada" in conteudo
    assert "Adicionar busca MCP" in conteudo
