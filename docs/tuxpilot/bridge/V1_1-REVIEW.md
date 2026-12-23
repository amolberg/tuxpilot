# Bridge v1.1 review notes: settings from the car screen + pairing page

Branch `wt/bridge-settings` (from `tuxpilot-dev` `e0334b942`), not pushed. Normative contract:
[CONTRACT.md](CONTRACT.md) 5.3/5.4. Overview for the device: [M10-BRIDGE.md](../M10-BRIDGE.md).

## What changed

One commit per item:

1. **Writes** (`640464059`)
   - New param `TuxBridgeWrites` ("allow changes", BOOL, PERSISTENT, default `0`).
   - `welcome.features` contains `params.write` only while it is on. Switching it closes every session with 1001
     (polled every second). Every `params.set` also re-reads it, so writes stop as soon as it is switched off.
   - `tuxpilot/bridge/settings.py` (`SettingsWriter`) is the only path to openpilot's params. The allowlist is
     enforced inside it. It also checks read-only keys (`Mads`), lock params (`AlwaysOnDMLock`, `RecordFrontLock`),
     type and range (a bool is not an int) and the onroad rule (an `offroad` key only while a fresh `deviceState`
     says offroad; unknown counts as onroad). It writes with `block=True`, reads the value back (a mismatch is
     `write_failed`) and logs an audit line: `params.set by '<label>' (<token id>): <key> <old> -> <new>`.
   - Server: `params.set` runs in a thread behind one lock. Limit: 1 write/s per token. Over it the client gets
     `write_rate_limited` with `retry_after_ms`, which is not a strike toward the request-rate close.
   - `params.list` entries get `writable`, `reason` and `unit`. Five new error codes.
   - Allowlist extended per the table. The schema and the generated CONTRACT blocks were regenerated, and the
     allowlist table is now generated too.
   - Mock: `--allow-writes`, values kept in `<state-dir>/params.json`, `--reset-params`, and `writes on|off` in
     `--interactive` mode.
2. **Docs + schema** (`635166328`)
   - CONTRACT.md v1.1: status, a `welcome` with `params.write`, the 1001 close, `params.list` fields, and the new
     section 5.4 (check order, errors, rate, audit, when settings take effect). Also examples, limits, security
     notes and the changelog.
   - Updated MOCK.md, M10-BRIDGE.md, CAR-BRIDGE.md, ROADMAP, PROGRESS (M15) and DRIVETEST. Every "read-only"
     claim that v1.1 makes untrue was corrected.
3. **"Car screen" page on the comma** (`0198e027a`)
   - New entry right before About TuxPilot (`openpilot/selfdrive/ui/mici/layouts/settings/settings.py`, listed in
     PATCHES.md).
   - Switches: "car screen link" (`TuxBridgeEnabled`) and "allow changes" (`TuxBridgeWrites`).
   - "pair": QR code, large 6-digit code, the `XXXX XXXX` certificate check, the address and a countdown. It waits
     for tuxbridged's certificate and never creates one itself. Without an address it says "connect to Wi-Fi or
     turn on tethering". The code works once; the page shows "paired", or "new code" after it expires, and cancels
     its own code when you leave the page.
   - "unpair all", with the number of paired screens and a slide-to-confirm. The server now also closes a connected
     session whose token was revoked (auth_failed, 4401, within about 1 s).
   - Every entry is disabled onroad, and the pairing page closes when the car starts.
   - Code: the logic is in `tuxpilot/ui/car_screen_model.py` (pure Python, tested). The raylib layer
     `tuxpilot/ui/car_screen.py` is built only from stock widgets. `pair.py` now exposes
     `create_offer`/`device_host`/`PairingOffer`, shared by the CLI and the page.
   - **The page has not been rendered**: this PC has no UI build (`raylib_nb` is missing). Only its logic is
     tested. The raylib file is checked only by compiling it, by static tests, and by reading the upstream widget
     code it calls.

`when` check (item 1, first step), done by reading the code that consumes each `live` key:

