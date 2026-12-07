"""Testes unitários do Agente Narrador (Text-to-Speech) e ativos multimodais."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console

import mcp_server
import narrador
from narrador import (
    anexar_player_audio_markdown,
    criar_agente_narrador,
    criar_modelo_narrador_dry_run,
    gerar_audio_edicao,
)
from redacao import executar_redacao
from schemas import RascunhoNewsletter


def _rascunho_exemplo() -> RascunhoNewsletter:
    return RascunhoNewsletter(
        titulo="Avanços em agentes multimodais",
        subtitulo="Do texto ao áudio automatizado em PT-BR.",
        introducao="Pipelines de agentes agora geram texto e áudio na mesma pasta.",
        secoes=["O narrador converte a edição aprovada em briefing falado."],
        conclusao="Próximo passo: adicionar ilustração automática.",
        fontes_citadas=["https://ai.pydantic.dev/"],
        versao=1,
    )


@pytest.mark.asyncio
async def test_gerar_audio_edicao_dry_run_salva_roteiro(tmp_path: Path) -> None:
    pasta = tmp_path / "edicoes" / "agentes-multimodais"
    agente = criar_agente_narrador(criar_modelo_narrador_dry_run("Agentes multimodais"))

    resultado = await gerar_audio_edicao(
        _rascunho_exemplo(), pasta, agente=agente, dry_run=True
    )

    assert resultado.arquivo_roteiro == pasta / "roteiro_audio.txt"
    assert resultado.arquivo_roteiro.exists()
    assert resultado.arquivo_audio is None
    assert resultado.roteiro.voz_sugerida == "pt-BR-ThalitaMultilingualNeural"
    conteudo_roteiro = resultado.arquivo_roteiro.read_text(encoding="utf-8")
    assert "\n\n" in conteudo_roteiro
    assert "\\n" not in conteudo_roteiro


def test_formatar_paragrafos_roteiro_quebra_bloco_unico_em_paragrafos() -> None:
    from narrador import aplicar_glossario_fonetico, formatar_paragrafos_roteiro
    from schemas import RoteiroAudio

    roteiro = RoteiroAudio(
        titulo_episodio="Resumo",
        paragrafos=[],
        texto_narracao=(
            "Primeira frase sobre harness de agentes. Segunda frase detalha o fluxo. "
            "Terceira frase explica os guardrails. Quarta frase fecha a edição."
        ),
    )
    paragrafos = formatar_paragrafos_roteiro(roteiro)
    assert len(paragrafos) == 2
    assert "Primeira frase" in paragrafos[0]
    assert "Terceira frase" in paragrafos[1]

    adaptado = aplicar_glossario_fonetico(
        "O framework usa harness, pipeline open-source e Pydantic com DeepSeek."
    )
    assert "freimeuôrk" in adaptado
    assert "hárnes" in adaptado
    assert "paipelaine" in adaptado
    assert "ôupen sórce" in adaptado
    assert "Paidêntic" in adaptado
    assert "Dip Sík" in adaptado


@pytest.mark.asyncio
async def test_gerar_audio_edicao_com_tts_mockado_gera_mp3_e_player(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pasta = tmp_path / "edicoes" / "agentes-multimodais"
    pasta.mkdir(parents=True)
    artigo = pasta / "artigo.md"
    artigo.write_text("# Título\n\nTexto da edição.\n", encoding="utf-8")

    async def _fake_tts(texto: str, destino_mp3: Path, *, voz: str | None = None) -> Path:
        del texto, voz
        destino_mp3.write_bytes(b"ID3-FAKE-MP3-DATA")
        return destino_mp3

    monkeypatch.setattr(narrador, "sintetizar_audio_mp3", _fake_tts)
    agente = criar_agente_narrador(criar_modelo_narrador_dry_run("Agentes multimodais"))

    resultado = await gerar_audio_edicao(
        _rascunho_exemplo(), pasta, agente=agente, dry_run=False
    )

    assert resultado.arquivo_audio == pasta / "audio.mp3"
    assert resultado.arquivo_audio.exists()
    anexar_player_audio_markdown(artigo, "audio.mp3")
    anexar_player_audio_markdown(artigo, "audio.mp3")  # idempotente
    conteudo = artigo.read_text(encoding="utf-8")
    assert conteudo.count('<audio controls src="audio.mp3">') == 1


@pytest.mark.asyncio
async def test_executar_redacao_com_hitl_dispara_narrador_na_pasta_edicao(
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
        confirmar_fn=lambda _: "s",
        console=console,
    )

    saida = buffer.getvalue()
    assert "[04. NARRADOR — TTS]" in saida
    assert resultado.ativos is not None
    assert resultado.ativos.pasta_edicao == "edicoes/avancos-na-computacao-quantica"
    assert (
        resultado.ativos.arquivo_roteiro_audio
        == "edicoes/avancos-na-computacao-quantica/roteiro_audio.txt"
    )
    assert (tmp_path / resultado.ativos.arquivo_roteiro_audio).exists()
