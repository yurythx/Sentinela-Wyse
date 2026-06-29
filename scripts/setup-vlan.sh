#!/usr/bin/env bash
# ============================================================
# Sentinela-Wyse — setup-vlan.sh
# Cria sub-interfaces VLAN 802.1Q sobre a interface física.
# Solicita IP via DHCP em cada VLAN e detecta a subnet
# automaticamente para anúncio via Tailscale Subnet Router.
#
# Uso:
#   sudo ./setup-vlan.sh <interface> <vlan_id> [vlan_id ...]
#
# Exemplos:
#   sudo ./setup-vlan.sh eth0 10
#   sudo ./setup-vlan.sh eth0 10 20 30
#
# Chamado automaticamente pelo sentinela-start.sh se
# VLAN_IDS estiver definido no .env (ex: VLAN_IDS="10 20").
#
# Pré-requisito: módulo 8021q (padrão no kernel Debian 12)
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "${SCRIPT_DIR}")"
ENV_FILE="${PROJECT_DIR}/.env"
DHCP_TIMEOUT=15  # segundos para aguardar IP do DHCP por VLAN

# ── Helpers ───────────────────────────────────────────────────
log()   { echo "[$(date '+%H:%M:%S')] [vlan] $*"; }
die()   { log "ERROR: $*"; exit 1; }
usage() {
    echo "Uso: $0 <interface> <vlan_id> [vlan_id ...]"
    echo "Ex:  $0 eth0 10 20 30"
    exit 1
}

[[ "$(id -u)" -eq 0 ]] || die "Requer root."
[[ "$#" -lt 2 ]]        && usage

PARENT_IF="$1"
shift
VLAN_IDS=("$@")

# ── Valida interface base ─────────────────────────────────────
ip link show "${PARENT_IF}" &>/dev/null \
    || die "Interface '${PARENT_IF}' não encontrada. Interfaces disponíveis: $(ip -brief link show | awk '{print $1}' | tr '\n' ' ')"

# ── Carrega módulo 8021q ──────────────────────────────────────
if ! lsmod | grep -q 8021q; then
    log "Carregando módulo 8021q..."
    modprobe 8021q || die "Falha ao carregar módulo 8021q."
fi
grep -qx "8021q" /etc/modules 2>/dev/null || echo "8021q" >> /etc/modules

# ── Cria VLANs e solicita IPs ────────────────────────────────
ROUTES_LIST=()

for vlan_id in "${VLAN_IDS[@]}"; do
    [[ "${vlan_id}" =~ ^[0-9]+$ ]] || { log "WARN: VLAN ID inválido: '${vlan_id}' — ignorando."; continue; }

    VLAN_IF="${PARENT_IF}.${vlan_id}"

    # Remove e recria (idempotente)
    if ip link show "${VLAN_IF}" &>/dev/null; then
        log "Interface ${VLAN_IF} já existe — recriando..."
        ip link del "${VLAN_IF}" 2>/dev/null || true
    fi

    ip link add link "${PARENT_IF}" name "${VLAN_IF}" type vlan id "${vlan_id}"
    ip link set "${VLAN_IF}" up
    log "Interface ${VLAN_IF} criada (VLAN ${vlan_id})."

    # Persiste a interface no /etc/network/interfaces.d/
    cat > "/etc/network/interfaces.d/sentinela-vlan${vlan_id}.conf" <<EOF
auto ${VLAN_IF}
iface ${VLAN_IF} inet dhcp
    vlan-raw-device ${PARENT_IF}
EOF

    # Solicita IP via DHCP e aguarda atribuição
    if command -v dhclient &>/dev/null; then
        log "Solicitando IP via DHCP em ${VLAN_IF}..."
        dhclient -1 -timeout "${DHCP_TIMEOUT}" "${VLAN_IF}" &>/dev/null \
            || log "WARN: DHCP não respondeu em ${DHCP_TIMEOUT}s em ${VLAN_IF} — configure IP manualmente se necessário."
    elif command -v udhcpc &>/dev/null; then
        udhcpc -i "${VLAN_IF}" -t 3 -T "${DHCP_TIMEOUT}" -q &>/dev/null \
            || log "WARN: udhcpc falhou em ${VLAN_IF}."
    else
        log "WARN: Nenhum cliente DHCP encontrado. Configure o IP de ${VLAN_IF} manualmente."
    fi

    # Detecta subnet após DHCP
    local_cidr=$(ip -o -f inet addr show "${VLAN_IF}" 2>/dev/null | awk '{print $4}' | head -1)

    if [[ -n "${local_cidr}" ]]; then
        if command -v ipcalc &>/dev/null; then
            subnet=$(ipcalc -n "${local_cidr}" | awk -F= '/^Network=/ {print $2}')
        else
            subnet="${local_cidr}"
        fi
        log "VLAN ${vlan_id} → ${VLAN_IF} → IP: ${local_cidr} → Subnet: ${subnet}"
        ROUTES_LIST+=("${subnet}")
    else
        log "WARN: Nenhum IP obtido em ${VLAN_IF} — subnet não adicionada ao TAILSCALE_ROUTES."
    fi
done

# ── Atualiza TAILSCALE_ROUTES no .env ────────────────────────
if [[ ${#ROUTES_LIST[@]} -gt 0 ]] && [[ -f "${ENV_FILE}" ]]; then
    ROUTES_STR=$(IFS=','; echo "${ROUTES_LIST[*]}")
    if grep -q "^TAILSCALE_ROUTES=" "${ENV_FILE}"; then
        sed -i "s|^TAILSCALE_ROUTES=.*|TAILSCALE_ROUTES=${ROUTES_STR}|" "${ENV_FILE}"
    else
        echo "TAILSCALE_ROUTES=${ROUTES_STR}" >> "${ENV_FILE}"
    fi
    log "TAILSCALE_ROUTES atualizado: ${ROUTES_STR}"
    log "Reinicie a stack para anunciar as novas subnets: docker compose up -d tailscale"
fi

log "Configuração VLAN concluída."
ip -brief addr show | grep -E "(${PARENT_IF})" || true
