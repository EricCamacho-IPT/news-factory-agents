"""Agente Distribuidor Social — gera arquivos prontos para copiar por mídia."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from pydantic_ai import Agent, ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RunUsage

from config_modelo import criar_modelo
from memoria import ler_regras
from schemas import KitDivulgacao, RascunhoNewsletter


@dataclass(frozen=True)
class ResultadoSocial:
    """Resultado consolidado da geração de peças separadas por rede social."""

    kit: KitDivulgacao
    arquivo_linkedin: Path
    arquivo_threads: Path
    arquivo_whatsapp: Path
    uso: RunUsage

    @property
    def arquivos_social(self) -> list[Path]:
        """Lista ordenada dos arquivos prontos para copiar e colar em cada mídia."""
        return [self.arquivo_linkedin, self.arquivo_threads, self.arquivo_whatsapp]


def criar_agente_social(model: Model | None = None) -> Agent[None, KitDivulgacao]:
    """Instancia o Agente Distribuidor Social com padrão editorial nativo por canal."""
    regras = ler_regras()
    instrucoes = (
        f"{regras}\n\n"
        "Você é um estrategista de distribuição editorial técnica em PT-BR.\n"
        "A partir do `RascunhoNewsletter` aprovado, produza um `KitDivulgacao` "
        "pronto para copiar e colar diretamente em cada plataforma (sem inventar fatos, "
        "sem clichês e sem sintaxe Markdown como `##` ou `**` no LinkedIn/Threads):\n"
        "- `post_linkedin`: abertura forte em 1 frase, parágrafos curtos (1 a 2 linhas "
        "cada) com 3 aprendizados concretos e chamada para leitura. Use quebras de "
        "linha reais entre parágrafos — nunca escreva `\\n` literal.\n"
        "- `thread_x`: 3 a 4 posts independentes e diretos para Threads / X (até 260 "
        "caracteres cada, sem numeração artificial excessiva).\n"
        "- `resumo_whatsapp`: mensagem curta (3 a 4 parágrafos rápidos) usando apenas "
        "formatação nativa do WhatsApp (*negrito* com asterisco simples).\n"
        "- `hashtags`: 3 a 5 hashtags técnicas relevantes começando com `#`."
    )
    return Agent(
        model or criar_modelo("social"),
        output_type=KitDivulgacao,
        instructions=instrucoes,
        name="agente_distribuidor_social",
    )


def criar_modelo_social_dry_run(tema: str) -> FunctionModel:
    """Cria FunctionModel determinístico do Distribuidor Social para `--dry-run`."""

    def _mock_social(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del messages
        payload = {
            "post_linkedin": (
                f"Acabamos de publicar uma nova análise técnica sobre {tema}.\n\n"
                "3 pontos práticos que valem a atenção de quem constrói com IA:\n\n"
                "• Fontes primárias verificadas em português e inglês.\n"
                "• Impacto real na arquitetura e no custo de operação.\n"
                "• Próximos marcos concretos para acompanhar no radar.\n\n"
                "O artigo completo e a versão em áudio já estão disponíveis na edição."
            ),
            "thread_x": [
                f"Nova edição técnica no ar sobre {tema}. Fatos diretos, sem hype.",
                "Cruzamos fontes em português e inglês e validamos cada referência antes de publicar.",
                "O artigo completo, a ilustração e o áudio já estão disponíveis na pasta da edição.",
            ],
            "resumo_whatsapp": (
                f"*Nova Edição:* {tema}\n\n"
                "Resumo técnico com fontes verificadas, ilustração editorial e versão "
                "em áudio para ouvir em menos de 2 minutos.\n\n"
                "Confira o artigo completo na pasta da edição."
            ),
            "hashtags": ["#IA", "#EngenhariaDeSoftware", "#AgentesDeIA", "#OpenSource"],
        }
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])

    return FunctionModel(_mock_social, model_name="dry-run-social")


def limpar_quebras_linha(texto: str) -> str:
    """Converte `\\n` literais em quebras reais e normaliza espaçamento entre parágrafos."""
    limpo = texto.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\r\n", "\n")
    linhas = [linha.rstrip() for linha in limpo.split("\n")]
    normalizado = "\n".join(linhas)
    normalizado = re.sub(r"\n{3,}", "\n\n", normalizado)
    return normalizado.strip()


def _normalizar_hashtags(hashtags: list[str]) -> str:
    """Garante prefixo `#` único em cada hashtag e remove duplicatas."""
    limpas: list[str] = []
    for tag in hashtags:
        t = tag.strip().lstrip("#")
        if t:
            formatada = f"#{t}"
            if formatada not in limpas:
                limpas.append(formatada)
    return " ".join(limpas)


def formatar_post_linkedin(kit: KitDivulgacao) -> str:
    """Formata `social_linkedin.txt` pronto para copiar e colar sem Markdown quebrado."""
    corpo = limpar_quebras_linha(kit.post_linkedin)
    corpo = re.sub(r"\*\*(.+?)\*\*", r"\1", corpo)
    hashtags = _normalizar_hashtags(kit.hashtags)
    return f"{corpo}\n\n{hashtags}\n" if hashtags else f"{corpo}\n"


def formatar_posts_threads(kit: KitDivulgacao) -> str:
    """Formata `social_threads.txt` com cada post pronto e separado por linha em branco."""
    total = len(kit.thread_x)
    blocos: list[str] = []
    for indice, post in enumerate(kit.thread_x, start=1):
        texto = limpar_quebras_linha(post)
        texto = re.sub(r"\*\*(.+?)\*\*", r"\1", texto)
        blocos.append(f"[{indice}/{total}]\n{texto}")
    hashtags = _normalizar_hashtags(kit.hashtags)
    if hashtags:
        blocos.append(hashtags)
    return "\n\n---\n\n".join(blocos) + "\n"


def formatar_resumo_whatsapp(kit: KitDivulgacao) -> str:
    """Formata `social_whatsapp.txt` usando negrito nativo do WhatsApp (`*texto*`)."""
    corpo = limpar_quebras_linha(kit.resumo_whatsapp)
    corpo = re.sub(r"\*\*(.+?)\*\*", r"*\1*", corpo)
    return f"{corpo}\n"


async def gerar_kit_social_edicao(
    rascunho: RascunhoNewsletter,
    pasta_edicao: Path,
    *,
    agente: Agent[None, KitDivulgacao] | None = None,
) -> ResultadoSocial:
    """Gera e salva arquivos separados (`social_linkedin.txt`, `social_threads.txt`, `social_whatsapp.txt`)."""
    pasta_edicao.mkdir(parents=True, exist_ok=True)
    distribuidor = agente or criar_agente_social()
    prompt = (
        "Crie o kit de divulgação multi-canal (LinkedIn, Threads/X e WhatsApp) "
        "a partir da newsletter aprovada abaixo, usando quebras de linha reais:\n"
        f"{rascunho.model_dump_json(indent=2)}"
    )
    resultado = await distribuidor.run(prompt)
    kit = resultado.output

    arq_linkedin = pasta_edicao / "social_linkedin.txt"
    arq_threads = pasta_edicao / "social_threads.txt"
    arq_whatsapp = pasta_edicao / "social_whatsapp.txt"

    arq_linkedin.write_text(formatar_post_linkedin(kit), encoding="utf-8")
    arq_threads.write_text(formatar_posts_threads(kit), encoding="utf-8")
    arq_whatsapp.write_text(formatar_resumo_whatsapp(kit), encoding="utf-8")

    return ResultadoSocial(
        kit=kit,
        arquivo_linkedin=arq_linkedin,
        arquivo_threads=arq_threads,
        arquivo_whatsapp=arq_whatsapp,
        uso=resultado.usage,
    )
