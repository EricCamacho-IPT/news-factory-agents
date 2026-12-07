"""Agente Ilustrador Editorial — roteador multi-provedor (HF Flux, Gemini Nano Banana e Pollinations)."""

from __future__ import annotations

import base64
import os
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

import httpx
from dotenv import load_dotenv
from pydantic_ai import Agent, ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RunUsage

from config_modelo import criar_modelo
from memoria import ler_regras
from schemas import BriefingVisual, RascunhoNewsletter

MODELOS_IMAGEM_GEMINI: tuple[str, ...] = (
    "gemini-3.1-flash-image-preview",
    "gemini-3.1-flash-image",
    "gemini-3.1-flash-lite-image",
    "gemini-2.5-flash-image",
)
MODELO_CF_PADRAO = "@cf/black-forest-labs/flux-1-schnell"
_CF_API_BASE = "https://api.cloudflare.com/client/v4/accounts"
MODELO_HF_PADRAO = "black-forest-labs/FLUX.1-schnell"
_MODELOS_HF_FALLBACK: tuple[str, ...] = (
    "black-forest-labs/FLUX.1-schnell",
)
_POLLINATIONS_BASE = "https://image.pollinations.ai/prompt"


@dataclass(frozen=True)
class ResultadoIlustracao:
    """Resultado consolidado da etapa de ilustração editorial da edição."""

    briefing: BriefingVisual
    arquivo_imagem: Path | None
    arquivo_briefing: Path
    origem: str
    uso: RunUsage
    aviso: str | None = None


def criar_agente_ilustrador(model: Model | None = None) -> Agent[None, BriefingVisual]:
    """Instancia o Agente Ilustrador focado em ilustração narrativa/animada do tema."""
    regras = ler_regras()
    instrucoes = (
        f"{regras}\n\n"
        "Você é um ilustrador editorial especializado em criar imagens expressivas "
        "e amigáveis (estilo animação 3D / Pixar / ilustração digital moderna) que "
        "representam visualmente o assunto concreto da matéria.\n"
        "A partir do `RascunhoNewsletter`, gere um `BriefingVisual`:\n"
        "- `titulo_capa`: título curto em PT-BR descrevendo a cena (máximo 8 palavras).\n"
        "- `prompt_imagem`: prompt conciso em INGLÊS (máximo 240 caracteres) descrevendo "
        "uma CENA ILUSTRADA concreta e carismática do tema (ex.: para IA chinesa, um "
        "robozinho amigável 3D cercado por lanternas e circuitos; para pássaros, um "
        "pássaro colorido 3D em seu habitat). NÃO faça capa de revista, ZERO texto, "
        "ZERO letras, ZERO marcas d'água.\n"
        "- `texto_alt`: descrição acessível em PT-BR da ilustração gerada.\n"
        "- `paleta_hex`: 3 cores hexadecimais harmônicas (#RRGGBB).\n"
        "- `destaques_visuais`: 3 elementos visuais presentes na cena."
    )
    return Agent(
        model or criar_modelo("ilustrador"),
        output_type=BriefingVisual,
        instructions=instrucoes,
        name="agente_ilustrador",
    )


def criar_modelo_ilustrador_dry_run(tema: str) -> FunctionModel:
    """Cria FunctionModel determinístico do Ilustrador para `--dry-run` e testes."""

    def _mock_ilustrador(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del messages
        payload = {
            "titulo_capa": f"Ilustração: {tema[:45].strip()}",
            "prompt_imagem": (
                f"Charming 3D animated editorial illustration representing {tema}, "
                "friendly stylized character, soft studio lighting, vibrant colors, "
                "no text, no letters"
            ),
            "texto_alt": f"Ilustração animada representando {tema}.",
            "paleta_hex": ["#0F172A", "#38BDF8", "#818CF8"],
            "destaques_visuais": [
                "Cena ilustrativa do tema",
                "Estilo animação 3D",
                "Iluminação cinematográfica",
            ],
        }
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])

    return FunctionModel(_mock_ilustrador, model_name="dry-run-ilustrador")


def _resolver_modelos_gemini() -> list[str]:
    """Monta a cadeia deduplicada de modelos Nano Banana (Gemini Image)."""
    env_modelo = os.getenv("GEMINI_IMAGE_MODEL", "").strip()
    candidatos = ([env_modelo] if env_modelo else []) + list(MODELOS_IMAGEM_GEMINI)
    cadeia: list[str] = []
    for nome in candidatos:
        if nome and nome not in cadeia:
            cadeia.append(nome)
    return cadeia


def _extrair_bytes_gemini(resposta: object) -> bytes | None:
    """Extrai bytes de imagem da resposta do `google-genai` (bytes ou base64 str)."""
    for candidato in getattr(resposta, "candidates", None) or []:
        partes = getattr(getattr(candidato, "content", None), "parts", None) or []
        for parte in partes:
            inline = getattr(parte, "inline_data", None)
            dados = getattr(inline, "data", None)
            if isinstance(dados, bytes) and dados:
                return dados
            if isinstance(dados, str) and dados:
                return base64.b64decode(dados)
    return None


