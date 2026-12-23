# Car-screen bridge design (comma four ↔ MG head unit)

Status: design (Phase 1, M4). **v1.0 (read-only) is implemented** (M10), and **v1.1 adds the allowlisted settings
writes of section 6** (off unless the owner switches on "allow changes" on the comma): see
[M10-BRIDGE.md](M10-BRIDGE.md) and the normative contract [bridge/CONTRACT.md](bridge/CONTRACT.md), which supersedes
the protocol sketch in section 4 and the rules in section 6 where they differ (they shipped as protocol v1.1, not
v2).

Goal: the MG Utility Android app (head unit, Android 9 / API 28, MediaTek MT2712, 1920x720 screen) gets a
"Comma" plugin that **mirrors openpilot live** and, later, **edits allowlisted settings**. The same feed gives
Kernel Panic mode its context. The bridge never influences driving.

## 1. Principles

1. **Observe, don't control.** The bridge has no path into openpilot's control loop: no cereal publishing, no
   joystick, no CAN. If it crashes or misbehaves, openpilot drives exactly the same.
2. **Read-only first.** v1.0 had no write operations at all. Settings writes came in v1.1, allowlisted, off by
   default, and only when it's safe to apply them (section 6, CONTRACT.md 5.4).
3. **Stable contract, not raw cereal.** The app sees a small, versioned JSON schema we own, not capnp structs.
   Upstream cereal churn is absorbed in one mapping file on the device.
4. **Cheap.** It must not cost the real-time processes anything measurable: low priority, conflated
   subscriptions, server-side rate limits, latest-value-wins when the client is slow.
5. **Local only.** It listens only on the Wi-Fi link to the head unit, never on LTE. No cloud.

## 2. Network

| Option | How | Pros | Cons |
|---|---|---|---|
| **A. comma hotspot (recommended)** | comma four enables tethering (AGNOS/NetworkManager "Hotspot", WPA2; `wifi_manager.set_tethering_active`). The head unit joins it as a Wi-Fi client | The head unit also gets internet over the comma's LTE/eSIM (useful for the app); the device controls the network; a stable subnet | Tethering must be on whenever the car is on; LTE data use if the head unit browses (use `GsmMetered`, and the app should stay light) |
| B. head-unit hotspot | The comma joins the head unit's hotspot as a client | No tethering on the comma | Not every MG head-unit build offers a hotspot; the comma loses its own uplink choice; the subnet can change |

The bridge binds only to the hotspot interface address (option A) or the Wi-Fi client address (B). It never
binds `0.0.0.0`, so it's never reachable over LTE. The app finds the device with mDNS (`_tuxbridge._tcp`), or uses
the fixed hotspot gateway IP as a fallback.

## 3. On-device service: `tuxbridged`

- Code: `tuxpilot/bridge/` (TuxPilot-owned). Registered as a `PythonProcess("tuxbridged", "tuxpilot.bridge.bridged",
  enabled_when=TuxBridgeEnabled param)` in `system/manager/process_config.py`. That's a one-line upstream edit,
  listed in PATCHES.md. It runs onroad **and** offroad (settings are edited while parked).
- Process: one asyncio process, `nice 10`, no core pinning. It subscribes with `SubMaster` (conflated) to the
  services below and serves a single WebSocket endpoint (`wss://<ip>:8473/v1`, port TBD).
- Resource budget: < 3 % of one core, < 60 MB RSS, < 200 kbit/s at default rates. It's measured on device with
  the stock `proclogd`/`deviceState` before it ever ships.
- Failure behavior: manager restarts it on crash. The app shows "bridge offline". Nothing else is affected.
- Why not reuse `webrtcd`? `system/webrtc/webrtcd.py` already streams cereal over WebRTC for comma connect.
  But it can also **publish** incoming services (e.g. `testJoystick`), it pulls in aiortc, and WebRTC is heavy
  on an Android 9 head unit. We may reuse it later for an *optional* road-camera stream (video only, no
  incoming services), not for state or settings.

### Live state sources (cereal services → bridge topics)

| Bridge topic | Default / max Hz | Source services (rate) | Content (flattened) |
|---|---|---|---|
| `drive` | 10 / 20 | `carState` (100), `selfdriveState` (100), `controlsState` (100), `carControl` (100) | speed, cruise set speed, engaged/enabled state, personality, gear, blinkers, **blindspot L/R**, steering angle, gas/brake pressed, standstill |
| `alert` | on change (≤ 10) | `selfdriveState` (alertText1/2, alertStatus, alertSize, alertType), `onroadEvents` (1) | active alert, its priority/status, and an `active` boolean. Drives the Kernel Panic "quiet" rule |
| `lead` | 10 / 20 | `radarState` (20) `leadOne/leadTwo`, `longitudinalPlan` (20) | lead present, distance, relative speed, planned accel/speed |
| `path` | 10 / 20 | `modelV2` (20) | lane lines + road edges + planned path, decimated to ~12 points each (metres, car frame), lane-line probabilities |
| `dm` | 2 / 5 | `driverMonitoringState` (20) | awareness, distracted flags, `isActiveMode` |
| `car` | 1 / 2 | `carState` + TuxPilot `tuxCarState` (future, see SIGNALS.md "Not in CarState") | doors, seatbelt, (later) TPMS, SOC, lights, wipers |
| `device` | 0.5 / 1 | `deviceState` (2), `managerState` (2), `peripheralState` (2) | onroad/offroad, temperatures, thermal status, network, free space, openpilot version/branch |
| `gps` | off / 1 | `gpsLocationExternal` (10) | position/speed/bearing. **Off by default (privacy)**; the app has to request it explicitly |
| `context` | 1 / 2 | derived (all of the above) | the Kernel Panic feed (section 7) |

