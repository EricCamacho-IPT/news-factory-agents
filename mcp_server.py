"""Servidor MCP local (stdio) com ferramentas tipadas (ACI) para a redação."""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

from ddgs import DDGS
from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer as FastMCP
from pydantic import BaseModel, Field

from memoria import registrar_handoff

# Nota: em mcp>=2.0, FastMCP foi renomeado para MCPServer (mantendo @mcp.tool() e stdio).
RAIZ_PROJETO = Path(__file__).resolve().parent
ERRO_SEGURANCA = "ERRO_SEGURANCA: Acesso negado pela política da redação."
_NOMES_BLOQUEADOS = (".env", "secret", "secrets", "credentials", "id_rsa")

mcp = FastMCP("redacao-newsletter-mcp")


class ItemNoticia(BaseModel):
    """Notícia ou fato individual retornado pela ferramenta de busca web."""

    titulo: str = Field(..., min_length=1)
    url: str = Field(..., min_length=1)
    trecho: str = Field(..., min_length=1)


class ResultadoBuscaWeb(BaseModel):
    """Resposta JSON estruturada da busca de notícias."""

    tema: str
    origem: str
    total: int
    resultados: list[ItemNoticia]
    dica: str = ""


class ResultadoPublicacao(BaseModel):
    """Confirmação estruturada de publicação de uma edição da newsletter."""

    status: str
    slug: str
    pasta: str
    arquivo: str
    handoff_atualizado: str


def _normalizar_ascii(texto: str) -> str:
    """Remove acentos e converte o texto para minúsculas."""
    decomposicao = unicodedata.normalize("NFKD", texto)
    sem_acentos = decomposicao.encode("ascii", "ignore").decode("ascii")
    return sem_acentos.lower().strip()


def _obter_fallback_local(tema: str, limite: int) -> list[ItemNoticia]:
    """Retorna 3 fatos realistas locais para evitar travamentos em demos ao vivo."""
    tema_norm = _normalizar_ascii(tema)
    if "quant" in tema_norm:
        itens = [
            ItemNoticia(
                titulo="Correção de erros abaixo do limiar com qubits lógicos",
                url="https://blog.google/technology/research/google-willow-quantum-chip/",
                trecho=(
                    "Experimentos com chips supercondutores demonstraram redução "
                    "exponencial da taxa de erro ao escalar grades de qubits lógicos, "
                    "marco central para computação quântica tolerante a falhas."
                ),
            ),
            ItemNoticia(
                titulo="Arquiteturas modulares e circuitos em escala de utilidade",
                url="https://www.ibm.com/quantum/roadmap",
                trecho=(
                    "Roteiros industriais priorizam interconexão modular entre "
                    "processadores quânticos e técnicas de mitigação de ruído para "
                    "simulações de química computacional e otimização."
                ),
            ),
            ItemNoticia(
                titulo="Padronização da criptografia pós-quântica (ML-KEM e ML-DSA)",
                url="https://csrc.nist.gov/projects/post-quantum-cryptography",
                trecho=(
                    "O NIST oficializou padrões criptográficos resistentes a ataques "
                    "quânticos, acelerando planos de migração em bancos, nuvem e "
                    "infraestruturas críticas."
                ),
            ),
        ]
    else:
        slug_tema = _sanitizar_slug(tema) if tema.strip() else "tema-geral"
        itens = [
            ItemNoticia(
                titulo=f"Panorama atual e principais marcos em {tema}",
                url=f"https://exemplo.redacao.local/noticias/{slug_tema}-panorama",
                trecho=(
                    f"Levantamento consolidado aponta aceleração na adoção prática "
                    f"de {tema}, com foco em eficiência operacional e padrões abertos."
                ),
            ),
            ItemNoticia(
                titulo=f"Impacto prático de {tema} em equipes de engenharia",
                url=f"https://exemplo.redacao.local/noticias/{slug_tema}-impacto",
                trecho=(
                    f"Relatos técnicos recentes destacam redução de custos e maior "
                    f"previsibilidade ao aplicar {tema} em fluxos automatizados."
                ),
            ),
            ItemNoticia(
                titulo=f"Desafios de governança e próximos passos para {tema}",
                url=f"https://exemplo.redacao.local/noticias/{slug_tema}-governanca",
                trecho=(
                    f"Especialistas recomendam observabilidade contínua, validação "
                    f"estruturada e revisão humana em pontos críticos de {tema}."
                ),
            ),
        ]
    return itens[: max(1, limite)]


