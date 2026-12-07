"""Orquestrador da redação automatizada (Etapa 03 — Ação) com 3 agentes e Rich."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from opentelemetry import trace
from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelMessage, ModelResponse, ModelRetry, RunContext, ToolCallPart
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.mcp import MCPToolset, StdioTransport
from pydantic_ai.models import Model
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RunUsage
from rich.console import Console
from rich.panel import Panel

from config_modelo import criar_modelo
from ilustrador import (
    ResultadoIlustracao,
    anexar_capa_markdown,
    criar_agente_ilustrador,
    criar_modelo_ilustrador_dry_run,
    gerar_ilustracao_edicao,
)
import mcp_server
from mcp_server import buscar_noticias_web, publicar_edicao_newsletter
from memoria import ler_guia_editorial, ler_regras, ler_skill_revisao
from narrador import (
    ResultadoNarracao,
    anexar_player_audio_markdown,
    carregar_roteiro_existente,
    criar_agente_narrador,
    criar_modelo_narrador_dry_run,
    gerar_audio_edicao,
)
from schemas import (
    AtivosEdicao,
    BriefingVisual,
    DossiePesquisa,
    FontePesquisa,
    KitDivulgacao,
    ParecerRevisao,
    PlanoBusca,
    RascunhoNewsletter,
    RoteiroAudio,
)
from social import (
    ResultadoSocial,
    criar_agente_social,
    criar_modelo_social_dry_run,
    gerar_kit_social_edicao,
)

_PADROES_PII_SEGREDOS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("chave de API (sk-)", re.compile(r"\bsk-[A-Za-z0-9_-]{6,}\b")),
    ("token GitHub (ghp_)", re.compile(r"\bghp_[A-Za-z0-9_]{6,}\b")),
    ("chave AWS (AKIA)", re.compile(r"\bAKIA[0-9A-Z]{8,}\b")),
    (
        "chave privada PEM (BEGIN PRIVATE KEY)",
        re.compile(r"BEGIN(?:\s+[A-Z]+)?\s+PRIVATE\s+KEY"),
    ),
    ("CPF", re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")),
    (
        "e-mail pessoal",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    ),
)

_CLICHES_PROIBIDOS: tuple[str, ...] = (
    "no mundo acelerado de hoje",
    "revolucionar a indústria",
    "mergulhar fundo",
)

_PADRAO_URL = re.compile(r"https?://[^\s)\]>\"',;]+")
_OTEL_CONFIGURADO = False


def configurar_observabilidade() -> trace.Tracer:
    """Configura OpenTelemetry + Arize Phoenix quando `ENABLE_OTEL=1` está ativo."""
    global _OTEL_CONFIGURADO
    load_dotenv()
    if os.getenv("ENABLE_OTEL", "0").strip() == "1" and not _OTEL_CONFIGURADO:
        from phoenix.otel import register

        endpoint = os.getenv(
            "OTEL_ENDPOINT", "http://127.0.0.1:6006/v1/traces"
        ).strip()
        register(
            project_name="redacao-agentes-demo",
            endpoint=endpoint,
            protocol="http/protobuf",
            auto_instrument=False,
            verbose=False,
        )
        Agent.instrument_all()
        _OTEL_CONFIGURADO = True
    return trace.get_tracer("redacao-agentes-demo")


def _flush_observabilidade() -> None:
    """Garante o envio imediato de todos os spans pendentes ao Arize Phoenix."""
    provider = trace.get_tracer_provider()
    flush_fn = getattr(provider, "force_flush", None)
    if callable(flush_fn):
        flush_fn(timeout_millis=5000)


class ContextoRedacao(BaseModel):
    """Dependências injetadas no Agente Redator para validação de fontes."""

    urls_autorizadas: list[str] = Field(
        default_factory=list,
        description="Lista de URLs verificadas coletadas pelo Agente Pesquisador.",
    )


class ResultadoRedacao(BaseModel):
    """Resumo estruturado de uma execução completa da redação."""

    plano_busca: PlanoBusca | None = None
    dossie: DossiePesquisa
    rascunho: RascunhoNewsletter
    parecer: ParecerRevisao
    rodadas_executadas: int
    publicado: bool
    arquivo_publicado: str | None = None
    ativos: AtivosEdicao | None = None


@dataclass(frozen=True)
class EquipeRedacao:
    """Agrupa os agentes especializados da linha de montagem editorial."""

    agente_planejador_busca: Agent[None, PlanoBusca]
    agente_pesquisador: Agent[None, DossiePesquisa]
    agente_redator: Agent[ContextoRedacao, RascunhoNewsletter]
    agente_revisor: Agent[None, ParecerRevisao]
    agente_narrador: Agent[None, RoteiroAudio] | None = None
    agente_ilustrador: Agent[None, BriefingVisual] | None = None
    agente_social: Agent[None, KitDivulgacao] | None = None


def criar_mcp_toolset() -> MCPToolset:
    """Cria conexão MCP via transporte stdio para o servidor local `mcp_server.py`."""
    transporte = StdioTransport(command="uv", args=["run", "mcp_server.py"])
    return MCPToolset(transporte)


def criar_agente_planejador_busca(
    model: Model | None = None,
) -> Agent[None, PlanoBusca]:
    """Instancia o Agente 0 (Planejador de Busca) para multi-query PT-BR e EN."""
    instrucoes = (
        "Você é um estrategista de busca técnica. Dado um tema editorial em "
        "português, reescreva-o em:\n"
        "- `queries_pt`: 1 a 2 consultas curtas (3 a 6 palavras-chave em PT-BR, "
        "sem artigos ou frases longas).\n"
        "- `queries_en`: 2 a 3 consultas técnicas curtas traduzidas/adaptadas "
        "para inglês (3 a 6 palavras-chave), usando os termos exatos da indústria "
        "para maximizar resultados reais na web."
    )
    return Agent(
        model or criar_modelo("pesquisador"),
        output_type=PlanoBusca,
        instructions=instrucoes,
        name="agente_planejador_busca",
    )


def criar_agente_pesquisador(
    model: Model | None = None, *, usar_mcp: bool = True
) -> Agent[None, DossiePesquisa]:
    """Instancia o Agente 1 (Pesquisador) conectado ao servidor MCP local."""
    regras = ler_regras()
    instrucoes = (
        f"{regras}\n\n"
        "Você é o Agente Pesquisador da redação. Você receberá um `PlanoBusca` "
        "com consultas curtas em português (`queries_pt`) e inglês (`queries_en`). "
        "Execute `buscar_noticias_web` para pelo menos uma consulta em PT-BR e "
        "duas consultas em inglês, combine os melhores resultados reais sem "
        "duplicar URLs e devolva um `DossiePesquisa` estritamente baseado nas "
        "fontes retornadas. Se alguma consulta retornar lista vazia, reformule "
        "com termos ainda mais curtos. Jamais invente URLs ou domínios `.local`."
    )
    toolsets = [criar_mcp_toolset()] if usar_mcp else []
    return Agent(
        model or criar_modelo("pesquisador"),
        output_type=DossiePesquisa,
        instructions=instrucoes,
        toolsets=toolsets,
        name="agente_pesquisador",
    )


def _normalizar_para_busca(texto: str) -> str:
    """Remove acentos e converte texto para minúsculas para checagem de clichês."""
    decomposicao = unicodedata.normalize("NFKD", texto)
    return decomposicao.encode("ascii", "ignore").decode("ascii").lower()


def _texto_completo_rascunho(rascunho: RascunhoNewsletter) -> str:
    """Concatena todos os campos textuais do rascunho para varredura de guardrails."""
    partes = [
        rascunho.titulo,
        rascunho.subtitulo,
        rascunho.introducao,
        *rascunho.secoes,
        rascunho.conclusao,
        *rascunho.fontes_citadas,
    ]
    return "\n".join(partes)


def _detectar_vazamento_pii_ou_segredos(texto: str) -> list[str]:
    """Identifica credenciais, chaves privadas, CPFs ou e-mails pessoais no texto."""
    return [
        nome for nome, padrao in _PADROES_PII_SEGREDOS if padrao.search(texto)
    ]


def _detectar_cliches_proibidos(texto: str) -> list[str]:
    """Identifica clichês proibidos pelo guia editorial (case/accent-insensitive)."""
    texto_norm = _normalizar_para_busca(texto)
    return [
        cliche
        for cliche in _CLICHES_PROIBIDOS
        if _normalizar_para_busca(cliche) in texto_norm
    ]


def _normalizar_url(url: str) -> str:
    """Normaliza URL removendo espaços e barra final excedente para comparação."""
    return url.strip().rstrip("/")


def _detectar_urls_nao_autorizadas(
    rascunho: RascunhoNewsletter, urls_autorizadas: list[str]
) -> list[str]:
    """Detecta URLs citadas ou embutidas no texto que não vieram do Pesquisador."""
    if not urls_autorizadas:
        return []
    permitidas = {_normalizar_url(u) for u in urls_autorizadas if u.strip()}
    encontradas = list(rascunho.fontes_citadas) + _PADRAO_URL.findall(
        _texto_completo_rascunho(rascunho)
    )
    nao_autorizadas: list[str] = []
    for url in encontradas:
        norm = _normalizar_url(url)
        if norm and norm not in permitidas and url not in nao_autorizadas:
            nao_autorizadas.append(url)
    return nao_autorizadas


def validar_rascunho_guardrails(
    ctx: RunContext[ContextoRedacao], rascunho: RascunhoNewsletter
) -> RascunhoNewsletter:
    """Output Guardrail do Agente Redator: bloqueia PII, clichês e URLs inventadas."""
    texto = _texto_completo_rascunho(rascunho)
    violacoes: list[str] = []

    vazamentos = _detectar_vazamento_pii_ou_segredos(texto)
    if vazamentos:
        violacoes.append(
            "Vazamento de credenciais/PII detectado ("
            + ", ".join(vazamentos)
            + "). Remova imediatamente qualquer chave, token, CPF ou e-mail."
        )

    cliches = _detectar_cliches_proibidos(texto)
    if cliches:
        violacoes.append(
            "Clichês proibidos pelo guia editorial detectados ("
            + ", ".join(f'"{c}"' for c in cliches)
            + "). Reescreva com linguagem objetiva e factual."
        )

    urls_invalidas = _detectar_urls_nao_autorizadas(
        rascunho, ctx.deps.urls_autorizadas
    )
    if urls_invalidas:
        violacoes.append(
            "URLs não autorizadas (fora do DossiePesquisa) detectadas: "
            + ", ".join(urls_invalidas)
            + ". Cite exclusivamente URLs retornadas pelo Agente Pesquisador."
        )

    if os.getenv("MOCK_SEARCH", "0").strip() != "1":
        urls_placeholder = [
            url
            for url in rascunho.fontes_citadas
            if "exemplo.redacao.local" in url.lower() or ".local/" in url.lower()
        ]
        if urls_placeholder:
            violacoes.append(
                "URLs fictícias/placeholder bloqueadas em modo real: "
                + ", ".join(urls_placeholder)
                + ". Utilize apenas URLs reais coletadas na web."
            )

    if violacoes:
        raise ModelRetry("Correção obrigatória pelo guardrail:\n- " + "\n- ".join(violacoes))
    return rascunho


def criar_agente_redator(
    model: Model | None = None,
) -> Agent[ContextoRedacao, RascunhoNewsletter]:
    """Instancia o Agente 2 (Redator) com output guardrails via `@output_validator`."""
    regras = ler_regras()
    guia = ler_guia_editorial()
    instrucoes = (
        f"{regras}\n\n{guia}\n\n"
        "Você é o Agente Redator. Escreva a newsletter em PT-BR a partir do "
        "`DossiePesquisa` sem inventar fatos ou URLs. Ao receber feedback do "
        "Revisor, incorpore todos os ajustes e incremente `versao`."
    )
    agente: Agent[ContextoRedacao, RascunhoNewsletter] = Agent(
        model or criar_modelo("redator"),
        output_type=RascunhoNewsletter,
        deps_type=ContextoRedacao,
        instructions=instrucoes,
        retries=2,
        name="agente_redator",
    )
    agente.output_validator(validar_rascunho_guardrails)
    return agente


def criar_agente_revisor(model: Model | None = None) -> Agent[None, ParecerRevisao]:
    """Instancia o Agente 3 (Revisor) carregando a rubrica sob demanda."""
    regras = ler_regras()
    rubrica = ler_skill_revisao()
    instrucoes = (
        f"{regras}\n\n{rubrica}\n\n"
        "Você é o Agente Revisor Editorial. Avalie clareza, tom, fidelidade às "
        "fontes e ausência de clichês, devolvendo um `ParecerRevisao` objetivo."
    )
    return Agent(
        model or criar_modelo("revisor"),
        output_type=ParecerRevisao,
        instructions=instrucoes,
        name="agente_revisor",
    )


def _criar_modelos_dry_run(
    tema: str, revisao_rigorosa: bool
) -> tuple[FunctionModel, FunctionModel, FunctionModel, FunctionModel]:
    """Cria FunctionModels determinísticos para teste de fumaça sem LLM externo."""
    estado = {"versao_redator": 0, "rodada_revisor": 0}

    def _mock_planejador(
        messages: list[ModelMessage], info: AgentInfo
    ) -> ModelResponse:
        del messages
        payload = {
            "tema_original": tema,
            "queries_pt": [tema[:45].strip(), f"{tema[:30].strip()} novidades"],
            "queries_en": [
                "quantum computing error correction qubits",
                "post-quantum cryptography NIST standards",
            ],
            "estrategia": "Combinar consultas curtas em PT-BR com termos técnicos em inglês.",
        }
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])

    def _mock_pesquisador(
        messages: list[ModelMessage], info: AgentInfo
    ) -> ModelResponse:
        del messages
        anterior = os.environ.get("MOCK_SEARCH")
        os.environ["MOCK_SEARCH"] = "1"
        try:
            busca = json.loads(buscar_noticias_web(tema, limite=3))
        finally:
            if anterior is None:
                os.environ.pop("MOCK_SEARCH", None)
            else:
                os.environ["MOCK_SEARCH"] = anterior
        fontes = [
            FontePesquisa(
                titulo=item["titulo"],
                url=item["url"],
                resumo_fato=item["trecho"],
            ).model_dump()
            for item in busca["resultados"]
        ]
        payload = {
            "tema": tema,
            "fatos_principais": [item["trecho"] for item in busca["resultados"]],
            "fontes": fontes,
            "angulo_sugerido": f"Impacto prático e marcos verificáveis de {tema}.",
        }
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])

    def _mock_redator(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del messages
        estado["versao_redator"] += 1
        versao = estado["versao_redator"]
        anterior = os.environ.get("MOCK_SEARCH")
        os.environ["MOCK_SEARCH"] = "1"
        try:
            busca = json.loads(buscar_noticias_web(tema, limite=3))
        finally:
            if anterior is None:
                os.environ.pop("MOCK_SEARCH", None)
            else:
                os.environ["MOCK_SEARCH"] = anterior
        urls = [item["url"] for item in busca["resultados"]]
        sufixo = " (Edição Refinada)" if versao > 1 else ""
        payload = {
            "titulo": f"{tema}: o que realmente mudou{sufixo}",
            "subtitulo": "Síntese objetiva dos avanços recentes com fontes verificáveis.",
            "introducao": (
                f"Nesta edição analisamos os marcos mais recentes em {tema} e "
                "o impacto concreto para equipes de engenharia."
            ),
            "secoes": [
                f"O que aconteceu: {busca['resultados'][0]['trecho']}",
                f"Por que importa: {busca['resultados'][1]['trecho']}",
                f"No radar: {busca['resultados'][2]['trecho']}",
            ],
            "conclusao": (
                "Acompanhe a evolução técnica separando marcos validados de hype "
                "e priorize arquitetura pronta para os novos padrões."
            ),
            "fontes_citadas": urls,
            "versao": versao,
        }
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])

    def _mock_revisor(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del messages
        estado["rodada_revisor"] += 1
        rodada = estado["rodada_revisor"]
        if revisao_rigorosa and rodada == 1:
            payload = {
                "aprovado": False,
                "nota": 7,
                "pontos_fortes": [
                    "Todas as URLs correspondem ao dossiê coletado.",
                    "Estrutura segue o guia editorial em PT-BR.",
                ],
                "ajustes_solicitados": [
                    "Tornar o título mais específico quanto ao impacto técnico.",
                    "Reforçar a conexão entre os marcos e a aplicação prática.",
                ],
                "requer_aprovacao_editorial": True,
            }
        else:
            payload = {
                "aprovado": True,
                "nota": 9,
                "pontos_fortes": [
                    "Fatos 100% rastreáveis às fontes do dossiê.",
                    "Tom claro, escaneável e livre de clichês.",
                ],
                "ajustes_solicitados": [],
                "requer_aprovacao_editorial": True,
            }
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])

    return (
        FunctionModel(_mock_planejador),
        FunctionModel(_mock_pesquisador),
        FunctionModel(_mock_redator),
        FunctionModel(_mock_revisor),
    )


def criar_equipe_redacao(
    tema: str, *, revisao_rigorosa: bool = False, dry_run: bool = False
) -> EquipeRedacao:
    """Monta os agentes usando modelos reais ou FunctionModel em `--dry-run`."""
    if dry_run:
        m_plan, m_pesq, m_red, m_rev = _criar_modelos_dry_run(tema, revisao_rigorosa)
        return EquipeRedacao(
            agente_planejador_busca=criar_agente_planejador_busca(m_plan),
            agente_pesquisador=criar_agente_pesquisador(m_pesq, usar_mcp=False),
            agente_redator=criar_agente_redator(m_red),
            agente_revisor=criar_agente_revisor(m_rev),
            agente_narrador=criar_agente_narrador(criar_modelo_narrador_dry_run(tema)),
            agente_ilustrador=criar_agente_ilustrador(
                criar_modelo_ilustrador_dry_run(tema)
            ),
            agente_social=criar_agente_social(criar_modelo_social_dry_run(tema)),
        )
    return EquipeRedacao(
        agente_planejador_busca=criar_agente_planejador_busca(),
        agente_pesquisador=criar_agente_pesquisador(usar_mcp=True),
        agente_redator=criar_agente_redator(),
        agente_revisor=criar_agente_revisor(),
        agente_narrador=criar_agente_narrador(),
        agente_ilustrador=criar_agente_ilustrador(),
        agente_social=criar_agente_social(),
    )


def _exibir_painel_planejador(console: Console, plano: PlanoBusca) -> None:
    """Imprime painel Rich com as queries multi-idioma (PT-BR / EN) geradas."""
    q_pt = "\n".join(f"• [PT] {q}" for q in plano.queries_pt)
    q_en = "\n".join(f"• [EN] {q}" for q in plano.queries_en)
    corpo = (
        f"[bold]Tema original:[/bold] {plano.tema_original}\n"
        f"[bold]Estratégia:[/bold] {plano.estrategia}\n\n"
        f"[bold]Consultas em Português:[/bold]\n{q_pt}\n\n"
        f"[bold]Consultas em Inglês:[/bold]\n{q_en}"
    )
    console.print(
        Panel(corpo, title="[00. PLANEJADOR DE BUSCA — PT/EN]", border_style="bright_magenta")
    )


def _exibir_painel_pesquisador(console: Console, dossie: DossiePesquisa) -> None:
    """Imprime painel Rich azul com o dossiê retornado pelo Agente Pesquisador."""
    fatos = "\n".join(f"• {fato}" for fato in dossie.fatos_principais)
    fontes = "\n".join(f"- {f.titulo} ({f.url})" for f in dossie.fontes)
    corpo = (
        f"[bold]Tema:[/bold] {dossie.tema}\n"
        f"[bold]Ângulo sugerido:[/bold] {dossie.angulo_sugerido}\n\n"
        f"[bold]Fatos principais:[/bold]\n{fatos}\n\n"
        f"[bold]Fontes ({len(dossie.fontes)}):[/bold]\n{fontes}"
    )
    console.print(Panel(corpo, title="[01. PESQUISADOR]", border_style="blue"))


def _exibir_painel_redator(console: Console, rascunho: RascunhoNewsletter) -> None:
    """Imprime painel Rich ciano com o rascunho gerado pelo Agente Redator."""
    secoes = "\n\n".join(f"• {secao}" for secao in rascunho.secoes)
    corpo = (
        f"[bold]{rascunho.titulo}[/bold]\n"
        f"[italic]{rascunho.subtitulo}[/italic]\n\n"
        f"{rascunho.introducao}\n\n"
        f"{secoes}\n\n"
        f"[bold]Conclusão:[/bold] {rascunho.conclusao}\n"
        f"[bold]Fontes citadas:[/bold] {len(rascunho.fontes_citadas)}"
    )
    console.print(
        Panel(
            corpo,
            title=f"[02. REDATOR - v{rascunho.versao}]",
            border_style="cyan",
        )
    )


def _exibir_painel_revisor(console: Console, parecer: ParecerRevisao) -> None:
    """Imprime painel Rich verde/amarelo com nota, pontos fortes e ajustes."""
    cor = "green" if (parecer.aprovado and parecer.nota >= 8) else "yellow"
    status = "APROVADO" if parecer.aprovado else "REVISÃO SOLICITADA"
    fortes = "\n".join(f"+ {p}" for p in parecer.pontos_fortes) or "Nenhum informado."
    ajustes = (
        "\n".join(f"! {a}" for a in parecer.ajustes_solicitados)
        or "Nenhum ajuste solicitado."
    )
    corpo = (
        f"[bold]Status:[/bold] {status}\n"
        f"[bold]Requer aprovação editorial humana:[/bold] "
        f"{'Sim' if parecer.requer_aprovacao_editorial else 'Não'}\n\n"
        f"[bold]Pontos fortes:[/bold]\n{fortes}\n\n"
        f"[bold]Ajustes solicitados:[/bold]\n{ajustes}"
    )
    console.print(
        Panel(
            corpo,
            title=f"[03. REVISOR - Nota {parecer.nota}/10]",
            border_style=cor,
        )
    )


def formatar_newsletter_markdown(rascunho: RascunhoNewsletter) -> str:
    """Renderiza um `RascunhoNewsletter` em documento Markdown pronto para publicação."""
    secoes_md = "\n\n".join(f"## Destaque {i}\n\n{texto}" for i, texto in enumerate(rascunho.secoes, start=1))
    fontes_md = "\n".join(f"- {url}" for url in rascunho.fontes_citadas)
    return (
        f"# {rascunho.titulo}\n\n"
        f"*{rascunho.subtitulo}*\n\n"
        f"{rascunho.introducao}\n\n"
        f"{secoes_md}\n\n"
        f"## Conclusão\n\n{rascunho.conclusao}\n\n"
        f"## Fontes\n\n{fontes_md}\n"
    )


def _montar_prompt_redator(
    dossie: DossiePesquisa, rodada: int, ajustes_anteriores: list[str]
) -> str:
    """Constrói o prompt estruturado enviado ao Agente Redator."""
    base = (
        f"Escreva a versão v{rodada} da newsletter com base no dossiê JSON abaixo:\n"
        f"{dossie.model_dump_json(indent=2)}\n"
        f"Defina `versao={rodada}`."
    )
    if not ajustes_anteriores:
        return base
    feedback = "\n".join(f"- {item}" for item in ajustes_anteriores)
    return f"{base}\n\nIncorpore obrigatoriamente estes ajustes do Revisor:\n{feedback}"


def _montar_prompt_revisor(
    dossie: DossiePesquisa,
    rascunho: RascunhoNewsletter,
    rodada: int,
    revisao_rigorosa: bool,
) -> str:
    """Constrói o prompt de avaliação enviado ao Agente Revisor."""
    prompt = (
        f"Avalie o rascunho v{rascunho.versao} em relação ao dossiê de pesquisa.\n\n"
        f"DOSSIÊ:\n{dossie.model_dump_json(indent=2)}\n\n"
        f"RASCUNHO:\n{rascunho.model_dump_json(indent=2)}"
    )
    if revisao_rigorosa and rodada == 1:
        prompt += (
            "\n\nMODO REVISÃO RIGOROSA (v1): exija ao menos uma rodada de "
            "refinamento nesta primeira versão (`aprovado=False`, `nota <= 7`) "
            "com sugestões concretas e construtivas em `ajustes_solicitados`."
        )
    return prompt


def _confirmar_e_publicar(
    console: Console,
    tema: str,
    rascunho: RascunhoNewsletter,
    parecer: ParecerRevisao,
    confirmar_fn: Callable[[str], str],
) -> tuple[bool, str | None]:
    """Executa pausa Human-in-the-Loop (suspend/resume) antes da publicação."""
    resumo_hitl = (
        f"[bold]Título:[/bold] {rascunho.titulo}\n"
        f"[bold]Versão final:[/bold] v{rascunho.versao}\n"
        f"[bold]Nota do Revisor:[/bold] {parecer.nota}/10 "
        f"({'Aprovado' if parecer.aprovado else 'Com ressalvas'})\n"
        f"[bold]Fontes citadas:[/bold] {len(rascunho.fontes_citadas)}"
    )
    console.print(
        Panel(resumo_hitl, title="[HUMAN-IN-THE-LOOP — PRÉ-PUBLICAÇÃO]", border_style="magenta")
    )
    resposta = confirmar_fn("Deseja publicar esta edição em edicoes/? [s/N] ").strip().lower()
    if resposta not in {"s", "sim"}:
        console.print("[yellow]Publicação cancelada pelo editor humano.[/yellow]")
        return False, None

    markdown = formatar_newsletter_markdown(rascunho)
    resumo_handoff = (
        f"Edição '{rascunho.titulo}' (v{rascunho.versao}, nota {parecer.nota}/10) "
        f"sobre '{tema}' aprovada e publicada."
    )
    retorno = json.loads(
        publicar_edicao_newsletter(
            slug=tema,
            conteudo_markdown=markdown,
            resumo_handoff=resumo_handoff,
        )
    )
    arquivo = str(retorno["arquivo"])
    pasta = str(retorno["pasta"])
    console.print(
        Panel(
            f"Pasta da edição: [bold]{pasta}/[/bold]\n"
            f"Texto salvo em: [bold]{arquivo}[/bold] (registrado em `handoff.md`).",
            title="[PUBLICADO]",
            border_style="green",
        )
    )
    return True, arquivo


def _exibir_painel_narrador(console: Console, narracao: ResultadoNarracao) -> None:
    """Imprime painel Rich com o roteiro falado e o arquivo de áudio gerado."""
    previa = narracao.roteiro.texto_narracao[:260].rstrip()
    if len(narracao.roteiro.texto_narracao) > 260:
        previa += "..."
    status_mp3 = (
        str(narracao.arquivo_audio.relative_to(mcp_server.RAIZ_PROJETO))
        if narracao.arquivo_audio is not None
        else (narracao.aviso or "Áudio MP3 não gerado.")
    )
    corpo = (
        f"[bold]Episódio:[/bold] {narracao.roteiro.titulo_episodio}\n"
        f"[bold]Voz TTS:[/bold] {narracao.roteiro.voz_sugerida}  |  "
        f"[bold]Duração estimada:[/bold] ~{narracao.roteiro.duracao_estimada_segundos}s\n\n"
        f"[bold]Prévia do roteiro:[/bold] {previa}\n\n"
        f"[bold]Roteiro salvo:[/bold] {narracao.arquivo_roteiro.relative_to(mcp_server.RAIZ_PROJETO)}\n"
        f"[bold]Áudio MP3:[/bold] {status_mp3}"
    )
    console.print(Panel(corpo, title="[04. NARRADOR — TTS]", border_style="bright_green"))


def _exibir_painel_ilustrador(
    console: Console, ilustracao: ResultadoIlustracao
) -> None:
    """Imprime painel Rich com a ilustração editorial gerada pelo Agente Ilustrador."""
    status_img = (
        ilustracao.arquivo_imagem.relative_to(mcp_server.RAIZ_PROJETO).as_posix()
        if ilustracao.arquivo_imagem is not None
        else (ilustracao.aviso or "Imagem não gerada.")
    )
    aviso_linha = (
        f"\n[yellow]Aviso:[/yellow] {ilustracao.aviso}"
        if ilustracao.aviso and ilustracao.arquivo_imagem is not None
        else ""
    )
    corpo = (
        f"[bold]Cena ilustrada:[/bold] {ilustracao.briefing.titulo_capa}\n"
        f"[bold]Origem:[/bold] {ilustracao.origem}\n"
        f"[bold]Arquivo salvo:[/bold] {status_img}{aviso_linha}"
    )
    console.print(Panel(corpo, title="[05. ILUSTRADOR]", border_style="bright_cyan"))


def _exibir_painel_social(console: Console, social_res: ResultadoSocial) -> None:
    """Imprime painel Rich com os arquivos separados gerados por rede social."""
    arquivos_str = "\n".join(
        f"• {arq.relative_to(mcp_server.RAIZ_PROJETO).as_posix()}"
        for arq in social_res.arquivos_social
    )
    hashtags = " ".join(social_res.kit.hashtags)
    corpo = (
        f"[bold]Arquivos prontos para copiar e colar:[/bold]\n{arquivos_str}\n\n"
        f"[bold]Peças geradas:[/bold] LinkedIn + Threads/X ({len(social_res.kit.thread_x)} posts) "
        f"+ WhatsApp\n"
        f"[bold]Hashtags:[/bold] {hashtags}"
    )
    console.print(Panel(corpo, title="[06. DISTRIBUIDOR SOCIAL]", border_style="bright_yellow"))


async def _executar_ativos_multimodais(
    console: Console,
    tracer: trace.Tracer,
    equipe: EquipeRedacao,
    rascunho: RascunhoNewsletter,
    arquivo_relativo: str,
    uso_total: RunUsage,
    *,
    gerar_audio: bool,
    gerar_imagem: bool,
    gerar_social: bool,
    dry_run: bool,
) -> AtivosEdicao:
    """Executa em paralelo (fan-out) Narrador TTS, Ilustrador e Distribuidor Social."""
    arquivo_artigo = mcp_server.RAIZ_PROJETO / arquivo_relativo
    pasta_edicao = arquivo_artigo.parent
    pasta_relativa = pasta_edicao.relative_to(mcp_server.RAIZ_PROJETO).as_posix()

    async def _tarefa_narrador() -> ResultadoNarracao | None:
        if not gerar_audio or equipe.agente_narrador is None:
            return None
        with tracer.start_as_current_span("narrador_tts"):
            return await gerar_audio_edicao(
                rascunho, pasta_edicao, agente=equipe.agente_narrador, dry_run=dry_run
            )

    async def _tarefa_ilustrador() -> ResultadoIlustracao | None:
        if not gerar_imagem or equipe.agente_ilustrador is None:
            return None
        with tracer.start_as_current_span("ilustrador_capa"):
            return await gerar_ilustracao_edicao(
                rascunho, pasta_edicao, agente=equipe.agente_ilustrador, dry_run=dry_run
            )

    async def _tarefa_social() -> ResultadoSocial | None:
        if not gerar_social or equipe.agente_social is None:
            return None
        with tracer.start_as_current_span("distribuidor_social"):
            return await gerar_kit_social_edicao(
                rascunho, pasta_edicao, agente=equipe.agente_social
            )

    with tracer.start_as_current_span("ativos_multimodais"):
        with console.status(
            "[bold cyan]⏳ [04–06] Ativos Multimodais: executando Narrador (TTS) + Ilustrador + Social em paralelo...[/bold cyan]"
        ):
            narracao, ilustracao, social_res = await asyncio.gather(
                _tarefa_narrador(), _tarefa_ilustrador(), _tarefa_social()
            )

    arquivo_audio_rel: str | None = None
    arquivo_roteiro_rel: str | None = None
    arquivos_imagens: list[str] = []
    arquivos_extras: list[str] = []

    if narracao is not None:
        uso_total.incr(narracao.uso)
        arquivo_roteiro_rel = narracao.arquivo_roteiro.relative_to(
            mcp_server.RAIZ_PROJETO
        ).as_posix()
        if narracao.arquivo_audio is not None:
            arquivo_audio_rel = narracao.arquivo_audio.relative_to(
                mcp_server.RAIZ_PROJETO
            ).as_posix()
        _exibir_painel_narrador(console, narracao)

    if ilustracao is not None:
        uso_total.incr(ilustracao.uso)
        arquivos_extras.append(
            ilustracao.arquivo_briefing.relative_to(mcp_server.RAIZ_PROJETO).as_posix()
        )
        if ilustracao.arquivo_imagem is not None:
            img_rel = ilustracao.arquivo_imagem.relative_to(
                mcp_server.RAIZ_PROJETO
            ).as_posix()
            arquivos_imagens.append(img_rel)
            anexar_capa_markdown(
                arquivo_artigo,
                ilustracao.arquivo_imagem.name,
                ilustracao.briefing.texto_alt,
            )
        _exibir_painel_ilustrador(console, ilustracao)

    if social_res is not None:
        uso_total.incr(social_res.uso)
        for arq in social_res.arquivos_social:
            arquivos_extras.append(arq.relative_to(mcp_server.RAIZ_PROJETO).as_posix())
        _exibir_painel_social(console, social_res)

    return AtivosEdicao(
        pasta_edicao=pasta_relativa,
        arquivo_artigo=arquivo_relativo,
        arquivo_audio=arquivo_audio_rel,
        arquivo_roteiro_audio=arquivo_roteiro_rel,
        arquivos_imagens=arquivos_imagens,
        arquivos_extras=arquivos_extras,
    )


def _exibir_painel_metricas(
    console: Console,
    uso_total: RunUsage,
    duracao_segundos: float,
    rodadas: int,
    otel_ativo: bool,
) -> None:
    """Imprime painel Rich com métricas consolidadas de tokens, latência e OTel."""
    phoenix_info = (
        "Ativo → http://127.0.0.1:6006 (projeto: [bold]redacao-agentes-demo[/bold])"
        if otel_ativo
        else "Desativado (ative com `ENABLE_OTEL=1` para visualizar no Phoenix)"
    )
    corpo = (
        f"[bold]Tempo total:[/bold] {duracao_segundos:.2f}s  |  "
        f"[bold]Rodadas Redator↔Revisor:[/bold] {rodadas}\n"
        f"[bold]Requisições LLM:[/bold] {uso_total.requests}  |  "
        f"[bold]Chamadas de Tools (MCP):[/bold] {uso_total.tool_calls}\n"
        f"[bold]Tokens:[/bold] entrada={uso_total.input_tokens} | "
        f"saída={uso_total.output_tokens} | total={uso_total.total_tokens}\n"
        f"[bold]Arize Phoenix (OTLP):[/bold] {phoenix_info}"
    )
    console.print(Panel(corpo, title="[04. MÉTRICAS DA EXECUÇÃO]", border_style="white"))


async def executar_redacao(
    tema: str,
    *,
    max_rodadas: int = 2,
    revisao_rigorosa: bool = False,
    dry_run: bool = False,
    gerar_audio: bool = True,
    gerar_imagem: bool = True,
    gerar_social: bool = True,
    confirmar_fn: Callable[[str], str] = input,
    console: Console | None = None,
    equipe: EquipeRedacao | None = None,
) -> ResultadoRedacao:
    """Orquestra Pesquisador -> Loop (Redator <-> Revisor) -> Human-in-the-Loop."""
    saida = console or Console()
    inicio = time.perf_counter()
    tracer = configurar_observabilidade()
    otel_ativo = os.getenv("ENABLE_OTEL", "0").strip() == "1"
    _silenciar_logs_http()
    equipe_ativa = equipe or criar_equipe_redacao(
        tema, revisao_rigorosa=revisao_rigorosa, dry_run=dry_run
    )
    uso_total = RunUsage()

    try:
        with tracer.start_as_current_span("pipeline_redacao_newsletter") as span_pai:
            span_pai.set_attribute("redacao.tema", tema)
            span_pai.set_attribute("redacao.max_rodadas", max_rodadas)
            span_pai.set_attribute("redacao.revisao_rigorosa", revisao_rigorosa)
            span_pai.set_attribute("redacao.dry_run", dry_run)

            with tracer.start_as_current_span("planejador_busca"):
                with saida.status(
                    "[bold magenta]⏳ [00] Planejador de Busca: gerando consultas PT-BR e EN...[/bold magenta]"
                ):
                    res_plano = await equipe_ativa.agente_planejador_busca.run(
                        f"Planeje consultas curtas em PT-BR e inglês para pesquisar: {tema}"
                    )
            uso_total.incr(res_plano.usage)
            plano_busca = res_plano.output
            _exibir_painel_planejador(saida, plano_busca)

            prompt_pesquisa = (
                f"Execute a pesquisa sobre '{tema}' usando `buscar_noticias_web` "
                f"com as consultas PT-BR e inglês do plano abaixo:\n"
                f"{plano_busca.model_dump_json(indent=2)}"
            )
            with tracer.start_as_current_span("pesquisador"):
                with saida.status(
                    "[bold blue]⏳ [01] Pesquisador: buscando fontes reais na web via MCP...[/bold blue]"
                ):
                    res_pesquisa = await equipe_ativa.agente_pesquisador.run(prompt_pesquisa)
            uso_total.incr(res_pesquisa.usage)
            dossie = res_pesquisa.output
            _exibir_painel_pesquisador(saida, dossie)

            ajustes: list[str] = []
            rascunho: RascunhoNewsletter | None = None
            parecer: ParecerRevisao | None = None
            rodadas = 0
            contexto_redacao = ContextoRedacao(
                urls_autorizadas=[fonte.url for fonte in dossie.fontes]
            )

            for rodada in range(1, max(1, max_rodadas) + 1):
                rodadas = rodada
                prompt_redator = _montar_prompt_redator(dossie, rodada, ajustes)
                with tracer.start_as_current_span(f"redator (v{rodada})"):
                    with saida.status(
                        f"[bold cyan]⏳ [02] Redator (v{rodada}): escrevendo rascunho e validando guardrails...[/bold cyan]"
                    ):
                        res_redator = await equipe_ativa.agente_redator.run(
                            prompt_redator, deps=contexto_redacao
                        )
                uso_total.incr(res_redator.usage)
                rascunho = res_redator.output
                _exibir_painel_redator(saida, rascunho)

                prompt_revisor = _montar_prompt_revisor(
                    dossie, rascunho, rodada, revisao_rigorosa
                )
                with tracer.start_as_current_span("revisor"):
                    with saida.status(
                        f"[bold yellow]⏳ [03] Revisor (v{rodada}): aplicando rubrica editorial (0–10)...[/bold yellow]"
                    ):
                        res_revisor = await equipe_ativa.agente_revisor.run(prompt_revisor)
                uso_total.incr(res_revisor.usage)
                parecer = res_revisor.output
                _exibir_painel_revisor(saida, parecer)

                if parecer.aprovado and parecer.nota >= 8:
                    break
                ajustes = list(parecer.ajustes_solicitados)

            assert rascunho is not None and parecer is not None
            span_pai.set_attribute("redacao.rodadas_executadas", rodadas)
            span_pai.set_attribute("redacao.nota_final", parecer.nota)
            publicado, arquivo = _confirmar_e_publicar(
                saida, tema, rascunho, parecer, confirmar_fn
            )
            span_pai.set_attribute("redacao.publicado", publicado)

            ativos: AtivosEdicao | None = None
            if publicado and arquivo is not None:
                ativos = await _executar_ativos_multimodais(
                    saida,
                    tracer,
                    equipe_ativa,
                    rascunho,
                    arquivo,
                    uso_total,
                    gerar_audio=gerar_audio,
                    gerar_imagem=gerar_imagem,
                    gerar_social=gerar_social,
                    dry_run=dry_run,
                )

            span_pai.set_attribute("redacao.total_tokens", uso_total.total_tokens)
            _exibir_painel_metricas(
                saida, uso_total, time.perf_counter() - inicio, rodadas, otel_ativo
            )
    finally:
        if otel_ativo:
            _flush_observabilidade()

    return ResultadoRedacao(
        plano_busca=plano_busca,
        dossie=dossie,
        rascunho=rascunho,
        parecer=parecer,
        rodadas_executadas=rodadas,
        publicado=publicado,
        arquivo_publicado=arquivo,
        ativos=ativos,
    )


def carregar_rascunho_de_artigo(pasta_edicao: Path) -> RascunhoNewsletter:
    """Reconstrói um `RascunhoNewsletter` a partir de `artigo.md` já publicado."""
    arquivo = pasta_edicao / "artigo.md"
    if not arquivo.exists():
        raise FileNotFoundError(f"Arquivo `artigo.md` não encontrado em '{pasta_edicao}'.")
    texto = arquivo.read_text(encoding="utf-8")
    blocos = [b.strip() for b in re.split(r"\n\s*\n+", texto) if b.strip()]

    titulo = pasta_edicao.name
    subtitulo = "Edição técnica publicada."
    introducao = ""
    secoes: list[str] = []
    conclusao = ""
    fontes: list[str] = []
    secao_atual = "cabecalho"

    for bloco in blocos:
        if bloco.startswith("# "):
            titulo = bloco.removeprefix("# ").strip()
        elif bloco.startswith("!["):
            continue
        elif secao_atual == "cabecalho" and bloco.startswith("*") and bloco.endswith("*"):
            subtitulo = bloco.strip("*").strip()
        elif bloco.startswith("## Conclusão"):
            secao_atual = "conclusao"
        elif bloco.startswith("## Fontes"):
            secao_atual = "fontes"
        elif bloco.startswith("## "):
            secao_atual = "secao"
        elif secao_atual == "cabecalho" and not introducao:
            introducao = bloco
        elif secao_atual == "secao":
            secoes.append(bloco)
        elif secao_atual == "conclusao":
            conclusao = f"{conclusao}\n\n{bloco}".strip() if conclusao else bloco
        elif secao_atual == "fontes":
            for linha in bloco.splitlines():
                url = linha.lstrip("-• ").strip()
                if url.startswith("http"):
                    fontes.append(url)

    return RascunhoNewsletter(
        titulo=titulo,
        subtitulo=subtitulo,
        introducao=introducao or titulo,
        secoes=secoes or [introducao or titulo],
        conclusao=conclusao or "Resumo editorial concluído.",
        fontes_citadas=fontes,
        versao=1,
    )


def _carregar_briefing_existente(pasta_edicao: Path) -> BriefingVisual | None:
    """Carrega `briefing_visual.json` salvo anteriormente na pasta da edição."""
    caminho = pasta_edicao / "briefing_visual.json"
    if not caminho.exists():
        return None
    return BriefingVisual.model_validate_json(caminho.read_text(encoding="utf-8"))


async def reexecutar_agente_edicao(
    pasta_edicao: Path,
    agente: str,
    *,
    dry_run: bool = False,
    novo_briefing: bool = False,
    console: Console | None = None,
    equipe: EquipeRedacao | None = None,
) -> AtivosEdicao:
    """Reexecuta apenas 1 agente pós-aprovação (`ilustrador`, `narrador`, `social` ou `todos`)."""
    saida = console or Console()
    inicio = time.perf_counter()
    tracer = configurar_observabilidade()
    otel_ativo = os.getenv("ENABLE_OTEL", "0").strip() == "1"
    _silenciar_logs_http()

    pasta_resolvida = pasta_edicao if pasta_edicao.is_absolute() else (mcp_server.RAIZ_PROJETO / pasta_edicao)
    rascunho = carregar_rascunho_de_artigo(pasta_resolvida)
    equipe_ativa = equipe or criar_equipe_redacao(rascunho.titulo, dry_run=dry_run)
    uso_total = RunUsage()

    arquivo_artigo = pasta_resolvida / "artigo.md"
    pasta_rel = pasta_resolvida.relative_to(mcp_server.RAIZ_PROJETO).as_posix()
    artigo_rel = arquivo_artigo.relative_to(mcp_server.RAIZ_PROJETO).as_posix()

    rodar_audio = agente in {"narrador", "todos"}
    rodar_imagem = agente in {"ilustrador", "todos"}
    rodar_social = agente in {"social", "todos"}
    briefing_previo = None if novo_briefing else _carregar_briefing_existente(pasta_resolvida)
    roteiro_previo = None if novo_briefing else carregar_roteiro_existente(pasta_resolvida)

    async def _tarefa_narrador() -> ResultadoNarracao | None:
        if not rodar_audio or equipe_ativa.agente_narrador is None:
            return None
        with tracer.start_as_current_span("narrador_tts"):
            return await gerar_audio_edicao(
                rascunho,
                pasta_resolvida,
                agente=equipe_ativa.agente_narrador,
                roteiro_existente=roteiro_previo,
                dry_run=dry_run,
            )

    async def _tarefa_ilustrador() -> ResultadoIlustracao | None:
        if not rodar_imagem or equipe_ativa.agente_ilustrador is None:
            return None
        with tracer.start_as_current_span("ilustrador_capa"):
            return await gerar_ilustracao_edicao(
                rascunho,
                pasta_resolvida,
                agente=equipe_ativa.agente_ilustrador,
                briefing_existente=briefing_previo,
                dry_run=dry_run,
            )

    async def _tarefa_social() -> ResultadoSocial | None:
        if not rodar_social or equipe_ativa.agente_social is None:
            return None
        with tracer.start_as_current_span("distribuidor_social"):
            return await gerar_kit_social_edicao(
                rascunho, pasta_resolvida, agente=equipe_ativa.agente_social
            )

    try:
        with tracer.start_as_current_span("reexecucao_agente_edicao") as span:
            span.set_attribute("redacao.pasta_edicao", pasta_rel)
            span.set_attribute("redacao.agente_reexecutado", agente)
            with saida.status(
                f"[bold cyan]⏳ Reexecutando agente '{agente}' para '{pasta_resolvida.name}'...[/bold cyan]"
            ):
                narracao, ilustracao, social_res = await asyncio.gather(
                    _tarefa_narrador(), _tarefa_ilustrador(), _tarefa_social()
                )
    finally:
        if otel_ativo:
            _flush_observabilidade()

    arquivo_audio_rel: str | None = None
    arquivo_roteiro_rel: str | None = None
    arquivos_imagens: list[str] = []
    arquivos_extras: list[str] = []

    if narracao is not None:
        uso_total.incr(narracao.uso)
        arquivo_roteiro_rel = narracao.arquivo_roteiro.relative_to(mcp_server.RAIZ_PROJETO).as_posix()
        if narracao.arquivo_audio is not None:
            arquivo_audio_rel = narracao.arquivo_audio.relative_to(mcp_server.RAIZ_PROJETO).as_posix()
        _exibir_painel_narrador(saida, narracao)

    if ilustracao is not None:
        uso_total.incr(ilustracao.uso)
        arquivos_extras.append(ilustracao.arquivo_briefing.relative_to(mcp_server.RAIZ_PROJETO).as_posix())
        if ilustracao.arquivo_imagem is not None:
            img_rel = ilustracao.arquivo_imagem.relative_to(mcp_server.RAIZ_PROJETO).as_posix()
            arquivos_imagens.append(img_rel)
            anexar_capa_markdown(
                arquivo_artigo, ilustracao.arquivo_imagem.name, ilustracao.briefing.texto_alt
            )
        _exibir_painel_ilustrador(saida, ilustracao)

    if social_res is not None:
        uso_total.incr(social_res.uso)
        for arq in social_res.arquivos_social:
            arquivos_extras.append(arq.relative_to(mcp_server.RAIZ_PROJETO).as_posix())
        _exibir_painel_social(saida, social_res)

    _exibir_painel_metricas(
        saida, uso_total, time.perf_counter() - inicio, rodadas=0, otel_ativo=otel_ativo
    )
    return AtivosEdicao(
        pasta_edicao=pasta_rel,
        arquivo_artigo=artigo_rel,
        arquivo_audio=arquivo_audio_rel,
        arquivo_roteiro_audio=arquivo_roteiro_rel,
        arquivos_imagens=arquivos_imagens,
        arquivos_extras=arquivos_extras,
    )


def criar_parser() -> argparse.ArgumentParser:
    """Configura a interface de linha de comando (CLI) da redação."""
    parser = argparse.ArgumentParser(
        description="Pipeline multiagente de redação de newsletter automatizada."
    )
    parser.add_argument(
        "--tema",
        help='Tema central da edição (ex.: "Avanços na computação quântica").',
    )
    parser.add_argument(
        "--reexecutar-edicao",
        help='Pasta de uma edição já gerada para reexecutar apenas 1 agente (ex.: "edicoes/meu-tema").',
    )
    parser.add_argument(
        "--agente",
        choices=["ilustrador", "narrador", "social", "todos"],
        default="ilustrador",
        help="Agente a reexecutar com `--reexecutar-edicao` (padrão: ilustrador).",
    )
    parser.add_argument(
        "--novo-briefing",
        action="store_true",
        help="Força recriar `briefing_visual.json` ao reexecutar o agente ilustrador.",
    )
    parser.add_argument(
        "--max-rodadas",
        type=int,
        default=2,
        help="Número máximo de iterações entre Redator e Revisor (padrão: 2).",
    )
    parser.add_argument(
        "--revisao-rigorosa",
        action="store_true",
        help="Orienta o Revisor a exigir pelo menos uma rodada de refinamento na v1.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Executa com FunctionModel local sem depender de Ollama ou API externa.",
    )
    parser.add_argument(
        "--sem-audio",
        action="store_true",
        help="Desativa o Agente Narrador (Text-to-Speech) após a publicação.",
    )
    parser.add_argument(
        "--sem-imagem",
        action="store_true",
        help="Desativa o Agente Ilustrador após a publicação.",
    )
    parser.add_argument(
        "--sem-social",
        action="store_true",
        help="Desativa o Agente Distribuidor Social após a publicação.",
    )
    return parser


def _silenciar_logs_http() -> None:
    """Reduz ruído de logs HTTP 503/retry no terminal salvo quando `DEBUG_HTTP=1`."""
    if os.getenv("DEBUG_HTTP", "0").strip() == "1":
        return
    for nome_logger in ("httpx", "httpcore", "google_genai", "google.genai"):
        logging.getLogger(nome_logger).setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> None:
    """Ponto de entrada CLI do pipeline de redação."""
    _silenciar_logs_http()
    parser = criar_parser()
    args = parser.parse_args(argv)
    if not args.reexecutar_edicao and not args.tema:
        parser.error("Informe `--tema` para nova edição ou `--reexecutar-edicao` para reprocessar um agente.")
    try:
        if args.reexecutar_edicao:
            asyncio.run(
                reexecutar_agente_edicao(
                    pasta_edicao=Path(args.reexecutar_edicao),
                    agente=args.agente,
                    dry_run=args.dry_run,
                    novo_briefing=args.novo_briefing,
                )
            )
            return
        asyncio.run(
            executar_redacao(
                tema=args.tema,
                max_rodadas=args.max_rodadas,
                revisao_rigorosa=args.revisao_rigorosa,
                dry_run=args.dry_run,
                gerar_audio=not args.sem_audio,
                gerar_imagem=not args.sem_imagem,
                gerar_social=not args.sem_social,
            )
        )
    except (ModelAPIError, ExceptionGroup) as erro:
        Console().print(
            Panel(
                f"Todos os modelos da cadeia de fallback falharam temporariamente:\n{erro}\n\n"
                "Dicas: aguarde alguns segundos e tente novamente, ative "
                "`OLLAMA_FALLBACK_ENABLED=1` no `.env` ou rode com `--dry-run`.",
                title="[ERRO DE PROVEDOR — FAILOVER ESGOTADO]",
                border_style="red",
            )
        )
        raise SystemExit(1) from erro


if __name__ == "__main__":
    main()