| Key | Consumer | Re-read |
|---|---|---|
| `LongitudinalPersonality` | selfdrived `params_thread` | 0.1 s |
| `IsMetric` | selfdrived, card `params_thread`, UI `update_params`, blinker pause | 0.1–3 s |
| `QuietMode` | soundd `QuietMode.load_param` | 2.5 s |
| `GreenLightAlert`, `LeadDepartAlert` | selfdrived `E2EAlertsHelper` param thread | 3 s |
| `ShowDebugInfo` | mici `DrivingLayoutMici` / `DeveloperLayoutMici` **`__init__` only** (plus their own toggle callback) | **never**: it only applies when the UI process starts |

So **`ShowDebugInfo` is `offroad`, not `live`** as in the shared table. It is the only change to the table. Even
offroad, a write only takes effect after the comma restarts; the label says so.

## Test results (exact)

Run from the worktree with
`OPENDBC_REPO=/root/projects/tuxpilot/opendbc_repo /root/.hermes/cache/tuxbridge-venv/bin/python`:

| Command | Result |
|---|---|
| `-m pytest -q tuxpilot/bridge` | **244 passed** in 92.7 s (126 at the start) |
| `-m pytest -q tuxpilot/tests/test_car_screen.py` | 16 passed (also part of the run below) |
| `-m pytest -q tuxpilot` | **Interrupted: 3 errors during collection** (`test_mads_replay.py`, `mads/tests/test_helpers.py`, `mads/tests/test_mads_steering_mode.py`: `ALTERNATIVE_EXPERIENCE` has no `ENABLE_MADS`, because the given `OPENDBC_REPO` is the `tuxpilot` opendbc without MADS; no local opendbc checkout has it). These files are unchanged on this branch |
| `-m pytest -q --continue-on-collection-errors tuxpilot` | **513 passed, 2 skipped, 16 errors** in 95.7 s. The same command at the start (`e0334b942`, clean worktree): 379 passed, 2 skipped, 16 errors, the same 16 (the 3 modules above + 13 `test_mads_dm.py` tests that need the MADS opendbc) |
| `-m tuxpilot.bridge.schema --check` | `up to date` (exit 0) |
| `ruff check` (0.17.8) on every `.py` changed since `e0334b942` | `All checks passed!` |

New test files: `tuxpilot/bridge/tests/test_settings.py` (every allowlist row: valid values and bounds read back,
wrong types incl. bool-for-int, out of range; `live` keys writable onroad and with the onroad state unknown;
`offroad` keys refused in both cases; writes disabled; locks; read-only `Mads`; reason order; read-back mismatch;
audit line; every non-allowlisted param key from `params_keys.h` refused). Also `tuxpilot/bridge/tests/test_writes.py`
(over sockets: feature flag, 1001 close on switching both ways, writes stop at once, onroad/offroad/unknown,
`params.list` fields, every error keeps the connection, the rate limit with no strike and per token across a
reconnect, read-back mismatch, v1.0 behaviour with writes off, every writable key end to end) and
`tuxpilot/tests/test_car_screen.py`. `test_safety.py` now allows Params writers only in `store.py` and in
`SettingsWriter.write` (after `check()`). `test_mock.py` and `test_schema.py` got v1.1 cases.

## What only the device can prove

1. The SCons build with the new `TuxBridgeWrites` key (`params_keys.h`). Here only the Python key parser
   (`fake_params.py`) reads it.
2. The car screen page renders and is usable on the comma four:
   - layout, font sizes, the 64 px code;
   - the QR code at screen height, readable by the head unit's camera;
   - the countdown, "new code", the slide-to-confirm for "unpair all";
   - entries greyed out while driving, and the pairing page closing when the car starts.
3. The UI process can read `/data/params/tuxbridge/` (created 0700 by tuxbridged) and write `TuxBridgePairing`.
   This assumes both run as the same user.
4. A write from the head unit changes the real param (`Params.put(..., block=True)` read back as the same type)
   and takes effect: `QuietMode` within 2.5 s while driving, `LongitudinalPersonality` within about 0.1 s and
   visible in `selfdriveState.personality`, `IsLdwEnabled` refused while driving and accepted parked.
5. The onroad gate against the real `deviceState` (2 Hz), including right after ignition and after tuxbridged
   restarts.
6. Switching "allow changes" on the comma reconnects the head unit app, and "unpair all" disconnects it (4401).
7. Writing Params from tuxbridged's executor thread while its event loop reads them (upstream selfdrived does the
   same from two threads).
