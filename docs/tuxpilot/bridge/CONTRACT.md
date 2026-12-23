# Car bridge contract: `tuxpilot.bridge.v1`

Status: **v1.1, normative.** v1.1 adds settings writes (`params.set`, feature `params.write`, section 5.4): additive,
`v` stays `1`. A v1.0 server keeps answering `params.set` with `not_supported`, and a v1.1 server with "allow changes"
off on the comma behaves exactly like v1.0 there. Changes per revision: section 12.
Design background: [CAR-BRIDGE.md](../CAR-BRIDGE.md). Mock server for app development: [MOCK.md](MOCK.md).

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are used as in RFC 2119. "Server" is `tuxbridged` on the
comma four (or the PC mock, which speaks the identical protocol). "Client" or "app" is the MG Utility plugin on the
head unit.

Sources of truth:

- Topics, fields and rates: `tuxpilot/bridge/topics.py`. Limits and error codes: `tuxpilot/bridge/protocol.py`.
- JSON Schema (draft 2020-12) of every frame: [`schema/v1.json`](schema/v1.json), generated from that code.
- The topic tables and the error table below are generated too (between the `generated` markers). A unit test fails
  if the code, the schema or this document drift apart, and every JSON example in this document is validated
  against the schema by a test.

## 1. Transport

| Item | Value |
|---|---|
| URL | `wss://<host>:8473/v1` |
| `host` | From the pairing QR code. Fallback when the comma runs its hotspot (network option A): `192.168.43.1` |
| TLS | TLS 1.2 or newer. Self-signed certificate (EC P-256), created on the device on first start, valid 20 years. No CA: the client MUST pin it (section 4.3) |
| WebSocket | RFC 6455, HTTP/1.1 upgrade, version 13 |
| Subprotocol | The client SHOULD offer `Sec-WebSocket-Protocol: tuxpilot.bridge.v1`; the server echoes it |
| Extensions | None. `permessage-deflate` is never negotiated |
| Frames | UTF-8 **text** frames, one JSON object per message. Client frames MUST be masked (RFC 6455). Binary frames close the connection (1003) |
| Size | Client → server messages MUST be <= 64 KiB after reassembly (else close 1009). Server messages are single, unfragmented text frames, typically < 2 KiB |
| Discovery | No mDNS in v1. The client uses `host`/`port` from the QR code; if that fails it MAY try `192.168.43.1:8473` |

The server binds only to the address of the Wi-Fi interface (param `TuxBridgeInterface`, default `wlan0`): the
hotspot address in network option A, or the address the head unit's hotspot assigned in option B. It never binds
`0.0.0.0`, so it is unreachable over LTE. If the address changes the server rebinds within 5 s and existing
connections are closed with 1001.

## 2. Frames

Every frame is a JSON object with:

- `t` (string): message type.
- `v` (integer): protocol major version, `1` for this document. A server that doesn't speak `v` answers
  `unsupported_version` with `supported: [..]` and closes (4426).
- `id` (integer or string <= 64 chars, optional on requests): echoed unchanged in the reply (`result`, `error`,
  `subscribed`, `pong`). Clients SHOULD set it on `params.*` requests.

Receivers MUST ignore unknown fields. Clients MUST treat an enum value they don't know as `"unknown"` (new values
can be added in a minor version). Numbers are JSON numbers (integers or decimals); `NaN`/`Infinity` never appear
(a non-finite source value becomes `null` or `0`, see the field tables). Field names are `snake_case`.

## 3. Connection lifecycle

```
client                                    server
  | TCP + TLS handshake (<= 3 s)             |
  | GET /v1 Upgrade: websocket ...  ------>  |
  | <------------------  101 Switching ...   |
  | [pair {secret|code}] ----------------->  |   only once, to get a token
  | <----------------------  paired {token}  |
  | hello {token} ------------------------>  |   within 3 s of the upgrade (or of `paired`)
  | <--------------------------  welcome     |
  | sub {topics: {drive: 10, ...}} ------->  |
  | <----------------------  subscribed      |
  | <-------  state (drive) ... (repeating)  |
  | ping (every 5 s) --------------------->  |
  | <------------------------------  pong    |
```

| Timer | Value | On expiry |
|---|---|---|
| TLS handshake + WebSocket upgrade | 3 s | TCP connection dropped |
| Upgrade → valid `hello` (also `paired` → `hello`) | 3 s | `error auth_timeout`, close 4408 |
| No frame of any kind from the client (incl. WebSocket ping/pong) | 15 s | `error timeout`, close 4408 |
| Server WebSocket ping | every 5 s | (the client's WebSocket stack answers with pong) |
| Server write buffer > 256 KiB for 5 s (client not reading) | | close 4429 |

Before authentication only `hello` and `pair` are accepted; anything else closes the connection (4401 for a known
request type, 4400 for garbage). At most 4 unauthenticated connections are held at a time; more are dropped
before the upgrade.

## 4. Pairing and authentication

### 4.1 Pairing QR payload

Settings → car screen → "pair" on the comma (or `python -m tuxpilot.bridge.pair` over SSH; both use the same code)
shows a QR code whose content is exactly this JSON (UTF-8, no whitespace in the real code):

```jsonc
{"v": 1, "host": "192.168.43.1", "port": 8473,
 "cert_sha256": "3f0c5e8a7d1b9e2f4a6c8d0e1f2a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c",
 "pairing_secret": "Qm9vdHN0cmFwU2VjcmV0MT"}
```

| Key | Type | Meaning |
|---|---|---|
| `v` | integer | Payload format version, `1`. Clients MUST reject other values |
| `host` | string | IPv4 address of the bridge |
| `port` | integer | TCP port (8473) |
| `cert_sha256` | string | 64 lowercase hex chars: SHA-256 of the server certificate in DER form |
| `pairing_secret` | string | One-time secret, 22 chars base64url (128 bit) |

It also prints a **6-digit code** (e.g. `482 913`) for head units without a camera, and the first 8 hex digits of
`cert_sha256` as `3F0C 5E8A`.

The secret and the code are valid for **2 minutes** and for **one** successful pairing, whichever comes first.
Creating a new pairing replaces the pending one. After 5 wrong codes the pending pairing is invalidated.

### 4.2 Pairing exchange

1. Connect (section 1), pinning `cert_sha256` from the QR code (4.3).
2. Send `pair` with `secret` (from the QR code) **or** `code` (6 digits), plus a `label` the user will recognise:

   ```json
   {"t": "pair", "v": 1, "secret": "Qm9vdHN0cmFwU2VjcmV0MT", "label": "MG4 head unit", "app": "mg-utility", "app_version": "1.2.0"}
   ```

3. The server answers `paired` with a new **device token** (256 bit, 43 chars base64url):

   ```json
   {"t": "paired", "v": 1, "token": "q8Xh0bP2lYc3m9VtR1sKk4ZJw7eN5uAa6dGfH2iL0oE", "token_id": "1a2b3c4d", "label": "MG4 head unit"}
   ```

4. The client MUST store the token in protected storage (Android Keystore-backed) and then send `hello` with it,
   on the same connection or a new one. The server stores only the token's SHA-256 (param `TuxBridgeTokens`,
   at most 8 tokens; the least recently used one is evicted).

