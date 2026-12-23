# M10: car bridge v1 (v1.0 read-only, v1.1 settings + pairing page)

The car-screen bridge designed in [CAR-BRIDGE.md](CAR-BRIDGE.md): `tuxbridged` on the comma four serves openpilot's
live state to the MG Utility app on the head unit as a small, versioned JSON protocol over TLS WebSocket. No cereal
publishing, no CAN. Off by default.

- **v1.0** was read-only: `params.set` always answered `not_supported`, and the only Params it wrote were its own
  pairing/token keys.
- **v1.1** (this revision) adds **settings writes** from the car screen: an allowlist of 15 writable settings (and a
  read-only `Mads`), only while the owner has switched on **"allow changes"** on the comma (`TuxBridgeWrites`,
  default off), `offroad` keys only while parked, type/range checks, read-back, 1 write/s per client and an audit
  log line per write. It also adds a **"car screen" page in the comma's settings** (switches, pairing with QR code,
  unpair all), so nothing needs SSH any more. Contract: CONTRACT.md 5.3/5.4; review notes:
  [bridge/V1_1-REVIEW.md](bridge/V1_1-REVIEW.md).

- Contract (normative, for the app): [bridge/CONTRACT.md](bridge/CONTRACT.md)
- JSON Schema of every frame: [bridge/schema/v1.json](bridge/schema/v1.json)
- PC mock for app development: [bridge/MOCK.md](bridge/MOCK.md)

## What was built

