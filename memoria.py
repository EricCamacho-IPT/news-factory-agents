"""Utilitários para leitura das gavetas de memória, skills e registro de handoff."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

RAIZ_PROJETO = Path(__file__).resolve().parent


def _resolver_caminho(relativo: str, base_dir: Path | None = None) -> Path:
    """Resolve um caminho relativo à raiz do projeto ou ao diretório informado."""
    raiz = base_dir if base_dir is not None else RAIZ_PROJETO
    return raiz / relativo


def _ler_arquivo_texto(caminho: Path) -> str:
    """Lê o conteúdo UTF-8 de um arquivo de memória em texto puro."""
    if not caminho.exists():
        raise FileNotFoundError(f"Arquivo de memória não encontrado: {caminho}")
    return caminho.read_text(encoding="utf-8")


def ler_regras(base_dir: Path | None = None) -> str:
    """Lê a Gaveta 1 (`RULES.md`) com regras permanentes e segurança."""
    return _ler_arquivo_texto(_resolver_caminho("RULES.md", base_dir))


def ler_guia_editorial(base_dir: Path | None = None) -> str:
    """Lê a Gaveta 2 (`docs/guia_editorial.md`) com o guia editorial."""
    return _ler_arquivo_texto(_resolver_caminho("docs/guia_editorial.md", base_dir))


def ler_skill_revisao(base_dir: Path | None = None) -> str:
    """Carrega sob demanda a rubrica do Agente Revisor (`skills/revisao_editorial/SKILL.md`)."""
    return _ler_arquivo_texto(
        _resolver_caminho("skills/revisao_editorial/SKILL.md", base_dir)
    )


def ler_handoff(base_dir: Path | None = None) -> str:
    """Lê a Gaveta 3 (`handoff.md`) com histórico de edições e pendências."""
    return _ler_arquivo_texto(_resolver_caminho("handoff.md", base_dir))


def registrar_handoff(
    titulo: str,
    resumo: str,
    pendencias: list[str] | None = None,
    base_dir: Path | None = None,
) -> Path:
    """Adiciona uma nova entrada datada ao final de `handoff.md`."""
    caminho = _resolver_caminho("handoff.md", base_dir)
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    linhas = [f"\n## [{timestamp}] {titulo}\n", f"- **Resumo**: {resumo}\n"]
    if pendencias:
        linhas.append("- **Pendências**:\n")
        linhas.extend(f"  - {item}\n" for item in pendencias)
    if not caminho.exists():
        caminho.write_text("# Handoff — Gaveta 3\n", encoding="utf-8")
    with caminho.open("a", encoding="utf-8") as arquivo:
        arquivo.writelines(linhas)
    return caminho