A wrong, expired or already used secret/code gets `error pairing_invalid` and close 4401.

**Code pairing caveat.** Without the QR code the client has no pin. It MUST then trust the certificate on first
use, show the first 8 hex digits of its SHA-256 as `XXXX XXXX` and ask the user to compare them with the comma
screen before sending the code, and pin it from then on. QR pairing has no such gap and SHOULD be preferred.

### 4.3 Certificate pinning

The client MUST NOT use the system CA store or hostname verification for this connection. After the TLS handshake
and before sending anything it MUST compute SHA-256 over the DER encoding of the server's leaf certificate and
compare it (lowercase hex) with the pinned `cert_sha256`; on mismatch it MUST close the connection and MUST NOT send
a token or a secret. (OkHttp users: the pair CLI also prints the SPKI pin, `sha256/<base64>`, for
`CertificatePinner`, combined with a trust manager that accepts this one self-signed certificate.)

The certificate is created once and kept across updates (`/data/params/tuxbridge/`). If it is ever regenerated,
all clients have to pair again.

### 4.4 Hello

```json
{"t": "hello", "v": 1, "token": "q8Xh0bP2lYc3m9VtR1sKk4ZJw7eN5uAa6dGfH2iL0oE", "app": "mg-utility", "app_version": "1.2.0"}
```

A valid token gets `welcome`; an unknown/revoked one gets `error auth_failed` (with `retry_after_ms`) and close
4401. On `auth_failed` the app SHOULD stop reconnecting and offer to pair again ("unpair all" on the comma's car
screen page revokes every token). A connected session whose token is revoked gets the same `error auth_failed` and
close 4401 within about 1 s (v1.1).

**Backoff.** Each failed `hello`/`pair` from a source IP blocks that IP for 1 s, 2 s, 4 s, ... up to 60 s (forgotten
after 10 min without failures). A connection from a blocked IP gets `error auth_backoff` with `retry_after_ms` right
after the upgrade and is closed (4429). Clients MUST wait at least `retry_after_ms` before reconnecting.

**Sessions.** At most **2** authenticated clients. A `hello` with a token that already has a session replaces the
older session (it gets `error replaced`, close 4409): a restarted app never locks itself out. A third distinct
client gets `error too_many_clients`, close 4409.

## 5. Messages

### 5.1 Client → server

| `t` | Fields | Reply |
|---|---|---|
| `hello` | `token`, optional `app`, `app_version` | `welcome` |
| `pair` | `secret` **or** `code`, optional `label` (<= 64 chars), `app`, `app_version` | `paired` |
| `sub` | `topics`: object `{topic: Hz}`; `0` = on change; `null` = the topic's default rate | `subscribed` (and `error unknown_topic` first, if any name was unknown) |
| `unsub` | `topics`: array of topic names | `subscribed` |
| `params.get` | `keys`: array of 1..32 allowlisted keys | `result` with `data: {key: value}` (`null` if unset) |
| `params.list` | | `result` with `data: {params: [...]}` |
| `params.set` | `key`, `value` | v1.1, only with feature `params.write`: `result` with `data: {key, value}` (value read back), or an error (section 5.4). Without the feature: `error not_supported` |
| `ping` | | `pong` |

`sub` is additive: it sets the rate of the named topics and leaves the others. Rates are clamped to
`[0.1, max_hz]` of the topic; the reply lists every current subscription with its **effective** rate. Right after
subscribing, the current value of each newly subscribed topic is sent immediately (if the server has one).

```json
{"t": "sub", "v": 1, "id": 1, "topics": {"drive": 10, "alert": 0, "lead": 10, "path": 5, "context": null}}
```

```json
{"t": "unsub", "v": 1, "id": 2, "topics": ["path"]}
```

```json
{"t": "params.get", "v": 1, "id": 7, "keys": ["LongitudinalPersonality", "IsMetric"]}
```

```json
{"t": "params.list", "v": 1, "id": 8}
```

```json
{"t": "params.set", "v": 1, "id": 9, "key": "QuietMode", "value": true}
```

```json
{"t": "ping", "v": 1, "id": 42}
```

### 5.2 Server → client

`welcome` (after a successful `hello`):

```json
{"t": "welcome", "v": 1, "server": "tuxbridged", "server_version": "1.1.0", "protocol": "tuxpilot.bridge.v1",
 "features": ["state", "params.read"],
 "device": {"onroad": true, "op_version": "0.10.1", "branch": "tuxpilot", "mock": false},
 "limits": {"max_hz": 20, "max_clients": 2, "max_message_bytes": 65536, "req_per_s": 10.0, "idle_timeout_s": 15.0, "ping_interval_s": 5.0},
 "topics": {"drive": {"default_hz": 10, "max_hz": 20}, "alert": {"default_hz": 0, "max_hz": 10},
            "lead": {"default_hz": 10, "max_hz": 20}, "path": {"default_hz": 10, "max_hz": 20},
            "dm": {"default_hz": 2, "max_hz": 5}, "car": {"default_hz": 1, "max_hz": 2},
            "device": {"default_hz": 0.5, "max_hz": 1}, "gps": {"default_hz": 1, "max_hz": 1},
            "context": {"default_hz": 1, "max_hz": 2}},
 "session": {"token_id": "1a2b3c4d", "label": "MG4 head unit"}, "mono_ms": 81234567}
```

`device.onroad` is `null` until the server has seen `deviceState`. `features` lists what this server supports on
this connection: `state` (topics), `params.read` (`params.get`/`params.list`) and, v1.1, `params.write`
(`params.set`). `params.write` is listed only while the owner has switched on "allow changes" on the comma (param
`TuxBridgeWrites`, off by default). The app MUST hide features the server doesn't list.

With "allow changes" on:

```json
{"t": "welcome", "v": 1, "server": "tuxbridged", "server_version": "1.1.0", "protocol": "tuxpilot.bridge.v1",
 "features": ["state", "params.read", "params.write"],
 "device": {"onroad": false, "op_version": "0.10.1", "branch": "tuxpilot", "mock": false},
 "limits": {"max_hz": 20, "max_clients": 2, "max_message_bytes": 65536, "req_per_s": 10.0, "idle_timeout_s": 15.0, "ping_interval_s": 5.0},
 "topics": {"drive": {"default_hz": 10, "max_hz": 20}, "alert": {"default_hz": 0, "max_hz": 10},
            "lead": {"default_hz": 10, "max_hz": 20}, "path": {"default_hz": 10, "max_hz": 20},
            "dm": {"default_hz": 2, "max_hz": 5}, "car": {"default_hz": 1, "max_hz": 2},
            "device": {"default_hz": 0.5, "max_hz": 1}, "gps": {"default_hz": 1, "max_hz": 1},
            "context": {"default_hz": 1, "max_hz": 2}},
 "session": {"token_id": "1a2b3c4d", "label": "MG4 head unit"}, "mono_ms": 81234567}
```

