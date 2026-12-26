# openhab-netmon

Network monitoring with openHAB 5 from a single YAML file.

`openhab-netmon` turns a description of your network into ready-to-use openHAB files (things,
items, sitemap, persistence, `exec.whitelist` and rules) for the **Network, SNMP, Systeminfo and
Exec bindings**, ships small **measurement probes** (packet loss, jitter, TLS certificates) and
evaluates the result: **status with exit code**, **availability report** and a look at openHAB's
own **metrics**.

It is the software for the German book *openHAB Network Monitoring* by Michael Christian
Dörflinger. Labels and messages are German.

```
network scan ──> inventory.yaml ──> netmon.yaml ──> out/ ──> $OPENHAB_CONF
(openHAB-Network-Binding-Scaffolding)  (you edit)   (ohnetmon render)
```

## Requirements

- Python 3.10+, `ping` (iputils), `openssl`; `snmp` (Net-SNMP tools) for `snmp-scan`
- openHAB 5 with the add-ons Network, SNMP, Exec, Systeminfo, JSONPath transformation, a
  persistence service (rrd4j) and, for `ohnetmon metrics`, the Metrics integration
- JavaScript Scripting or Python Scripting if you choose those rule languages

Tested with openHAB 5.3.0.

## Installation

```bash
sudo apt install python3-venv          # Debian, Ubuntu, Raspberry Pi OS
sudo python3 -m venv /opt/openhab-netmon
sudo /opt/openhab-netmon/bin/pip install openhab-netmon
sudo ln -s /opt/openhab-netmon/bin/ohnetmon /usr/local/bin/ohnetmon
```

Update: `sudo /opt/openhab-netmon/bin/pip install -U openhab-netmon`

## Quick start

```bash
ohnetmon init                          # sample netmon.yaml, or:
ohnetmon import inventory.yaml         # take over a network scan
ohnetmon snmp-scan router --write      # list interfaces and add the active ones
ohnetmon render --rules js             # dsl | js | python | none  -> out/
```

Check `out/`, then copy it to `$OPENHAB_CONF`. Two files need care: append
`out/misc/exec.whitelist` to your own, and merge `out/persistence/rrd4j.persist` if you already
have one. Nothing is written into openHAB by the tool itself.

## Commands

| Command | Purpose |
|---|---|
| `init` | create a sample `netmon.yaml` |
| `import FILE` | add devices from `inventory.yaml`; existing entries stay untouched |
| `snmp-scan DEVICE [--write]` | list interfaces via SNMP v1/v2c/v3 |
| `render [--rules LANG] [--templates DIR]` | generate and validate the openHAB files |
| `validate` | check the generated files again |
| `probe ping\|tcp\|tls\|dns HOST` | one line of JSON for the Exec binding |
| `status [--json] [--things]` | state of all devices; exit code 0 ok, 1 warning, 2 critical, 3 error |
| `report [--hours N] [--json] [--file F]` | availability, outages, latency from persistence |
| `wake DEVICE` | Wake-on-LAN through the thing action of the Network binding |
| `metrics [--top N] [--names]` | heap, threads, events and the most expensive rules |

`status`, `report`, `wake` and `metrics` read `OPENHAB_URL` and `OPENHAB_TOKEN` from the
environment (see `.env.example`).

## netmon.yaml

| Device field | Meaning |
|---|---|
| `id`, `label`, `address`, `mac` | identity; `mac` enables Wake-on-LAN |
| `critical` | part of the AND group `NM_gCritical`; exit code 2 when offline |
| `monitor: false` | absence is normal (phone, PC): no outage message |
| `depends_on` | device on the path; while it is offline, this device is not reported |
| `arp` | use ARP pings (phones) |
| `services` | TCP ports |
| `http` | URLs; online means HTTP status below 400 |
| `tls` | days until the certificate expires |
| `quality` | packet loss, jitter, P95 via `ohnetmon probe ping` |
| `snmp` | v1/v2c/v3, `interfaces` with data rates, `host: true` for load and memory |

`examples/labor.yaml` uses every field.

## Generated rules

1. **Outages**: every 15 s all items in `NM_gMonitored` are checked. A device is reported once,
   after `offline_after` seconds, and only while everything it depends on is reachable. Its return
   is reported with the duration. Messages go to `NM_Message`; add your notification service there.
2. **Data rates**: turns the 64-bit SNMP counters into `Number:DataTransferRate`; counter resets
   are ignored.

## Security

- The generated things contain SNMP credentials. Keep `netmon.yaml` and `out/` out of public
  repositories; prefer SNMPv3 and read-only access.
- `exec.whitelist` contains complete commands without placeholders, so items cannot inject
  anything.
- The probes run without root rights.

## Tests

```bash
pip install -e .[test] && pytest -q
```

## Support

If this project helps you: [Buy me a coffee](https://buymeacoffee.com/Michdo93)

## License

MIT
