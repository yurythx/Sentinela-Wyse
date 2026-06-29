# Como Funciona o Sentinela-Wyse

## O que é

O Sentinela-Wyse é um **implante de rede físico**. Você conecta o Dell Wyse 3040 em qualquer rede por um cabo Ethernet e ele fornece acesso remoto completo àquela rede — do seu notebook, celular ou qualquer máquina da sua tailnet, de onde você estiver.

Não há interface gráfica, não há teclado, não há monitor. Tudo opera de forma headless e automática.

---

## Sequência de boot (o que acontece quando você liga)

```
Wyse 3040 liga
    │
    ├─ [1] systemd: sentinela-killswitch.service
    │         Aplica regras nftables:
    │         - Bloqueia eth0 → portas de gerenciamento (8080, 9000, 9443, 22)
    │         - Permite apenas tráfego Tailscale sair pelo eth0
    │
    ├─ [2] systemd: sentinela-wyse.service → sentinela-start.sh
    │         - Habilita IP forwarding no kernel (obrigatório para Subnet Router)
    │         - Configura VLANs (se definidas no .env)
    │         - Aguarda conectividade de rede
    │         - Detecta subnet local automaticamente
    │         - Executa: docker compose up -d
    │
    └─ [3] Docker Compose sobe os containers em ordem:
              │
              ├─ [tailscale] ← primeiro, healthcheck obrigatório
              │     Autentica com a TS_AUTHKEY do .env
              │     Anuncia a subnet local para sua tailnet (Subnet Router)
              │     Habilita Tailscale SSH no dispositivo
              │     Status: ONLINE em ~30-45 segundos
              │
              ├─ [sentinela-wyse] ← só sobe após tailscale estar healthy
              │     Executa arp-scan --localnet automaticamente
              │     Salva resultado em results/arp_scan_TIMESTAMP.txt
              │     Fica disponível para comandos via docker exec
              │
              ├─ [dashboard]   → http://<tailscale-ip>:8080
              ├─ [portainer]   → https://<tailscale-ip>:9443
              └─ [watchtower]  → atualiza imagens remotas (4h diárias)
```

**Tempo total do cabo plugado até você ter acesso:** ~60 segundos.

---

## O papel do Tailscale Subnet Router

Esta é a peça central do projeto. O container Tailscale não é apenas uma VPN de ponto a ponto — ele opera como **Subnet Router**, o que significa que anuncia para toda a sua tailnet:

> *"Quem quiser chegar em 192.168.1.0/24, passa por mim."*

O resultado prático é que **sua máquina pessoal enxerga todos os IPs da rede alvo como se estivesse plugada fisicamente nela**, sem precisar de qualquer configuração adicional de VPN ou proxy.

```
Seu notebook (casa / hotel / qualquer lugar)
    │
    │  Tailscale (WireGuard criptografado)
    │
    ▼
[sentinela-wyse] na rede do alvo
    │
    │  Subnet Router — IP forwarding nativo
    │
    ├─ 192.168.1.1    roteador do alvo     (acesso direto)
    ├─ 192.168.1.10   servidor Windows     (acesso direto)
    ├─ 192.168.1.50   NAS                  (acesso direto)
    └─ 192.168.1.99   câmera IP            (acesso direto)
```

Você abre `192.168.1.1` no seu browser — cai no painel do roteador do alvo.
Você usa `nmap 192.168.1.10` no seu terminal — varre o servidor Windows do alvo.

---

## O que você descobre da rede

### Automaticamente, no primeiro boot

O container Kali executa `arp-scan --localnet` assim que sobe. O ARP opera na **camada 2 (enlace)** — é mais confiável que ping porque dispositivos com firewall que bloqueiam ICMP ainda respondem ARP.

Resultado salvo em `results/arp_scan_TIMESTAMP.txt`:

```
192.168.1.1    aa:bb:cc:dd:ee:ff    Netgear
192.168.1.10   11:22:33:44:55:66    Dell Inc.
192.168.1.50   77:88:99:aa:bb:cc    Synology Incorporated
192.168.1.99   de:ad:be:ef:00:01    Hikvision Digital Technology
```

Três informações por host: **IP**, **MAC address** e **fabricante** (identificado pela OUI do MAC).

### Sob demanda — o que você executa manualmente

| Ferramenta | O que descobre |
|-----------|---------------|
| `nmap -sV 192.168.1.0/24` | Portas abertas + versão de cada serviço |
| `nmap -O 192.168.1.10` | Sistema operacional estimado |
| `nmap -sU --top-ports 100` | Serviços UDP (DNS, SNMP, DHCP...) |
| `tshark -i eth0` | Tráfego da rede em tempo real |
| `tcpdump -w captura.pcap` | Captura de pacotes para análise posterior |
| `masscan -p1-65535 192.168.1.0/24` | Todas as portas em alta velocidade |
| `netdiscover -p` | Descoberta passiva — zero pacotes enviados |

---

## O que você tem acesso remotamente

| O quê | Como acessar | Descrição |
|-------|-------------|-----------|
| **Shell no host** | `ssh root@sentinela-wyse` | Debian 12 completo — gerencia tudo |
| **Shell Kali** | `docker exec -it sentinela-wyse bash` | Todas as ferramentas de pentest |
| **Rede inteira do alvo** | Qualquer IP diretamente | Via Subnet Router — nativo, sem proxy |
| **Dashboard** | `http://sentinela-wyse:8080` | Resultados de varreduras no browser |
| **Portainer** | `https://sentinela-wyse:9443` | Gerencia containers pelo browser |
| **Coleta de arquivos** | `scp root@sentinela-wyse:/opt/sentinela-wyse/results/ ./` | Baixa todos os resultados |

Todos os acessos de gerenciamento passam **exclusivamente pelo Tailscale** — o kill switch garante que nenhuma dessas portas fica exposta na rede do alvo.

---

## O que o kill switch protege

Sem o kill switch, ao plugar o Wyse em uma rede corporativa, o Dashboard (porta 8080) e o Portainer (porta 9443) ficariam visíveis para qualquer máquina daquela rede — expondo que há um implante.

Com o kill switch:

```
Máquina na rede alvo tenta acessar 192.168.x.x:8080  →  DROP (nftables)
Máquina na rede alvo tenta SSH em 192.168.x.x:22     →  DROP (nftables)

Você (via Tailscale) acessa sentinela-wyse:8080       →  ACEITO (tailscale0)
Você (via Tailscale) acessa sentinela-wyse:9443       →  ACEITO (tailscale0)
```

O dispositivo é invisível para a rede local além do tráfego de rede normal.

---

## O que não fazemos (por padrão)

O Sentinela é uma **plataforma de observação e acesso**, não um agente ofensivo autônomo. As ferramentas estão disponíveis, mas nada é executado automaticamente além do ARP scan inicial.

| Não automatizado | Motivo |
|-----------------|--------|
| Exploração de vulnerabilidades | Requer decisão humana — escopo do engajamento |
| Captura contínua de pacotes | Consome armazenamento — ativado sob demanda |
| Movimentação lateral | Fora do escopo de observação |
| Ataques ativos | Exige autorização explícita e separada |

---

## Resumo em uma frase

> Você conecta o cabo. Em ~60 segundos o dispositivo está online na sua tailnet, a rede alvo está mapeada, e você acessa qualquer IP dela de onde estiver — sem VPN adicional, sem configuração manual, sem tocar no equipamento de novo.
