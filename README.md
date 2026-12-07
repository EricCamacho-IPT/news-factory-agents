# News Factory Agents (`agente-palestra-demo`)

Projeto prático e **100% open source** demonstrando como construir, blindar, avaliar e colocar em produção um **pipeline multiagente de Redação de Notícias e Newsletter Multimodal** em Python.

Dado um tema qualquer, o sistema pesquisa fontes reais na web (PT-BR e inglês), redige a matéria, passa por revisão editorial com loop de melhoria, pede aprovação humana (**Human-in-the-Loop**) e gera em paralelo **texto ilustrado, áudio narrado e posts prontos para redes sociais**.

![Arquitetura de Agentes — 6 Etapas](docs/arquitetura_agentes.jpg)

---

## Como o Pipeline Funciona

```mermaid
flowchart TD
    U["Usuário envia tema"] --> P0["00. Planejador de Busca<br/>(Queries PT-BR + EN)"]
    P0 --> P1["01. Pesquisador<br/>(MCP stdio + ddgs)"]
    P1 --> P2["02. Redator<br/>(Guardrails + ModelRetry)"]
    P2 --> P3["03. Revisor<br/>(Rubrica 0–10)"]
    P3 -- "Nota &lt; 8 (ajustes)" --> P2
    P3 -- "Nota ≥ 8 (aprovado)" --> HITL{"Human-in-the-Loop<br/>Publicar? [s/N]"}
    HITL -- "Não" --> C["Cancelado"]
    HITL -- "Sim" --> PUB["Salva artigo.md + handoff.md"]
    PUB --> N["04. Narrador<br/>(edge-tts → audio.mp3)"]
    PUB --> I["05. Ilustrador<br/>(Cloudflare FLUX → ilustracao.jpg)"]
    PUB --> S["06. Distribuidor Social<br/>(LinkedIn, Threads, WhatsApp)"]
    N --> E["Edição Completa em edicoes/&lt;tema&gt;/"]
    I --> E
    S --> E
```

---

## Stack Utilizada em Cada Etapa