8. The cloudlog audit lines show up.

## Doubts

1. **`ShowDebugInfo` diverges from the shared table** (`offroad` instead of `live`, see above). The plugin should
   read `when`/`writable` from `params.list` and not hard-code the table. Alternatively drop the key from the
   allowlist, since a write only applies after a restart.
2. **`Mads` reports `when: "offroad"`.** The table says `-`, but the schema (and v1.0 clients) only know `live` /
   `offroad`. `writable` is always false with `reason: "locked"`, so `when` is informational for it.
3. **`RecordFront` also honours `RecordFrontLock`** (`locked`), like the stock UI. The table only names a lock for
   `AlwaysOnDM`. The lock is a fleet param and is never set on the owner's device.
4. **Additive behaviour outside the settings contract:** a connected session whose token is revoked ("unpair all")
   is closed with `auth_failed`/4401 within about 1 s. Before, it stayed connected until it reconnected. The
   plugin already has to handle `auth_failed`.
5. **Check order** isn't in the shared contract; I defined and documented it (CONTRACT.md 5.4). With writes off,
   an unknown key gets `not_supported`, not `not_allowed`. `locked` comes before `invalid_value`.
6. **What counts as a write for the rate limit:** only requests that pass every check (a refused value doesn't
   count; a write that then fails its read-back does). The limit is per token, not per connection.
7. **`IsMetric` is `live`** (it is re-read live), but it also sets the unit of `BlinkerMinLateralControlSpeed`.
   Switching units while driving with blinker pause on moves that threshold by a factor of 1.6 within 3 s. The
   stock UI allows the same toggle onroad.
8. **`LongitudinalPersonality` has a second writer** (selfdrived, on the steering-wheel distance button). A press
   at the same moment can make the read-back differ, and the app gets `write_failed`. That is correct, but it may
   surprise.
9. **Onroad freshness is 2 s** (the same threshold as the `quiet` rule). An `offroad` write accepted just before
   ignition is the same race the stock UI has. Most `offroad` keys are re-read by their consumers every few
   seconds anyway. `OpenpilotEnabledToggle` is read once when selfdrived starts, so such a write applies to this
   drive or the next, depending on which comes first.
10. **The pairing page computes the address the same way tuxbridged does**, but doesn't ask it. For up to 5 s after
    a network change (tuxbridged's rebind interval) the QR code can name an address the bridge hasn't bound yet.
11. **The page cancels its code in `hide_event`.** If the mici UI fires `hide_event` in cases I didn't foresee
    (e.g. screen dimming), the code is cancelled and a new one is made when the page is shown again.
12. **`PairQR` reaches into `QR`'s private members** (`_url`, `_texture`, `_generate_qr_code`), as the prime
    pairing page does. An upstream change to that widget would break it quietly (only at runtime, on the device).
13. **The audit line sends the head unit's label** (user-chosen, printable, ≤ 64 chars) to cloudlog, which is
    uploaded. It is not a secret, but it is new data in the logs.
14. **No on-device write history** the app can show (CAR-BRIDGE.md 6.5 had a ring buffer). Only cloudlog.
15. **`fake_params.py` now also parses `LongitudinalPersonality`** (its default is a C++ expression). Before,
    FakeParams didn't know the key at all. Nothing else changed in its key table (152 keys, compared).
16. **The mock's `--params`** can't override values the app already wrote to `params.json`. That is intended (they
    persist), and `--reset-params` clears them.

## Follow-up: PC render of the car screen page

The statement above that the page has not been rendered is superseded. It was rendered at 536x240 with
`comma-deps-raylib` (`RAYLIB_BACKEND=headless`) and stubbed `ui_state`/Params: main page, onroad (all entries disabled),
pairing, paired, no network and "unpair all"; the pairing page closed itself when the car started. Fixed from it:
- the `\u00b7` separator is not in the UI font and was drawn as `?`; it is gone,
- the countdown, the address hint and the "no network" help were cut off; the countdown is now on the address card,
- the address card is hidden unless there is a code.

Still open: nothing was run on a device, and the QR code was not scanned. It fills the screen height without a quiet
zone, and the navigation bar briefly covers its top edge. Pairing by the 6-digit code does not depend on it.
