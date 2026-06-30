#!/usr/bin/env bash
# ============================================================
# Sentinela-Wyse — entrypoint.sh
# Fluxo:
#   1. ARP scan → results/arp_scan_TIMESTAMP.txt
#   2. Notificação ntfy (se NTFY_TOPIC definido)
#   3. nmap -sV nos hosts descobertos → results/nmap_TIMESTAMP.xml (background)
#   4. Aguarda comandos (tail -f log) ou loop periódico
# ============================================================
set -euo pipefail

RESULTS_DIR="/opt/sentinela/results"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
SCAN_FILE="${RESULTS_DIR}/arp_scan_${TIMESTAMP}.txt"
NMAP_FILE="${RESULTS_DIR}/nmap_scan_${TIMESTAMP}.xml"
LOG_FILE="${RESULTS_DIR}/sentinela.log"
SCAN_INTERVAL="${SCAN_INTERVAL:-0}"
NTFY_TOPIC="${NTFY_TOPIC:-}"
NTFY_SERVER="${NTFY_SERVER:-https://ntfy.sh}"
NMAP_FLAGS="${NMAP_FLAGS:--sV --open -T4}"   # sobreponível via .env

# ── Helpers ───────────────────────────────────────────────────
log() {
    printf "[%s] [%s] %s\n" "$(date '+%Y-%m-%d %H:%M:%S')" "${1:-INFO}" "${2:-}" \
        | tee -a "${LOG_FILE}"
}

require_cmd() { command -v "$1" &>/dev/null || { log "ERROR" "Comando não encontrado: $1"; exit 1; }; }

# ── Detecção de interface ─────────────────────────────────────
detect_interface() {
    [[ -n "${SCAN_INTERFACE:-}" ]] && { echo "${SCAN_INTERFACE}"; return; }
    ip route show default 2>/dev/null \
        | awk '/default/ {print $5}' \
        | grep -Ev '^(lo|docker|br-|veth)' \
        | head -1
}

# ── 1. ARP Scan ───────────────────────────────────────────────
run_arp_scan() {
    local outfile="$1"
    local iface
    iface=$(detect_interface)
    local iface_flag=""
    [[ -n "${iface}" ]] && iface_flag="--interface=${iface}"

    log "INFO" "ARP scan → ${outfile} (interface: ${iface:-auto})"
    {
        echo "=== Sentinela-Wyse ARP Scan ==="
        echo "Data/hora : $(date)"
        echo "Interface : ${iface:-auto}"
        echo "Host      : $(hostname)"
        echo "IP local  : $(ip addr show "${iface:-lo}" 2>/dev/null | awk '/inet /{print $2}' | head -1 || echo 'N/A')"
        echo "---"
    } > "${outfile}"

    if arp-scan --localnet ${iface_flag} --retry=3 --timeout=500 2>&1 \
            | tee -a "${outfile}" | tee -a "${LOG_FILE}"; then
        log "INFO" "ARP scan concluído → ${outfile}"
    else
        log "WARN" "ARP scan retornou código não-zero."
    fi
}

# ── 2. Notificação ntfy ───────────────────────────────────────
send_notification() {
    local arp_file="$1"
    [[ -z "${NTFY_TOPIC}" ]] && return

    local count
    count=$(grep -cEo '^[0-9]{1,3}(\.[0-9]{1,3}){3}' "${arp_file}" 2>/dev/null || echo 0)

    local preview
    preview=$(grep -Eo '^[0-9]{1,3}(\.[0-9]{1,3}){3}[[:space:]]+[0-9a-f:]{17}[[:space:]]+.+' \
        "${arp_file}" 2>/dev/null | head -5 \
        | awk '{printf "%s  %s\n", $1, $3}' || echo "")

    local iface
    iface=$(grep '^Interface' "${arp_file}" | cut -d: -f2 | xargs || echo "?")

    local body
    body="${count} host(s) descobertos em ${iface}"
    [[ -n "${preview}" ]] && body="${body}"$'\n\n'"${preview}"

    log "INFO" "Enviando notificação ntfy → ${NTFY_SERVER}/${NTFY_TOPIC}"
    curl -s \
        -H "Title: Sentinela-Wyse: ${count} hosts" \
        -H "Priority: default" \
        -H "Tags: satellite" \
        -d "${body}" \
        "${NTFY_SERVER}/${NTFY_TOPIC}" >> "${LOG_FILE}" 2>&1 \
        && log "INFO" "Notificação enviada." \
        || log "WARN" "Falha ao enviar notificação ntfy."
}

# ── 3. nmap cascade (background) ─────────────────────────────
run_nmap_cascade() {
    local arp_file="$1"
    local nmap_file="$2"

    local tmp_ips
    tmp_ips=$(mktemp /tmp/sentinela-ips-XXXXXX.txt)

    grep -Eo '^[0-9]{1,3}(\.[0-9]{1,3}){3}' "${arp_file}" \
        | sort -u > "${tmp_ips}" 2>/dev/null || true

    local count
    count=$(wc -l < "${tmp_ips}" | tr -d ' ')

    if [[ "${count}" -eq 0 ]]; then
        log "WARN" "Nenhum host encontrado para nmap."
        rm -f "${tmp_ips}"
        return
    fi

    log "INFO" "nmap ${NMAP_FLAGS} em ${count} hosts → ${nmap_file} (background)"

    # shellcheck disable=SC2086
    nmap ${NMAP_FLAGS} -iL "${tmp_ips}" -oX "${nmap_file}" >> "${LOG_FILE}" 2>&1 \
        && log "INFO" "nmap concluído → ${nmap_file}" \
        || log "WARN" "nmap retornou erro não-zero — resultado parcial pode existir em ${nmap_file}" &

    rm -f "${tmp_ips}"
}

# ── Banner ────────────────────────────────────────────────────
mkdir -p "${RESULTS_DIR}"
require_cmd arp-scan
require_cmd nmap
require_cmd ip
require_cmd curl

cat <<'EOF'
  ___            _   _            _
 / __| ___ _ _ | |_(_)_ _  ___ | |__ _
 \__ \/ -_) ' \|  _| | ' \/ -_)| / _` |
 |___/\___|_||_|\__|_|_||_\___|_|_\__,_|
           W Y S E  —  Nó  Tático  de  Auditoria
EOF

log "INFO" "Container iniciado. PID: $$ | Kernel: $(uname -r)"
log "INFO" "NTFY: ${NTFY_TOPIC:-(desabilitado)} | NMAP_FLAGS: ${NMAP_FLAGS}"
log "INFO" "Interfaces:"
ip -brief addr show | tee -a "${LOG_FILE}"

# ── Execução principal ────────────────────────────────────────
run_arp_scan "${SCAN_FILE}"
send_notification "${SCAN_FILE}"
run_nmap_cascade "${SCAN_FILE}" "${NMAP_FILE}"

if [[ "${SCAN_INTERVAL}" -gt 0 ]]; then
    log "INFO" "Modo periódico: nova varredura a cada ${SCAN_INTERVAL}s"
    while true; do
        sleep "${SCAN_INTERVAL}"
        TS=$(date +"%Y%m%d_%H%M%S")
        ARP_F="${RESULTS_DIR}/arp_scan_${TS}.txt"
        NMP_F="${RESULTS_DIR}/nmap_scan_${TS}.xml"
        run_arp_scan "${ARP_F}"
        send_notification "${ARP_F}"
        run_nmap_cascade "${ARP_F}" "${NMP_F}"
    done
else
    log "INFO" "Aguardando. Use 'docker exec -it sentinela-wyse bash' para acesso."
    exec tail -f "${LOG_FILE}"
fi
