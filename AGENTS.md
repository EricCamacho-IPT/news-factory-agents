# AGENTS.md — Arquitetura e Diretrizes de Engenharia para Agentes

Este repositório implementa o projeto **`agente-palestra-demo`**: um pipeline completo de agentes de IA 100% open source para **Redação de Notícias e Newsletter Automatizada**.

Todo agente (ou desenvolvedor) que atuar neste repositório **deve** seguir estritamente as diretrizes abaixo.

## 1. Mapa de Arquitetura do Repositório

| Arquivo / Pasta | Etapa | Responsabilidade |
| --- | --- | --- |
| `config_modelo.py` | 01 Base / 02 Mente | Model Routing (`LLM_PROVIDER`: `ollama`, `google`, `deepseek`) com perfis opcionais por agente. |
| `schemas.py` | 02 Mente | Contratos Pydantic (`FontePesquisa`, `DossiePesquisa`, `RascunhoNewsletter`, `ParecerRevisao`). |
| `memoria.py` | 02 Mente | Leitura das 3 gavetas de memória, skills sob demanda e registro datado em `handoff.md`. |
| `mcp_server.py` | 03 Ação | Servidor MCP local (`stdio`) com 3 ferramentas tipadas: `buscar_noticias_web`, `ler_documento_redacao` e `publicar_edicao_newsletter`. |
| `redacao.py` | 03 Ação / 04 Blindagem / 05 Qualidade | Orquestrador CLI com `Planejador -> Pesquisador -> Redator <-> Revisor -> HITL -> Ativos Multimodais`, `@output_validator`, painéis `rich` e OpenTelemetry + Arize Phoenix. |
| `narrador.py` | Multimodal (TTS) | Agente Narrador (`RoteiroAudio`) + síntese gratuita de `audio.mp3` via `edge-tts` e embed `<audio controls>` em `edicoes/<slug>/artigo.md`. |
| `ilustrador.py` | Multimodal (Imagem) | Agente Ilustrador (`BriefingVisual`) + capa `capa.png` (Gemini Image) com fallback vetorial `capa.svg` e embed em `artigo.md`. |
| `social.py` | Multimodal (Social) | Agente Distribuidor Social (`KitDivulgacao`) gerando `social.md` (LinkedIn, Thread X, WhatsApp e Hashtags) em paralelo via `asyncio.gather`. |
| `permissions.json` & `scripts/run_jailed.sh` | 04 Blindagem | Política 3 colunas (`deny`/`ask`/`allow`), isolamento com `ai-jail` e governança de backup (`timeshift`/`restic`). |
| `evals.py` | 05 Qualidade | 4 evals determinísticos (`FunctionModel`) + 1 eval semântico `@pytest.mark.live` (LLM-as-Judge). |
| `api.py`, `Dockerfile`, `.dockerignore` | 06 Produção | API FastAPI (`GET /health`, `POST /newsletter/stream` SSE, `POST /newsletter/aprovar/{draft_id}`) e container não-root (`USER appuser`). |
| `edicoes/` | Saída | Newsletters aprovadas pelo editor humano em Markdown. |

## 2. Padrões de Código Obrigatórios

- **Tipagem estrita**: todas as funções, métodos, atributos e retornos devem possuir *type hints* completos (Python 3.11+). Contratos entre agentes/ferramentas devem usar `pydantic.BaseModel`. Evite `Any` sem justificativa explícita.
- **Funções curtas e coesas**: prefira funções pequenas (idealmente até ~30 linhas), com responsabilidade única e baixa complexidade.
- **Execução exclusiva com `uv run`**: nunca invoque `python`, `pytest` ou `uvicorn` diretamente do sistema; use sempre `uv run <comando>`.
- **Testes verificáveis**: toda nova funcionalidade, guardrail ou ferramenta deve incluir testes automatizados executáveis via `uv run pytest`.

## 3. Arquitetura de Memória Persistente (3 Gavetas) e Skills

Consulte as gavetas em texto puro antes de iniciar qualquer tarefa:

1. **Gaveta 1 — Regras Fixas e Segurança**: [`RULES.md`](RULES.md) (inviolável).
2. **Gaveta 2 — Guia Editorial**: [`docs/guia_editorial.md`](docs/guia_editorial.md).
3. **Gaveta 3 — Passagem de Turno**: [`handoff.md`](handoff.md) (leia no início e atualize ao encerrar uma sessão).
4. **Skill Sob Demanda**: [`skills/revisao_editorial/SKILL.md`](skills/revisao_editorial/SKILL.md) (rubrica carregada pelo Agente Revisor).

## 4. Invariantes do Stack e Segurança

- **Pydantic AI v2 (`>=2.0`)**: use `MCPToolset(StdioTransport(...))` — `MCPServerStdio` foi removido na v2.
- **MCP SDK v2 (`>=2.0`)**: use `from mcp.server.mcpserver import MCPServer` — `mcp.server.fastmcp` foi renomeado na v2.
- **Guardrails ativos**: o `agente_redator` exige `deps=ContextoRedacao(urls_autorizadas=...)` e bloqueia via `ModelRetry` credenciais/PII, clichês proibidos e URLs inventadas.
- **Política de acesso**: respeite [`permissions.json`](permissions.json); nunca leia, exiba ou versione `.env` nem chaves de API.

## 5. Comandos Operacionais Principais

```bash
uv sync
uv run python -m pytest tests evals.py -v -m "not live"
uv run redacao.py --tema "Avanços na computação quântica" --revisao-rigorosa --dry-run
uv run uvicorn api:app --host 0.0.0.0 --port 8000
uv run phoenix serve   # com ENABLE_OTEL=1 para traces OTLP
```

## 6. Verificação Antes de Concluir

1. Execute `uv run python -m pytest tests evals.py -v -m "not live"` e garanta 100% de aprovação.
2. Verifique aderência às regras em [`RULES.md`](RULES.md) e [`permissions.json`](permissions.json).
3. Atualize [`handoff.md`](handoff.md) quando houver mudança relevante de estado.