**Switching "allow changes" closes the session.** When the owner switches it on or off while a client is connected,
the server closes that connection with close code **1001** (no `error` frame) within about 1 s. The client
reconnects as usual (`hello` with its token) and gets the new `features`. Writes stop immediately when it is
switched off, even before the close: every `params.set` re-reads the switch.

`subscribed`:

```json
{"t": "subscribed", "v": 1, "id": 1, "topics": {"alert": 0, "context": 1, "drive": 10, "lead": 10, "path": 5}}
```

`state` (one topic value; field tables in section 6):

```json
{"t": "state", "v": 1, "topic": "alert", "seq": 812, "mono_ms": 81234500, "age_ms": 12, "stale": false,
 "data": {"active": true, "text1": "Car Detected in Blindspot", "text2": "", "status": "userPrompt", "size": "small",
          "type": "laneChangeBlocked/warning", "sound": "prompt", "events": ["laneChangeBlocked"]}}
```

`result`:

```json
{"t": "result", "v": 1, "id": 7, "ok": true, "data": {"LongitudinalPersonality": 1, "IsMetric": true}}
```

```json
{"t": "result", "v": 1, "id": 8, "ok": true, "data": {"params": [
  {"key": "LongitudinalPersonality", "type": "int", "when": "live", "label": "Driving personality (0 aggressive, 1 standard, 2 relaxed)", "value": 1, "writable": true, "min": 0, "max": 2},
  {"key": "IsMetric", "type": "bool", "when": "live", "label": "Use metric units", "value": true, "writable": true},
  {"key": "IsLdwEnabled", "type": "bool", "when": "offroad", "label": "Lane departure warnings", "value": true, "writable": false, "reason": "onroad"},
  {"key": "BlinkerMinLateralControlSpeed", "type": "int", "when": "offroad", "label": "Blinker pause below this speed", "value": 20, "writable": false, "reason": "onroad", "min": 0, "max": 130, "unit": "speed"},
  {"key": "Mads", "type": "bool", "when": "offroad", "label": "MADS (lateral without cruise); change it on the comma", "value": false, "writable": false, "reason": "locked"}]}}
```

(Onroad with "allow changes" on; the real list has every allowlisted key.)

`result` of `params.set` (`value` is what was read back from Params after the write):

```json
{"t": "result", "v": 1, "id": 9, "ok": true, "data": {"key": "QuietMode", "value": true}}
```

`error`:

```json
{"t": "error", "v": 1, "id": 9, "code": "not_supported", "msg": "settings changes are off (no params.write feature on this connection)"}
```

```json
{"t": "error", "v": 1, "id": 10, "code": "not_writable_onroad", "msg": "IsLdwEnabled can only be changed while parked (offroad)"}
```

```json
{"t": "error", "v": 1, "id": 11, "code": "write_rate_limited", "msg": "at most one change per 1 s", "retry_after_ms": 640}
```

```json
{"t": "error", "v": 1, "code": "auth_backoff", "msg": "too many failed attempts, retry later", "retry_after_ms": 4000}
```

Optional error fields: `retry_after_ms` (`auth_failed`, `pairing_invalid`, `auth_backoff`, `write_rate_limited`),
`supported` (`unsupported_version`), `topics` (`unknown_topic`), `keys` (`not_allowed`).

`pong`:

```json
{"t": "pong", "v": 1, "id": 42, "mono_ms": 81239000}
```

### 5.3 Params allowlist

