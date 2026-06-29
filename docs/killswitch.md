# Kill Switch nftables — Guia Operacional

O kill switch protege o dispositivo quando conectado a redes não confiáveis:

1. **Bloqueia acesso externo** (via `eth0`) às portas de gerenciamento — Dashboard (8080), Portainer (9000/9443) e SSH (22)
2. **Restringe saída do host** a tráfego Tailscale apenas — impede vazamento de dados caso o operador não perceba que o túnel caiu
3. **Mantém Tailscale funcional** — permite as portas que o daemon precisa para subir o túnel antes do bloqueio

---

## Portas permitidas na saída via eth0

| Porta | Protocolo | Motivo |
|-------|-----------|--------|
| 41641 | UDP | WireGuard — conexão direta Tailscale |
| 443 | TCP/UDP | DERP relay e coordenação (login.tailscale.com) |
| 3478 | UDP | STUN — NAT traversal |
| 53 | TCP/UDP | DNS — resolução de `derp*.tailscale.com` |

---

## Ativação e desativação

```bash
# Ativar (aplicado automaticamente no boot via systemd)
sudo /opt/sentinela-wyse/scripts/killswitch-enable.sh

# Desativar temporariamente (ex: manutenção local)
sudo /opt/sentinela-wyse/scripts/killswitch-disable.sh

# Verificar regras ativas
sudo nft list table inet sentinela_ks

# Ver pacotes bloqueados em tempo real
sudo journalctl -kf | grep sentinela-ks-blocked
```

## Instalação do serviço systemd

```bash
sudo cp /opt/sentinela-wyse/scripts/systemd/sentinela-killswitch.service \
        /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sentinela-killswitch

# Confirma que executa antes do Docker
sudo systemctl list-dependencies sentinela-wyse.service | grep killswitch
```

---

## Fluxo de inicialização com kill switch

```
boot
 └── sentinela-killswitch.service  ← aplica nftables
       └── sentinela-wyse.service
             └── sentinela-start.sh
                   ├── enable_ip_forwarding
                   ├── apply_killswitch (redundância)
                   └── docker compose up
                         ├── tailscale (auth via TCP 443 → permitido)
                         └── sentinela / dashboard / portainer
```

---

## Verificação de acesso

```bash
# Do host de auditoria (Wyse), confirma o que está bloqueado/permitido
nft list ruleset

# De uma máquina na mesma rede (eth0) — deve FALHAR:
nc -zv <IP-do-wyse> 8080   # Dashboard — bloqueado
nc -zv <IP-do-wyse> 9443   # Portainer — bloqueado
nc -zv <IP-do-wyse> 22     # SSH — bloqueado

# Da sua máquina via Tailscale — deve FUNCIONAR:
ssh root@sentinela-wyse               # SSH via Tailscale
curl http://sentinela-wyse:8080       # Dashboard
https://sentinela-wyse:9443           # Portainer
```

---

## Modo de emergência (acesso físico)

Se ficar bloqueado e precisar de acesso local urgente:

```bash
# Com teclado conectado ao Wyse
sudo nft delete table inet sentinela_ks

# Ou reinicia sem o serviço de kill switch
sudo systemctl stop sentinela-killswitch
```
