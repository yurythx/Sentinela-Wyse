import csv
import io
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import docker as docker_sdk
from flask import Flask, jsonify, render_template, Response

app = Flask(__name__)
RESULTS_DIR = Path(os.environ.get("RESULTS_DIR", "/results"))
SENTINELA_CONTAINER = "sentinela-wyse"

# Script executado via docker exec (scan manual).
# String regular (não f-string) — bash interpreta $, ${}, $() literalmente.
_SCAN_SCRIPT = """
IFACE=$(ip route show default 2>/dev/null | awk '/default/{print $5}' | grep -Ev '^(lo|docker|br-|veth)' | head -1)
TS=$(date +%Y%m%d_%H%M%S)
LOG="/opt/sentinela/results/sentinela.log"
ARP_OUT="/opt/sentinela/results/arp_scan_${TS}.txt"
NMAP_OUT="/opt/sentinela/results/nmap_scan_${TS}.xml"

{
  echo "=== Sentinela-Wyse ARP Scan ==="
  echo "Data/hora : $(date)"
  echo "Interface : ${IFACE:-auto}"
  echo "Host      : $(hostname)"
  echo "IP local  : $(ip addr show ${IFACE:-lo} 2>/dev/null | awk '/inet /{print $2}' | head -1 || echo N/A)"
  echo "---"
  arp-scan --localnet ${IFACE:+--interface=${IFACE}} --retry=2 --timeout=300 2>&1 || true
} > "${ARP_OUT}"

TMP_IPS=$(mktemp /tmp/sentinela-ips-XXXXXX.txt)
grep -Eo '^[0-9]{1,3}(\\.[0-9]{1,3}){3}' "${ARP_OUT}" | sort -u > "${TMP_IPS}" 2>/dev/null || true
if [[ -s "${TMP_IPS}" ]]; then
    nmap -sV --open -T4 -iL "${TMP_IPS}" -oX "${NMAP_OUT}" >> "${LOG}" 2>&1 \
        && echo "[$(date '+%Y-%m-%d %H:%M:%S')] [INFO] nmap concluído → ${NMAP_OUT}" >> "${LOG}" || true &
fi
rm -f "${TMP_IPS}"
echo "${ARP_OUT}"
"""


# ── Parsing — ARP ────────────────────────────────────────────────────────────

def _parse_scan_file(path: Path) -> dict:
    hosts = []
    meta = {"timestamp": "—", "interface": "—", "local_ip": "—", "host": "—"}
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return {"file": path.name, "meta": meta, "hosts": hosts}

    for line in text.splitlines():
        for key, pattern in (
            ("timestamp", r"^Data/hora\s*:\s*(.+)"),
            ("interface", r"^Interface\s*:\s*(.+)"),
            ("local_ip",  r"^IP local\s*:\s*(.+)"),
            ("host",      r"^Host\s*:\s*(.+)"),
        ):
            m = re.match(pattern, line)
            if m:
                meta[key] = m.group(1).strip()

        m = re.match(r"^(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F:]{17})\s*(.*)", line)
        if m:
            hosts.append({
                "ip":     m.group(1),
                "mac":    m.group(2),
                "vendor": m.group(3).strip() or "—",
            })

    return {"file": path.name, "meta": meta, "hosts": hosts}


def load_scans() -> list:
    if not RESULTS_DIR.exists():
        return []
    return [
        _parse_scan_file(f)
        for f in sorted(RESULTS_DIR.glob("arp_scan_*.txt"), reverse=True)
    ]


# ── Parsing — nmap XML ────────────────────────────────────────────────────────

def _parse_nmap_file(path: Path) -> dict:
    """Retorna {ip: [{port, protocol, service, version}]}"""
    hosts: dict = {}
    try:
        tree = ET.parse(path)
        root = tree.getroot()
        for host in root.findall("host"):
            addr = host.find('address[@addrtype="ipv4"]')
            if addr is None:
                continue
            ip = addr.get("addr", "")
            ports = []
            for port in host.findall(".//port"):
                state = port.find("state")
                if state is None or state.get("state") != "open":
                    continue
                svc = port.find("service")
                version = ""
                if svc is not None:
                    parts = [svc.get("product", ""), svc.get("version", ""), svc.get("extrainfo", "")]
                    version = " ".join(p for p in parts if p).strip()
                ports.append({
                    "port":     port.get("portid", "?"),
                    "protocol": port.get("protocol", "tcp"),
                    "service":  svc.get("name", "—") if svc is not None else "—",
                    "version":  version or "—",
                })
            if ip and ports:
                hosts[ip] = ports
    except Exception:
        pass
    return hosts


