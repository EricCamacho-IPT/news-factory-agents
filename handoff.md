# Handoff — Gaveta 3 (Histórico de Edições e Pendências)

> Registro persistente entre sessões das edições geradas, evolução técnica do pipeline e pendências em aberto.

## Estado Atual

- **Projeto**: `agente-palestra-demo`
- **Caso de uso**: Redação de Notícias / Newsletter Automatizada
- **Etapas concluídas**:
  - Setup do projeto com `uv` (Python >= 3.11) e dependências (`pydantic-ai`, `pydantic`, `mcp`, `ddgs`, `rich`, `fastapi`, `uvicorn`, `opentelemetry-sdk`, `opentelemetry-exporter-otlp`, `arize-phoenix`, `pytest`, `pytest-asyncio`, `httpx`).
  - Estrutura de memória persistente (`RULES.md`, `docs/guia_editorial.md`, `handoff.md`), skill sob demanda (`skills/revisao_editorial/SKILL.md`) e pasta `edicoes/`.
  - Etapa 01 (Base) e Etapa 02 (Mente): implementados `config_modelo.py`, `schemas.py` e `memoria.py`.
  - Etapa 03 (Ação — Parte 1): implementado servidor MCP local (`stdio`) em `mcp_server.py` com as 3 ferramentas tipadas (`buscar_noticias_web`, `ler_documento_redacao`, `publicar_edicao_newsletter`).
  - Etapa 03 (Ação — Parte 2): implementado orquestrador multiagente em `redacao.py` (Pesquisador + MCPToolset stdio, Redator, Revisor com rubrica sob demanda, loop de feedback v1→v2, painéis `rich`, `--revisao-rigorosa`, `--dry-run` com `FunctionModel` e Human-in-the-Loop).
  - Etapa 04 (Blindagem): adicionados `@output_validator` guardrails no `agente_redator` (PII/credenciais, clichês proibidos e URLs não autorizadas via `RunContext[ContextoRedacao]` + `ModelRetry`), criado `permissions.json` (3 colunas: `deny`/`ask`/`allow`) e criado `scripts/run_jailed.sh` (`ai-jail`, `timeshift`, `restic`).
  - Etapa 05 (Qualidade): instrumentado `redacao.py` com OpenTelemetry + Arize Phoenix (`ENABLE_OTEL=1`, spans hierárquicos `pipeline_redacao_newsletter` → `pesquisador` → `redator (vN)` → `revisor`), criada a suíte `evals.py` (4 evals determinísticos + 1 eval semântico `@pytest.mark.live` com LLM-as-Judge) e documentados `uv run phoenix serve` e `ai-usagebar` no `README.md`.
  - Etapa 06 (Produção): implementados `api.py` (FastAPI + Uvicorn com `GET /health`, `POST /newsletter/stream` SSE e `POST /newsletter/aprovar/{draft_id}` HITL), `Dockerfile` (`python:3.12-slim` + `uv sync --frozen --no-dev` + `USER appuser` + porta `8000`), `.dockerignore` e roteiro dos 6 prints para slides no `README.md`.
  - Resiliência de Model Routing: adicionado failover automático via `FallbackModel` em `config_modelo.py` (`GEMINI_FALLBACK_MODELS` + `OLLAMA_FALLBACK_ENABLED` cross-provider) para recuperar de erros 503/429 sem travar o pipeline, além de silenciamento de logs HTTP verbosos e tratamento limpo de erro em `redacao.py`.
  - Evolução da Pesquisa & Estrutura de Edições: adicionado `agente_planejador_busca` (multi-query PT/EN via `PlanoBusca`), busca real estrita no `mcp_server.py` (`text` + `news` sem fabricar URLs falsas quando `MOCK_SEARCH=0`), guardrail contra domínios `.local` no `agente_redator` e pasta dedicada por edição (`edicoes/<slug>/artigo.md`) pronta para receber áudio e imagens.
  - Agente Narrador (TTS) & Palco Multimodal: instalado `edge-tts`, criados `RoteiroAudio`/`AtivosEdicao` em `schemas.py` e `narrador.py` (`pt-BR-AntonioNeural`), integrado em `redacao.py` via `_executar_ativos_multimodais` (`asyncio.gather` pronto para plugar o próximo agente Ilustrador/Social) gravando `roteiro_audio.txt` + `audio.mp3` e embutindo `<audio controls>` em `artigo.md`.
  - Agentes Ilustrador & Distribuidor Social (Fan-Out Paralelo): `ilustrador.py` suporta roteamento multi-provedor (`IMAGE_PROVIDER=auto`: 1º Cloudflare Workers AI `@cf/black-forest-labs/flux-1-schnell` gratuito, 2º Hugging Face `InferenceClient`, 3º Pollinations com retry); `redacao.py` suporta reexecução parcial de um único agente sem reiniciar o pipeline (`--reexecutar-edicao <pasta> --agente ilustrador|narrador|social|todos`).

