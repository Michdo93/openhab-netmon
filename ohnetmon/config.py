"""netmon.yaml laden, prüfen und für die Templates aufbereiten."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

SETTINGS = {
    "prefix": "NM_",                # Anfang aller Item-Namen
    "location": "Netzwerk",         # Ort der Things
    "refresh": 60,                  # Sekunden, Ping und Dienste
    "snmp_refresh": 60,             # Sekunden, SNMP-Abfragen
    "offline_after": 90,            # Sekunden, bis ein Ausfall gemeldet wird
    "persistence": "rrd4j",         # None = keine Persistence-Datei
    "sitemap": "netmon",
    "command": "ohnetmon",          # Aufruf der Messproben auf dem openHAB-Rechner
}
DEVICE = {"id", "label", "address", "mac", "critical", "monitor", "depends_on", "enabled",
          "location", "arp", "refresh", "services", "http", "tls", "snmp", "quality"}
SNMP = {"version", "community", "port", "user", "auth_protocol", "auth_passphrase",
        "priv_protocol", "priv_passphrase", "host", "interfaces"}
QUALITY = {"count": 20, "interval": 300}
SPEEDTEST = {"url": None, "file": None, "refresh": 60, "upload_size": 1000000}

_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_ADDRESS = re.compile(r"^[A-Za-z0-9.\-:]+$")
_MAC = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")


class ConfigError(ValueError):
    pass


def make_id(text: str) -> str:
    """Beliebigen Text in eine gültige id verwandeln: 'NAS-2 (Keller)' -> 'nas_2_keller'."""
    s = re.sub(r"[^a-z0-9]+", "_", text.lower().translate(
        str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))).strip("_")
    return s if s[:1].isalpha() else f"d_{s}".rstrip("_")


def read(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: YAML-Mapping erwartet")
    return data


def write(path: Path, data: dict) -> None:
    head = "# openhab-netmon – Beschreibung des Netzes, frei editierbar\n"
    path.write_text(head + yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
                    encoding="utf-8")


def _unknown(where: str, given, allowed) -> None:
    extra = set(given) - set(allowed)
    if extra:
        raise ConfigError(f"{where}: unbekannte Felder {', '.join(sorted(extra))}")


def _entries(dev: dict, key: str, needed: str) -> list[dict]:
    """Liste mit eindeutigen ids: services, http, tls und interfaces."""
    result, seen = [], set()
    for raw in dev.get(key) or []:
        e = dict(raw)
        if needed not in e:
            raise ConfigError(f"{key}: Feld '{needed}' fehlt")
        e["id"] = make_id(str(e.get("id") or e.get("label") or f"{key}_{e[needed]}"))
        e["label"] = str(e.get("label") or e["id"])
        if e["id"] in seen:
            raise ConfigError(f"{key}: id '{e['id']}' doppelt")
        seen.add(e["id"])
        result.append(e)
    return result


def _device(raw: dict, st: dict) -> dict:
    d = dict(raw)
    where = f"Gerät {d.get('id') or d.get('label')}"
    _unknown(where, d, DEVICE)
    d["id"] = str(d.get("id") or make_id(str(d.get("label") or "")))
    if not _ID.match(d["id"]):
        raise ConfigError(f"{where}: id darf nur a-z, 0-9 und _ enthalten")
    d["label"] = str(d.get("label") or d["id"])
    if not _ADDRESS.match(str(d.get("address") or "")):
        raise ConfigError(f"{where}: address fehlt oder ist ungültig")
    if d.get("mac"):
        d["mac"] = str(d["mac"]).lower().replace("-", ":")
        if not _MAC.match(d["mac"]):
            raise ConfigError(f"{where}: ungültige MAC-Adresse {d['mac']}")
    d.setdefault("mac", None)
    d.setdefault("depends_on", None)
    d.setdefault("arp", False)
    d["monitor"] = bool(d.get("monitor", True))   # False: Ausfall ist normal (Handy, PC)
    d["critical"] = bool(d.get("critical", False))
    d["location"] = d.get("location") or st["location"]
    d["refresh"] = int(d.get("refresh") or st["refresh"])
    d["item"] = f"{st['prefix']}{d['id']}"
    try:
        d["services"] = _entries(d, "services", "port")
        d["http"] = _entries(d, "http", "url")
        d["tls"] = _entries(d, "tls", "port")
        snmp = d.get("snmp")
        if snmp:
            _unknown("snmp", snmp, SNMP)
            snmp = {"version": "v2c", "community": "public", "port": 161, "host": False, **snmp}
            if snmp["version"] not in ("v1", "v2c", "v3"):
                raise ConfigError("snmp.version muss v1, v2c oder v3 sein")
            if snmp["version"] == "v3" and not snmp.get("user"):
                raise ConfigError("snmp v3 braucht user")
            snmp["interfaces"] = _entries(snmp, "interfaces", "index")
            snmp["uid"] = f"snmp:{'target3' if snmp['version'] == 'v3' else 'target'}:{d['id']}"
        d["snmp"] = snmp or None
        q = d.get("quality")
        if q:
            q = {} if q is True else q
            _unknown("quality", q, QUALITY)
            q = {**QUALITY, **q}
            q["command"] = f"{st['command']} probe ping {d['address']} --count {q['count']}"
            q["timeout"] = q["count"] + 15
        d["quality"] = q or None
    except ConfigError as e:
        raise ConfigError(f"{where}: {e}") from None
    for t in d["tls"]:
        t["command"] = f"{st['command']} probe tls {d['address']} --port {t['port']}"
        if t.get("name"):
            t["command"] += f" --name {t['name']}"
    return d


def model(data: dict) -> dict:
    """Geprüftes Modell: nur aktive Geräte, alle Item-Namen und Befehle vorberechnet."""
    _unknown("netmon.yaml", data, {"settings", "devices", "speedtest", "systeminfo"})
    st = {**SETTINGS, **(data.get("settings") or {})}
    _unknown("settings", st, SETTINGS)
    devices, seen = [], set()
    for raw in data.get("devices") or []:
        if raw.get("enabled", True):
            d = _device(raw, st)
            if d["id"] in seen:
                raise ConfigError(f"Gerät {d['id']} ist doppelt")
            seen.add(d["id"])
            devices.append(d)
    for d in devices:
        chain, up = [d["id"]], d["depends_on"]
        while up:
            if up not in seen:
                raise ConfigError(f"Gerät {d['id']}: depends_on '{up}' gibt es nicht")
            if up in chain:
                raise ConfigError(f"Gerät {d['id']}: depends_on bildet einen Kreis")
            chain.append(up)
            up = next(x["depends_on"] for x in devices if x["id"] == up)
        d["upstream"] = chain[1:]
    sp = data.get("speedtest")
    if sp:
        _unknown("speedtest", sp, SPEEDTEST)
        sp = {**SPEEDTEST, **sp}
        if not (sp["url"] and sp["file"]):
            raise ConfigError("speedtest braucht url und file")
    ifaces = [{**i, "device": d, "item": f"{d['item']}_{i['id']}"}
              for d in devices if d["snmp"] for i in d["snmp"]["interfaces"]]
    return {"settings": st, "devices": devices, "speedtest": sp or None,
            "systeminfo": bool(data.get("systeminfo")), "interfaces": ifaces}


def load(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(f"{path} fehlt – zuerst 'ohnetmon import' oder 'ohnetmon init'")
    return model(read(path))
