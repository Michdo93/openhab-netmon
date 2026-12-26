"""Messproben für das Exec-Binding. Jede Probe liefert genau eine Zeile JSON.

Zahlen tragen ihre Einheit ("4.2 ms"), damit openHAB sie direkt als QuantityType versteht.
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
import socket
import ssl
import statistics
import subprocess
import time

_TIME = re.compile(r"icmp_seq=(\d+) .*time[=<]([\d.]+)")
_VALID = re.compile(r"^[A-Za-z0-9.:\-]+$")


def _check(host: str) -> str:
    if not _VALID.match(host) or host.startswith("-"):
        raise ValueError(f"ungültiger Host: {host!r}")
    return host


def evaluate(rtts: list[float], sent: int) -> dict:
    """Kennzahlen aus den Antwortzeiten (ms) in Sendereihenfolge."""
    loss = 100.0 * (sent - len(rtts)) / sent
    result = {"ok": bool(rtts), "sent": sent, "received": len(rtts), "loss": f"{loss:.1f} %"}
    if rtts:
        steps = [abs(b - a) for a, b in zip(rtts, rtts[1:])]
        ordered = sorted(rtts)
        p95 = ordered[max(0, -(-95 * len(ordered) // 100) - 1)]
        result.update(min=f"{ordered[0]:.2f} ms", avg=f"{statistics.fmean(rtts):.2f} ms",
                      max=f"{ordered[-1]:.2f} ms", p95=f"{p95:.2f} ms",
                      jitter=f"{statistics.fmean(steps) if steps else 0:.2f} ms")
    return result


def ping(host: str, count: int = 20) -> dict:
    """Paketverlust, Laufzeit und Jitter (mittlerer Abstand benachbarter Laufzeiten)."""
    tool = shutil.which("ping")
    if not tool:
        raise ValueError("'ping' fehlt – apt install iputils-ping")
    res = subprocess.run([tool, "-n", "-c", str(count), "-i", "0.2", "-W", "1", _check(host)],
                         capture_output=True, text=True, check=False, env={"LC_ALL": "C"})
    seen = {int(seq): float(ms) for seq, ms in _TIME.findall(res.stdout)}
    return {"host": host, **evaluate([seen[k] for k in sorted(seen)], count)}


def tcp(host: str, port: int, timeout: float = 5) -> dict:
    start = time.perf_counter()
    try:
        with socket.create_connection((_check(host), port), timeout=timeout):
            ms = (time.perf_counter() - start) * 1000
            return {"host": host, "port": port, "ok": True, "connect": f"{ms:.2f} ms"}
    except OSError as e:
        return {"host": host, "port": port, "ok": False, "error": str(e)}


def dns(name: str) -> dict:
    start = time.perf_counter()
    try:
        info = socket.getaddrinfo(_check(name), None, proto=socket.IPPROTO_TCP)
        ms = (time.perf_counter() - start) * 1000
        return {"name": name, "ok": True, "lookup": f"{ms:.2f} ms",
                "addresses": sorted({i[4][0] for i in info})}
    except OSError as e:
        return {"name": name, "ok": False, "error": str(e)}


def tls(host: str, port: int = 443, name: str | None = None, timeout: float = 5) -> dict:
    """Restlaufzeit des Zertifikats – auch bei selbst signierten Zertifikaten."""
    result = {"host": host, "port": port}
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    try:
        with socket.create_connection((_check(host), port), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=name or host) as s:
                pem = ssl.DER_cert_to_PEM_cert(s.getpeercert(binary_form=True))
                protocol = s.version()
    except OSError as e:
        return {**result, "ok": False, "error": str(e)}
    x509 = subprocess.run(["openssl", "x509", "-noout", "-enddate", "-subject", "-nameopt",
                           "multiline"], input=pem, capture_output=True, text=True, check=True)
    fields = dict(re.findall(r"^[ \t]*(\w+)[ \t]*=[ \t]*(.+)$", x509.stdout, re.M))
    end = dt.datetime.fromtimestamp(ssl.cert_time_to_seconds(fields["notAfter"]), dt.timezone.utc)
    subject = fields.get("commonName", "")
    left = end - dt.datetime.now(dt.timezone.utc)
    return {**result, "ok": left.total_seconds() > 0, "protocol": protocol, "subject": subject,
            "expires": end.strftime("%Y-%m-%dT%H:%M:%SZ"), "days": f"{left.days} d"}
