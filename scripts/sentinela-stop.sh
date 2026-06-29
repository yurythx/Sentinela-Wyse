#!/usr/bin/env bash
# ============================================================
# Sentinela-Wyse — sentinela-stop.sh
# Derruba o container Docker de forma limpa.
# Chamado pelo systemd ExecStop=.
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "${SCRIPT_DIR}")"
LOG_FILE="/var/log/sentinela-wyse.log"

log() {
    printf "[%s] [%s] sentinela-stop: %s\n" "$(date '+%Y-%m-%d %H:%M:%S')" "${1}" "${2}" \
        | tee -a "${LOG_FILE}"
}

log "INFO" "Encerrando container sentinela-wyse..."
cd "${PROJECT_DIR}"
docker compose down --timeout 30 2>&1 | tee -a "${LOG_FILE}" || true
log "INFO" "Container encerrado."
