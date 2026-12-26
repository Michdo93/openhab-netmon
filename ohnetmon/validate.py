"""Statische Prüfung der erzeugten Dateien, bevor sie in openHAB landen."""

from __future__ import annotations

import re
from pathlib import Path

CHANNELS = {
    "network:pingdevice": {"online": "Switch", "latency": "Number:Time", "lastseen": "DateTime"},
    "network:servicedevice": {"online": "Switch", "latency": "Number:Time",
                              "lastseen": "DateTime"},
    "network:httpdevice": {"online": "Switch", "httpStatus": "Number",
                           "latency": "Number:Time", "lastseen": "DateTime"},
    "network:speedtest": {"isRunning": "Switch", "progress": "Number:Dimensionless",
                          "rateUp": "Number:DataTransferRate",
                          "rateDown": "Number:DataTransferRate",
                          "testStart": "DateTime", "testEnd": "DateTime"},
    "exec:command": {"output": None, "exit": "Number", "run": "Switch",
                     "lastexecution": "DateTime", "input": "String"},
}
_S = r'"(?:[^"\\]|\\.)*"'
_THING = re.compile(rf'^Thing (\w+:\w+):(\w+) {_S} @ {_S} \[(.*)\] ?(\{{)?$')
_TYPE = re.compile(r'^\s+Type (\w+) : (\w+) ')
_ITEM = re.compile(r'^(Group(?::[\w:]+(?:\([^)]*\))?)?|[A-Z]\w+(?::\w+)?)\s+(\w+)\s*(.*)$')
_CHANNEL = re.compile(r'channel="([\w:]+?):(\w+):(\w+)"')


def _lines(text: str):
    for no, line in enumerate(text.splitlines(), 1):
        if line.strip() and not line.lstrip().startswith("//"):
            yield no, line.rstrip()


def check(things: str, items: str, sitemap: str, whitelist: str) -> list[str]:
    errors, known, current = [], {}, None
    allowed = {z for z in whitelist.splitlines() if z and not z.startswith("#")}
    for no, line in _lines(things):
        m = _THING.match(line)
        if m:
            kind, tid, params, block = m.groups()
            uid = f"{kind}:{tid}"
            if uid in known:
                errors.append(f"things:{no}: {uid} ist doppelt")
            known[uid] = dict(CHANNELS.get(kind, {}))
            current = uid if block else None
            if kind == "exec:command":
                cmd = re.search(rf'command=({_S})', params)
                if not cmd or cmd.group(1)[1:-1] not in allowed:
                    errors.append(f"things:{no}: Befehl von {uid} fehlt in exec.whitelist")
        elif _TYPE.match(line) and current:
            ctype, cid = _TYPE.match(line).groups()
            known[current][cid] = {"number": "Number", "switch": "Switch"}.get(ctype, "String")
        elif line.strip() not in ("}", "Channels:"):
            errors.append(f"things:{no}: nicht erkannt: {line.strip()}")
    names, groups = {}, []
    for no, line in _lines(items):
        m = _ITEM.match(line)
        if not m:
            errors.append(f"items:{no}: nicht erkannt: {line.strip()}")
            continue
        itype, name, rest = m.groups()
        if name in names:
            errors.append(f"items:{no}: {name} ist doppelt")
        names[name] = itype
        bare = re.sub(_S, '""', rest).split("{")[0]
        g = re.search(r"\(([\w\s,]+)\)", bare)
        groups += [(no, x.strip()) for x in g.group(1).split(",")] if g else []
        c = _CHANNEL.search(rest)
        if c:
            uid, channel = f"{c.group(1)}:{c.group(2)}", c.group(3)
            if uid.startswith("systeminfo:"):
                continue
            if channel not in known.get(uid, {}):
                errors.append(f"items:{no}: {name}: Channel {uid}:{channel} gibt es nicht")
            elif known[uid][channel] and known[uid][channel].split(":")[0] != itype.split(":")[0]:
                errors.append(f"items:{no}: {name}: {itype} passt nicht zum Channel {channel}")
    errors += [f"items:{no}: Gruppe {g} gibt es nicht" for no, g in groups if g not in names]
    errors += [f"sitemap:{no}: Item {i} gibt es nicht" for no, line in _lines(sitemap)
               for i in re.findall(r"item=(\w+)", line) if i not in names]
    if sitemap.count("{") != sitemap.count("}"):
        errors.append("sitemap: Klammern nicht ausgeglichen")
    return errors


def check_dir(out: Path, sitemap: str) -> list[str]:
    parts = ["things/netmon.things", "items/netmon.items", f"sitemaps/{sitemap}.sitemap",
             "misc/exec.whitelist"]
    missing = [p for p in parts if not (out / p).exists()]
    if missing:
        return [f"{p} fehlt" for p in missing]
    return check(*[(out / p).read_text(encoding="utf-8") for p in parts])