`params.get`, `params.list` and `params.set` only know these keys; any other key gets `error not_allowed` (with
`keys`). `when` says when a key can be written: `live` = also onroad, `offroad` = parked only. "Locked by" names the
comma param that locks the key (then it can't be written over the bridge), "always" means read-only over the
bridge. `unit` `speed` means km/h when `IsMetric` is true, else mph (the app shows the unit that matches the current
`IsMetric`).

`params.list` entries (all v1.0 fields kept):

| Field | Meaning |
|---|---|
| `key`, `type`, `when`, `label`, `value` | As in v1.0. `value` is `null` if the param is unset or unreadable |
| `min`, `max` | Range of `int` keys |
| `writable` | `true` = this connection could write it right now (v1.0 server: always `false`) |
| `reason` | v1.1, only when `writable` is false: `locked` (read-only or locked on the comma), `writes_disabled` ("allow changes" is off, or no `params.write` on this connection), `onroad` (an `offroad` key while onroad or while the onroad state is unknown). If several apply, the first in this order |
| `unit` | v1.1, optional: `min`, `s` or `speed` |

`writable` is a snapshot: the onroad state can change right after the reply. The app SHOULD re-read `params.list`
when `device.started` changes and MUST still handle the errors of section 5.4.

<!-- generated:params:begin -->
| Key | Type / range | Unit | `when` | Locked by | Label |
|---|---|---|---|---|---|
| `LongitudinalPersonality` | int 0..2 |  | live |  | Driving personality (0 aggressive, 1 standard, 2 relaxed) |
| `IsMetric` | bool |  | live |  | Use metric units |
| `ShowDebugInfo` | bool |  | offroad |  | Show debug info (applies after a restart) |
| `IsLdwEnabled` | bool |  | offroad |  | Lane departure warnings |
| `AlwaysOnDM` | bool |  | offroad | `AlwaysOnDMLock` | Always-on driver monitoring |
| `OpenpilotEnabledToggle` | bool |  | offroad |  | Enable openpilot |
| `RecordFront` | bool |  | offroad | `RecordFrontLock` | Record driver camera |
| `QuietMode` | bool |  | live |  | Quiet mode (mute engage/disengage sounds) |
| `GreenLightAlert` | bool |  | live |  | Green light alert |
| `LeadDepartAlert` | bool |  | live |  | Lead departure alert |
| `BlinkerPauseLateralControl` | int 0..1 |  | offroad |  | Pause steering with the blinker at low speed (0 off, 1 on) |
| `BlinkerMinLateralControlSpeed` | int 0..130 | speed (km/h when `IsMetric`, else mph) | offroad |  | Blinker pause below this speed |
| `BlinkerLateralReengageDelay` | int 0..10 | s | offroad |  | Steering resumes this long after the blinker |
| `RoadEdgeLaneChangeEnabled` | bool |  | offroad |  | Block lane changes toward a road edge |
| `MaxTimeOffroad` | int 0..1800 | min | offroad |  | Shut down after this long parked (0 = never) |
| `Mads` | bool |  | offroad | always (read-only) | MADS (lateral without cruise); change it on the comma |
<!-- generated:params:end -->

### 5.4 Settings writes (v1.1, feature `params.write`)

```json
{"t": "params.set", "v": 1, "id": 9, "key": "QuietMode", "value": true}
```

Success is a `result` whose `data.value` is the value **read back** from Params after the write, never an echo of
the request. An error leaves the connection open and the param unchanged. The server checks in this order and
answers the first that applies:

| # | Check | Error |
|---|---|---|
| 1 | `params.write` is not in this connection's `welcome.features`, or "allow changes" has been switched off since | `not_supported` |
| 2 | `key` is not a string or `value` is missing | `bad_request` |
| 3 | `key` is not on the allowlist (5.3) | `not_allowed` (with `keys`) |
| 4 | The key is read-only over the bridge (`Mads`) or locked on the comma (`AlwaysOnDMLock`, `RecordFrontLock`) | `locked` |
| 5 | Wrong type or out of range. `bool` keys take only `true`/`false`; `int` keys take only JSON integers in `min..max` (`true`, `1.0` and `"1"` are refused) | `invalid_value` |
| 6 | An `offroad` key while onroad. **Unknown onroad state counts as onroad**: no `deviceState` yet, or none for more than 2 s | `not_writable_onroad` |
| 7 | This client (token) already wrote less than 1 s ago | `write_rate_limited` with `retry_after_ms` |
| 8 | Read-back after the write differs from `value` | `write_failed` (`msg` says what was read) |

Rules:

- **Rate.** At most 1 write per second per client (per token, so reconnecting doesn't reset it). Only requests that
  pass checks 1-6 count as a write. `write_rate_limited` is **not** a strike toward the request-rate close (section
  8); the frame still counts toward the 10 frames/s limit.
- **Audit.** The comma logs every write: the token's label and id, the key, old -> new value.
- **Apply.** `live` keys take effect within seconds while driving (the processes that use them re-read them: about
  0.1 s for `LongitudinalPersonality`/`IsMetric`, 2.5 s for `QuietMode`, 3 s for `GreenLightAlert`/`LeadDepartAlert`).
  `offroad` keys take effect from the next drive. `ShowDebugInfo` only takes effect after the comma restarts.
- **Never readable or writable:** everything not in 5.3, for example alpha longitudinal, joystick/maneuver modes,
  SSH/ADB, GitHub keys, calibration, tokens/dongle id, updates/branch, and the bridge's own `TuxBridge*` params.

## 6. Topics

### 6.1 Semantics

- **Envelope.** `state` frames carry `topic`, `seq`, `mono_ms`, `age_ms`, `stale` and `data`.
- **`seq`** counts rebuilds of that topic on the server (from 1, per server process). Equal `seq` = the same data
  re-sent; gaps = values the client didn't get (latest wins). A server restart resets it.
- **`mono_ms`** is the server's monotonic clock (ms) when the newest source message of the topic arrived (`context`:
  when it was computed). It is only comparable with other `mono_ms` values and with `pong.mono_ms`.
- **`age_ms`** = server time of sending − `mono_ms`. **`stale`** is true when `age_ms` exceeds the topic's "Stale
  after" value. The app SHOULD show stale data as such ("data 2 s old") and MUST NOT treat stale data as current.
- **Rates.** A periodic topic (rate > 0) is sent at the subscribed rate whenever the server has a value, even an
  unchanged one (so `age_ms` keeps growing when the source stops). Rate `0` = on change: a frame only when `data`
  differs from the last one sent, at most `max_hz`. No frame is ever sent before the topic's first source message.
- **Backpressure.** At most one pending frame per topic per client; a newer value replaces an unsent older one. A
  slow client gets fewer frames, never a backlog.
- **Units** are SI unless the name says otherwise (`_kph`, `_deg`, `_percent`, `_c`, `_ms`, `_v`, `_rpm`).
- **Coordinates** (`path`, `lead.y_rel`): metres, x forward from the device, y **left positive**. (openpilot's model
  uses y right positive; the bridge negates it.)
- **Onroad/offroad.** `drive`, `alert`, `lead`, `path`, `dm`, `car` and `gps` come from processes that only run onroad;
  offroad they stop updating and turn `stale`. Use `device.started` (or `context.mood_inputs.onroad`) to tell.
- **GPS privacy.** The device doesn't even read GPS until a client subscribes to `gps`. The app MUST only subscribe
  after the user opted in, and SHOULD unsubscribe when the feature is off.

### 6.2 Topic reference

<!-- generated:topics:begin (python -m tuxpilot.bridge.schema --write) -->
| Topic | Default Hz | Max Hz | Stale after | Sources |
|---|---|---|---|---|
| `drive` | 10 | 20 | 500 ms | `carState`, `selfdriveState`, `carControl` |
| `alert` | 0 (on change) | 10 | 500 ms | `selfdriveState`, `onroadEvents` |
| `lead` | 10 | 20 | 500 ms | `radarState`, `longitudinalPlan` |
| `path` | 10 | 20 | 500 ms | `modelV2` |
| `dm` | 2 | 5 | 1000 ms | `driverMonitoringState` |
| `car` | 1 | 2 | 500 ms | `carState` |
| `device` | 0.5 | 1 | 3000 ms | `deviceState`, `peripheralState`, `managerState` |
| `gps` | 1 | 1 | 2000 ms | `gpsLocationExternal` |
| `context` | 1 | 2 | - | derived |

#### `drive`

Core driving state: speed, set speed, engagement, gear, blinkers, blind spots, pedals.

| Field | Type | Unit | Range | Source | Description |
|---|---|---|---|---|---|
| `v_ego` | number | m/s | 0..70 | carState.vEgo | Best estimate of speed |
| `v_ego_cluster` | number | m/s | 0..70 | carState.vEgoCluster | Speed as shown on the instrument cluster; 0 if the car doesn't report it (then show v_ego, like openpilot's UI) |
| `a_ego` | number | m/s² | -10..10 | carState.aEgo | Acceleration |
| `set_speed_kph` | number \| null | km/h | 1..254 | carState.vCruiseCluster | Cruise set speed as shown on the cluster; null when cruise isn't set (<= 0 or >= 255 in cereal) |
| `cruise_available` | bool |  |  | carState.cruiseState.available | Car's cruise main switch on |
| `cruise_enabled` | bool |  |  | carState.cruiseState.enabled | Car's cruise engaged |
| `state` | `disabled` \| `preEnabled` \| `enabled` \| `softDisabling` \| `overriding` \| `unknown` |  |  | selfdriveState.state | openpilot state machine |
| `enabled` | bool |  |  | selfdriveState.enabled | openpilot engaged (incl. overriding/softDisabling). This is `engaged` |
| `active` | bool |  |  | selfdriveState.active | openpilot actively controlling (not overriding) |
| `engageable` | bool |  |  | selfdriveState.engageable | openpilot could engage now |
| `lat_active` | bool |  |  | carControl.latActive | Lateral (steering) control active |
| `long_active` | bool |  |  | carControl.longActive | Longitudinal (gas/brake) control active |
| `personality` | `aggressive` \| `standard` \| `relaxed` \| `unknown` |  |  | selfdriveState.personality | Longitudinal personality |
| `gear` | `unknown` \| `park` \| `drive` \| `neutral` \| `reverse` \| `sport` \| `low` \| `brake` \| `eco` \| `manumatic` |  |  | carState.gearShifter | Gear |
| `blinker_left` | bool |  |  | carState.leftBlinker | Left turn signal on |
| `blinker_right` | bool |  |  | carState.rightBlinker | Right turn signal on |
| `blindspot_left` | bool |  |  | carState.leftBlindspot | Vehicle in the left blind spot |
| `blindspot_right` | bool |  |  | carState.rightBlindspot | Vehicle in the right blind spot |
| `steering_angle_deg` | number | deg | -720..720 | carState.steeringAngleDeg | Steering wheel angle, left positive |
| `steering_pressed` | bool |  |  | carState.steeringPressed | Driver is applying steering torque |
| `gas_pressed` | bool |  |  | carState.gasPressed | Driver is pressing the accelerator |
| `brake_pressed` | bool |  |  | carState.brakePressed | Driver is pressing the brake |
| `standstill` | bool |  |  | carState.standstill | Vehicle stopped |

