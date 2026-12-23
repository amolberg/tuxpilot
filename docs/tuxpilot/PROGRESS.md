# TuxPilot progress ledger

Updated at every milestone. "Verified" says how each result was checked. The car runs `mg-4-custom`, which is
untouched by all of this (openpilot `191a530ca`, opendbc `42904d39`).

## Milestones (Phase 1 complete 2026-12-22; M6–M8 added after owner decisions; Phase 2 = M9–M12; M13–M14 added after owner requests)

| # | Milestone | Status | Commit (openpilot `tuxpilot` / opendbc `tuxpilot`) | Verified how |
|---|---|---|---|---|
| M0 | Foundation | DONE | `f0ec6dc0e` | Docs only. The diff touches only `docs/tuxpilot/**` and the README header. Upstream remotes (commaai, Lukas, sunnypilot; both repos) added fetch-only (push URL `DISABLED`) and fetched |
| M1 | Signal inventory + RE toolkit | DONE | `65b740c69` (SIGNALS/DRIVE-CAPTURE), `9be3b450f` (toolkit merge, worker task 01) + this commit (route findings) | Toolkit: 17 offline tests pass (`pytest tuxpilot/tools/tests`, re-run by the lead on the merged tree). Ran on all 27 rlogs of Lukas's public route. Self-check: the DBC bit for blinker L/R, door, seatbelt, brake, reverse and park ranks #1 against carState (MCC 0.95–1.00, lag 0). Report: `re/route-73d49d6e-00000122.md` |
| M2 | Blind spot (data-gated) | **BLOCKED-ON-DATA** (scaffold done) | `b1d004fff` (gitlink bump) / opendbc `42ee571a` | `opendbc/car/mg/blindspot.py` is wired into carstate. `confirmed=False` keeps `left/rightBlindspot` False, and the message is never looked up. 6 new tests (gate + decode plumbing through `CarInterface` with a synthetic DBC message). The opendbc verify suite passes: 432 tests OK (15 skipped), `ruff` clean. RX only, nothing sent to the car changes |
| M3 | sunnypilot feature menu | DONE | `9267a74ee` (worker task 03) | Docs only. Reviewed by the lead: 30 features with source SHAs (sp `fa0c401a`, sp-opendbc `4cae2ae0`, sp-panda `bb6cef0d`), plus a MADS deep-dive and an MG4 hook analysis |
| M4 | Car-screen bridge design | DONE | `aeb7859d1` | Docs only. Service rates are taken from `cereal/services.py`. The param keys exist in `common/params_keys.h`. Live param re-read confirmed in `selfdrived.params_thread` |
| M5 | Branding plan | DONE | `6a8d20429` | Docs only. Every file path cited was checked to exist (mici UI, `soundd.py` WAV format 48 kHz mono 16-bit) |
| M6 | Read-only quick wins: `wheelSpeeds`, `brakeHoldActive` | DONE (`wheelSpeeds`); `brakeHoldActive` **skipped on evidence** | `2981ec1ed` (gitlink bump) + this commit / opendbc `5ab73f11` | `WhlSpdFR` scale checked on the public route: the median wheel/`VehSpdAvg` ratio is 0.997–1.008 in every speed bin for all four wheels (FR is just coarser, 0.03125 km/h), so all four are published. A replay of segments 5–6 through the real `CarInterface` gave wheel/`vEgoRaw` = 0.9996–1.0002 with `canValid` 100 %. `EHBS_HOLD.BrkHoldActive` is set while driving and braking (29 rising edges, runs at up to 71 km/h), so it isn't auto-hold and stays unpublished (pinned by a test). 2 new tests. The opendbc suite passes: 434 tests OK, `ruff` clean. RX only |
| M7 | sunnypilot features: max time offroad, blinker pause lateral, road-edge LC block, quiet mode, green light / lead departure | DONE | `538e9e922` (merge of `47753f82e` `af3c47e12` `b9dca1c04` `7c190d2f1` `64743e17b` `fb92c4b2b`, worker task 04) + `ef7b72d9a` (licence acknowledgments) | One commit per feature, each with a source link and the sunnypilot header. Each is behind a Param that defaults to stock ([M7-FEATURES.md](M7-FEATURES.md)). 140 offline tests pass (re-run by the lead), `ruff` clean, `log.capnp` parses with the new `laneChangeRoadEdge @107` and `e2eChime @108` (TuxPilot, at the end of the enum). The worker also ran the upstream tests (power monitoring, selfdrived alerts/state machine, latcontrol) against a targeted `libparams_c` build. No panda/safety/opendbc/TX code changed. The only effect on what's sent to the car is the optional blinker pause, which can only make `latActive` False. The MG4 carcontroller ramps from the measured angle on resume (read-only check) |
| M8 | MADS for MG4: written proposal | DONE. **APPROVED** 2026-12-22 with all recommended defaults (code on review branches only) | `77b73b9be` (worker task 05), merge `88b46e349` | [proposals/0001-mads-mg4.md](proposals/0001-mads-mg4.md): the v1 recommendation is unified engagement, brake disengages, and no `mg_canfd.h` change (Rivian-style limited brand). It covers the panda firmware diff (5 files), invariants as tests, the openpilot plan without the CP_SP/EventsSP plumbing, risks, rollback, and data needed. Route evidence: [re/mads-acc-signals-73d49d6e.md](re/mads-acc-signals-73d49d6e.md) (`AccMainOn` always 0 on the public route; EPS followed `LKA_CMD` with `ACC_CMD` in standby for ~8.6 s) |
| M9 | MADS v1 (proposal 0001) | DONE. Review: **APPROVED for the drive-test build only** (2026-12-22 08:15, default OFF), included in `tuxpilot-drivetest`. **Not merged into `tuxpilot`**, never into `mg-4-custom` | `tuxpilot-mads`: opendbc `0f6c68b2`, panda `98c6483`, openpilot `b3ad67c03`. Review sheet: `docs/tuxpilot/proposals/0001-mads-mg4-REVIEW.md` on the openpilot branch | **MADS off = stock, proven:** the pre-/post-MADS safety libraries were fed 57,333 random MG4 inputs plus 5.37 M route CAN frames per config and gave identical RX/TX/forward decisions and state bytes. A full-route `selfdrived`→`controlsd` replay gave 158,796 identical messages. Safety suite 4,349 OK, mutation 2,026/2,026 killed, MISRA OK, release build OK, panda H7 firmware builds, openpilot `tuxpilot` tests 270 passed. MADS on (route replay): SET cancels keep steering with the "Steering still on" alert, brake ends both. Red gates that are also red on `tuxpilot`: the opendbc coverage gate at `mg_canfd.h:91` and panda MISRA 8.7 in `ignition.h`. Lead added a codespell config line and the panda `LICENSE.sunnypilot.md` |
| M10 | Car bridge v1, read-only | DONE | `5033bd20c` (merge of `0196eb72d`, worker task 07) | `tuxbridged` (stdlib WebSocket + TLS, pinned cert, pairing → hashed tokens, rate limits, max 2 clients, binds the Wi-Fi interface only). It never publishes cereal, never touches CAN, and writes only its own pairing/token params (AST-checked by a test). Gated by `TuxBridgeEnabled` (default **off**). Contract `docs/tuxpilot/bridge/CONTRACT.md` + `schema/v1.json`, both generated from `tuxpilot/bridge/topics.py` with a drift test. PC mock: synthetic scenarios + route replay (`docs/tuxpilot/bridge/MOCK.md`). Lead re-ran the whole `tuxpilot/` suite after the merge: 272 passed, 2 skipped. Not run on the device (see M10-BRIDGE.md) |
| M11 | Branding v1 | DONE (not rendered) | `409263b5a` | Home title "TuxPilot", the version line unchanged (upstream version visible), "TuxPilot starting", an About TuxPilot settings page (tagline **sudo drive**, versions, credits, sunnypilot acknowledgment), and an original flat penguin mascot with pilot goggles (`tuxpilot/assets/`, SVG + 64/96/180 px PNGs). **Review fix:** the assets were first stored in Git LFS, which the device can't fetch (it pulls LFS from comma's bucket). They are now plain blobs via a `.gitattributes` override, and `mascot_path()` falls back to no icon unless the file has the PNG magic (8 tests). Alerts and the onroad view are untouched. **No screenshot:** the mici UI needs native parts (msgq, raylib) that need a full build. Checked by `tuxpilot/tests/test_branding.py` and `ruff` |
| M12 | Upstream sync prep | DONE on **review branches, NOT merged** | `tuxpilot-sync-20261222`: opendbc `e273665c` (Lukas `mg4-ev-20261203` + commaai `66b40028` + our commits), openpilot `49032d42b` (+ commaai master `104c687d8`). Doc: `docs/tuxpilot/sync/20261222.md` on that branch | **Recommendation: wait.** Steering is unchanged (158,792 identical steering frames in replay). But stock-ACC engagement moves to `0x1DA`, which stayed 0 on the public route, so openpilot might not engage with stock ACC. The safety accel max goes 1.0 → 1.5 m/s² (car code still requests ≤ 1.0), the accel encoding changes, the radar-brake handover moves from the panda to openpilot, and MG4 safety tests drop from 102 to 26. Coverage gate (84 %) and MISRA (14 findings in Lukas's code) fail on the new port. The worker's one safety edit (`4df4ab7e`: `enter_controls()`/`exit_controls()` instead of direct writes, needed for commaai's `test_globals`) is called out in the doc. 20 behaviour changes, line-referenced |
| M13 | Mascot v2, animated (replaces the rejected v1) | DONE (**awaiting image review**; not rendered on a device) | `6094c5921` (merge of `ace46810b`, worker task 09) | Original penguin co-pilot: goggles pushed up, smug half-lids, head about 45 %, 2-tone shading, rim light. Rig of part SVGs + `rig.json` + 6 clips (`idle`, `wave`, `happy`, `thinking`, `sleep`, `alert-sad`) → PNG sprite sheets at 64/128/256 px + `sheets.json`, which are the same files for the comma four and the MG Utility plugin (`docs/tuxpilot/MASCOT-PLAYER.md`, timing `frame = floor(t*fps) mod n`). 4 render rounds kept in `docs/tuxpilot/mascot/rounds/` with notes; final `docs/tuxpilot/mascot/preview.png` + GIFs. Sheets 2.2 MB, docs 2.3 MB, **no Git LFS** (checked; the `.gitattributes` override also covers `docs/tuxpilot/mascot/`). Reproducible build (byte-identical, dev-only resvg/Pillow venv). The raylib player (`tuxpilot/ui/mascot.py`) is used on the About page (`wave` → `idle`) and the offroad "starting" view (`thinking`, 128 px sheet), never onroad/alerts. Missing or corrupt sheet → no icon. 25 player/asset tests; the whole `tuxpilot/` suite on the merged tree: 299 passed, 2 skipped |
| M14 | Drive-test candidate | DONE | **`tuxpilot-drivetest`** = `tuxpilot` (`f5e04f7ba`) + merge of `tuxpilot-mads` (`0d3a50984`) + DRIVETEST.md update (`67b71db77`) + this ledger (merged in). Gitlinks: opendbc `tuxpilot-mads` `0f6c68b2`, panda `tuxpilot-mads` `98c6483`, `.gitmodules` → `../../amolberg/*` | Car port = the current `mg4-ev-20261111` (not the sync branch). One conflict (`params_keys.h`, both appended blocks kept). `.gitattributes` keeps the `tuxpilot/assets/**` LFS override, and all 28 committed PNGs (assets + mascot docs) were checked to be real PNG blobs (`\x89PNG`); `git ls-files ':(attr:filter=lfs)tuxpilot/'` is empty. Pushed with `GIT_LFS_SKIP_PUSH=1`: no new LFS objects (Q19). `tuxpilot/` tests on the merged tree in a minimal venv: 429 passed, 4 skipped, 13 errors. The 13 are the MADS DM tests, which need a built `libparams_c`/msgq (`OpenpilotPrefix`). They fail the same way on `tuxpilot-mads` itself in that venv and passed in the M9 worker's env with the built libraries. [DRIVETEST.md](DRIVETEST.md): the panda reflashes on first start and on rollback; MADS is step 5 (empty lot first) |
| M15 | Car bridge v1.1: settings from the car screen + pairing page on the comma | DONE on **`wt/bridge-settings`, not merged** (awaiting review) | branch `wt/bridge-settings` (from `tuxpilot-dev`), one commit per item; see [bridge/V1_1-REVIEW.md](bridge/V1_1-REVIEW.md) | `params.set` behind the new `TuxBridgeWrites` ("allow changes", default **off**), allowlist per the shared v1.1 contract (CONTRACT.md 5.3/5.4) with `ShowDebugInfo` moved to `offroad` (the UI only applies it at start), `offroad` keys only while `deviceState` says offroad (unknown = onroad), read-back, 1 write/s per token, audit log. All writes go through `tuxpilot/bridge/settings.py` (AST-checked). Mock `--allow-writes`. "Car screen" page next to About TuxPilot (mici UI): logic tested on PC, **not rendered**. Not run on the device |

## Summary of Phase 1

- **Docs** (`docs/tuxpilot/`): README (credits), ROADMAP, PATCHES, UPSTREAM-SYNC (tracks commaai `master` at
  release points, Lukas's dated branches, per-feature sunnypilot cherry-picks, test gate), SIGNALS, DRIVE-CAPTURE,
  SUNNYPILOT-MENU, CAR-BRIDGE, BRANDING, `proposals/` (safety-gate template), `tasks/` (worker specs).
- **Code**: `tuxpilot/tools/` (CAN RE toolkit: loader, inventory, correlator, timeline parser, tests);
  `opendbc/car/mg/blindspot.py` + tests (disabled BSD scaffold). There are no changes to safety,
  `carcontroller.py`, CAN TX or limits.
- **Key findings**
  - The head-unit decomp names the warning `RDA_L/RBSDAndLCAWrnng` (rear radar, 0 none / 1 level 1 / 2 level 2 per
    side). That gives the drive log a clear target: a 2-bit field per side.
  - The comma sees **three** live buses: 0 = car side, 2 = camera side, and **bus 1 = a gatewayed body/chassis bus
    with 68 undecoded addresses**. Bus 1 is the most promising place for mirror BSD lamps and other body signals.
  - Lukas's newer `mg4-ev-20261203` restructures the port (`mg4.dbc`, `mg.h`, `test_mg4.py`) and adds
    `ACC_STATE.AccMainOn`. It has no BSD either.
  - Cheap RX-only wins: `wheelSpeeds` is done (M6). Still open: cruise standstill/cluster speed, trunk in `doorOpen`,
    and the steady blinker state `0x32E` 18.6/18.7. `brakeHoldActive` needs a real auto-hold signal (M6 finding).
- **Worker threads used:** 2 (task 01 RE toolkit, task 03 sunnypilot menu). Both were reviewed, merged and their
  worktrees removed.

## Branches awaiting review (never merged by the lead)

| Repo | Branch | Head | What |
|---|---|---|---|
| `amolberg/opendbc` | `tuxpilot-mads` | `0f6c68b2` | MADS v1 safety core + MG4 MADS tests (M9) |
| `amolberg/panda` | `tuxpilot-mads` | `98c6483` | MADS firmware hunks (5 files) + `LICENSE.sunnypilot.md` (M9) |
| `amolberg/tuxpilot` | `tuxpilot-mads` | `b3ad67c03` | MADS openpilot side, `.gitmodules` → amolberg/panda, gitlinks, REVIEW sheet (M9). Branched from `7493b9fc1`; merging needs two append-only conflict fixes (`params_keys.h`, `PATCHES.md`) |
| `amolberg/opendbc` | `tuxpilot-sync-20261222` | `da830d48` | Lukas `mg4-ev-20261203` sync prep (M12) |
| `amolberg/tuxpilot` | `tuxpilot-sync-20261222` | `f7c8cc05b` | commaai master `104c687d8` + sync doc (M12) |
| `amolberg/tuxpilot` | `tuxpilot-drivetest` | `tuxpilot` + `tuxpilot-mads` (see M14) | M14 drive-test candidate, for installing on the comma. MADS included (approved for this build only, default off) |

## Sync doc 20261222 decisions (recorded 2026-12-22; reviewer decisions on the low-risk questions)

Source: `docs/tuxpilot/sync/20261222.md` §6 on branch `tuxpilot-sync-20261222`.

| Sync Q | Decision | What it means |
|---|---|---|
| 1. Longitudinal mode the car runs | **OPEN** (owner) | Asked again in DRIVETEST.md ("note stock ACC vs openpilot longitudinal") |
| 2. Sync decision | **OPEN** (owner) | Until then `tuxpilot` and `tuxpilot-drivetest` stay on Lukas `mg4-ev-20261111` |
| 3. openpilot `master` | **a**: wait for the next commaai release point | `tuxpilot` stays on `1.0.1`. The master merge stays only on the sync branch |
| 4. Tell Lukas? | **OPEN** (owner). Outward-facing: **nobody contacts Lukas** until the owner says yes | — |
| 5. Safety tests for the new MG4 code | **b**: MG4 test classes on opendbc's shared suites, as a test-only commit on the sync branch | **Done** (worker task [10](tasks/10-sync-mg4-tests.md)): opendbc `da830d48`, 120 new MG4 tests on the shared suites, full safety suite 4128 OK, `mg.h` coverage 84 % → 97 %. Five findings, e.g. the drive-torque check is only partial (byte 46 unchecked) and `ACC_STATE` has no checksum. Summarized in sync doc §7 |
| 6. MADS vs the new layout | **a**: rebase MADS only after the sync is decided | `tuxpilot-mads` stays on the current layout (`mg_canfd.h`) |
| 7. Publishing the opendbc side | **a**: keep `tuxpilot-sync-20261222` as its own branch, never merged into `tuxpilot` | — |

**Drive test:** `tuxpilot-drivetest` is deliberately built on the **current** car port (`mg4-ev-20261111`, what
`mg-4-custom` runs), not on the sync branch. The sync's E2/E3/E5 (stock-ACC engagement source, cruise-available,
the missing ACC fault alert) need their own separate car check. DRIVETEST.md says so.

## Open questions for the owner

1. ~~Sync to Lukas's `mg4-ev-20261203`?~~ **Superseded** by the 7 questions in `docs/tuxpilot/sync/20261222.md` §6 on
   branch `tuxpilot-sync-20261222` (prepared in M12). Original text: It restructures the port and changes safety/controller code.
   (a) stay on `20261111` for now, (b) sync in Phase 2 after a diff review (recommended), (c) sync now.
2. **Drive capture** ([DRIVE-CAPTURE.md](DRIVE-CAPTURE.md)): (a) do the full checklist (blind spot + parked body
   signals), recommended; (b) blind spot only; (c) later.
3. ~~Easy RX-only carstate fills~~: **answered**. GO for wheel speeds + brake hold, done as M6. Brake hold was
   skipped: the candidate bit isn't auto-hold. Remaining fills (cruise standstill/cluster speed, trunk, steady
   blinker): (a) do them the same way, (b) wait for the drive log.
4. ~~sunnypilot first picks~~: **answered**. All 5, done as M7 (each off by default; how to turn them on is in
   [M7-FEATURES.md](M7-FEATURES.md)).
5. ~~MADS engagement~~ / 6. ~~MADS on brake~~: **superseded** by the 11 questions in
   [proposal 0001 §13](proposals/0001-mads-mg4.md#13-open-questions-for-the-owner). Q1 there is the go/no-go.
7. **Settings for sunnypilot-derived features on the comma four**: (a) params over SSH only, (b) small TuxPilot
   screens on the device, (c) sunnylink (their cloud, not recommended).
8. **Map-based features** (they need a downloaded binary and OSM data): (a) never, (b) later and offline only,
   (c) fine.
9. **Car-screen bridge network**: (a) comma hotspot (recommended), (b) head-unit hotspot.
10. **Road-camera video on the car screen later** (via `webrtcd`, video only): (a) yes, Phase 4b; (b) no.
11. **GPS in the bridge feed**: (a) never, (b) opt-in per pairing, off by default.
12. ~~Home-screen title~~: **answered** (Phase 2 brief): "TuxPilot", done in M11. Original options: (a) "TuxPilot", (b) "TuxPilot" + small mascot, (c) keep "openpilot" and add a
    "TuxPilot" sub-line.
13. **Startup spinner**: (a) penguin, (b) keep the comma spinner.
14. **Sound pack scope**: (a) engage/disengage/refuse/pre-alert only (recommended), (b) no sound changes,
    (c) discuss more.
15. ~~Tagline~~: **answered**. Exactly "sudo drive" (BRANDING.md updated).
16. **The public-route rlog cache** (258 MB, `/root/projects/tuxpilot-wt/cache/`): (a) keep it as a replay
    baseline, (b) delete it.
17. **sunnypilot licence** (found in M7): sunnypilot's own code is under a *custom* MIT-style licence. Commercial
    or closed-source use needs their permission, and a visible acknowledgment is required. It is now in the README
    header and Credits. (a) keep it like this (non-commercial, open source; compliant as far as we can tell);
    (b) also ask sunnypilot for written confirmation; (c) replace the ported code with clean-room reimplementations.
18. **Enable M7 features for the next car build?** (a) all off (stock) and turn them on one by one over SSH, recommended;
    (b) turn on max-time-offroad + quiet mode by default; (c) other.

19. **Git LFS quota on `amolberg/tuxpilot`.** Pushing `tuxpilot-sync-20261222` uploaded **763 MB** of Git LFS objects
    (three new commaai driving-model `.pkl` files from master `104c687d8`) to the repo's GitHub LFS storage. GitHub
    LFS storage and bandwidth are metered per account. (a) fine as is; (b) from now on push upstream-model changes with
    the LFS pre-push upload skipped, and let the device fetch models from commaai (needs an `.lfsconfig` decision);
    (c) delete that branch's LFS objects (requires GitHub support or deleting the repo's LFS store).
20. **Pre-existing red gates** (on `tuxpilot` too, not caused by MADS): the opendbc 100 % coverage gate at Lukas's
    `mg_canfd.h:91`, and panda MISRA 8.7 in opendbc `ignition.h`. (a) fix them now in test-only / suppression commits
    (the same suppression sunnypilot uses for 8.7); (b) leave them until the Lukas sync is decided (the sync changes
    both files).
21. **Panda fork CI**: `amolberg/panda` `tuxpilot-mads` still pins commaai opendbc in its own `pyproject.toml`, so it
    builds only inside openpilot. (a) fine (we build it via openpilot); (b) point it at `amolberg/opendbc`
    `tuxpilot-mads` so the panda repo builds on its own.
22. **Car-bridge pairing without QR**: typed-code pairing must trust the certificate on first use (the user compares a
    short fingerprint). (a) accept for v1; (b) QR-only pairing.

23. **Mascot v2 review** (M13, `docs/tuxpilot/mascot/preview.png`): (a) approved; (b) another design round (feedback
    please); (c) approved, but also show the steering-wheel `pilot` pose somewhere (currently unused by any clip).
24. ~~Drive test timing~~: **resolved**. MADS v1 was approved for the drive-test build, so `tuxpilot-drivetest`
    now includes it (off by default). Install it when the comma is back and follow DRIVETEST.md.

## Blocked on car data

| Item | Needs | Notes |
|---|---|---|
| **M2: confirm BSD signal, then flip `MG4_BSD.confirmed`** | A drive per DRIVE-CAPTURE.md (10+ passes per side, rlogs) | Candidates from the public route: bus 1 `0x362` 33.0, bus 2 `0x2D5` 7.2/9.6–9.7, bus 2 `0x3F3` bytes 6/29–35, bus 1 `0x0C6`/`0x047`. If BSD is on bus 1, carstate needs a bus-1 parser (still RX only) |
| Auto hold (`brakeHoldActive`) | Parked section (`auto hold on/off`) and normal stops with auto hold on | `EHBS_HOLD.BrkHoldActive` is **not** it (M6) |
| EPB (`parkingBrake`), EPS torque (`steeringTorqueEps`), steer faults | Parked section of the capture plus normal driving | Search bus 0/1 |
| FCW/AEB (`stockFcw/stockAeb`), ESP off/active | Hard to trigger on purpose; collect opportunistically | VHAL `AAD_FCW_*`/`AAD_AEB_*` names hint at semantics |
| SOC/charging, TPMS, lights, wipers, hazards, per-door/hood | Parked section of the capture | Not in `CarState`. They'd go into a TuxPilot cereal struct for the bridge |
| LKAS / "star" button, ACC main switch | Parked section (press every steering-wheel button) | Needed for a MADS proposal |
| MADS feasibility: does the MG4 EPS accept `LKA_CMD` while stock ACC is off/standby? | Owner test in an empty lot, only after an approved proposal | Safety-gated, no code before approval |
| MADS v1 car checks (after review + merge) | Bench/parked, then an empty lot | The list is in the REVIEW sheet's "What only the car can prove" (EPS with ACC off/standby, brake-disengage feel, alert audibility, heartbeat/siren on the real panda) |
| Car bridge on the device | Device + head unit | M10-BRIDGE.md: SCons build with the new keys, process gate, `wlan0`/hotspot binding, cert creation, CPU/RSS soak, Android 9 TLS + pinning, `quiet` vs real alerts. v1.1 ([V1_1-REVIEW.md](bridge/V1_1-REVIEW.md)): writes reach the real Params and take effect, the onroad gate against real `deviceState`, the car screen page rendered and used on the comma four |
| Branding + mascot render | Device (or a full PC build) | M11/M13 are not rendered on the mici UI. Check the title width, the About page (`wave` → `idle`), the "starting" mascot, GPU texture memory (the 128 px sheets are 4096 px wide) and CPU while animating |
| Lukas-sync stock-ACC engagement | Short stock-ACC drive with rlogs | Sync doc: the new port engages stock ACC from `0x1DA`, which stayed 0 on the public route |

## Worker threads

| Task spec | Tree / branch | Status |
|---|---|---|
| [01-re-toolkit](tasks/01-re-toolkit.md) | `tuxpilot-wt/re-toolkit` / `wt/re-toolkit` | Merged `9be3b450f`; worktree and branch removed |
| [03-sunnypilot-menu](tasks/03-sunnypilot-menu.md) | `tuxpilot-wt/sp-menu` / `wt/sp-menu` | Merged `9267a74ee`; worktree and branch removed |
| [04-sp-features](tasks/04-sp-features.md) | `tuxpilot-wt/sp-features` / `wt/sp-features` | Merged `538e9e922`; worktree and branch removed |
| [05-mads-proposal](tasks/05-mads-proposal.md) | `tuxpilot-wt/mads-proposal` / `wt/mads-proposal` | Merged `88b46e349`; worktree and branch removed |
| [06-mads-v1](tasks/06-mads-v1.md) | `tuxpilot-wt/mads-{opendbc,panda,op}` / `tuxpilot-mads` | Pushed as review branches; trees kept for review fix-ups |
| [07-car-bridge](tasks/07-car-bridge.md) | `tuxpilot-wt/bridge` / `wt/bridge` | Merged `5033bd20c`; worktree and branch removed |
| [08-upstream-sync](tasks/08-upstream-sync.md) | `tuxpilot-wt/sync-{opendbc,op}` / `tuxpilot-sync-20261222` | Pushed as review branches; trees kept for review |
| [09-mascot-v2](tasks/09-mascot-v2.md) | `tuxpilot-wt/mascot` / `wt/mascot` | Merged `6094c5921`; worktree and branch removed |
| [10-sync-mg4-tests](tasks/10-sync-mg4-tests.md) | `tuxpilot-wt/sync-opendbc` / `tuxpilot-sync-20261222` | Pushed `da830d48` (review branch, not merged) |

## Process notes

- The first two task specs (`201ac8308`) quoted two personal names in their rules text. This was reworded to
  neutral wording in `580f57d80` (a new commit; pushed history was not rewritten) Both specs, and the template rule in `tasks/README.md`, now carry the standard
  wording (`8d1de566b`). Every push is gated by a grep of the diff and commit messages vs `191a530ca` / opendbc `42904d39`.
- During M3 research, a worker briefly lazy-fetched sunnypilot blobs into the main checkout's object store (no
  working-tree or branch change; `git count-objects` normal afterwards).
- M7/M8 workers also lazy-fetched some sunnypilot blobs into the shared object store while searching history
  (harmless, the same as above). The M7 worker found that the max-time-offroad commit message (`47753f82e`) links
  `560cde61a`. The correct latest source is `7461f70fd`, as recorded in M7-FEATURES.md (no amend).
- Phase 2: data-gated items stay BLOCKED-ON-DATA (the comma four is unavailable). Nothing ran on a device, and nothing
  went to `mg-4-custom` (openpilot `191a530ca`, opendbc `42904d39`, both unchanged).
- The M12 push uploaded 763 MB of LFS model files to the fork's GitHub LFS storage (question 19).
- LFS (Q19, until the owner answers): no new Git LFS objects get pushed to `amolberg/tuxpilot`. Pushes use
  `GIT_LFS_SKIP_PUSH=1`. If a branch would need new LFS uploads, stop and record it here. The sync branch
  `tuxpilot-sync-20261222` branched before the M11 LFS fix and still has the mascot v1 assets as LFS pointers. Merge
  `tuxpilot` into it the next time it is touched (it stays unmerged).