## Histórico de Edições Geradas

- *(Nenhuma edição publicada em `edicoes/` ainda.)*

## Pendências / Próximos Passos

- Pipeline completo das 6 etapas pronto para demonstração ao vivo e captura dos prints.

## [2026-12-01 19:52 UTC] Publicação da edição 'modelos-de-ia-chineses-e-novas-arquiteturas-eficientes-para-baratear-o-custo-computacional-v2'

- **Resumo**: Edição 'A Eficiência dos Modelos Chineses e o Novo Cenário da IA Global' (v2, nota 10/10) sobre 'Modelos de IA chineses e novas arquiteturas eficientes para baratear o custo computacional' aprovada e publicada.

## [2026-12-01 20:15 UTC] Publicação da edição 'as-diversas-ferramentas-de-harness-e-no-que-elas-ajudam-na-orquestracao-de-agentes-v2'

- **Resumo**: Edição 'O Papel das Ferramentas de Harness na Orquestração de Agentes' (v2, nota 9/10) sobre 'As diversas ferramentas de harness e no que elas ajudam na orquestração de agentes' aprovada e publicada.

## [2026-12-01 21:11 UTC] Publicação da edição 'ferramentas-de-harness-na-orquestracao-de-agentes-de-ia'

- **Resumo**: Edição 'A Ascensão dos Harnesses na Orquestração de Agentes de IA' (v2, nota 9/10) sobre 'Ferramentas de harness na orquestração de agentes de IA' aprovada e publicada.

## [2026-12-02 01:46 UTC] Publicação da edição 'modelos-de-ia-chineses-e-as-novas-arquiteturas-eficientes-para-baratear-o-uso-dos-modelos-pelo-publico-em-geral-o-foco-sera-o-uso-de-modelos-medios-e-pequenos'
- **Resumo**: Edição 'A economia de inferência na inteligência artificial chinesa de 2026' (v2, nota 9/10) sobre 'Modelos de IA chineses e as novas arquiteturas eficientes para baratear o uso dos modelos pelo público em geral, o foco será o uso de modelos médios e pequenos' aprovada e publicada.

## [2026-12-02 02:28 UTC] Publicação da edição 'modelos-de-ia-chineses-e-arquiteturas-eficientes-para-modelos-medios-e-pequenos'
- **Resumo**: Edição 'O Avanço dos Modelos de IA Chineses e a Eficiência em Arquiteturas Médias e Pequenas' (v2, nota 9/10) sobre 'Modelos de IA chineses e arquiteturas eficientes para modelos médios e pequenos' aprovada e publicada.

## [2026-12-04 13:29 UTC] Publicação da edição 'diferentes-ferramentas-de-harness-e-seu-impacto-na-orquestracao-de-agentes'
- **Resumo**: Edição 'Diferentes Ferramentas de Harness e o Impacto na Orquestração de Agentes' (v2, nota 10/10) sobre 'Diferentes ferramentas de Harness e seu impacto na orquestração de agentes' aprovada e publicada.

## [2026-12-04 20:04 UTC] Publicação da edição 'avancos-na-computacao-quantica'
- **Resumo**: Edição 'Avancos na computacao quantica: o que realmente mudou (Edição Refinada)' (v2, nota 9/10) sobre 'Avancos na computacao quantica' aprovada via API.
