"""Kommandozeile: ohnetmon <befehl>. Hilfe zu jedem Befehl mit --help."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import yaml

from . import __version__, config, importer, probe, snmp
from .render import render
from .validate import check_dir

SAMPLE = Path(__file__).parent / "templates" / "beispiel.yaml"


def table(rows: list[list], head: list[str]) -> None:
    cells = [head, *[[str(c) for c in r] for r in rows]]
    width = [max(len(r[i]) for r in cells) for i in range(len(head))]
    for r in cells:
        print("  ".join(c.ljust(w) for c, w in zip(r, width)).rstrip())


def cmd_init(a) -> int:
    if a.config.exists():
        raise config.ConfigError(f"{a.config} gibt es schon")
    a.config.write_text(SAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"[+] {a.config} angelegt")
    return 0


def cmd_import(a) -> int:
    current = config.read(a.config) if a.config.exists() else None
    data, added = importer.from_inventory(config.read(a.inventory), current)
    config.model(data)
    config.write(a.config, data)
    print(f"[+] {a.config}: {added} Geräte übernommen, {len(data['devices'])} gesamt")
    return 0


def cmd_snmp_scan(a) -> int:
    data = config.read(a.config) if a.config.exists() else {"devices": []}
    dev = next((d for d in data["devices"] if a.device in (d["id"], d.get("address"))), None)
    s = {"version": "v2c", "community": "public", **((dev or {}).get("snmp") or {})}
    s.update({k: v for k, v in {"version": a.version, "community": a.community,
                                "user": a.user}.items() if v})
    address = dev["address"] if dev else a.device
    name, rows = snmp.interfaces(address, s)
    print(f"{address} meldet sich als '{name}'")
    table([[r["index"], r["name"], r["alias"] or "-", "up" if r["up"] else "down",
            f"{r['speed']} Mbit/s" if r["speed"] else "-", r["in"], r["out"]] for r in rows],
          ["Index", "Name", "Beschreibung", "Link", "Tempo", "Bytes ein", "Bytes aus"])
    if a.write:
        if not dev:
            raise config.ConfigError(f"{a.device} steht nicht in {a.config}")
        have = {i["index"] for i in s.get("interfaces") or []}
        new = [{"index": r["index"], "id": config.make_id(r["name"]),
                "label": r["alias"] or r["name"]}
               for r in rows if r["up"] and r["name"] != "lo" and r["index"] not in have]
        dev["snmp"] = {**s, "interfaces": (s.get("interfaces") or []) + new}
        config.model(data)
        config.write(a.config, data)
        print(f"[+] {len(new)} Schnittstellen in {a.config} eingetragen")
    return 0


def cmd_render(a) -> int:
    model = config.load(a.config)
    for path in render(model, a.rules, a.out, a.templates):
        print(f"[+] {path}")
    return cmd_validate(a, model)


def cmd_validate(a, model=None) -> int:
    model = model or config.load(a.config)
    errors = check_dir(a.out, model["settings"]["sitemap"])
    for e in errors:
        print(f"[!] {e}", file=sys.stderr)
    print("[+] Prüfung bestanden" if not errors else f"[-] {len(errors)} Fehler")
    return 1 if errors else 0


def cmd_probe(a) -> int:
    if a.kind == "ping":
        result = probe.ping(a.host, a.count)
    elif a.kind == "tcp":
        result = probe.tcp(a.host, a.port)
    elif a.kind == "tls":
        result = probe.tls(a.host, a.port, a.name)
    else:
        result = probe.dns(a.host)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


def cmd_status(a) -> int:
    from . import api
    model = config.load(a.config)
    client = api.connect()
    rows, code = api.overview(model, api.states(client))
    if a.json:
        print(json.dumps({"exit": code, "devices": rows}, ensure_ascii=False, indent=2))
        return code
    table([[r["label"], r["address"], r["online"], r["latency"],
            f"{r['checks'] - len(r['bad'])}/{r['checks']}" if r["online"] == "ON" else "-",
            ", ".join(r["bad"])] for r in rows],
          ["Gerät", "Adresse", "Online", "Latenz", "Prüfungen", "gestört"])
    broken = [t for t in api.things(client) if t["status"] != "ONLINE"]
    if a.things or any(t["detail"] == "CONFIGURATION_ERROR" for t in broken):
        print()
        table([[t["uid"], t["status"], t["detail"], t["reason"][:60]] for t in broken]
              or [["alle Things ONLINE", "", "", ""]], ["Thing", "Status", "Detail", "Grund"])
    print(["\nOK", "\nWARNUNG", "\nKRITISCH"][code])
    return code


def cmd_report(a) -> int:
    from . import api, report
    model = config.load(a.config)
    rows = report.build(api.connect(), model, a.hours, a.service)
    text = (json.dumps(rows, ensure_ascii=False, indent=2) if a.json
            else report.markdown(rows, a.hours))
    if a.file:
        a.file.write_text(text, encoding="utf-8")
        print(f"[+] {a.file}")
    else:
        print(text, end="" if text.endswith("\n") else "\n")
    return 0


def cmd_wake(a) -> int:
    from . import api
    model = config.load(a.config)
    dev = next((d for d in model["devices"] if d["id"] == a.device), None)
    if not dev:
        raise config.ConfigError(f"Gerät {a.device} gibt es nicht")
    api.wake(api.connect(), dev)
    print(f"[+] Magic Packet an {dev['label']} ({dev['mac']}) gesendet")
    return 0


def cmd_metrics(a) -> int:
    from . import api
    data = api.metrics(api.connect())
    def pick(name, **want):
        return [(lb, v) for n, lb, v in data if n == name
                and all(lb.get(k) == w for k, w in want.items())]
    if a.names:
        print("\n".join(sorted({n for n, _, _ in data})))
        return 0
    heap = sum(v for _, v in pick("jvm_memory_used_bytes", area="heap")) / 2**20
    peak = sum(v for _, v in pick("jvm_memory_max_bytes", area="heap") if v > 0) / 2**20
    print(f"Java-Heap      {heap:.0f} von {peak:.0f} MiB")
    for _, v in pick("jvm_threads_live_threads"):
        print(f"Threads        {v:.0f}")
    events = sorted(((v, lb.get("topic", "")) for lb, v in pick("event_count_total")),
                    reverse=True)
    print(f"Ereignisse     {sum(v for v, _ in events):.0f} seit dem Start")
    counts = {lb.get("rule"): v for lb, v in pick("openhab_rule_duration_seconds_count")}
    rows = sorted(((v, lb.get("rule"), lb.get("rulename") or "") for lb, v in
                   pick("openhab_rule_duration_seconds_sum")), reverse=True)[:a.top]
    if rows:
        print()
        table([[r, f"{counts.get(r, 0):.0f}", f"{s:.2f} s",
                f"{1000 * s / counts[r]:.1f} ms" if counts.get(r) else "-"]
               for s, r, _ in rows], ["Regel", "Läufe", "Zeit gesamt", "im Mittel"])
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="ohnetmon", description="Netzwerküberwachung mit openHAB")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("-c", "--config", type=Path, default=Path("netmon.yaml"))
    ap.add_argument("-o", "--out", type=Path, default=Path("out"))
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, text):
        p = sub.add_parser(name, help=text, description=text)
        p.set_defaults(fn=fn)
        return p

    add("init", cmd_init, "Beispieldatei netmon.yaml anlegen")
    p = add("import", cmd_import, "inventory.yaml von openHAB-Network-Binding-Scaffolding lesen")
    p.add_argument("inventory", type=Path)
    p = add("snmp-scan", cmd_snmp_scan, "Schnittstellen eines Geräts per SNMP auflisten")
    p.add_argument("device", help="id aus netmon.yaml oder Adresse")
    p.add_argument("--version", choices=["v1", "v2c", "v3"])
    p.add_argument("--community")
    p.add_argument("--user")
    p.add_argument("--write", action="store_true", help="aktive Schnittstellen eintragen")
    p = add("render", cmd_render, "openHAB-Dateien erzeugen und prüfen")
    p.add_argument("--rules", choices=["dsl", "js", "python", "none"], default="dsl")
    p.add_argument("--templates", type=Path, help="Ordner mit eigenen Templates")
    add("validate", cmd_validate, "erzeugte Dateien prüfen")
    p = add("probe", cmd_probe, "Messprobe für das Exec-Binding, eine Zeile JSON")
    p.add_argument("kind", choices=["ping", "tcp", "tls", "dns"])
    p.add_argument("host")
    p.add_argument("--count", type=int, default=20)
    p.add_argument("--port", type=int, default=443)
    p.add_argument("--name", help="Servername für TLS (SNI)")
    p = add("status", cmd_status, "Zustand des Netzes; Exit-Code 0, 1 oder 2")
    p.add_argument("--json", action="store_true")
    p.add_argument("--things", action="store_true", help="Things, die nicht ONLINE sind")
    p = add("report", cmd_report, "Verfügbarkeit und Ausfälle aus der Persistence")
    p.add_argument("--hours", type=float, default=24)
    p.add_argument("--service", help="Persistence-Dienst, sonst der aus netmon.yaml")
    p.add_argument("--json", action="store_true")
    p.add_argument("--file", type=Path)
    p = add("wake", cmd_wake, "Gerät per Wake-on-LAN über openHAB wecken")
    p.add_argument("device")
    p = add("metrics", cmd_metrics, "openHAB selbst überwachen (Metrics-Integration)")
    p.add_argument("--top", type=int, default=5)
    p.add_argument("--names", action="store_true", help="nur die Namen aller Metriken")
    return ap


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    try:
        return a.fn(a)
    except (ValueError, OSError, RuntimeError, yaml.YAMLError,
            subprocess.SubprocessError) as e:
        print(f"[-] {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
