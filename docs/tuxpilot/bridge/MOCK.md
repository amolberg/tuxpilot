# Car bridge mock: develop the app without a comma

`python -m tuxpilot.bridge.mock` runs the **same server code** as `tuxbridged` on the comma
([CONTRACT.md](CONTRACT.md), `tuxpilot.bridge.v1`), fed by a synthetic scenario or a recorded drive instead of
the car. Pairing, tokens, TLS pinning, rate limits, `quiet` rules: all identical. Any Linux PC (or WSL) with
Python 3.12 works; no comma device, no openpilot build.

## Quick start

Running the tests, or a dependency problem on a clean PC: see [TESTING.md](TESTING.md) for the full dev setup.

From a checkout of the TuxPilot openpilot repo (branch `tuxpilot`):

```bash
uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python "pycapnp==2.1.0" numpy zstandard "PyJWT[crypto]"
export OPENDBC_REPO=/path/to/opendbc_repo     # only if the opendbc_repo/ submodule isn't checked out
.venv/bin/python -m tuxpilot.bridge.mock      # wss://127.0.0.1:8473/v1, synthetic "tour" scenario, prints a pairing
.venv/bin/python -m tuxpilot.bridge.pair --state-dir ~/.cache/tuxpilot/bridge-mock   # a fresh pairing (QR + code)
```

The mock prints the URL, the certificate pin (`cert_sha256`), and a pairing payload (the exact QR JSON) with a
6-digit code, valid 10 minutes in the mock (2 minutes on the device). Feed that JSON to the app the way the QR
scanner would, or render the QR with the `pair` command (it draws it in the terminal).

To reach the mock from a phone or the head unit on your LAN, bind all interfaces (**mock only**; the device never
does this): `--host 0.0.0.0`. The QR payload then says `<this PC's LAN IP>`; put the real IP in with
`pair --host 192.168.1.23`.

## Data sources

| Option | What you get |
|---|---|
| (default) `--scenario tour` | A 98 s loop through everything: offroad → startup → manual driving → engaged cruise → lead car → lane change left (pre, blocked by blind spot, starting, finishing) → DM warnings 1 and 2 → critical alert with soft disable → takeover → re-engage (relaxed) → stop. Every `quiet` reason except `no_data` shows up |
| `--scenario drive / lead / lane_change / alert / blindspot / disengage / dm / offroad` | One situation on a short loop |
| `--interactive` | Type commands on stdin to force a state (overrides the scenario until `resume`): `offroad`, `onroad`, `engage`, `disengage`, `speed 80`, `set 100`, `lead 30` / `lead off`, `lc pre left`, `lc starting left`, `lc off`, `blindspot right`, `alert critical` / `alert prompt` / `alert off`, `dm 2`, `personality relaxed`, `pause` (no messages at all: every topic goes `stale`, `context` goes `no_data`), `autoalerts off` (lane changes and DM warnings without the alert openpilot normally shows with them, so `quiet_reason` becomes `lane_change` / `dm_warning` instead of `alert`), `resume`, `help` |
| `--route LOG...` | Replay a real drive: rlog/qlog files, directories, or public route ids like `73d49d6e14131585/00000122--524c127afa/20:26` (downloaded into `$TUXPILOT_CACHE/logs`, default `~/.cache/tuxpilot`). Loops; `--no-loop` stops at the end |
| `--speed N` | Play the scenario or the route N times faster |

For `no_data` and staleness use `--interactive` and `pause`. For "bridge offline", stop the mock: the app must
then treat `context` as quiet.

## Settings writes (v1.1)

By default the mock behaves like a comma with "allow changes" **off**: `welcome.features` has no `params.write`,
`params.set` answers `not_supported`, and every `params.list` entry has `writable: false` with a `reason`.

| Option | Effect |
|---|---|
| `--allow-writes` | "allow changes" on: `params.write` in `features`, `params.set` works with every rule of CONTRACT.md 5.4 (allowlist, locks, type/range, onroad, 1 write/s, read-back) |
| `--params '{"QuietMode": true}'` | Initial values (on top of the built-in defaults) |
| `--reset-params` | Forget the values the app wrote |
| `writes on` / `writes off` (with `--interactive`) | Switch "allow changes" while running: connected apps are closed with 1001 and reconnect with the new `features` |

Values the app writes are kept in `<state-dir>/params.json` across mock restarts and win over `--params`. The
onroad rule uses the scenario's `deviceState`: `offroad` keys can only be written while the scenario is offroad
(`--scenario offroad`, or `offroad` in `--interactive`), and `pause` makes the onroad state unknown, which counts
as onroad. To try a locked key: `--params '{"AlwaysOnDMLock": true}'`.

```bash
.venv/bin/python -m tuxpilot.bridge.mock --scenario offroad --allow-writes --interactive
```

## Insecure dev options (mock only)

Refused on a comma device, and printed with a warning:

- `--insecure-no-tls`: plain `ws://` instead of `wss://` (e.g. to look at frames with a proxy).
- `--dev-token TOKEN`: also accept this fixed token in `hello`, no pairing needed.

```bash
.venv/bin/python -m tuxpilot.bridge.mock --insecure-no-tls --dev-token devtoken --scenario lane_change
```

The app must not ship with a way to turn TLS off or to skip pinning.

## A minimal client

`pip install websockets`, then with the QR payload JSON as the argument:

```python
import asyncio, hashlib, json, ssl, sys
import websockets

async def main(payload_json: str):
  qr = json.loads(payload_json)
  ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
  ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE      # no CA: we pin instead
  url = f"wss://{qr['host']}:{qr['port']}/v1"
  async with websockets.connect(url, ssl=ctx, subprotocols=["tuxpilot.bridge.v1"]) as ws:
    der = ws.transport.get_extra_info("ssl_object").getpeercert(binary_form=True)
    if hashlib.sha256(der).hexdigest() != qr["cert_sha256"]:
      raise SystemExit("certificate pin mismatch")
    await ws.send(json.dumps({"t": "pair", "v": 1, "secret": qr["pairing_secret"], "label": "my laptop"}))
    token = json.loads(await ws.recv())["token"]                    # store this; next time just send hello
    await ws.send(json.dumps({"t": "hello", "v": 1, "token": token, "app": "example"}))
    print(json.loads(await ws.recv())["t"])                          # welcome
    await ws.send(json.dumps({"t": "sub", "v": 1, "topics": {"drive": 2, "context": 1, "alert": 0}}))
    for _ in range(8):
      print(await ws.recv())

asyncio.run(main(sys.argv[1]))
```

## State and files

`--state-dir` (default `~/.cache/tuxpilot/bridge-mock`) holds the mock's certificate and key, the paired tokens
(`TuxBridgeTokens.json`, hashes only), the pending pairing and the settings the app wrote (`params.json`). The certificate stays the same across mock restarts,
so a paired app keeps working. `pair --list`, `pair --unpair-all` and `pair --cancel` work on it like on the device.

## Validating your frames

[`schema/v1.json`](schema/v1.json) (JSON Schema 2020-12) describes every frame: validate what the app sends against
`#/$defs/client` and what it receives against `#/$defs/server`. The schema is strict (no unknown fields) so that our
tests catch drift; the app itself must still ignore unknown fields at runtime (CONTRACT.md section 10).
