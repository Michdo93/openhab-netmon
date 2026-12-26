"""Schnittstellen eines Geräts per SNMP auflisten (Net-SNMP-Werkzeuge)."""

from __future__ import annotations

import re
import shutil
import subprocess

COLUMNS = {   # IF-MIB
    "name": "1.3.6.1.2.1.31.1.1.1.1", "alias": "1.3.6.1.2.1.31.1.1.1.18",
    "speed": "1.3.6.1.2.1.31.1.1.1.15", "oper": "1.3.6.1.2.1.2.2.1.8",
    "in": "1.3.6.1.2.1.31.1.1.1.6", "out": "1.3.6.1.2.1.31.1.1.1.10",
}
PRIV = {"DES": "DES", "AES128": "AES", "AES192": "AES-192", "AES256": "AES-256"}
SYSNAME = "1.3.6.1.2.1.1.5.0"


class SnmpError(RuntimeError):
    pass


def _auth(s: dict) -> list[str]:
    if s["version"] != "v3":
        return ["-v", s["version"][1:], "-c", s["community"]]
    args = ["-v", "3", "-u", s["user"], "-l", "noAuthNoPriv"]
    if s.get("auth_passphrase"):
        args[-1] = "authNoPriv"
        args += ["-a", s.get("auth_protocol") or "SHA", "-A", s["auth_passphrase"]]
        if s.get("priv_passphrase"):
            args[args.index("authNoPriv")] = "authPriv"
            args += ["-x", PRIV.get(s.get("priv_protocol") or "AES128", "AES"),
                     "-X", s["priv_passphrase"]]
    return args


def walk(address: str, s: dict, oid: str, tool: str = "snmpwalk") -> dict[int, str]:
    """{letzte Zahl der OID: Wert}"""
    if not shutil.which(tool):
        raise SnmpError(f"'{tool}' fehlt – apt install snmp")
    cmd = [tool, *_auth(s), "-On", "-Oq", "-Ov" if tool == "snmpget" else "-Oe",
           "-t", "2", "-r", "1", f"{address}:{s.get('port', 161)}", oid]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise SnmpError(f"{address}: {(res.stderr or res.stdout).strip().splitlines()[-1]}")
    if tool == "snmpget":
        return {0: res.stdout.strip().strip('"')}
    values = {}
    for line in res.stdout.splitlines():
        m = re.match(r"^\.?[\d.]+\.(\d+) (.*)$", line)
        if m and "No Such" not in line:
            values[int(m.group(1))] = m.group(2).strip().strip('"')
    return values


def interfaces(address: str, s: dict) -> tuple[str, list[dict]]:
    name = walk(address, s, SYSNAME, "snmpget")[0]
    table = {key: walk(address, s, oid) for key, oid in COLUMNS.items()}
    rows = []
    for index, ifname in table["name"].items():
        rows.append({"index": index, "name": ifname, "alias": table["alias"].get(index, ""),
                     "speed": int(table["speed"].get(index) or 0),
                     "up": table["oper"].get(index) == "1",
                     "in": int(table["in"].get(index) or 0),
                     "out": int(table["out"].get(index) or 0)})
    return name, rows
