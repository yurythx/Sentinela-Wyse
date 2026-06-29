# Guia de Instalação — Sentinela-Wyse

> Antes de instalar, leia [Como Funciona](como-funciona.md) para entender o fluxo completo do projeto.

## Pré-requisitos de Hardware

| Componente | Dell Wyse 3040 |
|-----------|----------------|
| CPU | Intel Atom x5-Z8350 (4 cores, 1.44 GHz) |
| RAM | 2 GB LPDDR3 |
| Storage | 8 GB eMMC (recomendado: USB stick 16 GB+) |
| Rede | 1x Ethernet Realtek RTL8168 |
| USB | 2x USB 2.0, 1x USB 3.0 |

> **Abordagem all-in-Docker:** o único pacote a instalar no host é o Docker.
> O Tailscale roda como container — nenhum `tailscaled` no host.

---

## 1. Instalação do Debian 12 (Headless)

### 1.1 Criação do USB de instalação

```bash
# No Linux/macOS
sudo dd if=debian-12-amd64-netinst.iso of=/dev/sdX bs=4M status=progress oflag=sync

# No Windows: use Rufus ou Balena Etcher
```

### 1.2 Configurações durante a instalação

- **Particionamento:** use todo o disco (eMMC ou USB)
- **Pacotes:** selecione apenas `SSH server` e `standard system utilities`
- **Hostname sugerido:** `sentinela-wyse`

> Ambiente totalmente **headless** — não instale ambiente gráfico.

---

## 2. Configuração inicial do Debian 12

```bash
ssh root@<IP-do-wyse>

apt update && apt upgrade -y

apt install -y \
    curl \
    ca-certificates \
    gnupg \
    ipcalc \
    git \
    iproute2 \
    net-tools
```

---

## 3. Instalação do Docker

```bash
# Remove versões antigas
for pkg in docker.io docker-doc docker-compose podman-docker containerd runc; do
    apt-get remove -y "$pkg" 2>/dev/null || true
done

# Adiciona repositório oficial
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg \
    -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc

echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
  https://download.docker.com/linux/debian \
  $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | tee /etc/apt/sources.list.d/docker.list

apt update
apt install -y docker-ce docker-ce-cli containerd.io \
               docker-buildx-plugin docker-compose-plugin

# Verifica
docker --version
docker compose version

# Habilita na inicialização
systemctl enable --now docker
```

> O host precisa ter o módulo `tun` carregado (já presente no kernel do Debian 12 padrão):
> ```bash
> modprobe tun
> echo "tun" >> /etc/modules
> ```

---

## 4. Obtenção da Auth Key do Tailscale

O Tailscale é gerenciado como container — não há instalação de pacote no host.

1. Acesse [https://login.tailscale.com/admin/settings/keys](https://login.tailscale.com/admin/settings/keys)
2. Clique em **Generate auth key**
3. Marque **Reusable** e **Pre-approved** (Devices → Auto-approve)
4. Copie a chave (formato: `tskey-auth-...`)

### 4.1 Aprovação de Subnet Router no Tailscale Admin

Após o primeiro boot do container, acesse o Admin Console e aprove as rotas:

1. [https://login.tailscale.com/admin/machines](https://login.tailscale.com/admin/machines)
2. Encontre o dispositivo `sentinela-wyse`
3. Clique em `...` → **Edit route settings**
4. Aprove a subnet anunciada

---

## 5. Instalação do Sentinela-Wyse

```bash
git clone https://github.com/yurythx/sentinela-wyse.git /opt/sentinela-wyse
cd /opt/sentinela-wyse

# Configura variáveis de ambiente
cp .env.example .env
nano .env
```

Valores obrigatórios no `.env`:

```dotenv
TS_AUTHKEY=tskey-auth-XXXXX   # Auth key gerada no passo 4
TS_HOSTNAME=sentinela-wyse    # Nome na tailnet
TAILSCALE_ROUTES=             # Deixar vazio para detecção automática
```

```bash
chmod +x scripts/*.sh
mkdir -p results
```

---

## 6. Configuração do Systemd

```bash
cp /opt/sentinela-wyse/scripts/systemd/sentinela-wyse.service \
   /etc/systemd/system/

systemctl daemon-reload
systemctl enable --now sentinela-wyse

# Acompanha logs em tempo real
journalctl -fu sentinela-wyse
```

---

## 7. Verificação do Ambiente

```bash
# Status do serviço systemd
systemctl status sentinela-wyse

# Ambos os containers rodando?
docker ps

# Tailscale online e autenticado?
docker exec sentinela-tailscale tailscale status

# IP Tailscale do dispositivo
docker exec sentinela-tailscale tailscale ip

# Logs do container Tailscale
docker logs sentinela-tailscale

# Logs do container de auditoria
docker logs sentinela-wyse

# Resultados das varreduras ARP
ls -lah /opt/sentinela-wyse/results/
cat /opt/sentinela-wyse/results/arp_scan_*.txt
```

---

## 8. Acesso Remoto via Tailscale

```bash
# SSH direto via Tailscale SSH (habilitado pelo --ssh no TS_EXTRA_ARGS)
ssh root@sentinela-wyse

# Ou pelo IP Tailscale
ssh root@<tailscale-ip>

# Shell no container de auditoria
ssh root@sentinela-wyse -t "docker exec -it sentinela-wyse bash"

# Execução remota de ferramenta
ssh root@sentinela-wyse "docker exec sentinela-wyse nmap -sn 192.168.1.0/24"
```

---

## 9. Solução de Problemas

| Sintoma | Causa provável | Solução |
|---------|---------------|---------|
| `tailscale-state` vazio após reboot | Volume Docker não montou | `docker volume inspect sentinela-tailscale-state` |
| Container Tailscale reiniciando | `TS_AUTHKEY` inválida ou expirada | Gere nova auth key e atualize o `.env` |
| `arp-scan: permission denied` | Container sem `privileged` | Verifique `docker-compose.yml` |
| Sentinela não sobe | Tailscale não passou no healthcheck | `docker logs sentinela-tailscale` |
| Subnet não aprovada | Falta aprovação manual | Acesse o Tailscale Admin Console |
| `/dev/net/tun` não existe | Módulo `tun` não carregado | `modprobe tun && echo tun >> /etc/modules` |