#### `alert`

The current openpilot alert (what the comma screen shows) and onroad event names.

| Field | Type | Unit | Range | Source | Description |
|---|---|---|---|---|---|
| `active` | bool |  |  | selfdriveState.alertSize | An alert is shown (size != none) |
| `text1` | string |  |  | selfdriveState.alertText1 | First line (may be empty) |
| `text2` | string |  |  | selfdriveState.alertText2 | Second line (may be empty) |
| `status` | `normal` \| `userPrompt` \| `critical` \| `unknown` |  |  | selfdriveState.alertStatus | normal / userPrompt (orange) / critical (red) |
| `size` | `none` \| `small` \| `mid` \| `full` \| `unknown` |  |  | selfdriveState.alertSize | Alert size on the comma screen |
| `type` | string |  |  | selfdriveState.alertType | Alert id `<event>/<eventType>`, e.g. `laneChange/warning`; empty if none |
| `sound` | `none` \| `engage` \| `disengage` \| `refuse` \| `warningSoft` \| `warningImmediateSystem` \| `warningImmediateUser` \| `prompt` \| `promptRepeat` \| `promptDistracted` \| `preAlert` \| `complete` \| `unknown` |  |  | selfdriveState.alertSound | Sound openpilot plays for this alert |
| `events` | array of string |  |  | onroadEvents[].name | Names of the current onroad events, sorted |

#### `lead`

Lead vehicle and longitudinal plan summary.

| Field | Type | Unit | Range | Source | Description |
|---|---|---|---|---|---|
| `present` | bool |  |  | radarState.leadOne.present | A lead vehicle is tracked |
| `d_rel` | number \| null | m | 0..250 | radarState.leadOne.dRel | Distance from the front bumper; null without a lead |
| `y_rel` | number \| null | m |  | radarState.leadOne.yRel | Lateral offset, left positive; null without a lead |
| `v_rel` | number \| null | m/s |  | radarState.leadOne.vRel | Relative speed (negative = closing in); null without a lead |
| `v_lead` | number \| null | m/s |  | radarState.leadOne.vLead | Absolute lead speed; null without a lead |
| `a_lead` | number \| null | m/s² |  | radarState.leadOne.aLeadK | Filtered lead acceleration; null without a lead |
| `radar` | bool |  |  | radarState.leadOne.radar | Lead confirmed by radar (vs vision only); false without a lead |
| `model_prob` | number \| null |  | 0..1 | radarState.leadOne.modelProb | Vision model lead probability; null without a lead |
| `lead2_present` | bool |  |  | radarState.leadTwo.present | A second lead is tracked |
| `lead2_d_rel` | number \| null | m |  | radarState.leadTwo.dRel | Distance to the second lead; null without one |
| `plan_has_lead` | bool |  |  | longitudinalPlan.hasLead | The planner is following a lead |
| `plan_accel` | number | m/s² | -4..2 | longitudinalPlan.aTarget | Planned acceleration |
| `plan_should_stop` | bool |  |  | longitudinalPlan.shouldStop | Planner wants to stop |
| `fcw` | bool |  |  | longitudinalPlan.fcw | Forward collision warning |

#### `path`

Lane lines, road edges and planned path from the driving model, decimated.

| Field | Type | Unit | Range | Source | Description |
|---|---|---|---|---|---|
| `lane_lines` | array of array of [x, y] |  |  | modelV2.laneLines[0..3].x/y | 4 lane lines (far left, left, right, far right), each up to 12 points, 0.1 m resolution |
| `lane_line_probs` | array of number |  |  | modelV2.laneLineProbs | Probability per lane line (4, 0..1) |
| `road_edges` | array of array of [x, y] |  |  | modelV2.roadEdges[0..1].x/y | 2 road edges (left, right), up to 12 points each |
| `road_edge_stds` | array of number |  |  | modelV2.roadEdgeStds | Std dev of each road edge (m) |
| `path` | array of [x, y] |  |  | modelV2.position.x/y | Planned path, up to 12 points |
| `lane_change_state` | `off` \| `preLaneChange` \| `laneChangeStarting` \| `laneChangeFinishing` \| `unknown` |  |  | modelV2.meta.laneChangeState | Lane change state machine |
| `lane_change_direction` | `none` \| `left` \| `right` \| `unknown` |  |  | modelV2.meta.laneChangeDirection | Lane change direction |
| `confidence` | `red` \| `yellow` \| `green` \| `unknown` |  |  | modelV2.confidence | Model confidence class |

#### `dm`

Driver monitoring.

| Field | Type | Unit | Range | Source | Description |
|---|---|---|---|---|---|
| `policy` | `wheeltouch` \| `vision` \| `unknown` |  |  | driverMonitoringState.activePolicy | vision = camera monitoring, wheeltouch = fallback |
| `awareness_percent` | integer | % | 0..100 | driverMonitoringState.visionPolicyState/wheeltouchPolicyState.awarenessPercent | Awareness of the active policy |
| `alert_level` | `none` \| `one` \| `two` \| `three` \| `unknown` |  |  | driverMonitoringState.alertLevel | DM warning level (none = no warning) |
| `distracted` | bool |  |  | driverMonitoringState.visionPolicyState.isDistracted | Driver judged distracted |
| `distracted_types` | object |  |  | driverMonitoringState.visionPolicyState.distractedTypes | Why the driver is distracted |
| `distracted_types.pose` | bool |  |  | ...distractedTypes.pose |  |
| `distracted_types.eye` | bool |  |  | ...distractedTypes.eye |  |
| `distracted_types.phone` | bool |  |  | ...distractedTypes.phone |  |
| `distracted_types.sleep` | bool |  |  | ...distractedTypes.sleep |  |
| `face_detected` | bool |  |  | driverMonitoringState.visionPolicyState.faceDetected | Face visible |
| `always_on` | bool |  |  | driverMonitoringState.alwaysOn | Always-on DM enabled |
| `lockout` | bool |  |  | driverMonitoringState.lockout | DM lockout active |
| `is_rhd` | bool |  |  | driverMonitoringState.isRHD | Right-hand drive detected |

#### `car`

Car body state (more fields once tuxCarState exists, see SIGNALS.md).

