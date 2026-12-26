"""Status, Wake-on-LAN und Metriken eines laufenden openHAB (REST API)."""

from __future__ import annotations

import contextlib
import io
import os
import re

from openhab import Actions, Items, OpenHABClient, Things

BINDINGS = ("network:", "snmp:", "exec:", "systeminfo:")


class ApiError(RuntimeError):
    pass


def connect(url: str | None = None, token: str | None = None) -> OpenHABClient:
    url = url or os.environ.get("OPENHAB_URL")
    token = token or os.environ.get("OPENHAB_TOKEN")
    if not url or not token:
        raise ApiError("OPENHAB_URL und OPENHAB_TOKEN setzen (siehe .env.example)")
    with contextlib.redirect_stdout(io.StringIO()):   # die Bibliothek schreibt sonst nach stdout
        return OpenHABClient(url=url.rstrip("/"), token=token)


def states(client) -> dict[str, str]:
    return {i["name"]: i["state"] for i in Items(client).getItems(fields="name,state")}


def things(client) -> list[dict]:
    """Things der vier Bindings mit Status und Begründung."""
    rows = []
    for t in Things(client).getThings(summary=True):
        if t["UID"].startswith(BINDINGS):
            s = t.get("statusInfo") or {}
            rows.append({"uid": t["UID"], "label": t.get("label") or t["UID"],
                         "status": s.get("status", "?"), "detail": s.get("statusDetail", ""),
                         "reason": s.get("description") or ""})
    return sorted(rows, key=lambda r: r["uid"])


def overview(model: dict, st: dict[str, str]) -> tuple[list[dict], int]:
    """Zeile je Gerät und Exit-Code nach Nagios-Art: 0 gut, 1 Warnung, 2 kritisch."""
    rows, code = [], 0
    for d in model["devices"]:
        online = st.get(f"{d['item']}_Online", "NULL")
        checks = [(s["label"], st.get(f"{d['item']}_{s['id']}_Online", "NULL"))
                  for s in d["services"] + d["http"]]
        if d["snmp"]:
            checks += [(i["label"], st.get(f"{d['item']}_{i['id']}_Link", "NULL"))
                       for i in d["snmp"]["interfaces"]]
        bad = [label for label, value in checks if value != "ON"]
        if online != "ON":
            code = max(code, 2 if d["critical"] else 1 if d["monitor"] else 0)
        elif bad:
            code = max(code, 1)
        rows.append({"id": d["id"], "label": d["label"], "address": d["address"],
                     "online": online, "latency": st.get(f"{d['item']}_Latency", "NULL"),
                     "checks": len(checks), "bad": bad if online == "ON" else []})
    return rows, code


def wake(client, device: dict) -> None:
    if not device["mac"]:
        raise ApiError(f"{device['id']} hat keine mac in netmon.yaml")
    uid = f"network:pingdevice:{device['id']}"
    for action in Actions(client).getActions(uid):
        # openHAB hängt eine Signatur an: network.sendWakeOnLanPacketViaMac#<hash>
        if action["actionUid"].split("#")[0].endswith("sendWakeOnLanPacketViaMac"):
            Actions(client).executeAction(uid, action["actionUid"], {})
            return
    raise ApiError(f"{uid} bietet keine Wake-on-LAN-Action an")


_SAMPLE = re.compile(r'^(\w+)(?:\{(.*)\})? ([-+\w.]+)$')


def parse_metrics(text: str) -> list[tuple[str, dict, float]]:
    """Prometheus-Textformat in (Name, Labels, Wert) zerlegen."""
    result = []
    for line in text.splitlines():
        m = _SAMPLE.match(line)
        if m and not line.startswith("#"):
            labels = dict(re.findall(r'(\w+)="((?:[^"\\]|\\.)*)"', m.group(2) or ""))
            result.append((m.group(1), labels, float(m.group(3))))
    return result


def metrics(client) -> list[tuple[str, dict, float]]:
    response = client.session.get(f"{client.url}/rest/metrics/prometheus", timeout=10)
    if response.status_code == 404:
        raise ApiError("Metrics-Integration ist nicht installiert")
    response.raise_for_status()
    return parse_metrics(response.text)
