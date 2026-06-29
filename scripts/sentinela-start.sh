#!/usr/bin/env bash
# ============================================================
# Sentinela-Wyse — sentinela-start.sh
# Inicialização do host (Debian 12). Sequência:
#   1. Habilita IP forwarding (obrigatório para Subnet Router)
#   2. Aplica kill switch nftables (bloqueia eth0 → portas mgmt)
#   3. Configura VLANs 802.1Q (se VLAN_IDS definido no .env)
#   4. Aguarda conectividade de rede
#   5. Detecta subnet local → TAILSCALE_ROUTES
#   6. Exporta TAILSCALE_IP salvo (para bind do Portainer)
#   7. Sobe a stack Docker (docker compose up -d)
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "${SCRIPT_DIR}")"
LOG_FILE="/var/log/sentinela-wyse.log"
ENV_FILE="${PROJECT_DIR}/.env"
NETWORK_TIMEOUT=120
DOCKER_COMPOSE="docker compose"

# Carrega variáveis do .env se existir
[[ -f "${ENV_FILE}" ]] && set -a && source "${ENV_FILE}" && set +a

# ── Helpers ───────────────────────────────────────────────────
log() {
    local level="${1:-INFO}"
    shift
    printf "[%s] [%s] sentinela-start: %s\n" "$(date '+%Y-%m-%d %H:%M:%S')" "${level}" "$*" \
        | tee -a "${LOG_FILE}"
}
die() { log "ERROR" "$*"; exit 1; }

# ── 1. IP Forwarding ─────────────────────────────────────────
enable_ip_forwarding() {
    log "INFO" "Habilitando IP forwarding no kernel..."
    sysctl -w net.ipv4.ip_forward=1          >> "${LOG_FILE}" 2>&1 || true
    sysctl -w net.ipv6.conf.all.forwarding=1 >> "${LOG_FILE}" 2>&1 || true

    local conf="/etc/sysctl.d/99-sentinela-forwarding.conf"
    if [[ ! -f "${conf}" ]]; then
        printf "net.ipv4.ip_forward=1\nnet.ipv6.conf.all.forwarding=1\n" > "${conf}"
        log "INFO" "IP forwarding persistido em ${conf}"
    fi
}

# ── 2. Kill Switch nftables ───────────────────────────────────
apply_killswitch() {
    local ks="${SCRIPT_DIR}/killswitch-enable.sh"
    if [[ -f "${ks}" ]] && command -v nft &>/dev/null; then
        log "INFO" "Aplicando kill switch nftables..."
        bash "${ks}" >> "${LOG_FILE}" 2>&1 \
            && log "INFO" "Kill switch ativo." \
            || log "WARN" "Kill switch retornou erro — verifique ${LOG_FILE}"
    else
        log "WARN" "nft não encontrado ou killswitch-enable.sh ausente — kill switch ignorado."
    fi
}

# ── 3. VLANs 802.1Q ──────────────────────────────────────────
setup_vlans() {
    local vlan_ids="${VLAN_IDS:-}"
    local vlan_iface="${VLAN_IFACE:-eth0}"

    [[ -z "${vlan_ids}" ]] && return

    log "INFO" "Configurando VLANs: ${vlan_ids} em ${vlan_iface}..."
    local vlan_script="${SCRIPT_DIR}/setup-vlan.sh"

    if [[ -f "${vlan_script}" ]]; then
        # Converte string "10 20 30" para argumentos individuais
        # shellcheck disable=SC2086
        bash "${vlan_script}" "${vlan_iface}" ${vlan_ids} >> "${LOG_FILE}" 2>&1 \
            && log "INFO" "VLANs configuradas." \
            || log "WARN" "Falha ao configurar VLANs — verifique ${LOG_FILE}"
    else
        log "WARN" "setup-vlan.sh não encontrado em ${SCRIPT_DIR}"
    fi
}

