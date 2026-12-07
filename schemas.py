"""Contratos Pydantic (Structured Output) do pipeline de newsletter."""

from __future__ import annotations

from pydantic import BaseModel, Field


class FontePesquisa(BaseModel):
    """Referência individual coletada durante a etapa de pesquisa."""

    titulo: str = Field(..., min_length=1, description="Título da fonte coletada.")
    url: str = Field(..., min_length=1, description="URL verificável da fonte.")
    resumo_fato: str = Field(
        ..., min_length=1, description="Resumo objetivo do fato extraído da fonte."
    )


class PlanoBusca(BaseModel):
    """Saída estruturada do Agente Planejador de Busca (multi-query PT/EN)."""

    tema_original: str = Field(..., min_length=1, description="Tema informado pelo editor.")
    queries_pt: list[str] = Field(
        ...,
        min_length=1,
        description="1 a 2 consultas curtas e objetivas em português.",
    )
    queries_en: list[str] = Field(
        ...,
        min_length=1,
        description="2 a 3 consultas técnicas curtas traduzidas para inglês.",
    )
    estrategia: str = Field(
        ..., min_length=1, description="Resumo da estratégia de busca escolhida."
    )


class DossiePesquisa(BaseModel):
    """Saída estruturada do Agente 1 (Pesquisador)."""

    tema: str = Field(..., min_length=1, description="Tema central pesquisado.")
    fatos_principais: list[str] = Field(
        ..., description="Lista de fatos verificáveis extraídos das fontes."
    )
    fontes: list[FontePesquisa] = Field(
        ..., description="Fontes coletadas que sustentam os fatos."
    )
    angulo_sugerido: str = Field(
        ..., min_length=1, description="Recorte editorial sugerido para a edição."
    )


class RascunhoNewsletter(BaseModel):
    """Saída estruturada do Agente 2 (Redator)."""

    titulo: str = Field(..., min_length=1, description="Título principal da edição.")
    subtitulo: str = Field(..., min_length=1, description="Subtítulo complementar.")
    introducao: str = Field(..., min_length=1, description="Parágrafo de abertura.")
    secoes: list[str] = Field(..., description="Blocos temáticos da newsletter.")
    conclusao: str = Field(..., min_length=1, description="Fechamento da edição.")
    fontes_citadas: list[str] = Field(
        ..., description="URLs das fontes citadas no texto."
    )
    versao: int = Field(
        default=1, ge=1, description="Número da versão/iteração do rascunho."
    )


class ParecerRevisao(BaseModel):
    """Saída estruturada do Agente 3 (Revisor Editorial)."""

    aprovado: bool = Field(..., description="Indica se o rascunho foi aprovado.")
    nota: int = Field(..., ge=1, le=10, description="Nota editorial de 1 a 10.")
    pontos_fortes: list[str] = Field(
        ..., description="Aspectos positivos identificados na revisão."
    )
    ajustes_solicitados: list[str] = Field(
        ..., description="Correções objetivas solicitadas ao redator."
    )
    requer_aprovacao_editorial: bool = Field(
        ...,
        description="Sinaliza necessidade de revisão humana antes da publicação.",
    )


class RoteiroAudio(BaseModel):
    """Saída estruturada do Agente Narrador (roteiro adaptado para Text-to-Speech)."""

    titulo_episodio: str = Field(
        ..., min_length=1, description="Chamada curta de abertura do áudio."
    )
    paragrafos: list[str] = Field(
        default_factory=list,
        description="Lista de 4 a 6 parágrafos curtos e naturais do roteiro falado.",
    )
    texto_narracao: str = Field(
        ...,
        min_length=20,
        description="Texto em PT-BR natural separado por parágrafos (sem URLs ou Markdown).",
    )
    voz_sugerida: str = Field(
        default="pt-BR-ThalitaMultilingualNeural",
        description="Voz neural multilíngue do edge-tts recomendada para a narração.",
    )
    duracao_estimada_segundos: int = Field(
        default=60,
        ge=15,
        le=600,
        description="Duração estimada da narração em segundos.",
    )


class AtivosEdicao(BaseModel):
    """Inventário extensível de arquivos gerados na pasta `edicoes/<slug>/`."""

    pasta_edicao: str
    arquivo_artigo: str
    arquivo_audio: str | None = None
    arquivo_roteiro_audio: str | None = None
    arquivos_imagens: list[str] = Field(default_factory=list)
    arquivos_extras: list[str] = Field(default_factory=list)


class BriefingVisual(BaseModel):
    """Saída estruturada do Agente Ilustrador para capa da edição."""

    titulo_capa: str = Field(
        ..., min_length=1, description="Chamada curta de capa (até 8 palavras)."
    )
    prompt_imagem: str = Field(
        ...,
        min_length=10,
        description="Prompt em inglês para geração de ilustração editorial limpa.",
    )
    texto_alt: str = Field(
        ..., min_length=1, description="Texto alternativo acessível em PT-BR."
    )
    paleta_hex: list[str] = Field(
        default_factory=lambda: ["#0F172A", "#38BDF8", "#818CF8"],
        description="3 cores hexadecimais para o tema visual da capa.",
    )
    destaques_visuais: list[str] = Field(
        default_factory=list,
        description="Até 3 tópicos curtos exibidos no cartão editorial SVG.",
    )


class KitDivulgacao(BaseModel):
    """Saída estruturada do Agente Distribuidor Social (multi-canal)."""

    post_linkedin: str = Field(
        ..., min_length=20, description="Post técnico em PT-BR para LinkedIn."
    )
    thread_x: list[str] = Field(
        ...,
        min_length=2,
        description="Sequência de 2 a 5 posts curtos para X/Twitter.",
    )
    resumo_whatsapp: str = Field(
        ...,
        min_length=20,
        description="Resumo direto de 3 a 4 linhas para WhatsApp/Telegram.",
    )
    hashtags: list[str] = Field(
        default_factory=list,
        description="3 a 5 hashtags técnicas relevantes.",
    )
