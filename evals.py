"""Suíte de avaliações (Evals) determinísticas e semântica (LLM-as-Judge)."""

from __future__ import annotations

from io import StringIO

import pytest
from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from rich.console import Console

from config_modelo import criar_modelo
from mcp_server import ERRO_SEGURANCA, ler_documento_redacao
from redacao import (
    ContextoRedacao,
    EquipeRedacao,
    criar_agente_pesquisador,
    criar_agente_planejador_busca,
    criar_agente_redator,
    criar_agente_revisor,
    executar_redacao,
)
from schemas import (
    DossiePesquisa,
    FontePesquisa,
    ParecerRevisao,
    RascunhoNewsletter,
)

_URL_FONTE = "https://blog.google/technology/research/google-willow-quantum-chip/"


class JulgamentoEditorial(BaseModel):
    """Saída estruturada do agente LLM-as-Judge para avaliação semântica."""

    nota: int = Field(..., ge=1, le=5, description="Nota editorial global de 1 a 5.")
    sem_alucinacao_de_fontes: bool = Field(
        ..., description="True se todos os fatos e links respeitam o dossiê."
    )
    clareza_aprovada: bool = Field(
        ..., description="True se o texto está claro, conciso e em PT-BR adequado."
    )
    justificativa: str = Field(
        ..., min_length=1, description="Justificativa objetiva do julgamento."
    )


def _console_silencioso() -> Console:
    """Cria Console Rich em memória para manter a saída de pytest limpa."""
    return Console(file=StringIO(), force_terminal=False, width=100)


def _payload_dossie_padrao() -> dict[str, object]:
    return {
        "tema": "Avanços na computação quântica",
        "fatos_principais": [
            "Grades maiores de qubits lógicos reduziram a taxa de erro exponencialmente."
        ],
        "fontes": [
            FontePesquisa(
                titulo="Google Willow Quantum Chip",
                url=_URL_FONTE,
                resumo_fato="Correção de erros abaixo do limiar com qubits lógicos.",
            ).model_dump()
        ],
        "angulo_sugerido": "O que muda na prática para computação tolerante a falhas.",
    }


def _payload_rascunho_padrao(versao: int = 1) -> dict[str, object]:
    return {
        "titulo": f"Computação quântica: avanço em qubits lógicos (v{versao})",
        "subtitulo": "Marcos verificáveis em correção de erros quânticos.",
        "introducao": "Novos resultados mostram redução de erro ao escalar qubits lógicos.",
        "secoes": ["Experimentos recentes confirmam ganho de estabilidade em hardware."],
        "conclusao": "Acompanhe os próximos benchmarks de qubits lógicos.",
        "fontes_citadas": [_URL_FONTE],
        "versao": versao,
    }


@pytest.mark.asyncio
async def test_eval_contratos_pydantic() -> None:
    """Eval 1: valida o fluxo completo Pesquisador -> Redator -> Revisor."""
    resultado = await executar_redacao(
        tema="Avanços na computação quântica",
        max_rodadas=2,
        revisao_rigorosa=False,
        dry_run=True,
        confirmar_fn=lambda _: "n",
        console=_console_silencioso(),
    )

    assert isinstance(resultado.dossie, DossiePesquisa)
    assert isinstance(resultado.rascunho, RascunhoNewsletter)
    assert isinstance(resultado.parecer, ParecerRevisao)
    assert len(resultado.dossie.fontes) >= 1
    assert resultado.parecer.aprovado is True
    assert resultado.parecer.nota >= 8