# ── 4. Aguarda conectividade ──────────────────────────────────
wait_for_network() {
    log "INFO" "Aguardando rede (timeout: ${NETWORK_TIMEOUT}s)..."
    local elapsed=0
    until ip route show default &>/dev/null && ping -c 1 -W 2 1.1.1.1 &>/dev/null; do
        if [[ "${elapsed}" -ge "${NETWORK_TIMEOUT}" ]]; then
            die "Rede não disponível após ${NETWORK_TIMEOUT}s."
        fi
        sleep 5; elapsed=$((elapsed + 5))
        log "INFO" "Aguardando rede... (${elapsed}s/${NETWORK_TIMEOUT}s)"
    done
    log "INFO" "Rede disponível: $(ip route show default | head -1)"
}

# ── 5. Detecta subnet para Tailscale Subnet Router ───────────
detect_and_export_subnet() {
    [[ -n "${TAILSCALE_ROUTES:-}" ]] && {
        log "INFO" "TAILSCALE_ROUTES já definido: ${TAILSCALE_ROUTES}"
        return
    }

    local iface
    iface=$(ip route show default 2>/dev/null | awk '/default/ {print $5}' | head -1)
    [[ -z "${iface}" ]] && { log "WARN" "Interface padrão não detectada."; return; }

    local cidr
    cidr=$(ip -o -f inet addr show "${iface}" | awk '{print $4}' | head -1)
    [[ -z "${cidr}" ]] && { log "WARN" "CIDR não detectado em ${iface}."; return; }

    if command -v ipcalc &>/dev/null; then
        local net
        net=$(ipcalc -n "${cidr}" | awk -F= '/^Network=/ {print $2}')
        export TAILSCALE_ROUTES="${net}"
    else
        export TAILSCALE_ROUTES="${cidr}"
    fi

    log "INFO" "TAILSCALE_ROUTES detectado: ${TAILSCALE_ROUTES} (${iface})"
}

# ── 6. Exporta TAILSCALE_IP para bind do Portainer ───────────
# Se não definido no .env, tenta ler do volume de estado do Tailscale.
# O Portainer fará bind em 0.0.0.0 no primeiro boot até que o usuário
# defina o IP no .env após confirmar o IP da tailnet.
export_tailscale_ip() {
    [[ -n "${TAILSCALE_IP:-}" ]] && {
        log "INFO" "TAILSCALE_IP definido no .env: ${TAILSCALE_IP}"
        return
    }
    log "INFO" "TAILSCALE_IP não definido — Portainer fará bind em 0.0.0.0."
    log "INFO" "Após o boot, obtenha o IP com:"
    log "INFO" "  docker exec sentinela-tailscale tailscale ip -4"
    log "INFO" "E defina TAILSCALE_IP no .env para restringir o acesso."
}

# ── 7. Sobe a stack Docker ────────────────────────────────────
start_stack() {
    log "INFO" "Verificando Docker..."
    systemctl is-active --quiet docker || {
        log "INFO" "Iniciando Docker..."
        systemctl start docker || die "Falha ao iniciar o Docker."
        sleep 3
    }

    cd "${PROJECT_DIR}"

    log "INFO" "Construindo imagem sentinela-wyse..."
    ${DOCKER_COMPOSE} build --pull 2>&1 | tee -a "${LOG_FILE}" \
        || die "Falha no build Docker."

    log "INFO" "Subindo stack (Tailscale + Sentinela + Dashboard + Portainer + Watchtower)..."
    ${DOCKER_COMPOSE} up -d 2>&1 | tee -a "${LOG_FILE}" \
        || die "Falha ao iniciar a stack."

    log "INFO" "Status:"
    ${DOCKER_COMPOSE} ps 2>&1 | tee -a "${LOG_FILE}"
}

# ── Main ──────────────────────────────────────────────────────
main() {
    [[ "$(id -u)" -eq 0 ]] || die "Requer root."
    mkdir -p "$(dirname "${LOG_FILE}")"

    log "INFO" "========================================"
    log "INFO" "Sentinela-Wyse — inicialização"
    log "INFO" "========================================"

    enable_ip_forwarding
    wait_for_network        # antes do kill switch — ping usa ICMP (bloqueado pelo nftables)
    apply_killswitch        # bloqueia eth0 após rede confirmada
    setup_vlans
    detect_and_export_subnet
    export_tailscale_ip
    start_stack

    log "INFO" "Inicialização concluída."
}

main "$@"