| Etapa | Tecnologias e Ferramentas Reais no Projeto |
| --- | --- |
| **01. Base** | Python 3.11+, [`uv`](https://docs.astral.sh/uv/) (`pyproject.toml`, `uv.lock`), `python-dotenv`, [`AGENTS.md`](AGENTS.md) |
| **02. Mente** | `pydantic-ai` v2 (`Agent`, `FallbackModel`), `pydantic` v2 ([`schemas.py`](schemas.py)), **Google Gemini** (ou **Ollama** local / **DeepSeek**), memória em 3 gavetas ([`RULES.md`](RULES.md), [`docs/guia_editorial.md`](docs/guia_editorial.md), [`handoff.md`](handoff.md)) e skill sob demanda ([`skills/revisao_editorial/SKILL.md`](skills/revisao_editorial/SKILL.md)) |
| **03. Ação** | `mcp` v2 ([`mcp_server.py`](mcp_server.py) via `stdio`), `ddgs` (busca DuckDuckGo gratuita), `rich` (painéis e spinners no terminal), `edge-tts` (voz neural multilíngue `pt-BR-ThalitaMultilingualNeural`), **Cloudflare Workers AI** (`@cf/black-forest-labs/flux-1-schnell`) para ilustrações |
| **04. Blindagem** | `@output_validator` + `ModelRetry` (bloqueia PII, chaves, clichês e URLs inventadas), whitelist no MCP (`ERRO_SEGURANCA` para `.env` e `..`), [`permissions.json`](permissions.json) (3 colunas `deny`/`ask`/`allow`) |
| **05. Qualidade** | `opentelemetry-sdk` (OTLP) + **Arize Phoenix** (`uv run phoenix serve`), `pytest` + `pytest-asyncio` + `FunctionModel` (**59 testes determinísticos** + **1 eval semântico LLM-as-Judge** em [`evals.py`](evals.py)) |
| **06. Produção** | `fastapi` + `uvicorn` ([`api.py`](api.py) com `GET /health`, `POST /newsletter/stream` SSE e `POST /newsletter/aprovar/{draft_id}`), [`Dockerfile`](Dockerfile) (`python:3.12-slim` + `USER appuser` não-root) |

---

## Passo a Passo para Rodar na Sua Máquina

### 1. Pré-requisitos
- **Python 3.11+**
- **`uv`** instalado ([guia oficial](https://docs.astral.sh/uv/getting-started/installation/)):
  - **Windows (PowerShell):** `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
  - **Linux / macOS:** `curl -LsSf https://astral.sh/uv/install.sh | sh`

### 2. Clonar e instalar dependências
```bash
git clone <URL_DO_SEU_REPOSITORIO>
cd news-factory-agents
uv sync
```

### 3. Primeiro teste imediato (sem precisar de nenhuma chave de API!)
Rode o modo `--dry-run` para ver o pipeline completo (painéis `rich`, loop `v1 → v2` e Human-in-the-Loop) funcionando em segundos:

```bash
uv run redacao.py --tema "Avanços na computação quântica" --revisao-rigorosa --dry-run
```

Rode também a suíte de **59 testes automatizados** (custo zero):
```bash
uv run python -m pytest tests evals.py -v -m "not live"
```

---

### 4. Configurar o `.env` para rodar com modelos reais gratuitos

Copie o modelo de variáveis de ambiente (**nunca versione seu `.env`** — ele já está bloqueado no `.gitignore`):

```bash
# Linux / macOS:
cp .env.example .env

# Windows (PowerShell):
Copy-Item .env.example .env
```

Escolha **um** provedor de texto (ambos gratuitos):

#### Opção A — Google Gemini (Free Tier no Google AI Studio)
1. Crie uma chave gratuita em [aistudio.google.com](https://aistudio.google.com/apikey).
2. No `.env`, configure:
   ```env
   LLM_PROVIDER=google
   GEMINI_MODEL=gemini-3.5-flash-lite
   GEMINI_FALLBACK_MODELS=gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.8-flash
   GOOGLE_API_KEY=cole_sua_chave_aqui
   MOCK_SEARCH=0
   ```

#### Opção B — Ollama (100% local e offline)
1. Instale o [Ollama](https://ollama.com/) e baixe o modelo: `ollama pull qwen3`
2. No `.env`, mantenha:
   ```env
   LLM_PROVIDER=ollama
   OLLAMA_MODEL=qwen3
   OLLAMA_BASE_URL=http://localhost:11434/v1
   ```

#### Ilustração gratuita (opcional, recomendado)
- Crie uma conta gratuita na [Cloudflare](https://dash.cloudflare.com/) (**10.000 neurons/dia grátis** com `@cf/black-forest-labs/flux-1-schnell`) e preencha no `.env`:
  ```env
  IMAGE_PROVIDER=auto
  CLOUDFLARE_ACCOUNT_ID=seu_account_id
  CLOUDFLARE_API_TOKEN=seu_token_workers_ai
  ```
- O áudio narrado (`edge-tts`) **já funciona de graça e sem nenhuma chave**!

---

### 5. Rodar uma edição real completa

```bash
uv run redacao.py --tema "Modelos de IA chineses e arquiteturas eficientes" --revisao-rigorosa
```

Quando o Revisor aprovar e aparecer o checkpoint **Human-in-the-Loop** (`Deseja publicar esta edição em edicoes/? [s/N]`), digite **`s`**.

Será criada a pasta `edicoes/<slug-do-tema>/` contendo:
- `artigo.md` — newsletter final revisada e ilustrada
- `ilustracao.jpg` + `briefing_visual.json` — ilustração gerada pelo Agente Ilustrador
- `audio.mp3` + `roteiro_audio.txt` — narração natural em PT-BR separada em parágrafos
- `social_linkedin.txt`, `social_threads.txt`, `social_whatsapp.txt` — textos prontos para copiar e colar

#### Reexecutar apenas 1 agente (sem rodar o pipeline do zero)
Se quiser regerar apenas a imagem, o áudio ou os posts sociais de uma edição já publicada:
```bash
uv run redacao.py --reexecutar-edicao "edicoes/<slug-do-tema>" --agente ilustrador
# Opções de --agente: ilustrador | narrador | social | todos
```

---

### 6. Observabilidade ao vivo com Arize Phoenix (OpenTelemetry)

1. Em um **Terminal 1**, suba o servidor local do Phoenix:
   ```bash
   uv run phoenix serve
   ```
   Abra `http://127.0.0.1:6006` no navegador.
2. Em um **Terminal 2**, rode o pipeline com `ENABLE_OTEL=1`:
   ```powershell
   # PowerShell (Windows):
   $env:ENABLE_OTEL="1"
   uv run redacao.py --tema "Avanços na computação quântica" --revisao-rigorosa
   ```
   ```bash
   # Linux / macOS:
   ENABLE_OTEL=1 uv run redacao.py --tema "Avanços na computação quântica" --revisao-rigorosa
   ```
3. No Phoenix, clique no projeto **`redacao-agentes-demo`** para inspecionar a árvore completa de spans, latência, chamadas MCP e tokens.

---

### 7. Rodar como API HTTP/SSE (FastAPI) ou Docker

#### Localmente com Uvicorn:
```bash
uv run uvicorn api:app --host 0.0.0.0 --port 8000
```
- Documentação interativa (Swagger): `http://localhost:8000/docs`
- Saúde do serviço: `http://localhost:8000/health`
- Streaming SSE: `POST /newsletter/stream` → retorna `draft_id` no evento `aguardando_editor`
- Aprovação humana (`resume`): `POST /newsletter/aprovar/{draft_id}`

#### Em Container Docker (usuário não-root `appuser`):
```bash
docker build -t agente-palestra-demo .
docker run --rm -p 8000:8000 --env-file .env agente-palestra-demo
```

---

## Estrutura do Projeto

```text
├── AGENTS.md                 # Diretrizes de engenharia e mapa de arquitetura
├── RULES.md                  # Gaveta 1: regras permanentes e limites de segurança
├── docs/
│   ├── guia_editorial.md     # Gaveta 2: público, tom de voz e estrutura editorial
│   └── arquitetura_agentes.jpg
├── handoff.md                # Gaveta 3: passagem de turno e histórico de edições
├── skills/
│   └── revisao_editorial/
│       └── SKILL.md          # Rubrica 0–10 carregada sob demanda pelo Revisor
├── config_modelo.py          # Model Routing + FallbackModel (Gemini / Ollama / DeepSeek)
├── schemas.py                # Contratos Pydantic (Structured Output)
├── memoria.py                # Leitura das 3 gavetas, skills e registro de handoff
├── mcp_server.py             # Servidor MCP local (stdio) com ddgs e whitelist de arquivos
├── redacao.py                # Orquestrador CLI (7 agentes + guardrails + Rich + OTel + HITL)
├── narrador.py               # Agente Narrador (edge-tts multilíngue + glossário fonético)
├── ilustrador.py             # Agente Ilustrador (Cloudflare FLUX / HF / Pollinations)
├── social.py                 # Agente Distribuidor Social (LinkedIn, Threads, WhatsApp)
├── api.py                    # API FastAPI com SSE e Human-in-the-Loop
├── evals.py                  # Evals determinísticos + LLM-as-Judge (@pytest.mark.live)
├── permissions.json          # Política declarativa 3 colunas (deny / ask / allow)
├── Dockerfile & .dockerignore
└── tests/                    # 59 testes automatizados via uv run pytest
```
