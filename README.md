# Sentinela-Wyse

**Nó tático de auditoria portátil baseado em Dell Wyse 3040 / Debian 12.**

Transforma um thin client Dell Wyse 3040 em um implante de rede headless, controlado remotamente via Tailscale, com container Kali Linux para execução de auditorias autorizadas em campo.

Stack **all-in-Docker** — o único pré-requisito no host é o Docker Engine.

---

## Arquitetura

```
┌──────────────────────────────────────────────────────────────────┐
│                        Rede Alvo (campo)                         │
│                                                                  │
│  [Switch/AP] ── eth0 ── [Dell Wyse 3040 / Debian 12]            │
│                 (trunked)      │                                 │
│               eth0.10/.20      │  nftables kill switch           │
│               (VLANs opcion.)  │  bloqueia eth0 → mgmt ports    │
│                                │                                 │
│              ┌─────────────────┴──────────────────┐             │
│              │  Docker Engine (único host dep.)    │             │
│              │                                    │             │
│              │  [tailscale]  network_mode: host   │             │
│              │    Subnet Router → anuncia subnets │             │
│              │    Tailscale SSH habilitado         │             │
│              │                                    │             │
│              │  [sentinela-wyse] network_mode:host│             │
│              │    arp-scan (auto boot)             │             │
│              │    nmap / tshark / tcpdump          │             │
│              │                                    │             │
│              │  [dashboard]  :8080 (tailscale only)│            │
│              │  [portainer]  :9443 (tailscale only)│            │
│              │  [watchtower] atualiza imagens 4h  │             │
│              │  [promtail]   → Loki (--profile logging)│        │
│              └────────────────────────────────────┘             │
└──────────────────────────────────────────────────────────────────┘
                                │ tailscale0
                       [Tailscale / Internet]
                                │
┌───────────────────────────────▼──────────────────────────────────┐
│                    Operador (qualquer lugar)                      │
│                                                                  │
│  ssh root@sentinela-wyse            → host via Tailscale SSH     │
│  http://sentinela-wyse:8080         → Dashboard (resultados)     │
│  https://sentinela-wyse:9443        → Portainer (Docker UI)      │
│  docker exec -it sentinela-wyse bash → shell Kali                │
└──────────────────────────────────────────────────────────────────┘
```

---

## Stack

| Container | Imagem | Função |
|-----------|--------|--------|
| `tailscale` | `tailscale/tailscale:latest` | VPN mesh + Subnet Router + SSH |
| `sentinela-wyse` | local (Kali rolling) | Auditoria: arp-scan, nmap, tshark... |
| `dashboard` | local (Python/Flask) | Web UI — resultados de varreduras |
| `portainer` | `portainer/portainer-ce:latest` | Gerenciamento Docker via browser |
| `watchtower` | `containrrr/watchtower:latest` | Atualização automática de imagens |
| `promtail` | `grafana/promtail:latest` | Log shipping → Loki *(opcional)* |

**Único pré-requisito no host:** Docker Engine + módulo `tun` do kernel.

---

## Estrutura do Repositório

```
sentinela-wyse/
├── Dockerfile                          # Imagem Kali headless
├── docker-compose.yml                  # Stack completa (6 serviços)
├── .env.example                        # Variáveis — copie para .env
├── .gitignore
├── container/
│   └── entrypoint.sh                   # ARP scan automático no boot
├── dashboard/
│   ├── Dockerfile
│   ├── app.py                          # Flask — parse e exibe resultados
│   ├── requirements.txt
│   └── templates/index.html            # UI dark terminal (sem CDN)
├── config/
│   └── promtail.yml                    # Config Promtail → Loki
├── scripts/
│   ├── sentinela-start.sh              # Orquestrador do host
│   ├── sentinela-stop.sh
│   ├── killswitch-enable.sh            # nftables kill switch
│   ├── killswitch-disable.sh
│   ├── setup-vlan.sh                   # Cria sub-interfaces 802.1Q
│   └── systemd/
│       ├── sentinela-wyse.service
│       └── sentinela-killswitch.service
├── results/                            # Volume persistente — varreduras
│   └── .gitkeep
└── docs/
    ├── instalacao.md                   # Guia completo de instalação
    ├── uso-operacional.md              # Comandos e checklist de campo
    ├── killswitch.md                   # nftables kill switch
    ├── vlan.md                         # Multi-interface / VLAN 802.1Q
    └── luks.md                         # Criptografia de storage
```

---

## Início Rápido

### 1. Host Debian 12 — pré-requisitos

```bash
# Docker
curl -fsSL https://get.docker.com | sh
systemctl enable --now docker

# Módulo TUN (padrão no kernel Debian 12)
modprobe tun && echo "tun" >> /etc/modules
```

### 2. Clone e configure

```bash
git clone https://github.com/yurythx/sentinela-wyse.git /opt/sentinela-wyse
cd /opt/sentinela-wyse

cp .env.example .env
nano .env   # Preencha TS_AUTHKEY obrigatoriamente

chmod +x scripts/*.sh
mkdir -p results
```

### 3. Systemd (auto-start no boot)

