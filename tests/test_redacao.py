"""Testes unitários do orquestrador `redacao.py` (loop v1->v2, Rich e HITL)."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

import pytest
from pydantic_ai.mcp import MCPToolset
from rich.console import Console

import mcp_server
from redacao import criar_mcp_toolset, executar_redacao


@pytest.mark.asyncio
async def test_executar_redacao_loop_revisao_rigorosa_e_paineis_rich() -> None:
    buffer = StringIO()
    console = Console(file=buffer, force_terminal=False, width=100)

    resultado = await executar_redacao(
        tema="Avanços na computação quântica",
        max_rodadas=2,
        revisao_rigorosa=True,
        dry_run=True,
        confirmar_fn=lambda _: "n",
        console=console,
    )

    saida = buffer.getvalue()
    assert resultado.rodadas_executadas == 2
    assert resultado.rascunho.versao == 2
    assert resultado.parecer.aprovado is True
    assert resultado.parecer.nota >= 8
    assert resultado.publicado is False
    assert resultado.arquivo_publicado is None

    assert "[00. PLANEJADOR DE BUSCA — PT/EN]" in saida
    assert "[01. PESQUISADOR]" in saida
    assert "[02. REDATOR - v1]" in saida
    assert "[03. REVISOR - Nota 7/10]" in saida
    assert "[02. REDATOR - v2]" in saida
    assert "[03. REVISOR - Nota 9/10]" in saida
    assert "[04. MÉTRICAS DA EXECUÇÃO]" in saida
    assert "[HUMAN-IN-THE-LOOP — PRÉ-PUBLICAÇÃO]" in saida
    assert resultado.plano_busca is not None
    assert len(resultado.plano_busca.queries_pt) >= 1
    assert len(resultado.plano_busca.queries_en) >= 1


@pytest.mark.asyncio
async def test_executar_redacao_hitl_publica_quando_confirmado(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(mcp_server, "RAIZ_PROJETO", tmp_path)
    buffer = StringIO()
    console = Console(file=buffer, force_terminal=False, width=100)

    resultado = await executar_redacao(
        tema="Avanços na computação quântica",
        max_rodadas=2,
        revisao_rigorosa=False,
        dry_run=True,
        confirmar_fn=lambda _: "s",
        console=console,
    )

    assert resultado.rodadas_executadas == 1
    assert resultado.publicado is True
    assert (
        resultado.arquivo_publicado
        == "edicoes/avancos-na-computacao-quantica/artigo.md"
    )

    arquivo_md = tmp_path / "edicoes" / "avancos-na-computacao-quantica" / "artigo.md"
    assert arquivo_md.exists()
    assert "# Avanços na computação quântica" in arquivo_md.read_text(encoding="utf-8")
    assert (tmp_path / "handoff.md").exists()


def test_criar_mcp_toolset_retorna_instancia_valida() -> None:
    toolset = criar_mcp_toolset()
    assert isinstance(toolset, MCPToolset)
