# Uso Operacional — Sentinela-Wyse

## Fluxo de Implantação em Campo

```
┌─────────────────────────────────────────────────────────────┐
│  1. Conecta cabo Ethernet na rede alvo                      │
│  2. Liga o Wyse 3040 (auto-start via systemd)               │
│  3. Tailscale anuncia a subnet da rede alvo                 │
│  4. Container Kali sobe e executa arp-scan automático       │
│  5. Operador acessa remotamente via Tailscale               │
└─────────────────────────────────────────────────────────────┘
```

---

## Ferramentas Disponíveis no Container

| Ferramenta | Uso |
|-----------|-----|
| `arp-scan` | Descoberta de hosts via ARP (camada 2) |
| `nmap` | Varredura de portas e fingerprinting |
| `netdiscover` | Descoberta passiva/ativa de hosts |
| `tshark` | Captura e análise de pacotes (CLI Wireshark) |
| `tcpdump` | Captura de pacotes brutos |
| `masscan` | Varredura de portas em alta velocidade |
| `fping` | Ping em múltiplos hosts simultaneamente |

---

## Comandos de Uso Comum

### Acesso ao Container

```bash
# Sessão interativa bash
docker exec -it sentinela-wyse bash

# Execução direta de comandos
docker exec sentinela-wyse <comando>
```

### Varreduras de Rede

```bash
# Descoberta de hosts (ARP - mais rápido e stealth)
docker exec sentinela-wyse arp-scan --localnet

# Descoberta com interface específica
docker exec sentinela-wyse arp-scan --interface=eth0 --localnet

# Ping sweep (ICMP)
docker exec sentinela-wyse nmap -sn 192.168.1.0/24

# Varredura de portas comuns (top 1000)
docker exec sentinela-wyse nmap -sV --open 192.168.1.0/24

# Varredura UDP
docker exec sentinela-wyse nmap -sU --top-ports 100 192.168.1.1

# OS fingerprinting (requer privilégio)
docker exec sentinela-wyse nmap -O 192.168.1.1

# Varredura rápida com masscan
docker exec sentinela-wyse masscan 192.168.1.0/24 -p 22,80,443,445 --rate=1000
```

### Captura de Pacotes

```bash
# Captura na interface host (via network_mode: host)
docker exec sentinela-wyse tcpdump -i eth0 -w /opt/sentinela/results/captura.pcap

# Captura filtrada (somente HTTP)
docker exec sentinela-wyse tcpdump -i eth0 port 80 -w /opt/sentinela/results/http.pcap

# Análise com tshark (exibe em tempo real)
docker exec sentinela-wyse tshark -i eth0 -Y "http.request"

# Exporta conversas TCP
docker exec sentinela-wyse tshark -r /opt/sentinela/results/captura.pcap \
    -q -z conv,tcp
```

### Resultados e Relatórios

```bash
# Lista todos os resultados
ls -lah /opt/sentinela-wyse/results/

# Agrega todos os hosts únicos encontrados nos scans ARP
grep -h "^\([0-9]\{1,3\}\.\)\{3\}" /opt/sentinela-wyse/results/arp_scan_*.txt \
    | awk '{print $1, $2}' \
    | sort -u

# Loga em tempo real
tail -f /opt/sentinela-wyse/results/sentinela.log
```

---

## Varredura Periódica Automática

Para habilitar varreduras automáticas a cada 5 minutos, configure no `.env`:

```bash
SCAN_INTERVAL=300
```

Em seguida, reinicie o container:

```bash
docker compose restart
```

---

## Acesso SSH via Tailscale

```bash
# Liste os nós da sua tailnet
tailscale status

# Conecte ao Sentinela remotamente
ssh root@sentinela-wyse-<hostname>

# Redirecione a porta para análise local (ex: ver resultados com Wireshark)
ssh -L 1234:localhost:1234 root@<tailscale-ip>
```

---

## Checklist de Engajamento

- [ ] Autorização escrita obtida do cliente/proprietário da rede
- [ ] Escopo definido (IPs, subnets, janela de tempo)
- [ ] Wyse 3040 conectado fisicamente à rede alvo
- [ ] Tailscale online e subnet aprovada no Admin Console
- [ ] Container sentinela-wyse em execução (`docker ps`)
- [ ] Primeiros resultados ARP disponíveis em `results/`
- [ ] Captura de pacotes iniciada (se no escopo)
- [ ] Relatório salvo ao final do engajamento

> **Aviso Legal:** Use esta ferramenta somente em redes para as quais você possui autorização expressa e documentada. O uso não autorizado pode constituir crime conforme a legislação vigente (Lei 12.737/2012 — Lei Carolina Dieckmann, e Lei 14.155/2021).
