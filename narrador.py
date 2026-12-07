"""Agente Narrador (Text-to-Speech) — voz multilíngue PT-BR/EN e roteiro em parágrafos."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from pydantic_ai import Agent, ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RunUsage

from config_modelo import criar_modelo
from memoria import ler_regras
from schemas import RascunhoNewsletter, RoteiroAudio

# Voz neural multilíngue: pronuncia português do Brasil com fluidez e alterna
# naturalmente para inglês ao ler termos técnicos (harness, framework, pipeline).
VOZ_PADRAO_TTS = "pt-BR-ThalitaMultilingualNeural"
VOZ_FALLBACK_TTS = "pt-BR-AntonioNeural"
_PADRAO_URL = re.compile(r"https?://\S+")

# Glossário fonético aplicado APENAS antes da síntese TTS (preservando a grafia
# original em `roteiro_audio.txt`) para evitar pronúncia literal de termos em inglês.
_GLOSSARIO_FONETICO_TTS: tuple[tuple[str, str], ...] = (
    ("open-source", "ôupen sórce"),
    ("open source", "ôupen sórce"),
    ("human-in-the-loop", "riúman in dê lúp"),
    ("ariZe phoenix", "Aráize Fínix"),
    ("opentelemetry", "Ôupen Telêmetri"),
    ("hugging face", "Hâguing Feice"),
    ("harnesses", "hárnesses"),
    ("harness", "hárnes"),
    ("frameworks", "freimeuôrks"),
    ("framework", "freimeuôrk"),
    ("pipelines", "paipelaines"),
    ("pipeline", "paipelaine"),
    ("guardrails", "guárd-reios"),
    ("guardrail", "guárd-reio"),
    ("workflows", "uôrkflous"),
    ("workflow", "uôrkflou"),
    ("benchmarks", "bêntchmarks"),
    ("benchmark", "bêntchmark"),
    ("feedbacks", "fídbéks"),
    ("feedback", "fídbék"),
    ("fallbacks", "fólbéks"),
    ("fallback", "fólbék"),
    ("prompts", "prômptis"),
    ("prompt", "prômpt"),
    ("tokens", "tôukens"),
    ("token", "tôuken"),
    ("runtime", "rântaime"),
    ("sandbox", "sêndbóks"),
    ("streaming", "stríming"),
    ("deploy", "diplói"),
    ("cloud", "cláudi"),
    ("tools", "tuls"),
    ("tool", "tul"),
    ("pydantic", "Paidêntic"),
    ("deepseek", "Dip Sík"),
    ("langgraph", "Lêng Gréf"),
    ("langchain", "Lêng Tchein"),
    ("openrouter", "Ôupen Ráuter"),
    ("cloudflare", "Cláudiflér"),
    ("microsoft", "Maicrossóft"),
    ("anthropic", "Antrópic"),
    ("copilot", "Cou-páilot"),
    ("github", "Guít Hâb"),
    ("docker", "Dóquer"),
    ("claude", "Clóde"),
    ("openai", "Ôupen Êi-Ái"),
    ("fastapi", "Fést A-P-I"),
    ("nvidia", "Ên-Vídia"),
    ("google", "Gúgol"),
    ("qwen", "Kuên"),
    ("agents", "êidjents"),
    ("agent", "êidjent"),
)


def aplicar_glossario_fonetico(texto: str) -> str:
    """Adapta termos técnicos em inglês e nomes de ferramentas para fala natural em PT-BR."""
    adaptado = texto
    for termo, pronuncia in _GLOSSARIO_FONETICO_TTS:
        padrao = re.compile(rf"(?<!\w){re.escape(termo)}(?!\w)", re.IGNORECASE)
        adaptado = padrao.sub(pronuncia, adaptado)
    return adaptado


@dataclass(frozen=True)
class ResultadoNarracao:
    """Resultado consolidado da etapa de narração em áudio da edição."""

    roteiro: RoteiroAudio
    arquivo_roteiro: Path
    arquivo_audio: Path | None
    uso: RunUsage
    aviso: str | None = None


def criar_agente_narrador(model: Model | None = None) -> Agent[None, RoteiroAudio]:
    """Instancia o Agente Narrador com padrão editorial de podcast técnico em PT-BR."""
    regras = ler_regras()
    instrucoes = (
        f"{regras}\n\n"
        "Você é um apresentador experiente de podcast técnico brasileiro.\n"
        "Transforme o `RascunhoNewsletter` em um roteiro falado natural e fluido:\n"
        "- Preencha `paragrafos` com 4 a 6 parágrafos curtos (2 a 3 frases cada): "
        "abertura envolvente, contexto, 2 a 3 destaques práticos e fechamento.\n"
        "- Preencha `texto_narracao` com esses mesmos parágrafos separados por linha "
        "em branco real (nunca tudo em uma única linha).\n"
        "- Escreva como alguém falando ao microfone: frases curtas, pontuação que "
        "crie pausas naturais, zero enumerações robóticas, zero URLs e zero Markdown.\n"
        "- Mantenha termos técnicos em inglês na grafia original (ex.: harness, "
        "framework, pipeline, open source) — a voz neural multilíngue os pronuncia "
        "nativamente — e escreva porcentagens por extenso (ex.: 'por cento').\n"
        f"- Use `voz_sugerida='{VOZ_PADRAO_TTS}'` e duração entre 45 e 120 segundos."
    )
    return Agent(
        model or criar_modelo("narrador"),
        output_type=RoteiroAudio,
        instructions=instrucoes,
        name="agente_narrador",
    )


def criar_modelo_narrador_dry_run(tema: str) -> FunctionModel:
    """Cria FunctionModel determinístico do Narrador para `--dry-run` e testes."""

    def _mock_narrador(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del messages
        paragrafos = [
            f"Olá! Bem-vindo ao nosso briefing técnico sobre {tema}.",
            (
                "Nesta edição reunimos os avanços mais relevantes verificados em "
                "fontes oficiais, separando o que já funciona em produção do hype."
            ),
            (
                "No detalhe, analisamos como essas mudanças impactam a arquitetura "
                "de times de engenharia no dia a dia."
            ),
            "Os links completos e todas as referências estão logo abaixo no texto da edição.",
        ]
        payload = {
            "titulo_episodio": f"Briefing em áudio: {tema}",
            "paragrafos": paragrafos,
            "texto_narracao": "\n\n".join(paragrafos),
            "voz_sugerida": VOZ_PADRAO_TTS,
            "duracao_estimada_segundos": 45,
        }
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])

    return FunctionModel(_mock_narrador, model_name="dry-run-narrador")


def _limpar_paragrafo_falado(texto: str) -> str:
    """Remove URLs, escapes literais e marcações Markdown de um parágrafo falado."""
    limpo = texto.replace("\\n", "\n").replace("\r\n", "\n")
    limpo = _PADRAO_URL.sub("", limpo)
    limpo = re.sub(r"[*_`#]+", "", limpo)
    limpo = re.sub(r"\s+", " ", limpo).strip()
    return limpo


def formatar_paragrafos_roteiro(roteiro: RoteiroAudio) -> list[str]:
    """Garante que o roteiro seja dividido em parágrafos curtos e bem espaçados."""
    if roteiro.paragrafos:
        limpos = [_limpar_paragrafo_falado(p) for p in roteiro.paragrafos]
        validos = [p for p in limpos if p]
        if validos:
            return validos

    bruto = roteiro.texto_narracao.replace("\\n", "\n").replace("\r\n", "\n")
    blocos = [_limpar_paragrafo_falado(b) for b in re.split(r"\n\s*\n+", bruto)]
    blocos = [b for b in blocos if b]
    if len(blocos) > 1:
        return blocos

    # Se o modelo devolveu tudo em um único bloco, agrupa de 2 em 2 frases.
    unico = blocos[0] if blocos else ""
    frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", unico) if f.strip()]
    if len(frases) <= 2:
        return [unico] if unico else []
    return [
        " ".join(frases[i : i + 2]) for i in range(0, len(frases), 2)
    ]


def _resolver_voz_tts(voz_sugerida: str | None = None) -> str:
    """Resolve a voz neural multilíngue priorizando `TTS_VOICE` no ambiente."""
    load_dotenv()
    voz_env = os.getenv("TTS_VOICE", "").strip()
    if voz_env:
        return voz_env
    if voz_sugerida and "Multilingual" in voz_sugerida:
        return voz_sugerida.strip()
    return VOZ_PADRAO_TTS


async def sintetizar_audio_mp3(
    texto: str, destino_mp3: Path, *, voz: str | None = None
) -> Path:
    """Sintetiza o texto em áudio `.mp3` natural via `edge-tts` (voz multilíngue)."""
    import edge_tts

    voz_principal = _resolver_voz_tts(voz)
    rate = os.getenv("TTS_RATE", "+0%").strip() or "+0%"
    destino_mp3.parent.mkdir(parents=True, exist_ok=True)

    vozes_tentativa = [voz_principal]
    if VOZ_FALLBACK_TTS not in vozes_tentativa:
        vozes_tentativa.append(VOZ_FALLBACK_TTS)

    texto_tts = aplicar_glossario_fonetico(texto)
    ultimo_erro: Exception | None = None
    for voz_atual in vozes_tentativa:
        try:
            comunicador = edge_tts.Communicate(texto_tts, voice=voz_atual, rate=rate)
            await comunicador.save(str(destino_mp3))
            return destino_mp3
        except Exception as erro:
            ultimo_erro = erro
    assert ultimo_erro is not None
    raise ultimo_erro


def carregar_roteiro_existente(pasta_edicao: Path) -> RoteiroAudio | None:
    """Carrega `roteiro_audio.txt` já salvo na pasta para re-sintetizar sem gastar LLM."""
    caminho = pasta_edicao / "roteiro_audio.txt"
    if not caminho.exists():
        return None
    blocos = [
        b.strip()
        for b in re.split(r"\n\s*\n+", caminho.read_text(encoding="utf-8"))
        if b.strip()
    ]
    if len(blocos) < 2:
        return None
    titulo = blocos[0]
    paragrafos = blocos[1:]
    return RoteiroAudio(
        titulo_episodio=titulo,
        paragrafos=paragrafos,
        texto_narracao="\n\n".join(paragrafos),
        voz_sugerida=VOZ_PADRAO_TTS,
    )


async def gerar_audio_edicao(
    rascunho: RascunhoNewsletter,
    pasta_edicao: Path,
    *,
    agente: Agent[None, RoteiroAudio] | None = None,
    roteiro_existente: RoteiroAudio | None = None,
    dry_run: bool = False,
) -> ResultadoNarracao:
    """Gera (ou reaproveita) `roteiro_audio.txt` em parágrafos e sintetiza `audio.mp3`."""
    pasta_edicao.mkdir(parents=True, exist_ok=True)
    arquivo_roteiro = pasta_edicao / "roteiro_audio.txt"

    if roteiro_existente is not None:
        roteiro = roteiro_existente
        uso = RunUsage()
        paragrafos = formatar_paragrafos_roteiro(roteiro)
        texto_formatado = "\n\n".join(paragrafos)
    else:
        narrador = agente or criar_agente_narrador()
        prompt = (
            "Adapte a newsletter aprovada abaixo para um roteiro falado natural em PT-BR, "
            "organizado em 4 a 6 parágrafos curtos (sem URLs nem Markdown):\n"
            f"{rascunho.model_dump_json(indent=2)}"
        )
        resultado = await narrador.run(prompt)
        roteiro = resultado.output
        uso = resultado.usage
        paragrafos = formatar_paragrafos_roteiro(roteiro)
        texto_formatado = "\n\n".join(paragrafos)
        arquivo_roteiro.write_text(
            f"{roteiro.titulo_episodio.strip()}\n\n{texto_formatado}\n",
            encoding="utf-8",
        )

    if dry_run:
        return ResultadoNarracao(
            roteiro=roteiro,
            arquivo_roteiro=arquivo_roteiro,
            arquivo_audio=None,
            uso=uso,
            aviso="Modo --dry-run: síntese MP3 ignorada (roteiro salvo em parágrafos).",
        )

    destino_mp3 = pasta_edicao / "audio.mp3"
    try:
        await sintetizar_audio_mp3(
            texto_formatado, destino_mp3, voz=roteiro.voz_sugerida
        )
        return ResultadoNarracao(
            roteiro=roteiro,
            arquivo_roteiro=arquivo_roteiro,
            arquivo_audio=destino_mp3,
            uso=uso,
        )
    except Exception as erro:
        return ResultadoNarracao(
            roteiro=roteiro,
            arquivo_roteiro=arquivo_roteiro,
            arquivo_audio=None,
            uso=uso,
            aviso=f"Falha ao sintetizar MP3 via edge-tts ({erro}); roteiro mantido.",
        )


def anexar_player_audio_markdown(
    arquivo_artigo: Path, nome_audio: str = "audio.mp3"
) -> None:
    """Insere bloco HTML `<audio controls>` no `artigo.md` para reprodução no blog/site."""
    if not arquivo_artigo.exists():
        return
    conteudo = arquivo_artigo.read_text(encoding="utf-8")
    if f'src="{nome_audio}"' in conteudo:
        return
    bloco_player = (
        "\n## Ouvir esta edição\n\n"
        f'<audio controls src="{nome_audio}">Seu navegador não suporta áudio HTML5.</audio>\n'
    )
    arquivo_artigo.write_text(conteudo.rstrip() + "\n" + bloco_player, encoding="utf-8")