def load_latest_nmap() -> dict:
    """Retorna os dados do nmap mais recente: {ip: [ports]}"""
    if not RESULTS_DIR.exists():
        return {}
    for f in sorted(RESULTS_DIR.glob("nmap_scan_*.xml"), reverse=True):
        result = _parse_nmap_file(f)
        if result:
            return result
    return {}


# ── Docker helpers ────────────────────────────────────────────────────────────

def _docker_client():
    return docker_sdk.from_env()


def get_container_status() -> dict:
    targets = [
        "sentinela-tailscale",
        "sentinela-wyse",
        "sentinela-dashboard",
        "sentinela-portainer",
        "sentinela-watchtower",
    ]
    try:
        client = _docker_client()
        all_containers = {c.name: c.status for c in client.containers.list(all=True)}
        return {name: all_containers.get(name, "absent") for name in targets}
    except Exception:
        return {name: "unknown" for name in targets}


# ── Views ─────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    scans    = load_scans()
    latest   = scans[0] if scans else None
    previous = scans[1] if len(scans) > 1 else None

    seen: dict = {}
    for s in scans:
        for h in s["hosts"]:
            seen.setdefault(h["ip"], h)
    all_hosts = sorted(seen.values(), key=lambda x: list(map(int, x["ip"].split("."))))

    new_hosts: list = []
    if latest and previous:
        prev_ips = {h["ip"] for h in previous["hosts"]}
        new_hosts = [h for h in latest["hosts"] if h["ip"] not in prev_ips]

    nmap_data  = load_latest_nmap()
    ts_ip      = os.environ.get("TAILSCALE_IP", "").strip() or "—"
    containers = get_container_status()

    return render_template(
        "index.html",
        scans=scans,
        latest=latest,
        all_hosts=all_hosts,
        new_hosts=new_hosts,
        nmap_data=nmap_data,
        ts_ip=ts_ip,
        containers=containers,
        now=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )


# ── API ───────────────────────────────────────────────────────────────────────

@app.route("/api/scans")
def api_scans():
    return jsonify(load_scans())


@app.route("/api/hosts")
def api_hosts():
    scans = load_scans()
    seen: dict = {}
    for s in scans:
        for h in s["hosts"]:
            seen.setdefault(h["ip"], h)
    return jsonify(
        sorted(seen.values(), key=lambda x: list(map(int, x["ip"].split("."))))
    )


@app.route("/api/host/<ip>")
def api_host_history(ip: str):
    """Histórico de aparições de um IP em todas as varreduras."""
    history = []
    for scan in load_scans():
        for h in scan["hosts"]:
            if h["ip"] == ip:
                history.append({
                    **h,
                    "scan":      scan["file"],
                    "timestamp": scan["meta"]["timestamp"],
                })
    return jsonify(history)


@app.route("/api/nmap/<ip>")
def api_nmap_ip(ip: str):
    """Portas abertas do nmap mais recente para um IP."""
    return jsonify(load_latest_nmap().get(ip, []))


@app.route("/api/status")
def api_status():
    return jsonify(get_container_status())


@app.route("/api/scan", methods=["POST"])
def api_trigger_scan():
    """Executa arp-scan + nmap no container sentinela-wyse."""
    try:
        client    = _docker_client()
        container = client.containers.get(SENTINELA_CONTAINER)
        exit_code, output = container.exec_run(
            ["bash", "-c", _SCAN_SCRIPT],
            user="root",
        )
        raw      = (output or b"").decode(errors="replace").strip()
        filename = raw.splitlines()[-1] if raw else "?"
        if exit_code not in (0, None):
            return jsonify({"ok": False, "error": f"exit {exit_code}: {raw}"}), 500
        return jsonify({"ok": True, "file": filename.split("/")[-1]})
    except docker_sdk.errors.NotFound:
        return jsonify({"ok": False, "error": "Container sentinela-wyse não encontrado"}), 404
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/api/export/csv")
def api_export_csv():
    """Download CSV com todos os hosts únicos + portas abertas do nmap."""
    scans = load_scans()
    seen: dict = {}
    for s in scans:
        for h in s["hosts"]:
            seen.setdefault(h["ip"], h)

    nmap_data = load_latest_nmap()
    hosts = sorted(seen.values(), key=lambda x: list(map(int, x["ip"].split("."))))

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ip", "mac", "vendor", "portas_abertas", "servicos"])
    for h in hosts:
        ports = nmap_data.get(h["ip"], [])
        port_str   = ", ".join(f"{p['port']}/{p['protocol']}" for p in ports)
        service_str = ", ".join(f"{p['port']}/{p['service']}" for p in ports)
        writer.writerow([h["ip"], h["mac"], h["vendor"], port_str, service_str])

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=sentinela-hosts-{ts}.csv"},
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, debug=False)
