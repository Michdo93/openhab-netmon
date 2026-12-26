"""Verfügbarkeit und Ausfälle aus der Persistence berechnen."""

from __future__ import annotations

import datetime as dt
import statistics

from openhab import Persistence

UTC = dt.timezone.utc


def availability(samples: list[tuple[float, bool]], start: float, end: float) -> dict:
    """samples: (Zeit, erreichbar), zeitlich sortiert. Jeder Wert gilt bis zum nächsten.

    Zeit vor dem ersten Wert ist unbekannt und zählt nicht mit.
    """
    up = down = 0.0
    outages, open_since = [], None
    points = [(max(t, start), ok) for t, ok in samples if t <= end]
    for (t, ok), nxt in zip(points, [p[0] for p in points[1:]] + [end]):
        span = max(0.0, nxt - t)
        if ok:
            up += span
            if open_since is not None:
                outages.append((open_since, t))
                open_since = None
        else:
            down += span
            open_since = t if open_since is None else open_since
    if open_since is not None:
        outages.append((open_since, end))
    outages = [(a, b) for a, b in outages if b > a]
    known = up + down
    longest = max((b - a for a, b in outages), default=0.0)
    return {"percent": 100 * up / known if known else None, "known": known, "down": down,
            "outages": outages, "longest": longest,
            "mttr": down / len(outages) if outages else 0.0}


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, round(p / 100 * len(ordered) + 0.5) - 1))]


def history(client, item: str, service: str, start: dt.datetime, end: dt.datetime) -> list:
    fmt = "%Y-%m-%dT%H:%M:%S.000Z"
    data = Persistence(client).getItemPersistenceData(
        item, serviceID=service, startTime=start.strftime(fmt), endTime=end.strftime(fmt),
        boundary=True)
    return [(p["time"] / 1000, p["state"]) for p in data.get("data") or []]


def _on(value: str) -> bool | None:
    if value in ("ON", "OFF"):
        return value == "ON"
    try:                       # rrd4j liefert Mittelwerte zwischen 0 und 1
        return float(value) >= 0.5
    except ValueError:
        return None


def build(client, model: dict, hours: float, service: str | None = None) -> list[dict]:
    service = service or model["settings"]["persistence"] or "rrd4j"
    end = dt.datetime.now(UTC)
    start = end - dt.timedelta(hours=hours)
    rows = []
    for d in model["devices"]:
        targets = [(d["label"], f"{d['item']}_Online", f"{d['item']}_Latency")]
        targets += [(f"{d['label']} – {s['label']}", f"{d['item']}_{s['id']}_Online", None)
                    for s in d["services"] + d["http"]]
        for label, item, latency in targets:
            raw = history(client, item, service, start, end)
            samples = [(t, _on(v)) for t, v in raw if _on(v) is not None]
            row = {"label": label, "item": item,
                   **availability(samples, start.timestamp(), end.timestamp())}
            if latency:
                ms = [float(str(v).split()[0]) for _, v in
                      history(client, latency, service, start, end) if str(v)[:1].isdigit()]
                if ms:
                    row.update(median=statistics.median(ms), p95=percentile(ms, 95))
            rows.append(row)
    return rows


def _clock(t: float) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%d.%m. %H:%M:%S")


def duration(seconds: float) -> str:
    s = int(round(seconds))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    return f"{s // 3600} h {s % 3600 // 60:02d} min"


def markdown(rows: list[dict], hours: float) -> str:
    out = [f"# Verfügbarkeit, Zeitraum {hours:g} h", "",
           "| Ziel | Verfügbar | Ausfälle | Ausfallzeit | Längster | Median | P95 |",
           "|---|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        pct = "–" if r["percent"] is None else f"{r['percent']:.2f} %"
        lat = [f"{r[k]:.2f} ms" if k in r else "–" for k in ("median", "p95")]
        out.append(f"| {r['label']} | {pct} | {len(r['outages'])} | {duration(r['down'])} | "
                   f"{duration(r['longest'])} | {lat[0]} | {lat[1]} |")
    lines = [f"- {_clock(a)} bis {_clock(b)} – {r['label']} ({duration(b - a)})"
             for r in rows for a, b in r["outages"]]
    if lines:
        out += ["", "## Ausfälle", "", *sorted(lines)]
    return "\n".join(out) + "\n"