| File (`tuxpilot/bridge/`) | What |
|---|---|
| `topics.py` | **Single source of truth** for topics: cereal services, rates, staleness, every field (type, unit, range, nullability, source cereal field) and the extractors. The schema and the topic tables in CONTRACT.md are generated from it |
| `protocol.py` | Constants: port 8473, path `/v1`, limits, error codes + close codes, the params allowlist (type, range, `when`, unit, lock param) |
| `settings.py` | v1.1: **the only path to openpilot's own params** (`SettingsWriter`): allowlist, "allow changes", locks, type/range, onroad rule, write + read-back, audit log. Also `JsonParams`, the mock's params file |
| `schema.py` | Generates `schema/v1.json` and the CONTRACT.md tables (`--write`), or checks them (`--check`) |
| `ws.py` | RFC 6455 server side on `asyncio` streams (stdlib only): upgrade, masking, fragmentation, ping/pong, close handshake, size/UTF-8/opcode checks |
| `server.py` | Sessions: hello/pair auth (3 s), max 2 clients (same token replaces), max 4 unauthenticated, per-topic latest-wins scheduling, Hz clamping, 10 req/s token bucket (3 strikes → close), 15 s liveness, slow-client cut-off. v1.1: `params.set` (1 write/s per token, the write in a thread), `features` per "allow changes" and the 1001 close when it is switched |
| `hub.py` | Latest value per topic, rebuilt at most at 20 Hz and only for subscribed topics; `seq` / `mono_ms` / staleness |
| `context.py` | Kernel Panic `context`: the device-computed `quiet` flag (8 ordered rules), mood inputs, recent events |
| `auth.py`, `store.py` | 256-bit tokens (SHA-256 stored), 2-minute one-time pairing secret + 6-digit code, per-IP exponential backoff. `store.py` writes only `TuxBridgeTokens` / `TuxBridgePairing` (refuses any other key) |
| `tls.py` | Self-signed EC P-256 certificate created on first start (`/data/params/tuxbridge/`, key mode 0600, never in git), fingerprints for pinning |
| `netif.py` | Bind address: interface (default `wlan0`) or IPv4 from `TuxBridgeInterface`; refuses `0.0.0.0`/`::` |
| `source.py` | `DeviceSM` (conflated `SubMaster`s; GPS only subscribed while a client wants it) and `FeedSM` (fed by mock/replay/tests) |
| `bridged.py` | The process: param check, `nice 10`, cert, rebinds when the Wi-Fi address changes (checked every 5 s) |
| `pair.py` | `python -m tuxpilot.bridge.pair`: QR payload + terminal QR (openpilot's own QR encoder) + 6-digit code; `--list`, `--unpair-all`, `--cancel`. The comma's car screen page uses the same functions |
| `mock.py`, `synthetic.py`, `replay.py` | The PC mock: synthetic scenarios (all states, interactive commands) or route replay (rlog/qlog/route id via `tuxpilot/tools/canlog.py` + `LogReader`), `--speed N`, looping; insecure dev options refused on a comma |
| `qr.py` | Terminal QR rendering on top of `openpilot/common/qrcode.py` |

Upstream edits (also in [PATCHES.md](PATCHES.md)): one `PythonProcess` line in
`openpilot/system/manager/process_config.py` and five keys in `openpilot/common/params_keys.h`:

| Param | Type | Flags | Default | Meaning |
|---|---|---|---|---|
| `TuxBridgeEnabled` | BOOL | PERSISTENT | `0` | Run `tuxbridged` (onroad and offroad) |
| `TuxBridgeInterface` | STRING | PERSISTENT | `wlan0` | Interface name or IPv4 address to bind |
| `TuxBridgeTokens` | JSON | PERSISTENT, DONT_LOG | - | Paired head units: token SHA-256, label, created / last seen |
| `TuxBridgePairing` | JSON | CLEAR_ON_MANAGER_START, DONT_LOG | - | Pending pairing: secret/code hashes, expiry, failure count |
| `TuxBridgeWrites` | BOOL | PERSISTENT | `0` | v1.1 "allow changes": the car screen may write the allowlisted settings |

Runtime dependencies on the device: stdlib (`asyncio`, `ssl`, `hashlib`, `secrets`, `fcntl`, ...) plus what openpilot
already ships: `pycapnp` (cereal), `cryptography` (via `PyJWT[crypto]`, only for creating the certificate),
`numpy` (only `pair.py`, through openpilot's QR module). No new packages.

## Enable it on the device

On the comma four, parked: **Settings → car screen** (next to "tuxpilot"):

| Entry | What it does |
|---|---|
| car screen link | `TuxBridgeEnabled`: runs `tuxbridged` |
| allow changes | `TuxBridgeWrites`: paired car screens may change the allowlisted settings (CONTRACT.md 5.3). Switching it reconnects connected screens |
| pair | QR code, the 6-digit code (large), the certificate check `XXXX XXXX` to compare during code pairing, the address and a 2-minute countdown. Right after switching the link on it waits for the bridge's certificate ("starting..."); without an address it says "connect to Wi-Fi or turn on tethering". One use; leaving the page cancels the code; "new code" after expiry |
| unpair all | Shows how many car screens are paired; revokes all of them after a slide-to-confirm. Connected screens are disconnected within about 1 s |

Every entry is disabled while driving, and the pairing page closes when the car starts. Code:
`tuxpilot/ui/car_screen_model.py` (logic, tested on PC) and `tuxpilot/ui/car_screen.py` (thin raylib layer, **not
rendered yet**: there is no UI build on the PC; it has to be checked on the device).

The same over SSH, offroad:

```bash
echo -n 1 > /data/params/d/TuxBridgeEnabled                   # manager starts tuxbridged within a second
cd /data/openpilot && PYTHONPATH=. python3 -m tuxpilot.bridge.pair    # QR + 6-digit code, valid 2 minutes
```

Turn on the comma's hotspot (Settings → Network → tethering), join it with the head unit, scan the QR code (or type
the code) in the app. Check: `ss -tlnp | grep 8473` must show `192.168.43.1:8473`, never `0.0.0.0:8473`.
`tuxbridged` logs to cloudlog (`tuxbridge: ...`, incl. the certificate fingerprint and auth failures).

Settings writes (v1.1) stay off until "allow changes" is switched on: `echo -n 1 > /data/params/d/TuxBridgeWrites`
(connected head units reconnect within about a second and then see `params.write`). Every write is logged to
cloudlog as `tuxbridge: params.set by '<label>' (<token id>): <key> <old> -> <new>`.

Other settings: `echo -n 192.168.43.1 > /data/params/d/TuxBridgeInterface` pins the address instead of the
interface. `python3 -m tuxpilot.bridge.pair --list` / `--unpair-all` manage paired head units. Turn it off with
`echo -n 0 > /data/params/d/TuxBridgeEnabled`. Deleting `/data/params/tuxbridge/` creates a new certificate on
the next start; every head unit then has to pair again.

## Tests

Clean-PC setup and the exact run lines: [bridge/TESTING.md](bridge/TESTING.md).

Offline, in a plain venv (no SCons build; `opendbc_repo` from any checkout):

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python "pycapnp==2.1.0" numpy zstandard "PyJWT[crypto]" "cryptography==50.0.1" \
  pytest pytest-mock jsonschema websockets
export OPENDBC_REPO=/root/projects/tuxpilot/opendbc_repo                 # if opendbc_repo/ isn't checked out
export TUXPILOT_BRIDGE_ROUTE_DIR=/root/projects/tuxpilot-wt/cache/logs/73d49d6e14131585/00000122--524c127afa
.venv/bin/python -m pytest tuxpilot/bridge                                # ~250 tests, ~95 s
.venv/bin/python -m tuxpilot.bridge.schema --check                        # schema + CONTRACT tables up to date
```

| File | Covers |
|---|---|
| `test_ws.py` | Framing: masking, 16/64-bit lengths, fragmentation (with interleaved ping), oversized frames and messages (1009), invalid UTF-8 incl. across fragments (1007), binary (1003), reserved opcodes, RSV bits, bad control frames, close codes/reasons; handshake (RFC accept key, path, method, version, key, subprotocol) |
| `test_auth.py` | Tokens (only hashes stored, eviction, revoke), pairing (one use, replay, expiry on both clocks, 5 wrong codes), backoff, the store's key restriction |
| `test_context.py` | Every `quiet` rule and their order, staleness of each input, the change flag, mood inputs, events, day rollover |
| `test_topics.py` | Mapping against real MG4 messages (cached route, segments 9 and 23): field values vs cereal, every source field exists in the cereal schema, every frame of both segments validates against the schema, `quiet` vs the alerts / lane changes / DM warnings recorded in the log |
| `test_server.py` | Over sockets: hello/welcome, Hz clamping, unknown topics, auth errors and close codes, backoff, auth timeout, pairing by secret and code, replayed and expired secrets, max clients + replacement, unauthenticated limit, request rate limit (single offence, close after 3), `params.set` refused, `params.get`/`list`, bad requests, liveness timeout and keep-alive, staleness (`age_ms`/`stale`), measured rates and on-change, immediate `context` on a quiet change, latest-wins, server shutdown; **e2e over TLS with a pinned certificate** using an independent client (`websockets`) |
| `test_gate.py` | Process config gate: param off (default) → not started, onroad or offroad; on → runs; the param keys; `bridged.main()` exits when disabled |
| `test_safety.py` | No PubMaster / pub_sock / sendcan / panda / car or control imports (syntax tree), Params writers only in `store.py` and in `settings.py`'s `SettingsWriter.write` (after `check()`), the writer refuses every param key that isn't on the allowlist, the import graph of the running modules, the device source only creates SubMasters (GPS lazily), never 0.0.0.0, mock refused on a comma |
| `test_settings.py` | v1.1, unit level: the allowlist equals the contract table, every key is a real param of that type, every row (valid values incl. bounds read back; wrong types incl. bool-for-int; out of range; `live` keys onroad and unknown; `offroad` keys refused onroad and unknown), writes disabled, locks, read-only `Mads`, reason order, read-back mismatch, the audit line, the mock's params file |
| `test_writes.py` | v1.1 over sockets: `features` per "allow changes", 1001 close and reconnect when it is switched (and writes stop at once), write + read-back + audit, onroad/offroad/unknown gating, `params.list` `writable`/`reason`/`unit`, every error keeps the connection, the 1 write/s limit (per token, survives a reconnect, no strike), read-back mismatch, v1.0 behaviour with writes off, every writable key end to end |
| `test_mock.py` | Mock + pair CLI as separate processes over TLS with pinning, insecure dev mode, TLS mock refuses plain clients and system-CA validation, route replay, interactive commands reaching every `quiet` reason, the terminal QR decoded back with openpilot's QR decoder; v1.1: `--allow-writes`, values kept in the state dir across restarts, `--reset-params`, the `writes on/off` command |
| `tuxpilot/tests/test_car_screen.py` | v1.1 car screen page logic: waits for the certificate (never creates it), gives up after 30 s, no network → address, QR payload equals the CLI's, code/certificate check/countdown, expiry, one use (paired + label), 5 wrong codes, leaving the page cancels only its own code, unpair all, offroad-only entries; end to end with the real server (QR and code pairing, replay refused, unpair all disconnects with 4401); static checks of the raylib layer and the settings hook |
| `test_schema.py` | Committed schema and CONTRACT.md tables (topics, params allowlist, errors) equal what the code generates; every JSON example in CONTRACT.md is a valid frame; the v1.1 examples, every error code and `reason` are documented |

## Resource budget (measured on PC)

Mock, TLS, synthetic `drive` scenario, one client subscribed to every default topic at its default rate (`drive`,
`lead`, `path` 10 Hz; `dm` 2; `car`, `context` 1; `device` 0.5; `alert` on change; no `gps`). AMD Ryzen 9 9950X,
shared machine under load (load average about 10). CPU from `/proc/<pid>/stat` over 60 s; bytes counted at the
WebSocket layer on the client.

| Case | CPU (one core) | RSS | Traffic |
|---|---|---|---|
| No client (hub loop drops to 5 Hz, context tracking only) | 0.25 % | 49 MB | - |
| 1 client, default rates | 1.4 % | 49 MB | 184 kbit/s, 34.7 frames/s |
| Route replay (MG4 segment 23), 1 client | 2.1 % | 129 MB (replay decoder, mock only) | 192 kbit/s |

Pure server work per 20 Hz tick (micro-benchmark): rebuilding all default topics 0.11 ms + JSON 0.01 ms, i.e.
0.24 % of a core; the rest is asyncio, TLS and syscalls. The mock's synthetic generator adds about 0.14 %.

Against the design budget (< 3 % of one core, < 60 MB, < 200 kbit/s): RSS and traffic fit. `path` is ~60 % of the
traffic (1.4 KB per frame); an app that needs less can subscribe it at 5 Hz. CPU on the comma's cores will be a
few times the PC figure, so the 3 % has to be measured on the device (below).

## Known limitations

- No mDNS: the app uses the host from the QR code (fallback `192.168.43.1`, the comma hotspot).
- Code pairing has a trust-on-first-use gap for the certificate (CONTRACT.md 4.2); QR pairing doesn't. The car
  screen page shows the `XXXX XXXX` check for it.
- The car screen page (v1.1) was rendered on PC only (536x240, headless raylib, stubbed `ui_state` and Params), not on a
  device. Touch, swiping and scanning the QR code with a phone are unchecked.
- Settings writes are logged (cloudlog), but there is no on-device history the app can show.
- `car` only has `carState` fields until `tuxCarState` exists (SIGNALS.md). On the MG4 port `battery_level` is
  likely `null` (`fuelGauge` unset) and `cruise_enabled` was false while engaged in the recorded route.
- Day counters in `context` (`disengagements_today`, `km_engaged_today`) restart with the process and aren't persisted.
- Pairing expiry also uses wall time (so a file store can't outlive a reboot); a clock jump of more than the TTL
  during the 2 minutes cancels the pairing.
- Up to 4 unauthenticated connections can be held open for 3 s each, so a hostile client on the hotspot could keep
  others from connecting (not from driving). WPA2 is the first line here.
- Route ids in the mock need comma's API to list the files (internet); local rlog/qlog paths don't.

## What needs the device to verify

1. Manager starts `tuxbridged` only with `TuxBridgeEnabled=1` (onroad and offroad) and stops it when cleared; the
   process runs at nice 10; a crash is restarted and nothing else is affected.
2. The real SCons build with the four new `params_keys.h` keys (not run here). Checked on PC: the `keys` table
   compiles with g++ (C++20) and the new entries have the intended flags/types/defaults, with only the generated
   cereal enum stubbed; the Python tests read the same header.
3. `wlan0` has `192.168.43.1` with tethering on; `ss -tlnp` shows only that address; the port isn't reachable over
   LTE; switching tethering off/on rebinds within 5 s.
4. `/data/params/tuxbridge/` is created and writable; `cryptography` from the device venv creates the certificate.
5. `SubMaster` on the device: every service in `topics.SERVICES` exists and conflates; `gpsLocationExternal` is
   only subscribed while a client wants `gps`.
6. Soak over a full drive, with and without a connected client: CPU (target < 3 % of one core), RSS (< 60 MB),
   thermals, and openpilot's own timing (`controlsState` / `modelV2` frame drops) unchanged.
7. Head unit (Android 9): TLS 1.2 with the EC P-256 certificate, pinning, WebSocket client, staying connected
   across tethering hiccups.
8. `quiet` against real alerts while driving (compare the app's log with the drive's qlog).
9. v1.1: the car screen page renders and works on the comma four (switches, QR readable by the head unit's camera,
   code size, countdown, disabled while driving, unpair all), the UI process can read the bridge's certificate dir
   and write `TuxBridgePairing`, and a write from the head unit changes the real param and takes effect (e.g.
   `QuietMode` within 2.5 s while driving, `IsLdwEnabled` refused while driving).
