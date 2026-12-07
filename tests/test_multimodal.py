"""Testes unitários do Agente Ilustrador (`ilustrador.py`), Distribuidor Social (`social.py`) e fan-out paralelo."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console

import ilustrador
import mcp_server
from ilustrador import (
    anexar_capa_markdown,
    criar_agente_ilustrador,
    criar_modelo_ilustrador_dry_run,
    gerar_ilustracao_edicao,
)
from redacao import executar_redacao
from schemas import RascunhoNewsletter
from social import (
    criar_agente_social,
    criar_modelo_social_dry_run,
    gerar_kit_social_edicao,
    limpar_quebras_linha,
)


def _rascunho_exemplo() -> RascunhoNewsletter:
    return RascunhoNewsletter(
        titulo="Ferramentas de harness na orquestração de agentes",
        subtitulo="Como harnesses estruturam testes, guardrails e execução confiável.",
        introducao="Harnesses se tornaram peça central em pipelines de agentes de IA.",
        secoes=["Separação entre modelo, ferramentas MCP e avaliação contínua."],
        conclusao="Adote contratos tipados e telemetria desde a v1.",
        fontes_citadas=["https://ai.pydantic.dev/"],
        versao=1,
    )


@pytest.mark.asyncio
async def test_ilustrador_dry_run_nao_cria_svg_e_salva_briefing(
    tmp_path: Path,
) -> None:
    pasta = tmp_path / "edicoes" / "harness-agentes"
    agente = criar_agente_ilustrador(criar_modelo_ilustrador_dry_run("Harness de Agentes"))

    res = await gerar_ilustracao_edicao(
        _rascunho_exemplo(), pasta, agente=agente, dry_run=True
    )

    assert res.origem == "dry_run"
    assert res.arquivo_imagem is None
    assert not (pasta / "capa.svg").exists()
    assert res.arquivo_briefing.exists()


@pytest.mark.asyncio
async def test_ilustrador_pollinations_gera_imagem_real_e_embute_no_artigo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("IMAGE_PROVIDER", "pollinations")
    pasta = tmp_path / "edicoes" / "harness-agentes"
    pasta.mkdir(parents=True)
    artigo = pasta / "artigo.md"
    artigo.write_text("# Título da Edição\n\nCorpo do artigo.\n", encoding="utf-8")

    def _fake_pollinations(prompt_imagem: str, pasta_ed: Path) -> Path:
        del prompt_imagem
        destino = pasta_ed / "ilustracao.jpg"
        destino.write_bytes(b"\xff\xd8\xff\xe0FAKEJPEG")
        return destino

    monkeypatch.setattr(ilustrador, "_gerar_imagem_pollinations", _fake_pollinations)
    agente = criar_agente_ilustrador(criar_modelo_ilustrador_dry_run("Harness de Agentes"))

    res = await gerar_ilustracao_edicao(
        _rascunho_exemplo(), pasta, agente=agente, dry_run=False
    )

    assert res.origem == "pollinations_flux"
    assert res.arquivo_imagem == pasta / "ilustracao.jpg"
    assert res.arquivo_imagem.exists()

    anexar_capa_markdown(artigo, "ilustracao.jpg", res.briefing.texto_alt)
    anexar_capa_markdown(artigo, "ilustracao.jpg", res.briefing.texto_alt)  # idempotente
    conteudo = artigo.read_text(encoding="utf-8")
    assert conteudo.count("](ilustracao.jpg)") == 1


@pytest.mark.asyncio
async def test_ilustrador_auto_prioriza_cloudflare_antes_de_hf(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("IMAGE_PROVIDER", "auto")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "cf_fake_acc")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf_fake_tok")
    monkeypatch.setenv("HF_TOKEN", "hf_fake_token")
    pasta = tmp_path / "edicoes" / "modelos-chineses"

    def _fake_cf(prompt_imagem: str, pasta_ed: Path) -> Path:
        del prompt_imagem
        destino = pasta_ed / "ilustracao.jpg"
        destino.write_bytes(b"\xff\xd8\xff\xe0FAKEJPEG")
        return destino

    monkeypatch.setattr(ilustrador, "_gerar_imagem_cloudflare", _fake_cf)
    agente = criar_agente_ilustrador(criar_modelo_ilustrador_dry_run("Modelos chineses"))

    res = await gerar_ilustracao_edicao(
        _rascunho_exemplo(), pasta, agente=agente, dry_run=False
    )

    assert res.origem == "cloudflare_flux"
    assert res.arquivo_imagem == pasta / "ilustracao.jpg"


@pytest.mark.asyncio
async def test_ilustrador_auto_usa_huggingface_quando_hf_token_configurado(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("IMAGE_PROVIDER", "auto")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "")
    monkeypatch.setenv("HF_TOKEN", "hf_fake_token")
    pasta = tmp_path / "edicoes" / "modelos-chineses"

    def _fake_hf(prompt_imagem: str, pasta_ed: Path) -> Path:
        del prompt_imagem
        destino = pasta_ed / "ilustracao.png"
        destino.write_bytes(b"\x89PNG\r\n\x1a\nFAKEPNG")
        return destino

    monkeypatch.setattr(ilustrador, "_gerar_imagem_huggingface", _fake_hf)
    agente = criar_agente_ilustrador(criar_modelo_ilustrador_dry_run("Modelos chineses"))

    res = await gerar_ilustracao_edicao(
        _rascunho_exemplo(), pasta, agente=agente, dry_run=False
    )

    assert res.origem == "huggingface_flux"
    assert res.arquivo_imagem == pasta / "ilustracao.png"
    assert not (pasta / "capa.svg").exists()


@pytest.mark.asyncio
async def test_reexecutar_agente_edicao_reaproveita_artigo_e_briefing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from redacao import reexecutar_agente_edicao
    from schemas import BriefingVisual

    monkeypatch.setattr(mcp_server, "RAIZ_PROJETO", tmp_path)
    monkeypatch.setenv("IMAGE_PROVIDER", "huggingface")
    monkeypatch.setenv("HF_TOKEN", "hf_fake_token")

    pasta = tmp_path / "edicoes" / "harness-agentes"
    pasta.mkdir(parents=True)
    (pasta / "artigo.md").write_text(
        "# Harness de Agentes\n\n*Subtítulo prático*\n\nIntrodução.\n\n## Destaque 1\n\nFato 1.\n\n## Conclusão\n\nFim.\n\n## Fontes\n\n- https://ai.pydantic.dev/\n",
        encoding="utf-8",
    )
    briefing = BriefingVisual(
        titulo_capa="Robô Orquestrador",
        prompt_imagem="Friendly 3D robot orchestrator",
        texto_alt="Robô 3D operando painel holográfico",
    )
    (pasta / "briefing_visual.json").write_text(
        briefing.model_dump_json(indent=2), encoding="utf-8"
    )

    def _fake_hf(prompt_imagem: str, pasta_ed: Path) -> Path:
        assert prompt_imagem == "Friendly 3D robot orchestrator"
        destino = pasta_ed / "ilustracao.png"
        destino.write_bytes(b"\x89PNG\r\n\x1a\nFAKEPNG")
        return destino

    monkeypatch.setattr(ilustrador, "_gerar_imagem_huggingface", _fake_hf)
    buffer = StringIO()
    console = Console(file=buffer, force_terminal=False, width=100)

    ativos = await reexecutar_agente_edicao(
        Path("edicoes/harness-agentes"),
        "ilustrador",
        dry_run=False,
        console=console,
    )

    assert ativos.arquivos_imagens == ["edicoes/harness-agentes/ilustracao.png"]
    assert (pasta / "ilustracao.png").exists()
    assert "](ilustracao.png)" in (pasta / "artigo.md").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_distribuidor_social_gera_arquivos_separados_sem_backslash_n(
    tmp_path: Path,
) -> None:
    assert limpar_quebras_linha("Linha 1\\n\\nLinha 2") == "Linha 1\n\nLinha 2"

    pasta = tmp_path / "edicoes" / "harness-agentes"
    agente = criar_agente_social(criar_modelo_social_dry_run("Harness de Agentes"))

    res = await gerar_kit_social_edicao(_rascunho_exemplo(), pasta, agente=agente)

    assert res.arquivo_linkedin == pasta / "social_linkedin.txt"
    assert res.arquivo_threads == pasta / "social_threads.txt"
    assert res.arquivo_whatsapp == pasta / "social_whatsapp.txt"

    for arq in res.arquivos_social:
        assert arq.exists()
        conteudo = arq.read_text(encoding="utf-8")
        assert "\\n" not in conteudo
        assert "\n\n" in conteudo


@pytest.mark.asyncio
async def test_fan_out_paralelo_multimodal_na_pasta_da_edicao(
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
        gerar_audio=True,
        gerar_imagem=True,
        gerar_social=True,
        confirmar_fn=lambda _: "s",
        console=console,
    )

    saida = buffer.getvalue()
    assert "[04. NARRADOR — TTS]" in saida
    assert "[05. ILUSTRADOR]" in saida
    assert "[06. DISTRIBUIDOR SOCIAL]" in saida

    assert resultado.ativos is not None
    pasta = tmp_path / resultado.ativos.pasta_edicao
    assert (pasta / "artigo.md").exists()
    assert "<audio" not in (pasta / "artigo.md").read_text(encoding="utf-8")
    assert (pasta / "roteiro_audio.txt").exists()
    assert not (pasta / "capa.svg").exists()
    assert (pasta / "briefing_visual.json").exists()
    assert (pasta / "social_linkedin.txt").exists()
    assert (pasta / "social_threads.txt").exists()
    assert (pasta / "social_whatsapp.txt").exists()