| Field | Type | Unit | Range | Source | Description |
|---|---|---|---|---|---|
| `door_open` | bool |  |  | carState.doorOpen | Any door open (as far as the port reports) |
| `seatbelt_unlatched` | bool |  |  | carState.seatbeltUnlatched | Driver seatbelt unlatched |
| `parking_brake` | bool |  |  | carState.parkingBrake | Parking brake set |
| `brake_hold_active` | bool |  |  | carState.brakeHoldActive | Auto hold active |
| `charging` | bool |  |  | carState.charging | Car is charging |
| `battery_level` | number \| null |  | 0..1 | carState.fuelGauge | Traction battery level 0..1; null when the port doesn't fill it (0) |
| `esp_disabled` | bool |  |  | carState.espDisabled | ESP switched off |

#### `device`

comma device health, onroad/offroad, version.

| Field | Type | Unit | Range | Source | Description |
|---|---|---|---|---|---|
| `started` | bool |  |  | deviceState.started | Onroad (car on and openpilot started) |
| `thermal_status` | `ok` \| `overheated` \| `critical` \| `unknown` |  |  | deviceState.thermalStatus | Thermal state |
| `max_temp_c` | number | °C | 0..110 | deviceState.maxTempC | Hottest sensor |
| `cpu_temp_c` | number \| null | °C |  | max(deviceState.cpuTempC) | Hottest CPU core; null if not reported |
| `free_space_percent` | number | % | 0..100 | deviceState.freeSpacePercent | Free storage |
| `memory_usage_percent` | integer | % | 0..100 | deviceState.memoryUsagePercent | RAM used |
| `cpu_usage_percent` | integer \| null | % | 0..100 | mean(deviceState.cpuUsagePercent) | Mean CPU usage over cores; null if not reported |
| `network_type` | `none` \| `wifi` \| `cell2G` \| `cell3G` \| `cell4G` \| `cell5G` \| `ethernet` \| `unknown` |  |  | deviceState.networkType | Uplink type |
| `network_strength` | `unknown` \| `poor` \| `moderate` \| `good` \| `great` |  |  | deviceState.networkStrength | Uplink signal strength |
| `network_metered` | bool |  |  | deviceState.networkMetered | Uplink is metered |
| `fan_speed_rpm` | integer | rpm | >= 0 | peripheralState.fanSpeedRpm | Fan speed |
| `voltage_v` | number | V | 0..16 | peripheralState.voltage / 1000 | Car 12 V supply as seen by the panda |
| `processes_not_running` | array of string |  |  | managerState.processes[] | Processes that should be running but aren't (name), sorted; empty when all good |
| `op_version` | string |  |  | Params Version (read once at start) | openpilot version |
| `branch` | string |  |  | Params GitBranch (read once at start) | Git branch |

#### `gps`

GPS position. Privacy: the device doesn't even read GPS until a client subscribes to `gps`; the app MUST only subscribe after the user opted in.

| Field | Type | Unit | Range | Source | Description |
|---|---|---|---|---|---|
| `latitude` | number | deg | -90..90 | gpsLocationExternal.latitude | WGS84 |
| `longitude` | number | deg | -180..180 | gpsLocationExternal.longitude | WGS84 |
| `altitude` | number | m |  | gpsLocationExternal.altitude | Above the ellipsoid |
| `speed` | number | m/s |  | gpsLocationExternal.speed | GPS speed |
| `bearing_deg` | number | deg | 0..360 | gpsLocationExternal.bearingDeg | Course over ground |
| `horizontal_accuracy_m` | number | m |  | gpsLocationExternal.horizontalAccuracy | 1-sigma horizontal accuracy |
| `has_fix` | bool |  |  | gpsLocationExternal.hasFix | Valid fix |
| `unix_ms` | integer | ms |  | gpsLocationExternal.unixTimestampMillis | GPS time |

#### `context`

Kernel Panic context feed: device-computed `quiet` flag + mood inputs (an extra frame on every quiet change).

| Field | Type | Unit | Range | Source | Description |
|---|---|---|---|---|---|
| `quiet` | bool |  |  | derived | true = the app must stop talking immediately and not start (rules: CONTRACT.md 7.1) |
| `quiet_reason` | `no_data` \| `startup` \| `alert` \| `dm_warning` \| `lane_change` \| `takeover` \| null |  |  | derived | Why quiet is true (first matching rule); null when quiet is false |
| `mood_inputs` | object |  |  | derived | Inputs for the app's personality; informative only |
| `mood_inputs.onroad` | bool |  |  | deviceState.started | Onroad |
| `mood_inputs.engaged` | bool |  |  | selfdriveState.enabled | openpilot engaged |
| `mood_inputs.speed_kph` | number | km/h |  | carState.vEgo * 3.6 | Speed (0 offroad) |
| `mood_inputs.set_speed_kph` | number \| null | km/h |  | carState.vCruiseCluster | Cruise set speed, null when not set |
| `mood_inputs.personality` | `aggressive` \| `standard` \| `relaxed` \| `unknown` |  |  | selfdriveState.personality | Longitudinal personality |
| `mood_inputs.lead` | object |  |  | radarState, carState | Lead summary |
| `mood_inputs.lead.present` | bool |  |  | radarState.leadOne.present | Lead tracked |
| `mood_inputs.lead.gap_s` | number \| null | s |  | radarState.leadOne.dRel / carState.vEgo | Time gap; null without a lead or below 1 m/s |
| `mood_inputs.blindspot` | object |  |  | carState | Blind spot occupancy |
| `mood_inputs.blindspot.left` | bool |  |  | carState.leftBlindspot |  |
| `mood_inputs.blindspot.right` | bool |  |  | carState.rightBlindspot |  |
| `mood_inputs.lane_change` | `none` \| `pre` \| `in_progress` \| `blocked_blindspot` |  |  | modelV2.meta + carState blindspots | none; pre (blinker on, waiting for torque); in_progress (starting/finishing); blocked_blindspot (pre with a vehicle in the blind spot on that side) |
| `mood_inputs.disengagements_today` | integer |  | >= 0 | derived | Engaged -> not engaged transitions today (since bridge start, resets at local midnight) |
| `mood_inputs.km_engaged_today` | number | km | >= 0 | derived | Distance driven while engaged today |
| `mood_inputs.drive_minutes` | number | min | >= 0 | derived | Minutes since the last offroad -> onroad transition; 0 offroad |
| `recent_events` | array of object |  |  | derived | Last 10 notable transitions, newest first |
| `recent_events[].mono_ms` | integer | ms |  | derived | Server monotonic time of the transition (same clock as frame mono_ms) |
| `recent_events[].kind` | `onroad` \| `offroad` \| `engaged` \| `disengaged` \| `lane_change_start` \| `lane_change_done` \| `lane_change_blocked` \| `alert` \| `dm_warning` \| `lead_appeared` \| `lead_lost` \| `blindspot` |  |  | derived | Transition kind |
| `recent_events[].dir` | `left` \| `right` (optional) |  |  | derived | Direction (lane_change_*, blindspot) |
| `recent_events[].text` | string (optional) |  |  | selfdriveState.alertText1 | Alert text (alert) or DM level (dm_warning) |
<!-- generated:topics:end -->

### 6.3 Example frames

