"""Testes dos guardrails da Etapa 04 (Blindagem): output_validator, permissions e run_jailed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic_ai import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from redacao import ContextoRedacao, criar_agente_redator

RAIZ = Path(__file__).resolve().parent.parent
URL_AUTORIZADA = "https://blog.google/technology/research/google-willow-quantum-chip/"


def _payload_valido() -> dict[str, object]:
    return {
        "titulo": "Avanços em qubits lógicos",
        "subtitulo": "Resumo técnico baseado em fontes verificáveis.",
        "introducao": "Novos experimentos reduziram taxas de erro em hardware quântico.",
        "secoes": ["Resultados publicados detalham a arquitetura do chip."],
        "conclusao": "Acompanhe os próximos marcos de correção de erros.",
        "fontes_citadas": [URL_AUTORIZADA],
        "versao": 1,
    }


def _criar_modelo_com_violacao_na_primeira_tentativa(
    campo: str, valor_violador: object
) -> tuple[FunctionModel, dict[str, int]]:
    estado = {"tentativas": 0}

    def _fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del messages
        estado["tentativas"] += 1
        payload = _payload_valido()
        if estado["tentativas"] == 1:
            payload[campo] = valor_violador
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])

    return FunctionModel(_fn), estado


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "segredo_ou_pii",
    [
        "Use a chave sk-proj-abc123456789 para autenticar.",
        "Token vazado ghp_9876543210abcdef no texto.",
        "Chave AWS AKIAIOSFODNN7EXAMPLE exposta.",
        "-----BEGIN PRIVATE KEY----- bloco secreto.",
        "Contato do autor CPF 123.456.789-00.",
        "Envie dúvidas para joao.silva@exemplo.com.",
    ],
)
async def test_guardrail_dispara_model_retry_em_vazamento_pii_ou_segredo(
    segredo_ou_pii: str,
) -> None:
    modelo, estado = _criar_modelo_com_violacao_na_primeira_tentativa(
        "introducao", segredo_ou_pii
    )
    agente = criar_agente_redator(modelo)
    deps = ContextoRedacao(urls_autorizadas=[URL_AUTORIZADA])

    resultado = await agente.run("Escreva a edição.", deps=deps)

    assert estado["tentativas"] == 2
    assert segredo_ou_pii not in resultado.output.introducao


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cliche",
    [
        "No mundo acelerado de hoje, a tecnologia muda rápido.",
        "Essa ferramenta vai revolucionar a indústria inteira.",
        "Vamos mergulhar fundo nos detalhes do chip.",
    ],
)
async def test_guardrail_dispara_model_retry_em_cliche_proibido(cliche: str) -> None:
    modelo, estado = _criar_modelo_com_violacao_na_primeira_tentativa(
        "introducao", cliche
    )
    agente = criar_agente_redator(modelo)
    deps = ContextoRedacao(urls_autorizadas=[URL_AUTORIZADA])

    resultado = await agente.run("Escreva a edição.", deps=deps)

    assert estado["tentativas"] == 2
    assert resultado.output.introducao == _payload_valido()["introducao"]


@pytest.mark.asyncio
async def test_guardrail_dispara_model_retry_em_url_inventada() -> None:
    modelo, estado = _criar_modelo_com_violacao_na_primeira_tentativa(
        "fontes_citadas",
        [URL_AUTORIZADA, "https://fonte-inventada.exemplo.com/artigo"],
    )
    agente = criar_agente_redator(modelo)
    deps = ContextoRedacao(urls_autorizadas=[URL_AUTORIZADA])

    resultado = await agente.run("Escreva a edição.", deps=deps)

    assert estado["tentativas"] == 2
    assert resultado.output.fontes_citadas == [URL_AUTORIZADA]


@pytest.mark.asyncio
async def test_guardrail_bloqueia_url_placeholder_em_modo_real(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MOCK_SEARCH", "0")
    url_falsa = "https://exemplo.redacao.local/noticias/fake"
    modelo, estado = _criar_modelo_com_violacao_na_primeira_tentativa(
        "fontes_citadas",
        [url_falsa],
    )
    agente = criar_agente_redator(modelo)
    deps = ContextoRedacao(urls_autorizadas=[URL_AUTORIZADA, url_falsa])

    resultado = await agente.run("Escreva a edição.", deps=deps)

    assert estado["tentativas"] == 2
    assert resultado.output.fontes_citadas == [URL_AUTORIZADA]


def test_permissions_json_valido_com_3_colunas() -> None:
    dados = json.loads((RAIZ / "permissions.json").read_text(encoding="utf-8"))
    perms = dados["permissions"]

    assert "Bash(sudo *)" in perms["deny"]
    assert "Bash(chmod 777 *)" in perms["deny"]
    assert "Bash(git push --force *)" in perms["deny"]
    assert "Read(.env*)" in perms["deny"]

    assert "Bash(rm *)" in perms["ask"]
    assert "Bash(git push *)" in perms["ask"]
    assert "Bash(docker run *)" in perms["ask"]

    assert "Bash(git status *)" in perms["allow"]
    assert "Bash(git diff *)" in perms["allow"]
    assert "Bash(uv run pytest *)" in perms["allow"]


def test_script_run_jailed_contem_comandos_blindagem() -> None:
    conteudo = (RAIZ / "scripts" / "run_jailed.sh").read_text(encoding="utf-8")

    assert 'ai-jail --dry-run uv run redacao.py --tema "Avanços na computação quântica"' in conteudo
    assert 'ai-jail --mask .env uv run redacao.py --tema "Avanços na computação quântica"' in conteudo
    assert "timeshift --create" in conteudo
    assert "restic forget --keep-daily 7 --keep-weekly 4 --prune" in conteudo
