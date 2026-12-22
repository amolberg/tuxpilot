# TuxPilot progress ledger

Updated at every milestone. "Verified" says how each result was checked. The car runs `mg-4-custom`, which is
untouched by all of this (openpilot `191a530ca`, opendbc `42904d39`).

## Milestones (Phase 1 complete 2026-12-22; M6–M8 added after owner decisions)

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
| M8 | MADS for MG4: written proposal | DONE (**DRAFT, awaiting decision**). No MADS code | `77b73b9be` (worker task 05), merge `88b46e349` | [proposals/0001-mads-mg4.md](proposals/0001-mads-mg4.md): the v1 recommendation is unified engagement, brake disengages, and no `mg_canfd.h` change (Rivian-style limited brand). It covers the panda firmware diff (5 files), invariants as tests, the openpilot plan without the CP_SP/EventsSP plumbing, risks, rollback, and data needed. Route evidence: [re/mads-acc-signals-73d49d6e.md](re/mads-acc-signals-73d49d6e.md) (`AccMainOn` always 0 on the public route; EPS followed `LKA_CMD` with `ACC_CMD` in standby for ~8.6 s) |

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

## Open questions for the owner

1. **Sync to Lukas's `mg4-ev-20261203`?** It restructures the port and changes safety/controller code.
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
12. **Home-screen title**: (a) "TuxPilot", (b) "TuxPilot" + small mascot, (c) keep "openpilot" and add a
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

## Worker threads

| Task spec | Tree / branch | Status |
|---|---|---|
| [01-re-toolkit](tasks/01-re-toolkit.md) | `tuxpilot-wt/re-toolkit` / `wt/re-toolkit` | Merged `9be3b450f`; worktree and branch removed |
| [03-sunnypilot-menu](tasks/03-sunnypilot-menu.md) | `tuxpilot-wt/sp-menu` / `wt/sp-menu` | Merged `9267a74ee`; worktree and branch removed |
| [04-sp-features](tasks/04-sp-features.md) | `tuxpilot-wt/sp-features` / `wt/sp-features` | Merged `538e9e922`; worktree and branch removed |
| [05-mads-proposal](tasks/05-mads-proposal.md) | `tuxpilot-wt/mads-proposal` / `wt/mads-proposal` | Merged `88b46e349`; worktree and branch removed |

## Process notes

- The first two task specs (`201ac8308`) quoted two personal names in their rules text. This was reworded to
  neutral wording in `580f57d80` (a new commit; pushed history was not rewritten) Both specs, and the template rule in `tasks/README.md`, now carry the standard
  wording (`8d1de566b`). Every push is gated by a grep of the diff and commit messages vs `191a530ca` / opendbc `42904d39`.
- During M3 research, a worker briefly lazy-fetched sunnypilot blobs into the main checkout's object store (no
  working-tree or branch change; `git count-objects` normal afterwards).
- M7/M8 workers also lazy-fetched some sunnypilot blobs into the shared object store while searching history
  (harmless, the same as above). The M7 worker found that the max-time-offroad commit message (`47753f82e`) links
  `560cde61a`. The correct latest source is `7461f70fd`, as recorded in M7-FEATURES.md (no amend).
