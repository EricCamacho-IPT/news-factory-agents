"""Smoke tests da API FastAPI (`api.py`), SSE, HITL e artefatos Docker."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import mcp_server
from api import app

RAIZ = Path(__file__).resolve().parent.parent


def _parsear_eventos_sse(corpo: str) -> list[tuple[str, dict[str, object]]]:
    """Converte resposta SSE bruta em lista de tuplas (evento, payload_json)."""
    eventos: list[tuple[str, dict[str, object]]] = []
    for bloco in corpo.strip().split("\n\n"):
        if not bloco.strip():
            continue
        nome = ""
        dados: dict[str, object] = {}
        for linha in bloco.splitlines():
            if linha.startswith("event: "):
                nome = linha.removeprefix("event: ").strip()
            elif linha.startswith("data: "):
                dados = json.loads(linha.removeprefix("data: ").strip())
        if nome:
            eventos.append((nome, dados))
    return eventos


def test_health_retorna_status_e_metadados(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3")
    monkeypatch.setenv("APP_ENV", "teste")

    client = TestClient(app)
    resp = client.get("/health")

    assert resp.status_code == 200
    dados = resp.json()
    assert dados["status"] == "ok"
    assert dados["provider"] == "ollama"
    assert dados["modelo"] == "qwen3"
    assert isinstance(dados["usuario_execucao"], str) and len(dados["usuario_execucao"]) > 0
    assert dados["ambiente"] == "teste"


def test_stream_sse_e_aprovacao_hitl(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(mcp_server, "RAIZ_PROJETO", tmp_path)
    client = TestClient(app)

    resp_stream = client.post(
        "/newsletter/stream",
        json={
            "tema": "Avanços na computação quântica",
            "aprovacao_automatica": False,
            "revisao_rigorosa": True,
            "dry_run": True,
        },
    )
    assert resp_stream.status_code == 200
    assert "text/event-stream" in resp_stream.headers["content-type"]

    eventos = _parsear_eventos_sse(resp_stream.text)
    nomes = [nome for nome, _ in eventos]
    assert nomes == [
        "planejador_busca",
        "pesquisador",
        "redator_v1",
        "revisor_feedback",
        "redator_v2",
        "revisor_feedback",
        "aguardando_editor",
    ]

    payload_espera = eventos[-1][1]
    draft_id = str(payload_espera["draft_id"])
    assert draft_id

    resp_aprovar = client.post(f"/newsletter/aprovar/{draft_id}")
    assert resp_aprovar.status_code == 200
    dados_aprovacao = resp_aprovar.json()
    assert dados_aprovacao["status"] == "publicado"
    assert dados_aprovacao["draft_id"] == draft_id

    arquivo_md = tmp_path / dados_aprovacao["arquivo"]
    assert arquivo_md.exists()
    assert (tmp_path / "handoff.md").exists()


def test_aprovar_draft_inexistente_retorna_404() -> None:
    client = TestClient(app)
    resp = client.post("/newsletter/aprovar/id-inexistente")
    assert resp.status_code == 404


def test_dockerfile_e_dockerignore_seguem_boas_praticas() -> None:
    dockerfile = (RAIZ / "Dockerfile").read_text(encoding="utf-8")
    dockerignore = (RAIZ / ".dockerignore").read_text(encoding="utf-8")

    assert "FROM python:3.12-slim" in dockerfile
    assert "uv sync --frozen --no-dev" in dockerfile
    assert "USER appuser" in dockerfile
    assert "EXPOSE 8000" in dockerfile

    for padrao in (".env", ".venv/", ".git/", "edicoes/", "__pycache__/"):
        assert padrao in dockerignore