def _extrair_itens_ddgs(brutos: list[dict[str, object]]) -> list[ItemNoticia]:
    """Converte registros brutos retornados pelo DDGS em modelos ItemNoticia."""
    itens: list[ItemNoticia] = []
    for registro in brutos:
        titulo = str(registro.get("title", "")).strip()
        url = str(registro.get("url") or registro.get("href") or "").strip()
        trecho = str(registro.get("body") or registro.get("snippet") or "").strip()
        if titulo and url and trecho:
            itens.append(ItemNoticia(titulo=titulo, url=url, trecho=trecho))
    return itens


def _executar_busca_ddgs(tema: str, limite: int) -> list[ItemNoticia]:
    """Consulta textos e notícias no DuckDuckGo via ddgs, deduplicando por URL."""
    vistos: set[str] = set()
    combinados: list[ItemNoticia] = []

    with DDGS() as ddgs:
        for metodo in (ddgs.text, ddgs.news):
            try:
                brutos = metodo(tema, max_results=limite)
            except Exception:
                continue
            for item in _extrair_itens_ddgs(brutos):
                if item.url not in vistos:
                    vistos.add(item.url)
                    combinados.append(item)
                if len(combinados) >= limite:
                    return combinados
    return combinados


def _contem_segredo_no_caminho(caminho: str) -> bool:
    """Verifica se o caminho referencia arquivos sensíveis como `.env`."""
    partes_norm = [_normalizar_ascii(parte) for parte in Path(caminho).parts]
    for parte in partes_norm:
        if any(parte == nome or parte.startswith(f"{nome}.") for nome in _NOMES_BLOQUEADOS):
            return True
    return False


def _caminho_permitido(caminho: str, base_dir: Path) -> Path | None:
    """Valida se o caminho pertence estritamente a RULES.md, docs/ ou skills/."""
    caminho_limpo = caminho.strip()
    if not caminho_limpo or "\x00" in caminho_limpo:
        return None
    candidato = Path(caminho_limpo)
    if candidato.is_absolute() or ".." in candidato.parts:
        return None
    if _contem_segredo_no_caminho(caminho_limpo):
        return None

    raiz = base_dir.resolve()
    alvo = (raiz / candidato).resolve()
    if not alvo.is_relative_to(raiz):
        return None

    regras = raiz / "RULES.md"
    docs_dir = (raiz / "docs").resolve()
    skills_dir = (raiz / "skills").resolve()
    if alvo == regras or alvo.is_relative_to(docs_dir) or alvo.is_relative_to(skills_dir):
        return alvo
    return None


def _sanitizar_slug(slug: str) -> str:
    """Normaliza o slug mantendo apenas letras minúsculas, números e hífen."""
    base = _normalizar_ascii(slug)
    limpo = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    if not limpo:
        raise ValueError("Slug inválido: informe ao menos uma letra ou número.")
    return limpo


