# ============================================================
# Sentinela-Wyse — Makefile
# Uso: make <alvo>  (execute no diretório raiz do projeto)
# ============================================================
.PHONY: help up down restart logs logs-wyse status build update \
        scan shell export report ks-on ks-off install clean

COMPOSE     := docker compose
CONTAINER   := sentinela-wyse
DASH_URL    := http://localhost:8080
REPORT_DIR  := reports

# Cor cyan para highlights
CYAN  := \033[36m
RESET := \033[0m

help:  ## Exibe esta ajuda
	@printf "\nSentinela-Wyse — comandos disponíveis:\n\n"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  $(CYAN)%-14s$(RESET) %s\n", $$1, $$2}'
	@echo ""

# ── Stack ────────────────────────────────────────────────────
up:  ## Inicia a stack completa via sentinela-start.sh
	@bash scripts/sentinela-start.sh

down:  ## Para todos os containers
	$(COMPOSE) down

restart:  ## Reinicia todos os containers
	$(COMPOSE) restart

status:  ## Estado dos containers e recursos
	@$(COMPOSE) ps
	@echo ""
	@docker stats --no-stream --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}" \
		sentinela-wyse sentinela-dashboard sentinela-tailscale 2>/dev/null || true

build:  ## Reconstrói imagens locais (wyse + dashboard)
	$(COMPOSE) build --pull

update:  ## Atualiza imagens remotas (tailscale, portainer) + reinicia
	$(COMPOSE) pull
	$(COMPOSE) up -d

# ── Logs ─────────────────────────────────────────────────────
logs:  ## Logs em tempo real (todos os serviços)
	$(COMPOSE) logs -f

logs-wyse:  ## Logs do container de auditoria
	$(COMPOSE) logs -f sentinela

# ── Operações de campo ────────────────────────────────────────
scan:  ## Executa ARP scan manual + nmap cascade agora
	@TS=$$(date +%Y%m%d_%H%M%S); \
	docker exec $(CONTAINER) bash -c " \
	  IFACE=\$$(ip route show default 2>/dev/null | awk '/default/{print \$$5}' | head -1); \
	  ARP=/opt/sentinela/results/arp_scan_$${TS}_manual.txt; \
	  NMAP=/opt/sentinela/results/nmap_scan_$${TS}_manual.xml; \
	  { echo '=== Sentinela-Wyse ARP Scan ==='; echo \"Data/hora : \$$(date)\"; \
	    echo \"Interface : \$${IFACE:-auto}\"; echo '---'; \
	    arp-scan --localnet \$${IFACE:+--interface=\$$IFACE} --retry=2 --timeout=300 2>&1 || true; \
	  } | tee \$$ARP; \
	  TMP=\$$(mktemp); \
	  grep -Eo '^[0-9]{1,3}(\.[0-9]{1,3}){3}' \$$ARP | sort -u > \$$TMP; \
	  [[ -s \$$TMP ]] && nmap -sV --open -T4 -iL \$$TMP -oX \$$NMAP >> /opt/sentinela/results/sentinela.log 2>&1 & \
	  rm -f \$$TMP"

shell:  ## Shell bash interativo no container de auditoria
	docker exec -it $(CONTAINER) bash

nmap:  ## nmap rápido na rede local (scan na mão)
	docker exec -it $(CONTAINER) nmap -sV --open -T4 --localnet

export:  ## Exporta CSV de hosts descobertos (salva em reports/)
	@mkdir -p $(REPORT_DIR)
	@FNAME="$(REPORT_DIR)/hosts-$$(date +%Y%m%d_%H%M%S).csv"; \
	curl -sf $(DASH_URL)/api/export/csv -o "$$FNAME" \
		&& echo "Exportado: $$FNAME" \
		|| echo "Erro: dashboard disponível em $(DASH_URL)?"

report:  ## Gera relatório HTML de engajamento (requer Python 3)
	@mkdir -p $(REPORT_DIR)
	@python3 scripts/generate-report.py \
		--results ./results \
		--output "$(REPORT_DIR)/report-$$(date +%Y%m%d_%H%M%S).html"

report-client:  ## Gera relatório com título customizado: make report-client TITLE="Empresa X"
	@mkdir -p $(REPORT_DIR)
	@python3 scripts/generate-report.py \
		--results ./results \
		--title "$(TITLE)" \
		--output "$(REPORT_DIR)/report-$$(date +%Y%m%d_%H%M%S).html"

# ── Kill switch ───────────────────────────────────────────────
ks-on:  ## Ativa o kill switch nftables
	@bash scripts/killswitch-enable.sh && echo "Kill switch ATIVO."

ks-off:  ## Desativa o kill switch nftables
	@bash scripts/killswitch-disable.sh && echo "Kill switch DESATIVADO."

# ── Instalação ────────────────────────────────────────────────
install:  ## Instala e habilita os services systemd no boot
	@cp scripts/systemd/sentinela-killswitch.service /etc/systemd/system/
	@cp scripts/systemd/sentinela-wyse.service /etc/systemd/system/
	@sed -i "s|/opt/sentinela-wyse|$$(pwd)|g" /etc/systemd/system/sentinela-*.service
	@systemctl daemon-reload
	@systemctl enable sentinela-killswitch.service sentinela-wyse.service
	@echo "Services instalados e habilitados no boot."

# ── Limpeza ───────────────────────────────────────────────────
clean:  ## Remove resultados de scan e logs (CUIDADO: irreversível)
	@read -p "Apagar todos os arquivos em results/? [s/N] " ans; \
	[ "$$ans" = "s" ] && rm -f results/arp_scan_*.txt results/nmap_scan_*.xml results/sentinela.log \
		&& echo "Limpo." || echo "Cancelado."
