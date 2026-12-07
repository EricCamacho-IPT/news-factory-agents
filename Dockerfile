FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# Instala apenas dependências de produção de forma determinística via uv.lock
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Copia código e gavetas de memória (sem .env, .git ou segredos graças ao .dockerignore)
COPY AGENTS.md RULES.md handoff.md README.md permissions.json ./
COPY api.py config_modelo.py ilustrador.py mcp_server.py memoria.py narrador.py redacao.py schemas.py social.py ./
COPY docs/ ./docs/
COPY skills/ ./skills/

# Cria pasta de saída e usuário não-root dedicado (princípio do menor privilégio)
RUN mkdir -p /app/edicoes \
    && useradd --create-home --shell /usr/sbin/nologin appuser \
    && chown -R appuser:appuser /app

USER appuser

ENV PATH="/app/.venv/bin:$PATH" \
    APP_ENV="producao" \
    PYTHONUNBUFFERED="1"

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
