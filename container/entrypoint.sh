#!/usr/bin/env bash
# ============================================================
# Sentinela-Wyse — entrypoint.sh
# Executado ao iniciar o container. Realiza varredura ARP
# automática e mantém o processo vivo para uso interativo.
# ============================================================
set -euo pipefail

RESULTS_DIR="/opt/sentinela/results"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
SCAN_FILE="${RESULTS_DIR}/arp_scan_${TIMESTAMP}.txt"
LOG_FILE="${RESULTS_DIR}/sentinela.log"
SCAN_INTERVAL="${SCAN_INTERVAL:-0}"

# ── Helpers ───────────────────────────────────────────────────
log() {
    local level="${1:-INFO}"
    shift
    printf "[%s] [%s] %s\n" "$(date '+%Y-%m-%d %H:%M:%S')" "${level}" "$*" | tee -a "${LOG_FILE}"
}

die() {
    log "ERROR" "$*"
    exit 1
}

require_cmd() {
    command -v "$1" &>/dev/null || die "Comando não encontrado: $1"
}

# ── Validações ────────────────────────────────────────────────
mkdir -p "${RESULTS_DIR}"
require_cmd arp-scan
require_cmd nmap
require_cmd ip

# ── Detecção de interface ─────────────────────────────────────
detect_interface() {
    if [[ -n "${SCAN_INTERFACE:-}" ]]; then
        echo "${SCAN_INTERFACE}"
        return
    fi
    # Seleciona a interface com rota default (exclui loopback e docker*)
    ip route show default 2>/dev/null \
        | awk '/default/ {print $5}' \
        | grep -Ev '^(lo|docker|br-|veth)' \
        | head -1
}

# ── Varredura ARP ─────────────────────────────────────────────
run_arp_scan() {
    local iface
    iface=$(detect_interface)
    local outfile="$1"

    if [[ -z "${iface}" ]]; then
        log "WARN" "Interface de rede não detectada. Tentando --localnet sem interface explícita."
        iface_flag=""
    else
        log "INFO" "Interface detectada: ${iface}"
        iface_flag="--interface=${iface}"
    fi

    log "INFO" "Iniciando varredura ARP — arquivo: ${outfile}"
    {
        echo "=== Sentinela-Wyse ARP Scan ==="
        echo "Data/hora : $(date)"
        echo "Interface : ${iface:-auto}"
        echo "Host      : $(hostname)"
        echo "IP local  : $(ip addr show "${iface:-lo}" 2>/dev/null | awk '/inet / {print $2}' | head -1 || echo 'N/A')"
        echo "---"
    } > "${outfile}"

    if arp-scan --localnet ${iface_flag} --retry=3 --timeout=500 2>&1 \
            | tee -a "${outfile}" \
            | tee -a "${LOG_FILE}"; then
        log "INFO" "Varredura ARP concluída → ${outfile}"
    else
        log "WARN" "Varredura ARP retornou código de saída não-zero. Verifique o arquivo de resultado."
    fi
}

# ── Banner ────────────────────────────────────────────────────
cat <<'EOF'
  ___            _   _            _
 / __| ___ _ _ | |_(_)_ _  ___ | |__ _
 \__ \/ -_) ' \|  _| | ' \/ -_)| / _` |
 |___/\___|_||_|\__|_|_||_\___|_|_\__,_|
           W Y S E  —  Nó  Tático  de  Auditoria
EOF

log "INFO" "Container iniciado. PID: $$"
log "INFO" "Kernel: $(uname -r)"
log "INFO" "Interfaces de rede disponíveis:"
ip -brief addr show | tee -a "${LOG_FILE}"

# ── Execução principal ────────────────────────────────────────
run_arp_scan "${SCAN_FILE}"

if [[ "${SCAN_INTERVAL}" -gt 0 ]]; then
    log "INFO" "Modo periódico ativo: nova varredura a cada ${SCAN_INTERVAL}s"
    while true; do
        sleep "${SCAN_INTERVAL}"
        PERIODIC_FILE="${RESULTS_DIR}/arp_scan_$(date +"%Y%m%d_%H%M%S").txt"
        run_arp_scan "${PERIODIC_FILE}"
    done
else
    log "INFO" "Container em espera. Use 'docker exec -it sentinela-wyse bash' para acesso."
    exec tail -f "${LOG_FILE}"
fi
