#!/usr/bin/env bash
# ============================================================
# Sentinela-Wyse — killswitch-disable.sh
# Remove as regras nftables do kill switch.
# Use para manutenção ou acesso local temporário.
# ============================================================
set -euo pipefail

[[ "$(id -u)" -eq 0 ]] || { echo "Requer root."; exit 1; }

if nft delete table inet sentinela_ks 2>/dev/null; then
    echo "[killswitch] Regras removidas. Tráfego irrestrito."
else
    echo "[killswitch] Tabela sentinela_ks não encontrada — kill switch já estava inativo."
fi