```bash
# Kill switch (antes do Docker)
cp scripts/systemd/sentinela-killswitch.service /etc/systemd/system/

# Serviço principal
cp scripts/systemd/sentinela-wyse.service /etc/systemd/system/

systemctl daemon-reload
systemctl enable --now sentinela-killswitch
systemctl enable --now sentinela-wyse
journalctl -fu sentinela-wyse
```

### 4. Execução manual

```bash
cd /opt/sentinela-wyse
bash scripts/killswitch-enable.sh   # Kill switch antes
docker compose up -d
docker compose logs -f
```

### 5. Verificação

```bash
docker ps                                                  # 5 containers up
docker exec sentinela-tailscale tailscale status           # Tailscale autenticado?
docker exec sentinela-tailscale tailscale ip -4            # Anota o IP → .env TAILSCALE_IP
curl http://localhost:8080                                 # Dashboard (local)
cat results/arp_scan_*.txt                                 # Primeiro scan
nft list table inet sentinela_ks                           # Kill switch ativo?
```

### 6. Após o primeiro boot — defina o TAILSCALE_IP

```bash
# Obtém o IP Tailscale e atualiza o .env
TS_IP=$(docker exec sentinela-tailscale tailscale ip -4)
sed -i "s|^TAILSCALE_IP=.*|TAILSCALE_IP=${TS_IP}|" .env
docker compose up -d portainer   # Reinicia Portainer com bind correto
```

---

## Variáveis de Ambiente

| Variável | Padrão | Descrição |
|---------|--------|-----------|
| `TS_AUTHKEY` | — | **Obrigatório.** Auth key do Tailscale |
| `TS_HOSTNAME` | `sentinela-wyse` | Nome na tailnet |
| `TAILSCALE_IP` | *(vazio)* | IP Tailscale para bind do Portainer |
| `TAILSCALE_ROUTES` | *(auto)* | Subnets anunciadas |
| `TZ` | `America/Sao_Paulo` | Timezone |
| `SCAN_INTERFACE` | *(auto)* | Interface para arp-scan |
| `SCAN_INTERVAL` | `0` | Scan periódico em segundos |
| `VLAN_IDS` | *(vazio)* | IDs de VLAN ex: `"10 20"` |
| `VLAN_IFACE` | `eth0` | Interface física base das VLANs |
| `WATCHTOWER_NOTIFY_URL` | *(vazio)* | URL notificação shoutrrr |
| `LOKI_URL` | — | URL Loki externo *(profile logging)* |

---

## Funcionalidades

| Funcionalidade | Detalhes |
|---------------|----------|
| Tailscale Subnet Router | Anuncia a rede alvo para sua tailnet — acesso completo sem VPN adicional |
| Tailscale SSH | SSH direto para o host via tailnet — sem exposição em eth0 |
| ARP scan automático | Mapa da rede disponível nos primeiros segundos após o boot |
| Dashboard web | `http://sentinela-wyse:8080` — resultados em tempo real, sem SSH |
| Portainer | `https://sentinela-wyse:9443` — gerenciamento Docker completo |
| Kill switch nftables | Bloqueia eth0 → portas de gerenciamento; restringe saída a Tailscale |
| Auto-update | Watchtower atualiza imagens remotas diariamente às 04:00 |
| VLAN 802.1Q | Audita múltiplas subnets por uma única porta trunked |
| Log shipping | Promtail envia logs para Loki externo (`--profile logging`) |
| LUKS | Volume de dados criptografado com unlock headless via keyfile |

---

## Acesso Remoto

```bash
# SSH (Tailscale SSH — sem necessidade de chave SSH manual)
ssh root@sentinela-wyse

# Shell Kali
ssh root@sentinela-wyse -t "docker exec -it sentinela-wyse bash"

# Execução remota de ferramenta
ssh root@sentinela-wyse "docker exec sentinela-wyse nmap -sn 192.168.1.0/24"

# Coleta de resultados
scp -r root@sentinela-wyse:/opt/sentinela-wyse/results/ ./resultados/
```

---

## Log Shipping (opcional)

```bash
# Ativa Promtail (requer LOKI_URL no .env)
docker compose --profile logging up -d promtail
docker logs sentinela-promtail
```

---

## Documentação

- [Como Funciona — visão geral do projeto](docs/como-funciona.md)
- [Guia de Instalação](docs/instalacao.md)
- [Uso Operacional](docs/uso-operacional.md)
- [Kill Switch nftables](docs/killswitch.md)
- [Multi-interface / VLAN](docs/vlan.md)
- [LUKS — Storage Criptografado](docs/luks.md)

---

## Segurança e Uso Ético

> Esta ferramenta destina-se exclusivamente a **testes de segurança autorizados**, auditorias com escopo documentado e laboratórios de aprendizado.

O uso em redes sem autorização expressa pode configurar crime conforme:
- **Lei 12.737/2012** (Lei Carolina Dieckmann)
- **Lei 14.155/2021** — crimes digitais

**Sempre obtenha autorização escrita antes de qualquer engajamento.**

---

*Hardware: Dell Wyse 3040 — Intel Atom x5-Z8350, 2 GB RAM, 8 GB eMMC, Debian 12 Bookworm.*
