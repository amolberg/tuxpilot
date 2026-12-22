# Task 07: car bridge v1, read-only (M10)

You are a worker on TuxPilot (personal openpilot fork, MG4 EV 2022, comma four). Implement **v1 (read-only)** of
`docs/tuxpilot/CAR-BRIDGE.md` (read it fully). The Android MG Utility plugin lives in another repo and is built by
someone else against **your contract and mock server**, so those must be excellent: precise, versioned, testable,
runnable on any Linux PC without a comma device.

Your tree: `/root/projects/tuxpilot-wt/bridge` (git worktree, branch `wt/bridge`, based on `tuxpilot`). Only writer.

## Rules (non-negotiable)
- Commit on `wt/bridge` only. **Never push. Never touch `mg-4-custom`.** No amend/rebase after committing.
- Never write personal names or aliases of the owner or the assistant anywhere; identity is preconfigured, check
  `git config user.email` (`271960157+amolberg@users.noreply.github.com`; set name `Alex Molberg` locally if needed).
- No device/car/LAN access. Internet only for git hosts / PyPI (test-only tools).
- **The service never publishes cereal messages, never writes Params (except its own pairing/token keys, see
  below), never touches CAN, never imports anything that can.** v1 has **no** settings-write path at all
  (`params.set` → error `not_supported`).
- Code in `tuxpilot/bridge/`. Upstream edits only: one `PythonProcess` line in
  `openpilot/system/manager/process_config.py` gated by a param `TuxBridgeEnabled` that **defaults OFF**, and param
  keys in `openpilot/common/params_keys.h` (`TuxBridgeEnabled` BOOL default 0, `TuxBridgeTokens` for token hashes,
  PERSISTENT | DONT_LOG). List every upstream edit in `docs/tuxpilot/PATCHES.md`.
- **Runtime dependencies on the device: stdlib + what openpilot already ships** (`pyproject.toml` dependencies:
  e.g. `cryptography` via `PyJWT[crypto]`, `numpy`, `pycapnp`). No new runtime deps (the comma's venv is fixed). So
  implement the WebSocket server (RFC 6455 server side, text frames, ping/pong, close) on `asyncio` + `ssl`
  yourself, or reuse something already vendored in the tree. Test-only deps (pytest, `websockets` client) are fine
  in your venv. mDNS: skip unless trivially possible with stdlib; document the fixed-IP fallback.
- No full SCons build; build only `libparams_c.so` if you need it (don't commit it), or inject a fake Params.
- Never leave background jobs running. Check `df -h /` before big downloads (keep ≥ 20 GB free).

## Deliverables
1. **`docs/tuxpilot/bridge/CONTRACT.md`**: the `tuxpilot.bridge.v1` contract, normative (MUST/SHOULD): transport
   (wss, port, path), handshake (`hello`/`welcome`), auth + pairing flow (pairing secret → device token, cert
   pinning via QR payload: exact QR JSON format), every message type with examples, every topic with every field
   (name, type, unit, range, nullability, source cereal field), rates/limits/errors (error code table),
   versioning/compat rules, liveness, staleness, the Kernel Panic `context` topic and the device-computed `quiet`
   flag rules (CAR-BRIDGE.md §7), and a changelog section.
2. **`docs/tuxpilot/bridge/schema/v1.json`**: JSON Schema (draft 2020-12) for every client→server and
   server→client message, generated from (or tested against) the code's single topic-mapping source of truth
   (`tuxpilot/bridge/topics.py`). A test fails if code and schema drift.
3. **`tuxpilot/bridge/`**: `bridged.py` (entry point / process), topic mapping from cereal (`SubMaster`,
   conflated, low priority), rate limiter (per-topic latest-wins, max Hz clamp, per-client request rate, max 2
   clients), auth (pairing secret with expiry, 256-bit tokens, only hashes stored), TLS with a self-signed cert
   generated on first start (stored under the params/persist dir, not in git), and binding only to the
   hotspot/Wi-Fi interface address (configurable; never 0.0.0.0 on device; document how it picks the address).
   Pairing UI on the comma is out of scope for v1: provide a CLI (`python -m tuxpilot.bridge.pair`) that prints the
   pairing payload + an ASCII QR if a stdlib/vendored QR generator exists in the tree (openpilot has QR code
   code for the UI; reuse it if feasible), else just the JSON.
4. **Replay/mock mode** (`python -m tuxpilot.bridge.mock`): serves the exact same contract on a normal Linux PC
   from (a) a recorded route (rlog/qlog path or public route id; reuse `tuxpilot/tools/canlog.py`'s download/cache
   helpers and openpilot's `LogReader`; the public MG4 route `73d49d6e14131585/00000122--524c127afa` is cached in
   `/root/projects/tuxpilot-wt/cache/logs/`) at real time or `--speed N`, looping; and (b) a synthetic scenario
   generator (no logs needed: drive, lead car, lane change, alert, blindspot, disengage) so the app developer can
   trigger every state including `quiet` transitions. Options for no-TLS/dev-token mode **only** in mock (clearly
   marked insecure, refused on device). Document quick start in `docs/tuxpilot/bridge/MOCK.md` (3–5 commands).
5. **Tests** (`tuxpilot/bridge/tests/`, offline): WebSocket framing (incl. fragmented/oversized/invalid frames),
   handshake/auth (bad token, expired pairing secret, replayed secret, rate-limited auth failures), topic mapping
   against real messages from the cached route, schema validation of every emitted frame, rate limiter, max
   clients, `quiet` flag rules, staleness/liveness, `params.set` refused, the process-config gate (param off →
   process not started), and an end-to-end test: mock server + client over TLS with a pinned cert.
6. **`docs/tuxpilot/M10-BRIDGE.md`**: what was built, how to enable on device (param over SSH), resource budget
   measured on PC (CPU/RSS of mock at default rates), known limitations, and what needs the device to verify.

## Report checklist (end your final message with this, filled in)
- [ ] Commits on `wt/bridge` (`git log --oneline tuxpilot..wt/bridge`)
- [ ] Upstream files touched (should be only process_config.py + params_keys.h + PATCHES.md)
- [ ] Test commands + output; schema-drift test; e2e TLS test
- [ ] Mock quick start verified from a clean shell (commands you ran)
- [ ] Runtime deps used (must be stdlib or already in openpilot's pyproject)
- [ ] What needs the device to verify
- [ ] Scratch cleaned up, no background jobs
