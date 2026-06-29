import csv
import io
import os
import re
from datetime import datetime
from pathlib import Path

import docker as docker_sdk
from flask import Flask, jsonify, render_template, Response

app = Flask(__name__)
RESULTS_DIR = Path(os.environ.get("RESULTS_DIR", "/results"))
SENTINELA_CONTAINER = "sentinela-wyse"

# Script executado via docker exec para scan manual.
# String comum (não f-string) — $ e ${} são passados literalmente ao bash.
_SCAN_SCRIPT = """
IFACE=$(ip route show default 2>/dev/null | awk '/default/{print $5}' | grep -Ev '^(lo|docker|br-|veth)' | head -1)
TS=$(date +%Y%m%d_%H%M%S)
OUTFILE="/opt/sentinela/results/arp_scan_${TS}.txt"
{
  echo "=== Sentinela-Wyse ARP Scan ==="
  echo "Data/hora : $(date)"
  echo "Interface : ${IFACE:-auto}"
  echo "Host      : $(hostname)"
  echo "IP local  : $(ip addr show ${IFACE:-lo} 2>/dev/null | awk '/inet /{print $2}' | head -1 || echo N/A)"
  echo "---"
  arp-scan --localnet ${IFACE:+--interface=${IFACE}} --retry=2 --timeout=300 2>&1 || true
} > "${OUTFILE}"
echo "${OUTFILE}"
"""


# ── Parsing ───────────────────────────────────────────────────────────────────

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
    scans      = load_scans()
    latest     = scans[0] if scans else None
    previous   = scans[1] if len(scans) > 1 else None

    # Hosts únicos (agrega todos os scans)
    seen: dict = {}
    for s in scans:
        for h in s["hosts"]:
            seen.setdefault(h["ip"], h)
    all_hosts = sorted(seen.values(), key=lambda x: list(map(int, x["ip"].split("."))))

    # Diff: hosts que aparecem no scan mais recente mas não no anterior
    new_hosts: list = []
    if latest and previous:
        prev_ips = {h["ip"] for h in previous["hosts"]}
        new_hosts = [h for h in latest["hosts"] if h["ip"] not in prev_ips]

    ts_ip      = os.environ.get("TAILSCALE_IP", "").strip() or "—"
    containers = get_container_status()

    return render_template(
        "index.html",
        scans=scans,
        latest=latest,
        all_hosts=all_hosts,
        new_hosts=new_hosts,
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
    """Retorna em quais varreduras um IP apareceu."""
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


@app.route("/api/status")
def api_status():
    return jsonify(get_container_status())


@app.route("/api/scan", methods=["POST"])
def api_trigger_scan():
    """Executa arp-scan no container sentinela-wyse e salva em results/."""
    try:
        client    = _docker_client()
        container = client.containers.get(SENTINELA_CONTAINER)
        exit_code, output = container.exec_run(
            ["bash", "-c", _SCAN_SCRIPT],
            user="root",
        )
        raw = (output or b"").decode(errors="replace").strip()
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
    """Download CSV com todos os hosts únicos descobertos."""
    scans = load_scans()
    seen: dict = {}
    for s in scans:
        for h in s["hosts"]:
            seen.setdefault(h["ip"], h)

    hosts = sorted(seen.values(), key=lambda x: list(map(int, x["ip"].split("."))))

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["ip", "mac", "vendor"])
    writer.writeheader()
    writer.writerows(hosts)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=sentinela-hosts-{ts}.csv"},
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, debug=False)
