#!/usr/bin/env bash
# ==============================================================================
# scripts/run_jailed.sh — Execução isolada (ai-jail) e governança de backup
# Etapa 04 (Blindagem) — agente-palestra-demo
# ==============================================================================
set -euo pipefail

TEMA="${1:-Avanços na computação quântica}"
MODO="${2:-dry-run}"

case "${MODO}" in
  dry-run)
    echo "[BLINDAGEM] Auditoria sem execução (dry-run do ai-jail):"
    ai-jail --dry-run uv run redacao.py --tema "${TEMA}"
    ;;
  run)
    echo "[BLINDAGEM] Execução isolada mascarando .env:"
    ai-jail --mask .env uv run redacao.py --tema "${TEMA}"
    ;;
  *)
    echo "Uso: $0 [\"Tema da newsletter\"] [dry-run|run]" >&2
    exit 1
    ;;
esac

# ==============================================================================
# Exemplos diretos para demonstração ao vivo na palestra:
#
# 1) Auditoria sem execução:
#    ai-jail --dry-run uv run redacao.py --tema "Avanços na computação quântica"
#
# 2) Execução isolada mascarando .env:
#    ai-jail --mask .env uv run redacao.py --tema "Avanços na computação quântica"
#
# ------------------------------------------------------------------------------
# Governança de snapshots locais (Timeshift) e backup externo (Restic):
#
# # Criar snapshot do sistema antes de liberar agentes com permissão de escrita:
# sudo timeshift --create --comments "pre-agente-redacao" --tags D
#
# # Aplicar política de retenção e limpeza no repositório de backup externo:
# restic forget --keep-daily 7 --keep-weekly 4 --prune
# ==============================================================================