```json
{"t": "state", "v": 1, "topic": "drive", "seq": 1234, "mono_ms": 81234567, "age_ms": 8, "stale": false,
 "data": {"v_ego": 27.4, "v_ego_cluster": 27.9, "a_ego": 0.12, "set_speed_kph": 100.0, "cruise_available": true,
          "cruise_enabled": true, "state": "enabled", "enabled": true, "active": true, "engageable": true,
          "lat_active": true, "long_active": true, "personality": "standard", "gear": "drive",
          "blinker_left": false, "blinker_right": true, "blindspot_left": false, "blindspot_right": true,
          "steering_angle_deg": -2.4, "steering_pressed": false, "gas_pressed": false, "brake_pressed": false,
          "standstill": false}}
```

```json
{"t": "state", "v": 1, "topic": "lead", "seq": 77, "mono_ms": 81234560, "age_ms": 15, "stale": false,
 "data": {"present": true, "d_rel": 42.3, "y_rel": 0.15, "v_rel": -1.2, "v_lead": 26.2, "a_lead": -0.1, "radar": true,
          "model_prob": 0.97, "lead2_present": false, "lead2_d_rel": null, "plan_has_lead": true, "plan_accel": -0.3,
          "plan_should_stop": false, "fcw": false}}
```

```json
{"t": "state", "v": 1, "topic": "path", "seq": 55, "mono_ms": 81234540, "age_ms": 35, "stale": false,
 "data": {"lane_lines": [[[0.0, 5.4], [12.0, 5.4], [192.0, 5.1]], [[0.0, 1.8], [12.0, 1.8], [192.0, 1.5]],
                         [[0.0, -1.8], [12.0, -1.8], [192.0, -2.1]], [[0.0, -5.4], [12.0, -5.4], [192.0, -5.7]]],
          "lane_line_probs": [0.4, 0.95, 0.95, 0.4], "road_edges": [[[0.0, 7.2], [192.0, 6.9]], [[0.0, -7.2], [192.0, -7.5]]],
          "road_edge_stds": [0.3, 0.3], "path": [[0.0, 0.0], [10.0, 0.0], [270.0, -0.3]],
          "lane_change_state": "off", "lane_change_direction": "none", "confidence": "green"}}
```

(Real frames have up to 12 points per polyline.)

```json
{"t": "state", "v": 1, "topic": "device", "seq": 9, "mono_ms": 81234000, "age_ms": 120, "stale": false,
 "data": {"started": true, "thermal_status": "ok", "max_temp_c": 58.2, "cpu_temp_c": 57.2, "free_space_percent": 63.4,
          "memory_usage_percent": 41, "cpu_usage_percent": 24, "network_type": "cell4G", "network_strength": "good",
          "network_metered": true, "fan_speed_rpm": 2400, "voltage_v": 12.65, "processes_not_running": [],
          "op_version": "0.10.1", "branch": "tuxpilot"}}
```

## 7. `context`: the Kernel Panic feed

`context` is computed on the device from the other inputs, at the subscribed rate (default 1 Hz, max 2 Hz), plus
**an extra frame immediately whenever `quiet` changes**, regardless of the subscribed rate.

```json
{"t": "state", "v": 1, "topic": "context", "seq": 5021, "mono_ms": 81234600, "age_ms": 0, "stale": false,
 "data": {"quiet": false, "quiet_reason": null,
          "mood_inputs": {"onroad": true, "engaged": true, "speed_kph": 98.6, "set_speed_kph": 110.0, "personality": "standard",
                          "lead": {"present": true, "gap_s": 1.6}, "blindspot": {"left": false, "right": true},
                          "lane_change": "none", "disengagements_today": 3, "km_engaged_today": 54.2, "drive_minutes": 41.0},
          "recent_events": [{"mono_ms": 81230000, "kind": "lane_change_done", "dir": "left"},
                            {"mono_ms": 81100000, "kind": "engaged"}]}}
```

### 7.1 Quiet rules (normative)

The server evaluates these in order at 20 Hz; the first match sets `quiet: true` and `quiet_reason`:

| # | Condition | `quiet_reason` |
|---|---|---|
| 1 | `deviceState` never received, or older than 2 s | `no_data` |
| 2 | Offroad (`deviceState.started` false): **not quiet**, stop here | `null` |
| 3 | Onroad for < 5 s, or no `selfdriveState` since going onroad | `startup` |
| 4 | `selfdriveState` older than 1 s | `no_data` |
| 5 | An alert is shown (`alertSize != none`) or `alertStatus != normal` | `alert` |
| 6 | Driver-monitoring warning (`driverMonitoringState.alertLevel != none`, message <= 2 s old) | `dm_warning` |
| 7 | Lane change in progress (`modelV2.meta.laneChangeState` is `laneChangeStarting` or `laneChangeFinishing`, <= 1 s old) | `lane_change` |
| 8 | openpilot went from engaged to not engaged less than 5 s ago | `takeover` |
| - | none of the above | `null` (`quiet: false`) |

App obligations:

- While `quiet` is true the app MUST stop speaking immediately (cut the current utterance) and MUST NOT start.
- The app MUST treat a missing `context`, a `context` frame with `stale: true`, or no `context` frame for more than
  **2 s** (by its own clock) as `quiet: true`. Subscribing at >= 1 Hz is therefore REQUIRED for Kernel Panic mode.
- The app MUST also duck/stop its own audio while the head unit plays openpilot sounds; openpilot's alerts always
  win. `alert.sound` tells which sound openpilot plays.
- Nothing in `context` is a control input; Kernel Panic mode has no write path.

### 7.2 Mood inputs and events

`mood_inputs` are informative (see the field table in 6.2). The day counters (`disengagements_today`,
`km_engaged_today`) count since the bridge process started and reset at local midnight; they are not persisted.
`drive_minutes` counts from the offroad → onroad transition the bridge saw (or from its start if it started
onroad).

`recent_events` holds the last 10 transitions, newest first. Kinds: `onroad`, `offroad`, `engaged`, `disengaged`,
`lane_change_start`/`lane_change_done`/`lane_change_blocked` (with `dir`), `alert` (with `text` = first alert line,
on every new alert type), `dm_warning` (with `text` = `one`/`two`/`three`, when the level rises), `lead_appeared`,
`lead_lost` (debounced: the state must hold for 1 s), `blindspot` (with `dir`, when a side becomes occupied).
The first observed state is not an event.

## 8. Limits and errors

| Limit | Value |
|---|---|
| Authenticated clients | 2 (same token replaces) |
| Unauthenticated connections | 4 |
| Client frames | 10 per second per client (token bucket, burst 10). Over the limit: `error rate_limited` and the frame is dropped; the 3rd `rate_limited` within 10 s closes the connection (4429) |
| Client message size | 64 KiB |
| Topic rates | per topic `max_hz` (<= 20 Hz), minimum 0.1 Hz |
| Paired tokens | 8 |
| Settings writes (v1.1) | 1 `params.set` per second per client (token); over it: `error write_rate_limited` with `retry_after_ms`, never a close |

