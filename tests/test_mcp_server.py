"""Testes unitários do servidor MCP local (`mcp_server.py`)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import mcp_server
from mcp_server import (
    ERRO_SEGURANCA,
    buscar_noticias_web,
    ler_documento_redacao,
    publicar_edicao_newsletter,
)


def test_buscar_noticias_web_mock_computacao_quantica(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MOCK_SEARCH", "1")

    bruto = buscar_noticias_web("Avanços na computação quântica", limite=5)
    dados = json.loads(bruto)

    assert dados["origem"] == "fallback_local"
    assert dados["total"] == 3
    assert len(dados["resultados"]) == 3
    assert any("qubits" in item["trecho"].lower() for item in dados["resultados"])


def test_buscar_noticias_web_erro_de_rede_nao_fabrica_urls_falsas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MOCK_SEARCH", "0")

    def _falhar(tema: str, limite: int) -> list[mcp_server.ItemNoticia]:
        raise RuntimeError("Rate limit simulado")

    monkeypatch.setattr(mcp_server, "_executar_busca_ddgs", _falhar)

    dados = json.loads(buscar_noticias_web("Agentes de IA", limite=3))
    assert dados["origem"] == "ddgs_erro"
    assert dados["total"] == 0
    assert dados["resultados"] == []
    assert "inglês" in dados["dica"].lower()


def test_ler_documento_redacao_autorizados() -> None:
    assert "RULES.md" in ler_documento_redacao("RULES.md")
    assert "Guia Editorial" in ler_documento_redacao("docs/guia_editorial.md")
    assert "Revisão Editorial" in ler_documento_redacao(
        "skills/revisao_editorial/SKILL.md"
    )


@pytest.mark.parametrize(
    "caminho_bloqueado",
    [
        ".env",
        ".env.example",
        "../RULES.md",
        "docs/../.env",
        "docs/../../secrets.txt",
        "pyproject.toml",
        "config_modelo.py",
        "C:/Windows/win.ini",
        "/etc/passwd",
    ],
)
def test_ler_documento_redacao_bloqueia_acessos_indevidos(
    caminho_bloqueado: str,
) -> None:
    assert ler_documento_redacao(caminho_bloqueado) == ERRO_SEGURANCA


def test_publicar_edicao_newsletter_sanitiza_slug_e_atualiza_handoff(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(mcp_server, "RAIZ_PROJETO", tmp_path)

    resposta = json.loads(
        publicar_edicao_newsletter(
            slug="Edição #01: Computação Quântica!!",
            conteudo_markdown="# Newsletter Quântica\n\nConteúdo aprovado.",
            resumo_handoff="Primeira edição sobre computação quântica publicada.",
        )
    )

    assert resposta["status"] == "publicado"
    assert resposta["slug"] == "edicao-01-computacao-quantica"
    assert resposta["pasta"] == "edicoes/edicao-01-computacao-quantica"
    assert resposta["arquivo"] == "edicoes/edicao-01-computacao-quantica/artigo.md"

    arquivo_salvo = tmp_path / "edicoes" / "edicao-01-computacao-quantica" / "artigo.md"
    assert arquivo_salvo.exists()
    assert "Conteúdo aprovado." in arquivo_salvo.read_text(encoding="utf-8")

    handoff = tmp_path / "handoff.md"
    assert handoff.exists()
    conteudo_handoff = handoff.read_text(encoding="utf-8")
    assert "edicao-01-computacao-quantica" in conteudo_handoff
    assert "Primeira edição sobre computação quântica publicada." in conteudo_handoff
