# LUKS — Criptografia de Storage Headless

> **Leia com atenção antes de executar.** Um erro no processo de LUKS em uma máquina headless pode resultar em bloqueio permanente sem possibilidade de recuperação remota.

---

## Estratégia recomendada

Não criptografe a partição raiz (onde o OS e o Docker estão instalados) em um ambiente headless — você precisaria de um servidor de unlock remoto (dropbear + initramfs) para desbloquear no boot, o que aumenta a complexidade de forma desproporcional.

**Abordagem segura:** criptografe apenas o volume de dados (`/opt/sentinela-wyse/results`), usando uma partição separada ou um arquivo de container LUKS, com unlock automático via keyfile armazenado no eMMC protegido.

---

## Opção A — Arquivo container LUKS (sem reparticionar)

Ideal para o Wyse 3040 com eMMC pequeno. Cria um arquivo de imagem criptografado para os resultados.

```bash
# 1. Cria o arquivo container (500 MB — ajuste conforme necessário)
dd if=/dev/zero of=/opt/sentinela-wyse/vault.img bs=1M count=500 status=progress

# 2. Formata com LUKS2
cryptsetup luksFormat --type luks2 /opt/sentinela-wyse/vault.img
# (informe a passphrase — será substituída por keyfile no passo 4)

# 3. Abre o container
cryptsetup open /opt/sentinela-wyse/vault.img sentinela-vault

# 4. Formata e monta
mkfs.ext4 /dev/mapper/sentinela-vault
mount /dev/mapper/sentinela-vault /opt/sentinela-wyse/results
```

### Unlock automático via keyfile (headless)

```bash
# 5. Gera keyfile com alta entropia
dd if=/dev/urandom bs=512 count=4 of=/etc/sentinela/luks.key
chmod 400 /etc/sentinela/luks.key

# 6. Adiciona o keyfile ao slot LUKS (mantém passphrase no slot 0 como backup)
cryptsetup luksAddKey /opt/sentinela-wyse/vault.img /etc/sentinela/luks.key

# 7. Testa abertura via keyfile
cryptsetup open --key-file /etc/sentinela/luks.key \
    /opt/sentinela-wyse/vault.img sentinela-vault-test
cryptsetup close sentinela-vault-test
```

### Automação via systemd

```bash
# /etc/systemd/system/sentinela-vault.service
cat > /etc/systemd/system/sentinela-vault.service <<'EOF'
[Unit]
Description=Sentinela-Wyse LUKS Vault
Before=sentinela-wyse.service
After=local-fs.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/sh -c 'cryptsetup open --key-file /etc/sentinela/luks.key /opt/sentinela-wyse/vault.img sentinela-vault && mount /dev/mapper/sentinela-vault /opt/sentinela-wyse/results'
ExecStop=/bin/sh -c 'umount /opt/sentinela-wyse/results; cryptsetup close sentinela-vault'

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now sentinela-vault
```

---

## Opção B — Partição dedicada no USB externo

Para maior capacidade ou isolamento físico (retire o USB e os dados somem).

```bash
# Partição: /dev/sdb1 (USB externo)
cryptsetup luksFormat --type luks2 /dev/sdb1
cryptsetup luksAddKey /dev/sdb1 /etc/sentinela/luks.key

# /etc/crypttab
echo "sentinela-data UUID=$(blkid -s UUID -o value /dev/sdb1) /etc/sentinela/luks.key luks,nofail" \
    >> /etc/crypttab

# /etc/fstab
echo "/dev/mapper/sentinela-data /opt/sentinela-wyse/results ext4 defaults,nofail 0 2" \
    >> /etc/fstab
```

---

## Proteção do keyfile

O keyfile está no eMMC raiz (não criptografado). A segurança depende de:
- `chmod 400 /etc/sentinela/luks.key` — somente root lê
- `chown root:root /etc/sentinela/luks.key`
- Acesso físico ao eMMC = acesso ao keyfile. Para cenários de captura física, o keyfile deve estar em hardware separado (YubiKey, TPM) — fora do escopo desta versão.

## Backup do keyfile (obrigatório)

```bash
# Copia para uma máquina remota via Tailscale (NUNCA para a nuvem sem criptografia adicional)
scp /etc/sentinela/luks.key operador@100.x.x.x:/backup/sentinela-wyse.key

# Ou imprime o conteúdo para papel e guarda em cofre físico
xxd /etc/sentinela/luks.key
```

> **Perda do keyfile + esquecimento da passphrase = perda permanente dos dados.**
