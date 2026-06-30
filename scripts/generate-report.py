#!/usr/bin/env python3
"""
Sentinela-Wyse — Gerador de Relatório HTML de Auditoria de Rede

Lê results/arp_scan_*.txt e results/nmap_scan_*.xml e gera um
relatório HTML auto-contido pronto para entrega ao cliente.

Uso:
    python3 scripts/generate-report.py
    python3 scripts/generate-report.py --title "Empresa XYZ" --output relatorio.html
    python3 scripts/generate-report.py --results /opt/sentinela/results/
"""
import argparse
import html as _html
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime
from pathlib import Path


# ── Parsers ──────────────────────────────────────────────────────────────────

def parse_arp_file(path: Path) -> dict:
    meta = {"timestamp": "—", "interface": "—", "local_ip": "—", "host": "—"}
    hosts = []
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return {"file": path.name, "ts": "", "meta": meta, "hosts": hosts}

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

    ts_match = re.search(r"(\d{8}_\d{6})", path.stem)
    return {"file": path.name, "ts": ts_match.group(1) if ts_match else "", "meta": meta, "hosts": hosts}


def parse_nmap_xml(path: Path) -> dict:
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
    except Exception as e:
        print(f"[WARN] {path.name}: {e}", file=sys.stderr)
    return hosts


def load_all(results_dir: Path):
    scans = sorted(
        [parse_arp_file(f) for f in results_dir.glob("arp_scan_*.txt")],
        key=lambda s: s["ts"],
    )
    nmap_map: dict = {}
    for f in results_dir.glob("nmap_scan_*.xml"):
        m = re.search(r"(\d{8}_\d{6})", f.stem)
        if m:
            nmap_map[m.group(1)] = parse_nmap_xml(f)
    return scans, nmap_map


def build_host_db(scans, nmap_map):
    """Agrega scans em uma base de hosts com first_seen/last_seen."""
    db: dict = {}
    for scan in scans:
        ts  = scan["meta"]["timestamp"]
        nmp = nmap_map.get(scan["ts"], {})
        for h in scan["hosts"]:
            ip = h["ip"]
            if ip not in db:
                db[ip] = {**h, "first_seen": ts, "last_seen": ts, "scan_count": 0, "ports": []}
            db[ip]["last_seen"]  = ts
            db[ip]["scan_count"] += 1
            if not db[ip]["ports"] and ip in nmp:
                db[ip]["ports"] = nmp[ip]

    # Segunda passagem: preenche portas do nmap mais recente para hosts sem dados
    for nmp in reversed(list(nmap_map.values())):
        for ip, ports in nmp.items():
            if ip in db and not db[ip]["ports"]:
                db[ip]["ports"] = ports

    # Resumo de serviços: {serviço: set(ips)}
    services: dict = defaultdict(set)
    for h in db.values():
        for p in h["ports"]:
            services[p["service"]].add(h["ip"])
    services_summary = dict(sorted(services.items(), key=lambda x: -len(x[1])))

    return db, services_summary


# ── HTML helpers ─────────────────────────────────────────────────────────────

def e(text: str) -> str:
    return _html.escape(str(text))


def sort_key_ip(ip: str):
    try:
        return list(map(int, ip.split(".")))
    except Exception:
        return [0, 0, 0, 0]


# ── Report HTML ──────────────────────────────────────────────────────────────