def _gerar_imagem_cloudflare(prompt_imagem: str, pasta_edicao: Path) -> Path:
    """Gera imagem real via Cloudflare Workers AI (`@cf/black-forest-labs/flux-1-schnell`)."""
    account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
    api_token = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
    if not account_id or not api_token:
        raise RuntimeError("CLOUDFLARE_ACCOUNT_ID ou CLOUDFLARE_API_TOKEN não configurados.")

    modelo = os.getenv("CLOUDFLARE_IMAGE_MODEL", MODELO_CF_PADRAO).strip() or MODELO_CF_PADRAO
    url = f"{_CF_API_BASE}/{account_id}/ai/run/{modelo}"
    resposta = httpx.post(
        url,
        headers={"Authorization": f"Bearer {api_token}"},
        json={"prompt": prompt_imagem, "steps": 4},
        timeout=60.0,
    )
    resposta.raise_for_status()
    content_type = resposta.headers.get("content-type", "").lower()

    if content_type.startswith("image/"):
        dados_img = resposta.content
    else:
        corpo = resposta.json()
        img_b64 = (corpo.get("result") or {}).get("image")
        if not isinstance(img_b64, str) or not img_b64:
            raise RuntimeError(f"Resposta sem campo result.image: {corpo.get('errors')}")
        dados_img = base64.b64decode(img_b64)

    extensao = "png" if dados_img.startswith(b"\x89PNG") else "jpg"
    destino = pasta_edicao / f"ilustracao.{extensao}"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(dados_img)
    return destino


def _gerar_imagem_huggingface(prompt_imagem: str, pasta_edicao: Path) -> Path:
    """Gera imagem real via `huggingface_hub.InferenceClient(provider='auto')`."""
    token = os.getenv("HF_TOKEN", "").strip()
    if not token:
        raise RuntimeError("HF_TOKEN não configurado.")

    from huggingface_hub import InferenceClient

    env_modelo = os.getenv("HF_IMAGE_MODEL", "").strip()
    # Prioriza FLUX.1-schnell se o .env ainda apontar para o modelo SD3 antigo.
    candidatos = list(_MODELOS_HF_FALLBACK) + ([env_modelo] if env_modelo else [])
    modelos: list[str] = []
    for nome in candidatos:
        if nome and nome not in modelos:
            modelos.append(nome)

    client = InferenceClient(provider="auto", api_key=token)
    destino_png = pasta_edicao / "ilustracao.png"
    erros: list[str] = []
    for modelo in modelos:
        try:
            imagem = client.text_to_image(prompt_imagem, model=modelo)
            destino_png.parent.mkdir(parents=True, exist_ok=True)
            imagem.save(destino_png, format="PNG")
            return destino_png
        except Exception as erro:
            erros.append(f"{modelo}: {erro}")
    raise RuntimeError(" ; ".join(erros))


def _gerar_imagem_gemini(prompt_imagem: str, pasta_edicao: Path) -> Path:
    """Gera ilustração PNG 16:9 via Nano Banana (exige cota/faturamento no Google AI Studio)."""
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY não configurada.")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    erros: list[str] = []
    destino_png = pasta_edicao / "ilustracao.png"
    for modelo_img in _resolver_modelos_gemini():
        try:
            config = types.GenerateContentConfig(
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(aspect_ratio="16:9"),
            )
            resposta = client.models.generate_content(
                model=modelo_img,
                contents=prompt_imagem,
                config=config,
            )
            dados_img = _extrair_bytes_gemini(resposta)
            if dados_img:
                destino_png.write_bytes(dados_img)
                return destino_png
            erros.append(f"{modelo_img}: resposta sem imagem")
        except Exception as erro:
            erros.append(f"{modelo_img}: {erro}")
    raise RuntimeError(" ; ".join(erros))


def _gerar_imagem_pollinations(prompt_imagem: str, pasta_edicao: Path) -> Path:
    """Gera ilustração gratuita via Pollinations.ai com prompt compacto e retry (flux -> turbo)."""
    prompt_curto = prompt_imagem.strip()[:260]
    prompt_codificado = urllib.parse.quote(prompt_curto, safe="")
    modelo_pref = os.getenv("POLLINATIONS_MODEL", "flux").strip() or "flux"
    modelos = [modelo_pref] + [m for m in ("turbo", "flux") if m != modelo_pref]

    erros: list[str] = []
    for modelo in modelos:
        url = (
            f"{_POLLINATIONS_BASE}/{prompt_codificado}"
            f"?width=1024&height=576&nologo=true&model={modelo}"
        )
        for tentativa in range(2):
            try:
                resposta = httpx.get(url, follow_redirects=True, timeout=40.0)
                resposta.raise_for_status()
                content_type = resposta.headers.get("content-type", "").lower()
                if content_type.startswith("image/") and len(resposta.content) >= 1000:
                    extensao = "png" if "png" in content_type else "jpg"
                    destino = pasta_edicao / f"ilustracao.{extensao}"
                    destino.write_bytes(resposta.content)
                    return destino
                erros.append(f"{modelo}: resposta não-imagem ({content_type})")
                break
            except Exception as erro:
                erros.append(f"{modelo}#{tentativa + 1}: {erro}")
                if tentativa == 0:
                    time.sleep(2.0)
    raise RuntimeError(" ; ".join(erros))


