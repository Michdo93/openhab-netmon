"""Modell -> openHAB-Dateien (Jinja2). Die Ausgabe spiegelt $OPENHAB_CONF."""

from __future__ import annotations

import json
from pathlib import Path

from jinja2 import ChoiceLoader, Environment, FileSystemLoader, StrictUndefined

TEMPLATES = Path(__file__).parent / "templates"
COMMON = {
    "netmon.things.j2": "things/netmon.things",
    "netmon.items.j2": "items/netmon.items",
    "netmon.sitemap.j2": "sitemaps/{sitemap}.sitemap",
    "exec.whitelist.j2": "misc/exec.whitelist",
}
RULES = {
    "dsl": ("netmon.rules.j2", "rules/netmon.rules"),
    "js": ("netmon.js.j2", "automation/js/netmon.js"),
    "python": ("netmon.py.j2", "automation/python/netmon.py"),
}


def quote(value) -> str:
    """Zeichenkette in doppelten Anführungszeichen, gültig in DSL, JavaScript und Python."""
    return json.dumps(str(value), ensure_ascii=False)


def environment(own: Path | None = None) -> Environment:
    loaders = [FileSystemLoader(str(own))] if own else []
    env = Environment(loader=ChoiceLoader([*loaders, FileSystemLoader(str(TEMPLATES))]),
                      undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True,
                      keep_trailing_newline=True, autoescape=False)
    env.filters["q"] = quote
    env.filters["fromjson"] = json.loads
    return env


def render(model: dict, lang: str, out: Path, own: Path | None = None) -> list[Path]:
    env, st = environment(own), model["settings"]
    jobs = dict(COMMON)
    if st["persistence"]:
        jobs["netmon.persist.j2"] = "persistence/{persistence}.persist"
    if lang != "none":
        jobs[RULES[lang][0]] = RULES[lang][1]
    written = []
    for template, target in jobs.items():
        path = out / target.format(**st)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(env.get_template(template).render(**model, P=st["prefix"]),
                        encoding="utf-8")
        written.append(path)
    for other, (_, target) in RULES.items():     # nur eine Sprache darf aktiv sein
        if other != lang:
            (out / target).unlink(missing_ok=True)
    return written