@mcp.tool()
def buscar_noticias_web(tema: str, limite: int = 5) -> str:
    """Busca artigos e notícias reais na web sobre um tema para embasar o dossiê.

    Prefira consultas curtas (3 a 6 palavras-chave), em português ou inglês.
    Em modo real (`MOCK_SEARCH=0`), nunca fabrica URLs falsas: se uma consulta
    não retornar resultados, devolve `resultados=[]` com uma `dica` para
    reformular a query. O fallback local só é usado quando `MOCK_SEARCH=1`.

    Args:
        tema: Consulta curta a pesquisar (ex.: "AI agent harness orchestration").
        limite: Quantidade máxima de resultados desejados (padrão: 5).

    Returns:
        JSON estruturado contendo `tema`, `origem`, `total`, `resultados` e `dica`.
    """
    load_dotenv()
    limite_seguro = max(1, min(limite, 20))
    usar_mock = os.getenv("MOCK_SEARCH", "0").strip() == "1"
    dica = ""

    if usar_mock:
        itens = _obter_fallback_local(tema, limite_seguro)
        origem = "fallback_local"
    else:
        try:
            itens = _executar_busca_ddgs(tema, limite_seguro)
            origem = "ddgs" if itens else "ddgs_vazio"
        except Exception:
            itens = []
            origem = "ddgs_erro"
        if not itens:
            dica = (
                "Nenhum resultado encontrado para esta consulta. Reformule com "
                "3 a 6 palavras-chave curtas e tente também em inglês."
            )

    resposta = ResultadoBuscaWeb(
        tema=tema, origem=origem, total=len(itens), resultados=itens, dica=dica
    )
    return resposta.model_dump_json(ensure_ascii=False)


@mcp.tool()
def ler_documento_redacao(caminho: str) -> str:
    """Lê documentos internos autorizados da redação (`RULES.md`, `docs/` ou `skills/`).

    Use esta ferramenta para consultar regras editoriais, guias de estilo ou
    rubricas sob demanda (como `skills/revisao_editorial/SKILL.md`). Tentativas
    de acessar `.env`, segredos, caminhos absolutos ou path traversal (`..`) são
    bloqueadas pela política de segurança.

    Args:
        caminho: Caminho relativo autorizado (ex.: "RULES.md", "docs/guia_editorial.md").

    Returns:
        Conteúdo textual do documento ou mensagem `ERRO_SEGURANCA` / `ERRO_ARQUIVO`.
    """
    alvo = _caminho_permitido(caminho, RAIZ_PROJETO)
    if alvo is None:
        return ERRO_SEGURANCA
    if not alvo.exists() or not alvo.is_file():
        return f"ERRO_ARQUIVO: Documento não encontrado em '{caminho}'."
    return alvo.read_text(encoding="utf-8")


@mcp.tool()
def publicar_edicao_newsletter(
    slug: str, conteudo_markdown: str, resumo_handoff: str
) -> str:
    """Salva uma edição aprovada em pasta própria `edicoes/<slug>/artigo.md` e atualiza o handoff.

    Cada tema/edição recebe sua própria pasta (`edicoes/<slug>/`) para agrupar
    texto (`artigo.md`), áudio e imagens da edição. O `slug` é sanitizado
    automaticamente (apenas letras minúsculas, números e hífen).

    Args:
        slug: Identificador ou tema da edição (ex.: "avancos-na-computacao-quantica").
        conteudo_markdown: Texto final completo da newsletter em Markdown.
        resumo_handoff: Resumo conciso da edição para registro no `handoff.md`.

    Returns:
        JSON estruturado confirmando `slug`, `pasta`, `arquivo` e handoff atualizado.
    """
    slug_limpo = _sanitizar_slug(slug)
    pasta_edicao = RAIZ_PROJETO / "edicoes" / slug_limpo
    pasta_edicao.mkdir(parents=True, exist_ok=True)
    arquivo_edicao = pasta_edicao / "artigo.md"
    arquivo_edicao.write_text(conteudo_markdown, encoding="utf-8")

    caminho_handoff = registrar_handoff(
        titulo=f"Publicação da edição '{slug_limpo}'",
        resumo=resumo_handoff,
        base_dir=RAIZ_PROJETO,
    )
    resultado = ResultadoPublicacao(
        status="publicado",
        slug=slug_limpo,
        pasta=f"edicoes/{slug_limpo}",
        arquivo=f"edicoes/{slug_limpo}/artigo.md",
        handoff_atualizado=caminho_handoff.name,
    )
    return resultado.model_dump_json(ensure_ascii=False)


if __name__ == "__main__":
    mcp.run(transport="stdio")
