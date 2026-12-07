"""Configuração e roteamento resiliente de modelos LLM (Model Routing + Fallback)."""

from __future__ import annotations

import os

import httpx2
from dotenv import load_dotenv
from google.genai.types import HttpRetryOptions
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.models import Model
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.deepseek import DeepSeekProvider
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.openai import OpenAIProvider

_PROVEDOR_PADRAO = "ollama"
_OLLAMA_MODELO_PADRAO = "qwen3"
_OLLAMA_URL_PADRAO = "http://localhost:11434/v1"
_GEMINI_MODELO_PADRAO = "gemini-3.5-flash-lite"
_GEMINI_FALLBACKS_PADRAO: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash",
)
_DEEPSEEK_MODELO_PADRAO = "deepseek-chat"
_DEEPSEEK_FALLBACKS_PADRAO: tuple[str, ...] = ("deepseek-chat",)
_ERROS_FALLBACK = (ModelAPIError,)


def _resolver_nome_modelo(prefixo: str, padrao: str, perfil: str) -> str:
    """Resolve o nome do modelo considerando sobrescrita opcional por perfil."""
    perfil_normalizado = perfil.strip().upper()
    if perfil_normalizado and perfil_normalizado != "PADRAO":
        modelo_perfil = os.getenv(f"{prefixo}_MODEL_{perfil_normalizado}", "").strip()
        if modelo_perfil:
            return modelo_perfil
    modelo_base = os.getenv(f"{prefixo}_MODEL", "").strip()
    return modelo_base or padrao


def _resolver_cadeia_nomes(
    prefixo: str,
    padrao: str,
    fallbacks_padrao: tuple[str, ...],
    perfil: str,
    usar_fallback: bool,
) -> list[str]:
    """Monta a lista ordenada e sem duplicatas: modelo primário + fallbacks."""
    primario = _resolver_nome_modelo(prefixo, padrao, perfil)
    if not usar_fallback:
        return [primario]

    env_fallbacks = os.getenv(f"{prefixo}_FALLBACK_MODELS", "").strip()
    candidatos_extras = (
        [item.strip() for item in env_fallbacks.split(",") if item.strip()]
        if env_fallbacks
        else list(fallbacks_padrao)
    )
    cadeia: list[str] = [primario]
    for nome in candidatos_extras:
        if nome not in cadeia:
            cadeia.append(nome)
    return cadeia


def _instanciar_ollama(nome_modelo: str) -> OpenAIChatModel:
    """Instancia um modelo local gratuito servido pelo Ollama."""
    base_url = os.getenv("OLLAMA_BASE_URL", _OLLAMA_URL_PADRAO).strip()
    provider = OpenAIProvider(base_url=base_url, api_key="ollama")
    return OpenAIChatModel(model_name=nome_modelo, provider=provider)


def _montar_com_fallback(
    modelos: list[Model], *, permitir_fallback_ollama: bool = False
) -> Model:
    """Envolve múltiplos modelos em `FallbackModel` para failover automático (503/429)."""
    cadeia = list(modelos)
    if (
        permitir_fallback_ollama
        and os.getenv("OLLAMA_FALLBACK_ENABLED", "0").strip() == "1"
    ):
        modelo_local = _resolver_nome_modelo("OLLAMA", _OLLAMA_MODELO_PADRAO, "padrao")
        cadeia.append(_instanciar_ollama(modelo_local))

    if len(cadeia) == 1:
        return cadeia[0]
    return FallbackModel(cadeia[0], *cadeia[1:], fallback_on=_ERROS_FALLBACK)


def _criar_modelo_ollama(perfil: str, usar_fallback: bool) -> Model:
    """Cria modelo Ollama local com fallback opcional via `OLLAMA_FALLBACK_MODELS`."""
    nomes = _resolver_cadeia_nomes("OLLAMA", _OLLAMA_MODELO_PADRAO, (), perfil, usar_fallback)
    return _montar_com_fallback([_instanciar_ollama(nome) for nome in nomes])


def _criar_modelo_google(perfil: str, usar_fallback: bool) -> Model:
    """Cria modelo Google Gemini com timeout curto e failover rápido em 503/429."""
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GOOGLE_API_KEY não configurada para LLM_PROVIDER=google.")
    nomes = _resolver_cadeia_nomes(
        "GEMINI", _GEMINI_MODELO_PADRAO, _GEMINI_FALLBACKS_PADRAO, perfil, usar_fallback
    )
    timeout_seg = float(os.getenv("LLM_TIMEOUT_SECONDS", "45").strip() or "45")
    http_client = httpx2.AsyncClient(
        timeout=httpx2.Timeout(timeout_seg, connect=10.0)
    )
    retry_options = HttpRetryOptions(attempts=2, initial_delay=1.0, max_delay=3.0)
    provider = GoogleProvider(
        api_key=api_key,
        http_client=http_client,
        retry_options=retry_options,
    )
    modelos: list[Model] = [
        GoogleModel(model_name=nome, provider=provider) for nome in nomes
    ]
    return _montar_com_fallback(modelos, permitir_fallback_ollama=usar_fallback)


def _criar_modelo_deepseek(perfil: str, usar_fallback: bool) -> Model:
    """Cria modelo DeepSeek com fallback automático via provedor nativo do Pydantic AI."""
    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise ValueError("DEEPSEEK_API_KEY não configurada para LLM_PROVIDER=deepseek.")
    nomes = _resolver_cadeia_nomes(
        "DEEPSEEK",
        _DEEPSEEK_MODELO_PADRAO,
        _DEEPSEEK_FALLBACKS_PADRAO,
        perfil,
        usar_fallback,
    )
    provider = DeepSeekProvider(api_key=api_key)
    modelos: list[Model] = [
        OpenAIChatModel(model_name=nome, provider=provider) for nome in nomes
    ]
    return _montar_com_fallback(modelos, permitir_fallback_ollama=usar_fallback)


def criar_modelo(perfil: str = "padrao", *, usar_fallback: bool = True) -> Model:
    """Cria o modelo LLM de acordo com `LLM_PROVIDER`, perfil e cadeia de fallback.

    Provedores suportados:
    - ``ollama`` (padrão gratuito/local)
    - ``google`` (Gemini com failover automático para 503/429)
    - ``deepseek`` (engatilhado para uso futuro via DEEPSEEK_API_KEY)
    """
    load_dotenv()
    provedor = os.getenv("LLM_PROVIDER", _PROVEDOR_PADRAO).strip().lower()
    if provedor == "ollama":
        return _criar_modelo_ollama(perfil, usar_fallback)
    if provedor == "google":
        return _criar_modelo_google(perfil, usar_fallback)
    if provedor == "deepseek":
        return _criar_modelo_deepseek(perfil, usar_fallback)
    raise ValueError(
        f"LLM_PROVIDER inválido: '{provedor}'. Use 'ollama', 'google' ou 'deepseek'."
    )
