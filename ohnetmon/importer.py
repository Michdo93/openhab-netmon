"""inventory.yaml (openHAB-Network-Binding-Scaffolding) nach netmon.yaml übernehmen."""

from __future__ import annotations


def from_inventory(inv: dict, current: dict | None = None) -> tuple[dict, int]:
    """Neue Geräte ergänzen; was in netmon.yaml schon steht, bleibt unverändert."""
    data = current or {"settings": {}, "systeminfo": True, "devices": []}
    data.setdefault("devices", [])
    known = {d["id"] for d in data["devices"]} | {d.get("address") for d in data["devices"]}
    added = 0
    for d in inv.get("devices") or []:
        if not d.get("enabled", True) or d["id"] in known or d.get("address") in known:
            continue
        dev = {"id": d["id"], "label": d.get("label") or d["id"], "address": d["address"]}
        if d.get("mac"):
            dev["mac"] = d["mac"]
        services = [{"id": s["id"], "port": s["port"], "label": s.get("label") or s["id"]}
                    for s in d.get("services") or [] if s.get("enabled")]
        if services:
            dev["services"] = services
        data["devices"].append(dev)
        added += 1
    return data, added