<!-- generated:errors:begin -->
| Code | Then closes with | Meaning |
|---|---|---|
| `bad_request` | - (connection stays open) | Malformed frame: not a JSON object, missing/invalid field, or wrong type. Before authentication the connection is closed (4400). |
| `unsupported_version` | 4426 | `v` is not a protocol version this server speaks; `supported` lists them. |
| `unknown_type` | - (connection stays open) | Unknown `t`. Before authentication the connection is closed (4400). |
| `auth_required` | 4401 | The first frame was not `hello` or `pair`. |
| `auth_failed` | 4401 | Unknown or revoked token. Also sent to a connected session within about 1 s when its token is revoked ("unpair all" on the comma). |
| `auth_timeout` | 4408 | No valid `hello` within 3 s of the upgrade. |
| `auth_backoff` | 4429 | Too many failed `hello`/`pair` attempts from this address; `retry_after_ms` says when to retry. |
| `pairing_invalid` | 4401 | Pairing secret/code wrong, expired, already used, or no pairing is pending. |
| `too_many_clients` | 4409 | Already 2 authenticated clients (a reconnect with the same token replaces the old session instead). |
| `replaced` | 4409 | This session was replaced by a newer connection with the same token. |
| `unknown_topic` | - (connection stays open) | A `sub`/`unsub` named a topic that doesn't exist; the valid ones were applied. |
| `rate_limited` | - (connection stays open) | More than 10 frames/s. After 3 of these within 10 s the connection is closed (4429). |
| `not_allowed` | - (connection stays open) | Param key is not on the allowlist. |
| `not_supported` | - (connection stays open) | Operation not supported: `params.set` while `params.write` is not in `welcome.features` (v1.0 server, or "allow changes" is off on the comma). |
| `not_writable_onroad` | - (connection stays open) | `params.set` of an `offroad` key while onroad (or while the onroad state is unknown). |
| `locked` | - (connection stays open) | `params.set` of a key that is locked on the comma (or read-only over the bridge). |
| `invalid_value` | - (connection stays open) | `params.set` value has the wrong type or is out of range (a bool is not an int). |
| `write_failed` | - (connection stays open) | The value read back after the write differs from the requested one; `msg` says what was read. |
| `write_rate_limited` | - (connection stays open) | More than 1 `params.set` per second from this client; `retry_after_ms` says when to retry. Not a strike toward closing. |
| `timeout` | 4408 | No frame from the client for 15 s. |
| `internal_error` | - (connection stays open) | Server bug; the request had no effect. |

| Close code | Meaning |
|---|---|
| 1000 | normal closure |
| 1001 | server shutting down, bound address went away, or "allow changes" was switched on the comma (reconnect) |
| 1002 | WebSocket protocol error (unmasked frame, bad opcode, bad fragmentation, RSV bits, ...) |
| 1003 | binary frame (only text frames are accepted) |
| 1007 | text frame is not valid UTF-8 |
| 1009 | message larger than 64 KiB |
| 1011 | internal server error |
| 4400 | bad_request / unknown_type before authentication |
| 4401 | auth_required / auth_failed / pairing_invalid |
| 4408 | auth_timeout / timeout (liveness) |
| 4409 | too_many_clients / replaced |
| 4426 | unsupported_version |
| 4429 | auth_backoff / repeated rate_limited / slow client |
<!-- generated:errors:end -->

After authentication, `bad_request`, `unknown_type`, `unknown_topic`, `not_allowed`, `not_supported`,
`not_writable_onroad`, `locked`, `invalid_value`, `write_failed`, `write_rate_limited` and a single `rate_limited`
leave the connection open; the request had no effect (for `write_failed`: the param may hold another value, which
the `msg` names; re-read it).

## 9. Liveness and staleness

- The client MUST send a frame at least every 15 s and SHOULD send `ping` every 5 s; WebSocket-level pings/pongs
  also count. The server sends a WebSocket ping every 5 s.
- The client SHOULD consider the server gone if it receives nothing (no `state`, no `pong`, no WebSocket ping) for
  10 s, show "bridge offline", and reconnect with backoff (1, 2, 4 ... 30 s).
- Staleness per frame: `stale` / `age_ms` (section 6.1). `pong.mono_ms` lets the client relate `mono_ms` values to its
  own clock if it needs to.

## 10. Versioning and compatibility

- `v` is the protocol **major** version. Within a major version the server only makes additive changes: new topics,
  new fields, new enum values, new error codes, new message types, new `features`. Clients MUST ignore what they
  don't know (section 2) and MUST NOT fail on additional fields.
- Removing or renaming a field, changing a type, unit or meaning, or changing a rule in section 7.1 in a less strict
  direction is a breaking change: it bumps `v`. A server then speaks `v` and `v - 1` for at least one TuxPilot
  release (the client picks by sending its `v`; `welcome` and all replies use the client's `v`).
- `server_version` is informational (semver of the implementation). Clients MUST gate UI on `features`, not on
  `server_version`.
- `schema/v1.json` describes the latest v1 minor revision; the changelog lists what each revision added.

## 11. Security notes

- Local only: the server never binds 0.0.0.0 and is not reachable over LTE. The hotspot's WPA2 is a second layer,
  not the only one.
- The bridge doesn't publish cereal messages and doesn't touch CAN. It writes params in exactly two places: its own
  `TuxBridgeTokens`/`TuxBridgePairing`, and (v1.1) the allowlisted settings of section 5.3, only while the owner has
  switched on "allow changes" on the comma (default off), with the onroad rule, type/range checks and read-back of
  section 5.4. A write can change a setting the driver could also change on the comma (e.g. the driving
  personality while driving), nothing else: no control input, no safety limit.
- Tokens and pairing secrets are only stored hashed. Tokens, secrets and codes never appear in logs.
- Out of scope for v1: per-token permissions (every token reads everything and, with "allow changes" on, may write),
  token expiry (use "unpair all").

## 12. Changelog

| Version | Date | Changes |
|---|---|---|
| v1.0 | 2026-12-22 | First version: topics `drive`, `alert`, `lead`, `path`, `dm`, `car`, `device`, `gps`, `context`; pairing (QR secret or 6-digit code), tokens, pinning; read-only `params.get`/`params.list`; `params.set` always `not_supported` |
| v1.1 | 2026-12-23 | Settings writes: feature `params.write` (only while "allow changes", param `TuxBridgeWrites`, is on; switching it closes sessions with 1001); `params.set` → `result {key, value}` with the read-back value (5.4); `params.list` entries get optional `reason` and `unit`, `writable` is now real; allowlist extended (`GreenLightAlert`, `LeadDepartAlert`, `BlinkerPauseLateralControl`, `BlinkerMinLateralControlSpeed`, `BlinkerLateralReengageDelay`, `RoadEdgeLaneChangeEnabled`, `MaxTimeOffroad`, `Mads` read-only); `ShowDebugInfo` is `offroad` (was `live`: it only applies after a restart); `AlwaysOnDM`/`RecordFront` respect their lock params; new errors `not_writable_onroad`, `locked`, `invalid_value`, `write_failed`, `write_rate_limited`; pairing page on the comma. `server_version` 1.1.0 |