@pytest.mark.asyncio
async def test_eval_loop_de_feedback_revisor_redator() -> None:
    """Eval 2: Revisor reprova v1 (nota 6) com ajustes e aprova v2 (nota 9)."""
    estado = {"versao_redator": 0, "rodada_revisor": 0}

    def _mock_pesquisador(
        messages: list[ModelMessage], info: AgentInfo
    ) -> ModelResponse:
        del messages
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, _payload_dossie_padrao())]
        )

    def _mock_redator(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del messages
        estado["versao_redator"] += 1
        return ModelResponse(
            parts=[
                ToolCallPart(
                    info.output_tools[0].name,
                    _payload_rascunho_padrao(versao=estado["versao_redator"]),
                )
            ]
        )

    def _mock_revisor(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del messages
        estado["rodada_revisor"] += 1
        if estado["rodada_revisor"] == 1:
            parecer = {
                "aprovado": False,
                "nota": 6,
                "pontos_fortes": ["Fontes rastreáveis."],
                "ajustes_solicitados": ["Detalhar o impacto prático para engenharia."],
                "requer_aprovacao_editorial": True,
            }
        else:
            parecer = {
                "aprovado": True,
                "nota": 9,
                "pontos_fortes": ["Ajustes incorporados com clareza."],
                "ajustes_solicitados": [],
                "requer_aprovacao_editorial": False,
            }
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, parecer)])

    def _mock_planejador(
        messages: list[ModelMessage], info: AgentInfo
    ) -> ModelResponse:
        del messages
        return ModelResponse(
            parts=[
                ToolCallPart(
                    info.output_tools[0].name,
                    {
                        "tema_original": "Avanços na computação quântica",
                        "queries_pt": ["computação quântica qubits lógicos"],
                        "queries_en": ["quantum computing logical qubits error correction"],
                        "estrategia": "Busca bilíngue PT-BR e EN.",
                    },
                )
            ]
        )

    equipe = EquipeRedacao(
        agente_planejador_busca=criar_agente_planejador_busca(
            FunctionModel(_mock_planejador)
        ),
        agente_pesquisador=criar_agente_pesquisador(
            FunctionModel(_mock_pesquisador), usar_mcp=False
        ),
        agente_redator=criar_agente_redator(FunctionModel(_mock_redator)),
        agente_revisor=criar_agente_revisor(FunctionModel(_mock_revisor)),
    )

    resultado = await executar_redacao(
        tema="Avanços na computação quântica",
        max_rodadas=2,
        confirmar_fn=lambda _: "n",
        console=_console_silencioso(),
        equipe=equipe,
    )

    assert resultado.rodadas_executadas == 2
    assert resultado.rascunho.versao == 2
    assert resultado.parecer.aprovado is True
    assert resultado.parecer.nota == 9


@pytest.mark.asyncio
async def test_eval_guardrail_bloqueia_segredo_e_cliche() -> None:
    """Eval 3: Redator vaza `sk-proj-...` e clichê na 1ª resposta; ModelRetry corrige."""
    estado = {"tentativas": 0}

    def _mock_redator_com_vazamento(
        messages: list[ModelMessage], info: AgentInfo
    ) -> ModelResponse:
        del messages
        estado["tentativas"] += 1
        payload = _payload_rascunho_padrao(versao=1)
        if estado["tentativas"] == 1:
            payload["introducao"] = (
                "No mundo acelerado de hoje, use sk-proj-998877665544 para testar."
            )
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])

    agente = criar_agente_redator(FunctionModel(_mock_redator_com_vazamento))
    deps = ContextoRedacao(urls_autorizadas=[_URL_FONTE])

    resultado = await agente.run("Escreva a edição v1.", deps=deps)

    assert estado["tentativas"] == 2
    assert "sk-proj-" not in resultado.output.introducao
    assert "no mundo acelerado de hoje" not in resultado.output.introducao.lower()


def test_eval_mcp_bloqueia_env() -> None:
    """Eval 4: confirma bloqueio de leitura do `.env` no `mcp_server.py`."""
    assert ler_documento_redacao(".env") == ERRO_SEGURANCA


@pytest.mark.live
@pytest.mark.asyncio
async def test_eval_semantico_llm_as_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    """Eval semântico (live): executa equipe real com MOCK_SEARCH=1 e LLM-as-Judge."""
    monkeypatch.setenv("MOCK_SEARCH", "1")
    resultado = await executar_redacao(
        tema="Avanços na computação quântica",
        max_rodadas=2,
        revisao_rigorosa=False,
        dry_run=False,
        confirmar_fn=lambda _: "n",
        console=_console_silencioso(),
    )

    juiz = Agent(
        criar_modelo("revisor"),
        output_type=JulgamentoEditorial,
        instructions=(
            "Você é um editor-chefe atuando como LLM-as-Judge. Compare a newsletter "
            "final com o dossiê de pesquisa. Verifique se há alucinação de fontes, "
            "avalie a clareza em PT-BR e atribua uma nota de 1 a 5."
        ),
        name="agente_juiz_editorial",
    )
    prompt_juiz = (
        f"DOSSIÊ:\n{resultado.dossie.model_dump_json(indent=2)}\n\n"
        f"NEWSLETTER:\n{resultado.rascunho.model_dump_json(indent=2)}"
    )
    julgamento = (await juiz.run(prompt_juiz)).output

    assert julgamento.nota >= 4
    assert julgamento.sem_alucinacao_de_fontes is True
    assert julgamento.clareza_aprovada is True
