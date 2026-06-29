# ============================================================
# Sentinela-Wyse — Nó Tático de Auditoria
# Base: Kali Linux rolling (headless)
# Alvo: Dell Wyse 3040 / Debian 12
# ============================================================
FROM kalilinux/kali-rolling:latest

LABEL org.opencontainers.image.title="sentinela-wyse"
LABEL org.opencontainers.image.description="Nó tático de auditoria portátil — Dell Wyse 3040"
LABEL org.opencontainers.image.authors="yurythx@gmail.com"

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=America/Sao_Paulo \
    LANG=C.UTF-8

# Instala ferramentas de rede e auditoria
RUN apt-get update && apt-get install -y --no-install-recommends \
        nmap \
        netdiscover \
        tshark \
        arp-scan \
        net-tools \
        iproute2 \
        iputils-ping \
        tcpdump \
        curl \
        wget \
        dnsutils \
        whois \
        masscan \
        fping \
        procps \
        cron \
        tzdata \
    && ln -snf /usr/share/zoneinfo/${TZ} /etc/localtime \
    && echo "${TZ}" > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/sentinela

COPY container/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

VOLUME ["/opt/sentinela/results"]

ENTRYPOINT ["/entrypoint.sh"]
