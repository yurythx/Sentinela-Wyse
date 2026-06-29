#!/usr/bin/env bash
# ============================================================
# Sentinela-Wyse — killswitch-enable.sh
# Aplica regras nftables que:
#   1. Bloqueiam acesso externo (eth0) às portas de gerenciamento
#      (Dashboard :8080, Portainer :9000/:9443)
#   2. Restringem saída do host a tráfego Tailscale apenas,
#      impedindo vazamento de dados pelo eth0 caso o túnel caia
#
# Portas e protocolos necessários para o Tailscale subir:
#   UDP 41641   — WireGuard direto
#   TCP/UDP 443 — DERP relay e coordenação (login.tailscale.com)
#   UDP 3478    — STUN
#   UDP 123     — NTP (opcional mas recomendado)
#
# Uso:
#   sudo ./killswitch-enable.sh
#   sudo systemctl enable --now sentinela-killswitch
# ============================================================
set -euo pipefail

MGMT_PORTS="8080, 9000, 9443"
LOG_TAG="sentinela-ks"

log() { echo "[$(date '+%H:%M:%S')] [killswitch] $*"; }
die() { log "ERROR: $*"; exit 1; }

[[ "$(id -u)" -eq 0 ]] || die "Requer root."
command -v nft &>/dev/null || die "nftables não encontrado. Execute: apt install nftables"

log "Aplicando regras nftables (kill switch)..."

# Limpa apenas a tabela do Sentinela — não afeta outras regras do sistema
nft delete table inet sentinela_ks 2>/dev/null || true

nft -f - <<'NFTEOF'
table inet sentinela_ks {

    # ── Chains de entrada ─────────────────────────────────────
    chain input {
        type filter hook input priority filter; policy accept;

        # Loopback e conexões estabelecidas sempre permitidos
        iif "lo" accept
        ct state established,related accept

        # Tailscale — tudo permitido
        iif "tailscale0" accept

        # Bloqueia acesso às portas de gerenciamento via interface física
        # (Dashboard, Portainer só acessíveis pelo tailscale0)
        iif != "tailscale0" iif != "lo" tcp dport { 8080, 9000, 9443 } \
            log prefix "sentinela-ks-blocked: " drop
    }

    # ── Chains de saída ───────────────────────────────────────
    chain output {
        type filter hook output priority filter; policy drop;

        # Loopback e fluxos estabelecidos
        oif "lo" accept
        ct state established,related accept

        # Interface Tailscale — tráfego irrestrito (subnet router)
        oif "tailscale0" accept

        # Redes internas do Docker
        oif "docker0" accept
        # Interfaces de container (veth*)
        oif =~ "veth.*" accept
        # Interface de bridge de compose (br-*)
        oif =~ "br-.*" accept

        # DNS — necessário para resolver login.tailscale.com antes do túnel subir
        udp dport 53 accept
        tcp dport 53 accept

        # Portas que o Tailscale precisa para estabelecer o túnel
        udp dport 41641 accept    # WireGuard
        tcp dport 443  accept     # DERP/coordenação
        udp dport 443  accept     # DERP/QUIC
        udp dport 3478 accept     # STUN
        udp dport 123  accept     # NTP

        # Qualquer outra saída via interface física: DROP (kill switch)
    }

    # ── Forward (Subnet Router) ───────────────────────────────
    chain forward {
        type filter hook forward priority filter; policy drop;

        ct state established,related accept
        iif "tailscale0" accept   # Da tailnet para rede local
        oif "tailscale0" accept   # Da rede local para tailnet
    }
}
NFTEOF

log "Kill switch ativo. Regras aplicadas:"
nft list table inet sentinela_ks | grep -E 'chain|drop|accept|log' | head -30
log "Para desativar: sudo ./killswitch-disable.sh"