Topic payloads are generated from one mapping file (`tuxpilot/bridge/topics.py`), and the schema
(`docs/tuxpilot/bridge/schema/v1.json`, JSON Schema) is generated from it and tested. A cereal field rename breaks a
unit test, not the app.

## 4. Protocol (`tuxpilot.bridge.v1`, JSON over WebSocket)

All frames are JSON objects with `t` (type) and `v` (protocol major version). Client → server:

```jsonc
{"t": "hello", "v": 1, "app": "mg-utility", "app_version": "1.2.0", "token": "<bearer>"}
{"t": "sub", "v": 1, "topics": {"drive": 10, "alert": 0, "lead": 10, "path": 5}}   // Hz; 0 = on change
{"t": "unsub", "v": 1, "topics": ["path"]}
{"t": "params.get", "v": 1, "id": 7, "keys": ["LongitudinalPersonality", "IsMetric"]}
{"t": "params.list", "v": 1, "id": 8}                     // the allowlist + current values + whether writable now
{"t": "params.set", "v": 1, "id": 9, "key": "LongitudinalPersonality", "value": 2}   // v2 only
{"t": "ping", "v": 1}
```

Server → client:

```jsonc
{"t": "welcome", "v": 1, "server": "tuxbridged", "server_version": "1.0.0", "features": ["state", "params.read"],
 "device": {"onroad": true, "op_version": "1.0.1", "branch": "tuxpilot"}, "limits": {"max_hz": 20, "max_clients": 2}}
{"t": "state", "v": 1, "topic": "drive", "seq": 1234, "mono_ms": 81234567, "data": {"v_ego": 27.4, "engaged": true, "...": "..."}}
{"t": "result", "v": 1, "id": 7, "ok": true, "data": {"LongitudinalPersonality": 1, "IsMetric": true}}
{"t": "error", "v": 1, "id": 9, "code": "not_writable_onroad", "msg": "..."}
{"t": "pong", "v": 1}
```

- **Versioning:** `v` is the protocol major version. Additive changes (new topics, new fields) don't bump it, and
  the app ignores unknown fields. Breaking changes bump `v`, and the server supports `v` and `v-1` for at least
  one release. `features` lets the app hide UI the device doesn't support yet (e.g. `params.write`).
- **Rate limiting:** the server clamps the requested Hz to `limits.max_hz`, sends at most one pending frame per
  topic (latest wins; a slow client never builds a backlog), allows at most 2 clients, and caps requests at
  10 req/s per client (`params.*`, `ping`). Over the limit, the server sends `error` and closes after repeat
  offenses.
- **Liveness:** the client pings every 5 s. The server closes after 15 s of silence. Each `state` carries `seq`
  and `mono_ms` so the app can show staleness ("data 2 s old").

## 5. Authentication

- **Pairing (once):** in TuxPilot settings on the comma (offroad), "Pair car screen" shows a QR code (and a
  6-digit code). The QR holds `{host, port, cert_sha256, pairing_secret}`. The app scans it with the head unit's
  camera if one is available, otherwise the user types the 6 digits. The app exchanges the pairing secret for a
  random 256-bit **device token**. The secret expires after 2 minutes or one use.
- **Storage:** the comma stores only the token hash (Params key `TuxBridgeTokens`, persistent, `DONT_LOG`), with a
  label and created/last-seen times. "Unpair all" in settings clears it.
- **Transport security:** TLS with a self-signed certificate generated on first start. The app **pins** its
  SHA-256 from the QR, so there's no CA, and a spoofed hotspot client can't man-in-the-middle the link. WPA2 on
  the hotspot is a second layer, not the only one.
- Every connection must send `hello` with a valid token within 3 s, or it gets closed. Failed attempts are
  rate-limited (exponential backoff per source IP) and logged.

## 6. Settings (shipped as v1.1): allowlist and safe-apply rules

Implemented in protocol v1.1; the normative rules and the final allowlist are in CONTRACT.md 5.3/5.4. Differences
from this design: `ShowDebugInfo` is `offroad` (the UI only applies it after a restart), the allowlist also has the
M7 keys and a read-only `Mads`, and the audit is a log line per write (no ring buffer the app can show yet).