def render_report(title: str, scans: list, nmap_map: dict, generated_at: str) -> str:
    host_db, services = build_host_db(scans, nmap_map)
    all_hosts = sorted(host_db.values(), key=lambda h: sort_key_ip(h["ip"]))

    first_scan = scans[0]["meta"]["timestamp"] if scans else "—"
    last_scan  = scans[-1]["meta"]["timestamp"] if scans else "—"
    total_ports = sum(len(h["ports"]) for h in host_db.values())
    hosts_with_ports = sum(1 for h in host_db.values() if h["ports"])
    vendors = sorted({h["vendor"] for h in host_db.values() if h["vendor"] != "—"})

    # ── Inventory rows ────────────────────────────────────────
    inv_rows = ""
    for i, h in enumerate(all_hosts, 1):
        ports_str = ", ".join(f"{p['port']}/{p['service']}" for p in h["ports"]) or "—"
        inv_rows += f"""
        <tr>
          <td class="mono center">{i}</td>
          <td class="mono green"><a href="#{e(h['ip'])}">{e(h['ip'])}</a></td>
          <td class="mono">{e(h['mac'])}</td>
          <td>{e(h['vendor'])}</td>
          <td class="mono center">{"<span class='badge-port'>"+str(len(h['ports']))+"</span>" if h['ports'] else "—"}</td>
          <td class="mono small">{e(h['first_seen'])}</td>
          <td class="mono small">{e(h['last_seen'])}</td>
          <td class="center">{h['scan_count']}</td>
        </tr>"""

    # ── Services rows ─────────────────────────────────────────
    svc_rows = ""
    for svc, ips in list(services.items())[:20]:
        svc_rows += f"""
        <tr>
          <td class="mono">{e(svc)}</td>
          <td class="center">{len(ips)}</td>
          <td class="mono small">{e(', '.join(sorted(ips, key=sort_key_ip)))}</td>
        </tr>"""

    # ── Host detail cards ─────────────────────────────────────
    detail_cards = ""
    for h in all_hosts:
        ports_table = ""
        if h["ports"]:
            port_rows = "".join(
                f"<tr><td class='mono'>{e(p['port'])}/{e(p['protocol'])}</td>"
                f"<td class='mono cyan'>{e(p['service'])}</td>"
                f"<td class='small'>{e(p['version'])}</td></tr>"
                for p in h["ports"]
            )
            ports_table = f"""
            <table class="inner-table">
              <thead><tr><th>Porta</th><th>Serviço</th><th>Versão</th></tr></thead>
              <tbody>{port_rows}</tbody>
            </table>"""
        else:
            ports_table = "<p class='muted'>Sem dados nmap ou nenhuma porta aberta detectada.</p>"

        detail_cards += f"""
        <div class="host-card" id="{e(h['ip'])}">
          <div class="host-card-header">
            <div>
              <span class="host-ip">{e(h['ip'])}</span>
              <span class="host-mac">{e(h['mac'])}</span>
              <span class="host-vendor">{e(h['vendor'])}</span>
            </div>
            <div class="host-meta">
              Visto {h['scan_count']}x · Primeiro: {e(h['first_seen'])} · Último: {e(h['last_seen'])}
            </div>
          </div>
          <div class="host-card-body">
            <div class="section-label">Portas abertas (nmap)</div>
            {ports_table}
          </div>
        </div>"""

    # ── Timeline ──────────────────────────────────────────────
    timeline_rows = ""
    for scan in reversed(scans):
        nmp     = nmap_map.get(scan["ts"], {})
        ts      = scan["meta"]["timestamp"]
        iface   = scan["meta"]["interface"]
        count   = len(scan["hosts"])
        n_count = len(nmp)
        timeline_rows += f"""
        <tr>
          <td class="mono">{e(ts)}</td>
          <td class="center">{count}</td>
          <td class="center">{"<span class='badge-port'>"+str(n_count)+"</span>" if n_count else "—"}</td>
          <td class="mono small">{e(iface)}</td>
          <td class="mono small">{e(scan['file'])}</td>
        </tr>"""

    # ── Vendor breakdown ──────────────────────────────────────
    vendor_counts: dict = defaultdict(int)
    for h in host_db.values():
        vendor_counts[h["vendor"]] += 1
    vendor_rows = "".join(
        f"<tr><td>{e(v)}</td><td class='center'>{c}</td></tr>"
        for v, c in sorted(vendor_counts.items(), key=lambda x: -x[1])
    )

    # ── Final HTML ────────────────────────────────────────────
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Relatório de Auditoria — {e(title)}</title>
<style>
  :root {{
    --bg:      #ffffff;
    --surface: #f6f8fa;
    --border:  #d0d7de;
    --green:   #1a7f37;
    --cyan:    #0550ae;
    --muted:   #6e7781;
    --text:    #1f2328;
    --red:     #cf222e;
    --accent:  #0969da;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
          font-size: 13px; color: var(--text); background: var(--bg); line-height: 1.5; }}
  .mono   {{ font-family: 'SF Mono','Fira Code','Consolas',monospace; }}
  .small  {{ font-size: 11px; }}
  .muted  {{ color: var(--muted); }}
  .green  {{ color: var(--green); }}
  .cyan   {{ color: var(--cyan); }}
  .center {{ text-align: center; }}

  /* ── Cover ── */
  .cover {{
    background: #0d1117; color: #e6edf3; padding: 48px 56px 40px;
    page-break-after: always;
  }}
  .cover-logo {{ font-size: 11px; letter-spacing: 3px; color: #3fb950; margin-bottom: 48px; }}
  .cover-title {{ font-size: 32px; font-weight: 700; margin-bottom: 8px; }}
  .cover-subtitle {{ font-size: 16px; color: #8b949e; margin-bottom: 48px; }}
  .cover-meta {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }}
  .cover-meta-item {{ background: #161b22; border-radius: 6px; padding: 12px 16px; }}
  .cover-meta-label {{ font-size: 10px; color: #8b949e; text-transform: uppercase; letter-spacing: 1px; }}
  .cover-meta-value {{ font-size: 16px; font-weight: 600; color: #3fb950; margin-top: 4px; }}

  /* ── Layout ── */
  .container {{ max-width: 960px; margin: 0 auto; padding: 32px 24px; }}

  /* ── Section ── */
  h2 {{
    font-size: 16px; font-weight: 700; padding-bottom: 8px;
    border-bottom: 2px solid var(--border); margin: 32px 0 16px;
    color: var(--text);
  }}
  h3 {{ font-size: 13px; font-weight: 600; color: var(--muted);
        text-transform: uppercase; letter-spacing: 1px; margin: 20px 0 10px; }}

  /* ── Summary cards ── */
  .summary-grid {{ display: grid; grid-template-columns: repeat(4,1fr); gap: 12px; margin: 16px 0; }}
  .summary-card {{
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 8px; padding: 14px 16px;
  }}
  .summary-label {{ font-size: 10px; text-transform: uppercase; letter-spacing: 1px; color: var(--muted); }}
  .summary-value {{ font-size: 28px; font-weight: 700; color: var(--green); margin-top: 4px; }}
  .summary-value.blue {{ color: var(--accent); }}

  /* ── Table ── */
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin: 0; }}
  th {{
    background: var(--surface); font-weight: 600; text-transform: uppercase;
    letter-spacing: .5px; font-size: 10px; padding: 8px 10px;
    text-align: left; border-bottom: 2px solid var(--border);
    color: var(--muted);
  }}
  td {{ padding: 7px 10px; border-bottom: 1px solid var(--border); }}
  tr:last-child td {{ border-bottom: none; }}
  tr:hover td {{ background: var(--surface); }}
  .tbl-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: 6px; }}
  .inner-table th {{ background: #f0f0f0; font-size: 10px; }}
  .inner-table td {{ padding: 5px 8px; font-size: 11px; }}

  /* ── Badge ── */
  .badge-port {{
    background: #dff7e7; color: var(--green); border: 1px solid #aed6b8;
    border-radius: 12px; padding: 1px 8px; font-size: 11px; font-weight: 600;
  }}

  /* ── Host cards ── */
  .host-card {{ border: 1px solid var(--border); border-radius: 8px; margin-bottom: 12px; overflow: hidden; }}
  .host-card-header {{
    display: flex; align-items: flex-start; justify-content: space-between;
    padding: 10px 14px; background: var(--surface); flex-wrap: wrap; gap: 8px;
  }}
  .host-ip     {{ font-size: 16px; font-weight: 700; color: var(--green); margin-right: 12px; font-family: monospace; }}
  .host-mac    {{ font-family: monospace; color: var(--cyan); margin-right: 12px; }}
  .host-vendor {{ color: var(--muted); }}
  .host-meta   {{ font-size: 11px; color: var(--muted); white-space: nowrap; }}
  .host-card-body {{ padding: 12px 14px; }}
  .section-label {{ font-size: 10px; text-transform: uppercase; color: var(--muted); letter-spacing: 1px; margin-bottom: 8px; }}

  /* ── Vendors ── */
  .vendor-pills {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 12px 0; }}
  .vendor-pill {{
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 20px; padding: 3px 12px; font-size: 11px;
  }}

  /* ── Footer ── */
  .report-footer {{
    margin-top: 48px; padding-top: 16px; border-top: 1px solid var(--border);
    color: var(--muted); font-size: 11px; display: flex;
    justify-content: space-between;
  }}

  /* ── Print ── */
  @media print {{
    body {{ font-size: 11px; }}
    .cover {{ page-break-after: always; }}
    .host-card {{ page-break-inside: avoid; }}
    h2 {{ page-break-after: avoid; }}
    a {{ color: inherit; text-decoration: none; }}
  }}

  a {{ color: var(--accent); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
</style>
</head>
<body>

<!-- ── Cover ────────────────────────────────────────────────── -->
<div class="cover">
  <div class="cover-logo">SENTINELA-WYSE · RELATÓRIO DE AUDITORIA DE REDE</div>
  <div class="cover-title">{e(title)}</div>
  <div class="cover-subtitle">Network Discovery &amp; Service Enumeration</div>
  <div class="cover-meta">
    <div class="cover-meta-item">
      <div class="cover-meta-label">Hosts únicos descobertos</div>
      <div class="cover-meta-value">{len(host_db)}</div>
    </div>
    <div class="cover-meta-item">
      <div class="cover-meta-label">Portas abertas identificadas</div>
      <div class="cover-meta-value">{total_ports}</div>
    </div>
    <div class="cover-meta-item">
      <div class="cover-meta-label">Período de coleta</div>
      <div class="cover-meta-value" style="font-size:13px">{e(first_scan)}<br>até {e(last_scan)}</div>
    </div>
    <div class="cover-meta-item">
      <div class="cover-meta-label">Varreduras realizadas</div>
      <div class="cover-meta-value">{len(scans)}</div>
    </div>
  </div>
  <div style="margin-top:32px;color:#8b949e;font-size:11px">
    Relatório gerado em {e(generated_at)} · Sentinela-Wyse Tactical Audit Node
  </div>
</div>

<div class="container">

<!-- ── Resumo ────────────────────────────────────────────────── -->
<h2>Resumo Executivo</h2>
<div class="summary-grid">
  <div class="summary-card">
    <div class="summary-label">Hosts únicos</div>
    <div class="summary-value">{len(host_db)}</div>
  </div>
  <div class="summary-card">
    <div class="summary-label">Com portas abertas</div>
    <div class="summary-value blue">{hosts_with_ports}</div>
  </div>
  <div class="summary-card">
    <div class="summary-label">Portas abertas</div>
    <div class="summary-value">{total_ports}</div>
  </div>
  <div class="summary-card">
    <div class="summary-label">Varreduras</div>
    <div class="summary-value blue">{len(scans)}</div>
  </div>
</div>

<h3>Fabricantes detectados</h3>
<div class="vendor-pills">
  {"".join(f"<span class='vendor-pill'>{e(v)}</span>" for v in vendors) or "<span class='muted'>Nenhum identificado</span>"}
</div>

<!-- ── Inventário ─────────────────────────────────────────────── -->
<h2>Inventário de Hosts</h2>
<div class="tbl-wrap">
  <table>
    <thead>
      <tr>
        <th>#</th><th>IP</th><th>MAC</th><th>Fabricante</th>
        <th>Portas</th><th>Primeiro visto</th><th>Último visto</th><th>Scans</th>
      </tr>
    </thead>
    <tbody>{inv_rows}</tbody>
  </table>
</div>

<!-- ── Serviços ───────────────────────────────────────────────── -->
{"<h2>Serviços Detectados (nmap)</h2><div class='tbl-wrap'><table><thead><tr><th>Serviço</th><th>Hosts</th><th>IPs</th></tr></thead><tbody>" + svc_rows + "</tbody></table></div>" if svc_rows else ""}

<!-- ── Timeline ─────────────────────────────────────────────────── -->
<h2>Timeline de Varreduras</h2>
<div class="tbl-wrap">
  <table>
    <thead>
      <tr><th>Data/hora</th><th>Hosts</th><th>nmap</th><th>Interface</th><th>Arquivo</th></tr>
    </thead>
    <tbody>{timeline_rows}</tbody>
  </table>
</div>

<!-- ── Detalhes por host ────────────────────────────────────────── -->
<h2>Detalhes por Host</h2>
{detail_cards if detail_cards else "<p class='muted'>Nenhum host registrado.</p>"}

<!-- ── Fabricantes ────────────────────────────────────────────── -->
<h2>Distribuição de Fabricantes</h2>
<div class="tbl-wrap">
  <table>
    <thead><tr><th>Fabricante (OUI)</th><th>Hosts</th></tr></thead>
    <tbody>{vendor_rows}</tbody>
  </table>
</div>

<!-- ── Footer ─────────────────────────────────────────────────── -->
<div class="report-footer">
  <span>Sentinela-Wyse Tactical Audit Node · Dell Wyse 3040 / Debian 12</span>
  <span>Gerado em {e(generated_at)}</span>
</div>

</div>
</body>
</html>"""


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Sentinela-Wyse — Gerador de Relatório HTML",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--results", default="./results", help="Diretório results/ (padrão: ./results)")
    parser.add_argument("--output",  default=None, help="Arquivo de saída HTML (padrão: auto)")
    parser.add_argument("--title",   default="Auditoria de Rede", help="Título do engajamento")
    args = parser.parse_args()

    results_dir = Path(args.results)
    if not results_dir.exists():
        print(f"[ERRO] Diretório não encontrado: {results_dir}", file=sys.stderr)
        sys.exit(1)

    print(f"[INFO] Lendo resultados de: {results_dir.resolve()}")
    scans, nmap_map = load_all(results_dir)

    if not scans:
        print("[WARN] Nenhum arquivo arp_scan_*.txt encontrado.", file=sys.stderr)

    print(f"[INFO] {len(scans)} scan(s) ARP | {len(nmap_map)} resultado(s) nmap")

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    html_content = render_report(args.title, scans, nmap_map, generated_at)

    if args.output:
        out_path = Path(args.output)
    else:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = Path(f"reports/report-{ts}.html")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_content, encoding="utf-8")
    print(f"[OK] Relatório gerado: {out_path.resolve()}")


if __name__ == "__main__":
    main()
