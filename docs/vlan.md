# Multi-interface e VLAN 802.1Q

Permite que o Sentinela-Wyse audite múltiplas VLANs simultaneamente a partir de uma única porta Ethernet, desde que o switch suporte tagged frames (trunking/802.1Q).

---

## Pré-requisito de rede

O switch deve estar configurado para entregar as VLANs como tagged frames na porta onde o Wyse está conectado (modo **trunk**). VLANs de acesso (untagged) não requerem configuração adicional.

---

## Uso do script

```bash
# Sintaxe
sudo /opt/sentinela-wyse/scripts/setup-vlan.sh <interface> <vlan_id>:<subnet> [...]

# Exemplo: duas VLANs sobre eth0
sudo /opt/sentinela-wyse/scripts/setup-vlan.sh eth0 \
    10:192.168.10.0/24 \
    20:10.20.0.0/24

# Resultado: cria eth0.10 e eth0.20, solicita IPs via DHCP,
# atualiza TAILSCALE_ROUTES no .env
```

---

## Configuração automática no boot

Defina no `.env`:

```dotenv
VLAN_IDS=10 20 30
VLAN_IFACE=eth0
```

O `sentinela-start.sh` chamará `setup-vlan.sh` automaticamente antes do `docker compose up`.

---

## Varredura por VLAN

Após as sub-interfaces estarem ativas, execute varreduras específicas por interface:

```bash
# Descobre hosts na VLAN 10
docker exec sentinela-wyse arp-scan --interface=eth0.10 --localnet

# Descobre hosts na VLAN 20
docker exec sentinela-wyse arp-scan --interface=eth0.20 --localnet

# Varredura em todas as VLANs de uma vez (background)
for vlan in 10 20 30; do
    docker exec sentinela-wyse arp-scan \
        --interface=eth0.${vlan} --localnet \
        > /opt/sentinela-wyse/results/arp_vlan${vlan}_$(date +%s).txt &
done
wait
```

---

## Tailscale anunciando múltiplas subnets

O script `setup-vlan.sh` atualiza `TAILSCALE_ROUTES` no `.env` automaticamente. Para múltiplas subnets:

```dotenv
# .env após execução do setup-vlan.sh
TAILSCALE_ROUTES=192.168.10.0/24,10.20.0.0/24
```

Depois de reiniciar a stack, o container Tailscale anuncia todas as subnets:

```bash
docker compose restart tailscale
docker exec sentinela-tailscale tailscale status  # confirma rotas anunciadas
```

No Tailscale Admin Console: aprove cada subnet individualmente em **Edit route settings**.

---

## Verificação

```bash
# Sub-interfaces criadas?
ip -brief link show | grep eth0

# IPs atribuídos?
ip -brief addr show | grep eth0

# Rotas por VLAN?
ip route show | grep eth0
```