def _executar_cadeia_provedores_imagem(
    prompt_imagem: str, pasta_edicao: Path
) -> tuple[Path | None, str, str | None]:
    """Roteia geração de imagem: Cloudflare FLUX -> Hugging Face -> Pollinations."""
    provedor = os.getenv("IMAGE_PROVIDER", "auto").strip().lower()
    erros: list[str] = []

    if provedor == "cloudflare":
        ordem = [("cloudflare_flux", _gerar_imagem_cloudflare)]
    elif provedor == "huggingface":
        ordem = [("huggingface_flux", _gerar_imagem_huggingface)]
    elif provedor == "gemini":
        ordem = [("gemini_nano_banana", _gerar_imagem_gemini)]
    elif provedor == "pollinations":
        ordem = [("pollinations_flux", _gerar_imagem_pollinations)]
    else:
        ordem = []
        if (
            os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
            and os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
        ):
            ordem.append(("cloudflare_flux", _gerar_imagem_cloudflare))
        if os.getenv("HF_TOKEN", "").strip():
            ordem.append(("huggingface_flux", _gerar_imagem_huggingface))
        if os.getenv("GEMINI_IMAGE_ENABLED", "0").strip() == "1":
            ordem.append(("gemini_nano_banana", _gerar_imagem_gemini))
        ordem.append(("pollinations_flux", _gerar_imagem_pollinations))

    for nome_origem, fn in ordem:
        try:
            img = fn(prompt_imagem, pasta_edicao)
            return img, nome_origem, None
        except Exception as erro:
            erros.append(f"{nome_origem}: {erro}")

    dica = (
        "Dica: configure `CLOUDFLARE_ACCOUNT_ID` + `CLOUDFLARE_API_TOKEN` (10k neurons/dia grátis) "
        "no `.env` e reexecute com `--reexecutar-edicao <pasta> --agente ilustrador`."
    )
    return None, "erro", f"{' | '.join(erros)}. {dica}"


async def gerar_ilustracao_edicao(
    rascunho: RascunhoNewsletter,
    pasta_edicao: Path,
    *,
    agente: Agent[None, BriefingVisual] | None = None,
    briefing_existente: BriefingVisual | None = None,
    dry_run: bool = False,
) -> ResultadoIlustracao:
    """Gera (ou reaproveita) `briefing_visual.json` e cria a ilustração real na pasta da edição."""
    load_dotenv()
    pasta_edicao.mkdir(parents=True, exist_ok=True)
    arquivo_briefing = pasta_edicao / "briefing_visual.json"

    if briefing_existente is not None:
        briefing = briefing_existente
        uso = RunUsage()
    else:
        ilustrador = agente or criar_agente_ilustrador()
        prompt = (
            "Crie o briefing de uma ilustração animada e expressiva (sem texto na imagem "
            "e sem formato de capa de revista) que represente visualmente a matéria abaixo:\n"
            f"{rascunho.model_dump_json(indent=2)}"
        )
        resultado = await ilustrador.run(prompt)
        briefing = resultado.output
        uso = resultado.usage
        arquivo_briefing.write_text(
            briefing.model_dump_json(indent=2), encoding="utf-8"
        )

    if dry_run:
        return ResultadoIlustracao(
            briefing=briefing,
            arquivo_imagem=None,
            arquivo_briefing=arquivo_briefing,
            origem="dry_run",
            uso=uso,
            aviso="Modo --dry-run: geração de imagem ignorada (briefing salvo).",
        )

    img, origem, aviso = _executar_cadeia_provedores_imagem(
        briefing.prompt_imagem, pasta_edicao
    )
    return ResultadoIlustracao(
        briefing=briefing,
        arquivo_imagem=img,
        arquivo_briefing=arquivo_briefing,
        origem=origem,
        uso=uso,
        aviso=aviso,
    )


def anexar_capa_markdown(
    arquivo_artigo: Path, nome_imagem: str, texto_alt: str
) -> None:
    """Insere ou atualiza a ilustração logo após o título H1 em `artigo.md`."""
    if not arquivo_artigo.exists():
        return
    conteudo = arquivo_artigo.read_text(encoding="utf-8")
    tag_imagem = f"![{texto_alt}]({nome_imagem})"
    if f"]({nome_imagem})" in conteudo:
        return
    linhas = conteudo.splitlines()
    for idx, linha in enumerate(linhas):
        if linha.startswith("![") and (
            "](ilustracao." in linha or "](capa." in linha
        ):
            linhas[idx] = tag_imagem
            arquivo_artigo.write_text("\n".join(linhas) + "\n", encoding="utf-8")
            return
    if linhas and linhas[0].startswith("# "):
        novo = "\n".join([linhas[0], "", tag_imagem, *linhas[1:]]) + "\n"
    else:
        novo = f"{tag_imagem}\n\n{conteudo}"
    arquivo_artigo.write_text(novo, encoding="utf-8")