Read-back is always available for allowlisted keys (`params.get` / `params.list`). Writes follow these rules:

1. **Allowlist only.** Each entry: key, type, allowed values/range, `when` = `live` | `offroad`, human label.
   Anything not listed can't be read or written. Initial candidates (stock keys used by the comma four
   settings UI):

   | Key | Type | `when` | Notes |
   |---|---|---|---|
   | `LongitudinalPersonality` | int 0–2 | live | `selfdrived` re-reads the param periodically (the same param the steering-wheel distance button writes) |
   | `IsMetric` | bool | live | display only |
   | `ShowDebugInfo` | bool | live | display only |
   | `IsLdwEnabled` | bool | offroad | |
   | `AlwaysOnDM` | bool | offroad | respects `AlwaysOnDMLock`; refused when locked |
   | `OpenpilotEnabledToggle` | bool | offroad | |
   | `RecordFront` | bool | offroad | |
   | TuxPilot keys (`Tux*`, e.g. Kernel Panic on/off, sound pack) | — | per key | ours, defined with the feature |

2. **Never writable over the bridge:** `AlphaLongitudinalEnabled`, `JoystickDebugMode`, `LongitudinalManeuverMode`,
   `LateralManeuverMode`, `SshEnabled`, `AdbEnabled`, `GithubUsername`/SSH keys, `CarParams*`, calibration keys,
   tokens/dongle IDs, update/branch params, and anything that would need a restart while onroad.
3. **Onroad rule:** while `deviceState.started` (onroad), only `live` keys can be written. `offroad` keys return
   `not_writable_onroad`. Nothing that requires a process restart is ever written onroad.
4. **Validation:** type and range are checked server-side. Writes go through `Params.put` (atomic), get read back,
   and are confirmed with the read-back value.
5. **Audit:** every write is logged with token label, key, old → new value and time (`cloudlog` plus a small
   local ring buffer the app can show).
6. **Rate:** at most 1 write per second per client.

## 7. Kernel Panic mode: context feed

Kernel Panic mode (Phase 5) is a meme voice personality in the head-unit app. The app does speech in/out
(head-unit mic and speaker) and generates the replies. The comma only provides context. Hard rules from the
roadmap: **talk-only, never controls driving, silent during alerts.**

The `context` topic (1–2 Hz, plus an immediate frame on any change of `quiet`):

```jsonc
{"t": "state", "topic": "context", "data": {
  "quiet": false,                 // true => app must stop talking immediately and not start
  "quiet_reason": null,           // "alert" | "dm_warning" | "lane_change" | "takeover" | "startup"
  "mood_inputs": {
    "engaged": true, "speed_kph": 98, "set_speed_kph": 110, "personality": "standard",
    "lead": {"present": true, "gap_s": 1.6}, "blindspot": {"left": false, "right": true},
    "lane_change": "none",          // none | pre | in_progress | blocked_blindspot
    "disengagements_today": 3, "km_engaged_today": 54.2, "drive_minutes": 41
  },
  "recent_events": [               // last ~10 notable transitions, newest first
    {"mono_ms": 81230000, "kind": "lane_change_done", "dir": "left"},
    {"mono_ms": 81100000, "kind": "engaged"}
  ]
}}
```

- **`quiet` is computed on the device**, so it can't drift from openpilot's own state. It's true whenever
  `selfdriveState.alertStatus != normal`, any alert is shown (`alertSize != none`), a driver-monitoring warning
  is active, a lane change is in progress, or the last disengagement was < 5 s ago. The app treats a missing or
  stale `context` (> 2 s) as `quiet: true`.
- The app must also duck or stop its own audio when the head unit plays openpilot-relevant chimes. The app
  treats openpilot's alert sounds as the highest priority, always.
- No camera frames, audio or GPS go into the context feed. The mic audio stays in the app.
- Kernel Panic mode has **no** write path. It can't change settings. "Turn it off" is handled by the app itself.

## 8. Testing plan (when implemented)

- Unit tests: topic mapping against recorded `cereal` messages (a replay of an MG4 route), schema validation of
  every frame, the auth and pairing flow, the rate limiter, the allowlist/onroad rules (table-driven).
- An integration test on PC: replay a route into `SubMaster` with a fake device state, run a WebSocket client
  script, and check rates, staleness and `quiet` transitions against the alerts in the log.
- On-device soak (by the device maintainer): CPU/RSS/thermal over a full drive, with and without a connected
  client. Then a check that openpilot's own timing stats (`controlsState`/`modelV2` frame drops) are unchanged.

## 9. Open questions

1. Network option: (a) comma hotspot, recommended; (b) head-unit hotspot.
2. Optional road-camera video on the car screen later via `webrtcd` (video-only)? (a) yes, Phase 4b; (b) no.
3. GPS in the bridge: (a) never; (b) opt-in per pairing (default off).
