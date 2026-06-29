import os
import re
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template

app = Flask(__name__)
RESULTS_DIR = Path(os.environ.get("RESULTS_DIR", "/results"))


def _parse_scan_file(path: Path) -> dict:
    """Parse an arp-scan result file produced by entrypoint.sh."""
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

        # Linhas de host: "192.168.1.1\taa:bb:cc:dd:ee:ff\tVendor"
        m = re.match(
            r"^(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F:]{17})\s*(.*)", line
        )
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


def tailscale_ip() -> str:
    # Lido do .env via docker-compose (TAILSCALE_IP).
    # Defina após o primeiro boot: docker exec sentinela-tailscale tailscale ip -4
    return os.environ.get("TAILSCALE_IP", "—").strip() or "—"


@app.route("/")
def index():
    scans = load_scans()
    latest = scans[0] if scans else None

    seen: dict = {}
    for s in scans:
        for h in s["hosts"]:
            seen.setdefault(h["ip"], h)
    all_hosts = sorted(seen.values(), key=lambda x: list(map(int, x["ip"].split("."))))

    return render_template(
        "index.html",
        scans=scans,
        latest=latest,
        all_hosts=all_hosts,
        ts_ip=tailscale_ip(),
        now=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )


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


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, debug=False)
