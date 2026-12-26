import json
import re
from pathlib import Path

import pytest

from ohnetmon import api, cli, config, importer, probe, report
from ohnetmon.render import render
from ohnetmon.validate import check, check_dir

FULL = {
    "settings": {"offline_after": 45},
    "devices": [
        {"id": "router", "label": 'Router "Keller"', "address": "192.168.50.1", "critical": True,
         "snmp": {"interfaces": [{"index": 3, "id": "wan", "label": "Internet"}]}},
        {"id": "nas", "label": "NAS", "address": "192.168.50.10", "depends_on": "router",
         "mac": "02-50-00-00-00-10", "services": [{"id": "smb", "port": 445}],
         "http": [{"id": "web", "url": "http://192.168.50.10/"}],
         "tls": [{"id": "https", "port": 443}], "quality": True,
         "snmp": {"version": "v3", "user": "u", "auth_passphrase": "a" * 8,
                  "priv_passphrase": "p" * 8, "host": True}},
        {"id": "handy", "label": "Handy", "address": "handy.local", "monitor": False,
         "arp": True},
        {"id": "alt", "label": "Alt", "address": "192.168.50.99", "enabled": False},
    ],
    "speedtest": {"url": "http://203.0.113.10/", "file": "10M.iso"},
    "systeminfo": True,
}


@pytest.mark.parametrize("lang,path", [("dsl", "rules/netmon.rules"),
                                       ("js", "automation/js/netmon.js"),
                                       ("python", "automation/python/netmon.py")])
def test_render_and_validate(tmp_path, lang, path):
    files = render(config.model(FULL), lang, tmp_path)
    assert tmp_path / path in files
    assert check_dir(tmp_path, "netmon") == []
    text = (tmp_path / path).read_text()
    assert "NM_nas_smb_Online" in text and "NM_handy_Online" not in text
    assert r'Router \"Keller\"' in text
    if lang == "python":
        compile(text, path, "exec")


def test_only_one_rule_language(tmp_path):
    render(config.model(FULL), "dsl", tmp_path)
    render(config.model(FULL), "js", tmp_path)
    assert not (tmp_path / "rules/netmon.rules").exists()


def test_disabled_device_and_mac():
    m = config.model(FULL)
    assert [d["id"] for d in m["devices"]] == ["router", "nas", "handy"]
    assert m["devices"][1]["mac"] == "02:50:00:00:00:10"


@pytest.mark.parametrize("device,message", [
    ({"id": "a", "address": "x", "depends_on": "b"}, "gibt es nicht"),
    ({"id": "a", "address": "x", "depends_on": "a"}, "Kreis"),
    ({"id": "a", "address": "x; rm"}, "address"),
    ({"id": "A-1", "address": "x"}, "id darf"),
    ({"id": "a", "address": "x", "mac": "12"}, "MAC"),
    ({"id": "a", "address": "x", "farbe": 1}, "farbe"),
    ({"id": "a", "address": "x", "snmp": {"version": "v3"}}, "user"),
])
def test_config_errors(device, message):
    with pytest.raises(config.ConfigError, match=message):
        config.model({"devices": [device]})


def test_validator_finds_errors():
    errors = check('Thing exec:command:x "X" @ "Y" [ command="ls", interval=5 ]\n',
                   'Switch A "a" (gX) { channel="network:pingdevice:n:online" }\nSwitch A "b"\n',
                   "sitemap s {\n Text item=B\n", "")
    text = "\n".join(errors)
    for part in ("whitelist", "network:pingdevice:n:online", "A ist doppelt", "gX", "B gibt",
                 "Klammern"):
        assert part in text


def test_probe_statistics():
    r = probe.evaluate([10, 12, 11, 40], 5)
    assert (r["loss"], r["jitter"], r["max"], r["p95"]) == (
        "20.0 %", "10.67 ms", "40.00 ms", "40.00 ms")
    assert probe.evaluate([], 3) == {"ok": False, "sent": 3, "received": 0, "loss": "100.0 %"}
    with pytest.raises(ValueError):
        probe.tcp("-oProxyCommand", 1)


def test_availability():
    r = report.availability([(0, True), (60, False), (90, True)], 0, 120)
    assert r["percent"] == 75 and r["outages"] == [(60, 90)] and r["mttr"] == 30
    r = report.availability([(50, False)], 0, 100)
    assert r["known"] == 50 and r["percent"] == 0 and r["longest"] == 50
    assert report.availability([], 0, 100)["percent"] is None


def test_overview_exit_codes():
    m = config.model(FULL)
    st = {k: "ON" for k in ("NM_router_Online", "NM_router_wan_Link", "NM_nas_Online",
                            "NM_nas_smb_Online", "NM_nas_web_Online", "NM_handy_Online")}
    assert api.overview(m, st)[1] == 0
    assert api.overview(m, {**st, "NM_handy_Online": "OFF"})[1] == 0
    assert api.overview(m, {**st, "NM_nas_smb_Online": "OFF"})[1] == 1
    assert api.overview(m, {**st, "NM_router_Online": "OFF"})[1] == 2


def test_metrics_parser():
    rows = api.parse_metrics('# TYPE a counter\na_total{x="1",y="b c"} 2.5\nb 1.0E3\n')
    assert rows == [("a_total", {"x": "1", "y": "b c"}, 2.5), ("b", {}, 1000.0)]


def test_import_keeps_existing(tmp_path):
    inv = {"devices": [
        {"id": "nas", "label": "NAS neu", "address": "192.168.50.10"},
        {"id": "druck", "label": "Druck", "address": "192.168.50.20",
         "services": [{"id": "raw", "port": 9100, "enabled": True},
                      {"id": "x", "port": 1, "enabled": False}]}]}
    data, added = importer.from_inventory(inv, {"devices": [
        {"id": "nas", "label": "Mein NAS", "address": "192.168.50.10"}]})
    assert added == 1 and data["devices"][0]["label"] == "Mein NAS"
    assert [s["id"] for s in data["devices"][1]["services"]] == ["raw"]


def test_cli_init_and_render(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init"]) == 0
    assert cli.main(["render", "--rules", "js"]) == 0
    assert cli.main(["init"]) == 3
    assert cli.main(["probe", "tcp", "127.0.0.1", "--port", "1"]) == 1
    last = [z for z in capsys.readouterr().out.splitlines() if z.startswith("{")][-1]
    assert json.loads(last)["ok"] is False


def test_lines_fit_and_no_tabs():
    for f in Path(cli.__file__).parent.glob("*.py"):
        for line in f.read_text().splitlines():
            assert len(line) <= 100 and not re.search(r"\t", line)


def test_wake_finds_action_with_signature_suffix(monkeypatch):
    calls = []

    class FakeActions:
        def __init__(self, client):
            pass

        def getActions(self, uid):
            return [{"actionUid": "network.sendWakeOnLanPacketViaIp#ab12"},
                    {"actionUid": "network.sendWakeOnLanPacketViaMac#ab12"}]

        def executeAction(self, uid, action, body):
            calls.append((uid, action))

    monkeypatch.setattr(api, "Actions", FakeActions)
    api.wake(None, {"id": "pc", "mac": "02:50:00:00:00:60"})
    assert calls == [("network:pingdevice:pc", "network.sendWakeOnLanPacketViaMac#ab12")]
