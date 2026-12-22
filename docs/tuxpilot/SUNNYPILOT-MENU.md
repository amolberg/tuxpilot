# sunnypilot feature menu (M3)

A decision menu of sunnypilot features TuxPilot could cherry-pick, without merging sunnypilot.
It ends with a detailed MADS analysis and a short list of suggested first picks. It is docs only; no code
was changed. Items marked **unverified** come from reading code or naming, not from a test or a drive.

## 1. What was inspected

| Repo | Ref | Commit | Date |
|---|---|---|---|
| `sunnypilot/sunnypilot` | `master` | `fa0c401a4cea7abcf46ba3cafc656e5d1be38d88` | 2026-12-20 |
| `sunnypilot/sunnypilot` | `dev` (only the file tree was listed) | `5964b41c4a13274b9b4b9378b200897c4b2b9cd3` | 2026-12-20 |
| `sunnypilot/opendbc` | `master` (= submodule pin of sp `master`) | `4cae2ae05b4d861867e2716f353925c4faadd579` | 2026-12-18 |
| `sunnyhaibin/panda` | submodule pin of sp `master` | `bb6cef0d604324b515f60f48cf1aba281b3f4e9d` | 2026-11-28 |
| `commaai/panda` (for the diff) | our submodule pin | `2ac5253ddb7f7533b7f082796cb7016ef71fdd1e` | 2026-11-27 |
| ours: `amolberg/tuxpilot` | `tuxpilot` | `1b90e8067` (`bump to 1.0.1`) + docs | 2026-12-19 |
| ours: `amolberg/opendbc` | `tuxpilot` (Lukas `mg4-ev-20261111`) | `42904d39de54` | 2026-12-20 |
| Lukas `opendbc` (for comparison only) | `mg4-ev-20261203` | `870d8f1b` | |

### How far sunnypilot is from our base

The distance is smaller than expected:

- **openpilot side.** sunnypilot `master` has merged commaai `master` up to `release: openpilot 1.0`
  (`5df3948e`, 2026-12-15). Our base `1b90e8067 bump to 1.0.1` is only **3 commits** later. Both trees use the
  new `openpilot/` sub-directory layout, so sunnypilot paths map 1:1 to ours.
- **opendbc side.** sunnypilot opendbc and our MG4 port share the commaai merge-base `27fa1c5d`, and sunnypilot
  has also merged `66b40028` (2026-11-25, `safety: reset heartbeat mismatches on every engagement`), which our
  MG4 branch sits on. sunnypilot opendbc has **no MG4 / `mg_canfd`** support. It only has the upstream `mg.h`
  (MG ZS/MG5, a debug-only safety mode).

The real cost of a port is not version drift. It is sunnypilot's **shared infrastructure** (below).

### How sunnypilot lays out its features

| Where | What |
|---|---|
| `openpilot/sunnypilot/` | Most openpilot-side logic: `mads/`, `selfdrive/controls/lib/*` (lane change, blinker pause, NNLC, speed limit, smart cruise, e2e alerts, road-edge), `selfdrive/selfdrived/events*.py` (EventsSP), `selfdrive/car/` (ICBM, cruise ext, car-specific events), `models/` + `modeld_v2/` (model selector and their own modeld), `mapd/`, `livedelay/`, `sunnylink/`, `system/` (params migration, statsd, a sensord fork) |
| `openpilot/selfdrive/ui/sunnypilot/` | The raylib UI. `layouts/settings/*` and `onroad/*` are for **TIZI/TICI (comma 3/3X)**. `mici/` is for the **comma four** and is small: home, onboarding, models, sunnylink, an "always offroad" button, BSM indicators, and MADS status colours |
| `openpilot/system/ui/sunnypilot/` | Widget library (toggles, option controls, tree dialog, html render, ...) |
| `opendbc/sunnypilot/` | `mads_base.py`, `interfaces.py` (`CarInterfaceBaseSP`, BSM helper, setup hooks), and per-brand `car/<brand>/{mads,icbm,carstate_ext,values_ext,...}.py` |
| `opendbc/safety/sunnypilot/` | `mads.h`, `mads_declarations.h`. Plus MADS edits inside `safety.h`, `declarations.h`, `lateral.h` and many `safety/modes/*.h` |
| `common/params_keys.h` | **137 extra param keys** compared with our tree |
| `cereal/custom.capnp` | 523 lines (ours: 71). Fills the reserved `Event` slots `@107..@116, @136` with `SelfdriveStateSP`, `ModelManagerSP`, `LongitudinalPlanSP`, `OnroadEventSP`, `CarParamsSP`, `CarControlSP`, `BackupManagerSP`, `CarStateSP`, `LiveMapDataSP`, `ModelDataV2SP`, `GpsLocationSP`. `services.py` adds 10 services |
| `cereal/log.capnp` | Renames `PandaState.controlsAllowedRESERVED1/2 @38/@39` to `controlsAllowedLateral/Longitudinal`. Upstream added the reserved fields for forks in `f170440f4` (#37747) |
| Submodules | Forks of **panda** (`sunnyhaibin/panda`), **msgq**, **tinygrad**, **opendbc**, plus a `neural_network_data` submodule |

Counted against our tree, sunnypilot `master` modifies about **91 upstream files under `selfdrive/`**
(including UI and tests), 9 under `system/ui/`, 3 in `cereal/`, and 2 in `system/manager/`.

### Shared infrastructure and what it would cost us

| Tag | Infra | Port cost / advice |
|---|---|---|
| **P** | Param keys in `params_keys.h` | Cheap. Add only the keys a feature needs, one line each (with the same name and default as sunnypilot) |
| **C** | `custom.capnp` structs + `services.py` | Medium. If a feature needs one, copy that struct **with the same capnp ID and slot number**, so our logs stay readable by sunnypilot tools. Every upstream `log.capnp` sync then touches the reserved block, so record it in PATCHES.md |
| **E** | `EventsSP` / `OnroadEventSP` (a parallel event + alert system, about 23 SP alert definitions in `sunnypilot/selfdrive/selfdrived/events.py`) | Medium. For one or two alerts it is cheaper to add the event to upstream `selfdrive/selfdrived/events.py` (a PATCHES.md entry) than to port EventsSP |
| **O** | opendbc `CarParamsSP` / `CarControlSP` / `CarStateSP` and the `CP_SP` argument threaded through **every** `CarInterface`/`CarState`/`CarController` signature | **Expensive and invasive.** It changes every brand, the MG4 port included. Avoid it. Re-express what a feature needs with upstream structs or a small MG-only shim |
| **PF** | Forked panda firmware (`heartbeat_engaged_mads`, `controls_allowed_sp_pkt` in health, `safety_param_sp` via `0xdf` param2) | Small diff (6 files, +45/-9 in `board/` and `python/` vs commaai `2ac5253`). It is still a panda-firmware change, so it goes in a proposal |
| **UI-T** | TIZI/TICI settings and onroad UI | **Not used on the comma four.** Anything that only lives here would need a new mici screen |
| **UI-M** | mici (comma four) UI | Small. Only a few SP hooks exist |
| **SL** | sunnylink (cloud): server-driven settings UI, backups, remote access, uploader, stats | On the comma four, sunnypilot's own settings (MADS, lane change, cruise, ...) are mostly **set remotely through sunnylink** (`sunnylink/settings_ui_src/pages/*.yaml`, `remote_configurable: true`), because the mici UI has no panels for them. Without sunnylink we set params over SSH or build our own small mici panel |
| **X** | External downloads at runtime (mapd Go binary from `github.com/pfeiferj/openpilot-mapd`, OSM data, model lists from `raw.githubusercontent.com/sunnypilot/sunnypilot-models`) | Owner decision (network, privacy, supply chain) |

## 2. Main table

Effort: **S** = a few files and no new infra; **M** = new infra piece(s) or several upstream patches;
**L** = cross-cutting (panda + opendbc + openpilot + UI). "Source" is the latest sunnypilot commit touching the
feature on `master` (the feature files were moved by `560cde61a`, the `openpilot/` restructure, so earlier
history is before that commit).

MG4 facts used below: **angle** steering (`steerControlType = angle`), stock ACC by default, openpilot
longitudinal as **alpha** (op-long), `radarUnavailable = True`, **no BSM signal decoded yet** (M2), **comma four**
(mici UI).

| # | Feature | What it does | Main files/dirs (sp `master`) | Shared infra | Safety / CAN TX? | Effort | MG4 relevance | Rec. |
|---|---|---|---|---|---|---|---|---|
| 1 | **MADS** (Modular Assistive Driving System) | Lateral can run without ACC. Separate lateral/long engagement, pause on brake, unified engagement | `openpilot/sunnypilot/mads/`, `opendbc/safety/sunnypilot/mads*.h`, `opendbc/sunnypilot/car/*/mads.py`; source `ee120a148` (oc) / `878f2a6f` (safety) | P, C, E, PF, (O), SL for settings | **y**: panda allows lateral without `controls_allowed`; heartbeat and health change | **L** | **high** (most-wanted driving feature) but **no LKAS button known**, see §3 | **later** (proposal first) |
| 2 | sunnypilot settings UI | TIZI/TICI settings panels (steering, cruise, display, visuals, models, vehicle, ...) | `selfdrive/ui/sunnypilot/layouts/settings/`, `system/ui/sunnypilot/widgets/` | UI-T, P | n | L | **none** on comma four (mici UI not used by these panels) | **skip**; build tiny mici panels per feature if needed |
| 3 | sunnylink settings (SDUI) | Cloud/app-driven settings pages, compiled from YAML | `sunnypilot/sunnylink/settings_ui_src/`, `settings_ui.json`, `tools/compile_settings_ui.py` | SL | n | M | low. Useful *only* as a design reference for a param list | **skip** |
| 4 | Neural Network Lateral Control (NNLC) | Per-platform NN feed-forward for **torque** lateral | `sunnypilot/selfdrive/controls/lib/nnlc/`, `neural_network_data` submodule, `opendbc/sunnypilot/car/torque_data/neural_ff_weights.json`; source `674d01ecc` | O, C (`CarParamsSP.neuralNetworkLateralControl`) | n | M | **none**: MG4 is angle-controlled, there is no MG4 model | **skip** |
| 5 | Torque tuning tools | Custom/live torque params, relaxed live torque, jerk-aware torque, torque v0 | `sunnypilot/selfdrive/controls/lib/latcontrol_torque_*.py`, `locationd/torqued_ext.py`, `steering_sub_layouts/torque_settings.py` | P, O, UI-T | n | M | **none** (angle) | **skip** |
| 6 | Live/fixed lateral delay toggle (lagd toggle) | Choose live-estimated (`lagd`) vs a fixed software delay | `sunnypilot/livedelay/`; source `53e13a7bc` | P | n | S | low–med. Could help tune MG4's 0.3 s `steerActuatorDelay` | later |
| 7 | Auto lane change timer / nudgeless | Lane change after a timer (0/0.05/0.5/1/2/3 s) without a nudge. Optional "wait for clear BSM" | `sunnypilot/selfdrive/controls/lib/auto_lane_change.py` + patch to `selfdrive/controls/lib/desire_helper.py`; source `a06366ce9` | P | n (planning only) | S | **high** for comfort, **but unsafe without BSM**. Pair with M2 | **take after M2** (keep default = Nudge) |
| 8 | Road-edge lane change block (RELC) | Blocks a lane change toward a road edge (model road-edge std + lane-line probs) | `sunnypilot/selfdrive/controls/lib/relc.py`; source `2d859a8ca` (#1085) | P, C (`ModelDataV2SP.left/rightLaneChangeEdgeBlock`), E (`laneChangeRoadEdge`) | n | S–M | **med–high**: no BSM yet, so a model-based guard is extra protection | **take** (with #7, or alone) |
| 9 | Blind-spot features (BSM display, lane-change wait) | Onroad BSM indicators. ALC waits for a clear blind spot. `has_bsm()` per brand | `selfdrive/ui/sunnypilot/onroad/blind_spot_indicators.py` (used by mici HUD too), `auto_lane_change.py` (`AutoLaneChangeBsmDelay`), `opendbc/sunnypilot/car/interfaces.py:has_bsm` | P, UI-M | n | S | **high once M2 lands** (needs `leftBlindspot/rightBlindspot`) | **take after M2** |
| 10 | Blinker pause lateral | Pauses steering below a speed while the blinker is on, re-engages after a delay | `sunnypilot/selfdrive/controls/lib/blinker_pause_lateral.py` + `controlsd_ext.get_lat_active`; source `560cde61a` | P | n (lateral just goes inactive, which is always allowed) | S | **high**: urban turns with angle steering fighting the driver | **take** |
| 11 | Lane turn desire | Sends a turn desire to the model below a speed when the blinker is on (and the blind spot is clear) | `sunnypilot/selfdrive/controls/lib/lane_turn_desire.py` + `desire_helper.py`; source `560cde61a` | P, C (`TurnDirection`) | n | S | med | later |
| 12 | Green light / lead-departure alerts | Chime when the light turns green or the lead drives off while stopped | `sunnypilot/selfdrive/controls/lib/e2e_alerts_helper.py`; source `560cde61a` | P, E | n | S–M | med. Works with vision leads (no radar) | **take** (as plain upstream events) |
| 13 | Speed limit control / assist | Speed limit resolver (car / map / combined policies) plus assist that adjusts set speed | `sunnypilot/selfdrive/controls/lib/speed_limit/`, `card.py` `VCruiseHelper` patch; source `106221e91` | P, C (`LongitudinalPlanSP`, `CarStateSP.speedLimit`, `LiveMapDataSP`), E | n with op-long; **y** for stock ACC (needs ICBM button TX) | M–L | med. MG4 TSR speed-limit signal unknown (data-gated). Map source needs #16 | later |
| 14 | Smart Cruise Control (vision / map turn speed) | Slows for curves from the model or map | `sunnypilot/selfdrive/controls/lib/smart_cruise_control/`; source `0dacd0eec` | P, C, (X for map) | n (op-long only) | M | med, only with op-long | later |
| 15 | Intelligent Cruise Button Management (ICBM) | Drives the *stock* ACC set speed by spoofing cruise buttons | `sunnypilot/selfdrive/car/intelligent_cruise_button_management/`, `opendbc/sunnypilot/car/*/icbm.py` | O, C, P | **y**: CAN TX of buttons. MG4 safety today rejects any pressed button on `0x1E1` | M | med (speed limit with stock ACC) | **skip** for now |
| 16 | OSM / mapd map data | Offline OSM speed limits, curves, road name | `sunnypilot/mapd/`, `selfdrive/ui/sunnypilot/layouts/settings/osm.py`, `onroad/road_name.py`, `locationd/gps_fuser.py` | X (Go binary from GitHub + OSM downloads), C, P | n | M | low–med | later (owner decides on X) |
| 17 | Custom ACC increments | Short/long-press set-speed step sizes | `sunnypilot/selfdrive/car/cruise_ext.py`, `card.py` / `selfdrive/car/cruise.py` patch | P, (O) | n (op-long only) | S | med if op-long is used (5 km/h steps) | later |
| 18 | Dynamic Experimental Control (DEC) | Auto-switch between chill and experimental longitudinal | **removed**: `5ec0c0219 Sunset Dynamic Experimental Mode (DEC) (#2056)`, 2026-10-16 | — | n | — | — | **skip** (gone from sp) |
| 19 | Model selector / modeld_v2 | Download and switch driving models, sunnypilot's own modeld (Chestnut, USB GPU, ...) | `sunnypilot/models/`, `sunnypilot/modeld_v2/`, `ModelManager_*` params; source `5fc330bd6`, `fa0c401a4` | C (`ModelManagerSP`), X, tinygrad fork, UI-M (`mici/layouts/models.py`) | n | **L** | low. Stock model is the TuxPilot baseline | **skip** |
| 20 | Blendful lateral policy (alpha) | Blends the model path toward lane center | `sunnypilot/modeld_v2/blendful.py` (#2073, `97135965e`) | modeld_v2, C | n | M | low (alpha, model-coupled) | skip |
| 21 | Developer UI / onroad info panels | Dev UI, chevron metrics, true vEgo, rainbow path, rocket fuel, standstill timer, torque bar | `selfdrive/ui/sunnypilot/onroad/developer_ui/`, `chevron_metrics.py`, `rainbow_path.py`, `rocket_fuel.py` | UI-T, P | n | M | **none on comma four** (TIZI/TICI only) | skip (write our own mici overlay if wanted) |
| 22 | Sound / alert customization, Quiet mode | Quiet mode plays only `warningSoft`, `warningImmediate*`, `promptDistracted`, `promptRepeat` (`ALERTS_ALWAYS_PLAY`). SP alert sounds `promptSingleLow/High`. Our `soundd.py` has critical-max ramp sounds that sp's copy lacks, so redo the hunk by hand rather than cherry-picking it | `sunnypilot/selfdrive/ui/quiet_mode.py` + `selfdrive/ui/soundd.py` patch; source `24aba1d40` | P, C (`SelfdriveStateSP.AudibleAlert` for the extra sounds) | n | S | med (personal taste) | **take** (QuietMode only) |
| 23 | Display: brightness, onroad screen-off, screensaver, interactivity timeout | Display tweaks | `selfdrive/ui/sunnypilot/layouts/settings/display.py`, `ui_state.py` (`OnroadScreenOffTimer`, `ScreenSaver*`, `InteractivityTimeout`) | UI-T, P | n | S–M | low. Mostly wired in the TIZI/TICI UI; mici effect unverified | skip |
| 24 | Forced offroad ("Always offroad", boot mode) | Keeps the device offroad with ignition on (pandad masks ignition). Optional boot into it | `selfdrive/pandad/pandad.cc` + `panda_safety.cc` (`getOffroadMode`), `system/manager/manager.py` (`DeviceBootMode`), `mici/layouts/settings.py` | P, UI-M | n. It *reduces* actuation: no car safety mode is set | S–M | med (parked updates, diagnostics while the car is on) | later (good 2nd wave) |
| 25 | Max time offroad | Configurable shutdown timer instead of the fixed 30 h | `system/hardware/power_monitoring.py` (`MaxTimeOffroad`) | P | n | **S** | **high**: protects the MG4's 12 V battery (12 V drain is a commonly reported MG4 issue; unverified for our car) | **take** |
| 26 | sunnylink + backups | Cloud pairing, remote settings, encrypted param backup/restore, athena-like remote access incl. SSH proxy (`wss://athena.sunnylink.ai`, `ssh.sunnypilot.ai`), uploader, influx stats | `sunnypilot/sunnylink/` | SL, C (`BackupManagerSP`), X | n | L | low. **Privacy**: device id, params and logs go to a third-party cloud; remote shell proxy | **skip** |
| 27 | Fleet / upload controls | `OnroadUploads` (allow the uploader onroad), sunnylink uploader, copyparty LAN file server | `system/manager/process_config.py` (`uploader_ready`), `EnableCopyparty` | P, (SL) | n | S | low–med | later (`OnroadUploads` only) |
| 28 | Car-specific "sunnypilot car" hooks | Per-brand `*_ext.py` (carstate/values/fingerprints), `CarInterfaceBaseSP`, `car_specific.py` events, platform selector (`CarPlatformBundle`) | `opendbc/sunnypilot/car/<brand>/`, `opendbc/sunnypilot/car/interfaces.py`, `sunnypilot/selfdrive/car/car_specific.py` | O | varies | L | **none** (no MG code there). We already force the `MG_4_EV` fingerprint | skip (pattern only, see §3.4) |
| 29 | Driver-monitoring tweaks under MADS | DM counts `carControl.latActive` as engaged. Gas counts as driver input only when fully engaged | `selfdrive/monitoring/dmonitoringd.py` patch (`0b7df7df1` #1820) | — | n | S | part of MADS | with MADS |
| 30 | Stop-hold debounce | Debounces the stop release in op-long | `sunnypilot/selfdrive/controls/lib/stop_hold.py` (`b12d75706`, #2178) | — | n (op-long) | S | low–med (op-long only) | later |

## 3. MADS in detail

### 3.1 What MADS does for the driver

- **Separate engagement.** Lateral (lane centering, "ALC") and longitudinal (ACC) can be on independently.
  Lateral can be engaged by:
  - the car's **LKAS / LFA button** (`ButtonType.lkas`);
  - the **main cruise** switch turning on (`MadsMainCruiseAllowed`);
  - **Unified Engagement Mode** (`MadsUnifiedEngagementMode`, UEM): engaging cruise also engages lateral, and
    lateral then **stays on after cruise disengages** until the MADS button or car off.
- **Brake behaviour** (`MadsSteeringMode`, `sunnypilot/mads/helpers.py:MadsSteeringModeOnBrake`):
  `0` remain active, `1` pause (lateral resumes on brake release), `2` disengage lateral.
- **Silent pause states.** With lateral-only engaged, door open / seatbelt at standstill, wrong or reverse
  gear, brake hold and park brake **pause** lateral silently instead of raising a disengage alert
  (`mads.py:update_events`). Lateral comes back when the condition clears.
- **Blinker pause** is a separate feature (#10), commonly used with MADS.
- **Alerts.** New SP events `lkasEnable`, `lkasDisable`, `silentLkasEnable/Disable`, `manualSteeringRequired`,
  `manualLongitudinalRequired`, `controlsMismatchLateral`, `pedalPressedAlertOnly`, `wrongCarModeAlertOnly`, ...
- **Partial support ("limited brands").** Rivian and most Tesla have no consistent main/LKAS signal. They are
  forced to UEM + "disengage on brake" (`helpers.py:get_mads_limited_brands`,
  `set_car_specific_params`, `MADS_NO_ACC_MAIN_BUTTON`). **This is the closest model to the MG4 today.**
- **Settings** (params, all `P`): `Mads`, `MadsMainCruiseAllowed`, `MadsSteeringMode`,
  `MadsUnifiedEngagementMode`. Brand extras: `TeslaMadsScreenButton`. On the comma four they are shown only in
  **sunnylink** (`sunnylink/settings_ui_src/pages/steering.yaml`, section `mads`). The TIZI/TICI panel is
  `selfdrive/ui/sunnypilot/layouts/settings/steering_sub_layouts/mads_settings.py`. **The mici UI has no
  MADS settings.**

### 3.2 Panda side (opendbc safety + panda firmware)

Files (sunnypilot opendbc `4cae2ae0`):

- `opendbc/safety/sunnypilot/mads_declarations.h`:
  - flags `ALT_EXP_ENABLE_MADS 1024`, `ALT_EXP_MADS_DISENGAGE_LATERAL_ON_BRAKE 2048`,
    `ALT_EXP_MADS_PAUSE_LATERAL_ON_BRAKE 4096` (mirrored in `opendbc/safety/__init__.py:ALTERNATIVE_EXPERIENCE`);
  - `MADSState` (edge-tracked `acc_main`, `mads_button`, `op_controls_allowed`, `braking`,
    `mads_steering_disengage`);
  - disengage reasons (brake, lag, button, ACC main off, non-PCM main desync, heartbeat mismatch, steering).
- `opendbc/safety/sunnypilot/mads.h`, the state machine. Lateral is **requested** on a rising edge of:
  - `acc_main_on`,
  - the MADS button, or
  - `controls_allowed` (this is UEM, on the panda side).

  It is **granted** (`safety.controls_allowed_lateral = true`) only when `system_enabled` is set. It is
  **removed** on:
  - an ACC-main falling edge,
  - a steering-disengage rising edge,
  - brake, depending on the mode. Pause re-requests on release if the brake was the only reason,
  - RX lag (`tick`),
  - 3 heartbeat mismatches (`mads_heartbeat_engaged_check`).

  It never touches `controls_allowed`.
- Generic hooks in `opendbc/safety/safety.h`:
  - `rx_hook_copy` calls `mads_state_update(vehicle_moving, acc_main_on, controls_allowed, brake_pressed || regen_braking, steering_disengage)` after `generic_rx_checks()`;
  - `tick_copy` calls `mads_exit_controls(MADS_DISENGAGE_REASON_LAG)`;
  - `heartbeat_check_copy` calls `mads_heartbeat_engaged_check()`;
  - `set_hooks_copy` keeps the MADS flags across a safety-mode change;
  - new entry points: `safety_param_sp()`, `safety_mads_alternative_experience()`, `safety_heartbeat_mads()`.
- `opendbc/safety/declarations.h`: `SafetyState` gains `mads_button_press`, `m_mads_state`,
  `controls_allowed_lateral`, `heartbeat_engaged_mads`, `heartbeat_engaged_mads_mismatches`. `SafetySetup`
  gains `current_safety_param_sp` (a **second 16-bit param**, separate from `safetyParam`) and brand bools.
- `opendbc/safety/lateral.h`: every lateral check (torque, angle, curvature) uses
  `controls_allowed || controls_allowed_lateral`. Longitudinal (`get_longitudinal_allowed`) still uses
  `controls_allowed` only. The test `test_longitudinal_allowed_independent_of_mads` covers this.
- **Panda firmware fork** (`sunnyhaibin/panda` `bb6cef0d` vs commaai `2ac5253`, +45/-9):
  - `board/main_comms.h`: `0xdf` (alternative experience) takes `param2 = safety_param_sp` and calls
    `safety_mads_alternative_experience()`; `0xf3` (heartbeat) takes `param2 = engaged_mads`.
  - `board/health.h` + `main_comms.h`: `controls_allowed_sp_pkt` (bit0 = lateral-or-full, bit1 = full).
  - `board/main.c`: siren/heartbeat-lost handling also for `heartbeat_engaged_mads`.
  - `python/__init__.py`, `python/constants.py`: matching host API.

**What each brand's safety mode must do:**

- set `safety.acc_main_on` from a trustworthy main-switch signal;
- optionally set `safety.mads_button_press` (`MADS_BUTTON_PRESSED` / `NOT_PRESSED`; it stays `UNAVAILABLE`
  otherwise);
- keep `brake_pressed` / `regen_braking` / `vehicle_moving` accurate;
- optionally set `steering_disengage`;
- for non-PCM (op-long) cars where the main state is *computed*, add a desync check like Hyundai's.

Real examples:

- **Hyundai CAN-FD**, `opendbc/safety/modes/hyundai_canfd.h`:
  - In `hyundai_canfd_rx_hook`, cruise buttons `0x1cf`: `mads_button_press = GET_BIT(msg, 23U)` (the LFA
    button), main button bit 19. The alt-buttons variant `0x1aa` uses bits 39 / 34.
  - `acc_main_on = GET_BIT(msg, 66U)` from `SCC_CONTROL 0x1a0` (stock long only).
  - In op-long mode the main state is toggled on the device. `hyundai_common.h:hyundai_common_acc_main_on_sync()`
    exits MADS with `MADS_DISENGAGE_REASON_NON_PCM_ACC_MAIN_DESYNC` after 3 mismatches.
  - Car side: `opendbc/sunnypilot/car/hyundai/mads.py` (LFA/LKAS icon handling in the controller,
    `get_main_cruise` toggle).
- **Toyota**, `opendbc/safety/modes/toyota.h`: no MADS button in safety. `acc_main_on` comes from `0x1D3` bit 15
  or `0x365` bit 0 (whichever the car has), so on Toyota MADS engages from the main switch or UEM.
- **Tesla**, `opendbc/safety/modes/tesla.h`: an optional "screen button" (3/4/5-finger touch count in
  `msg->data[3]`), selected by `safety_param_sp` flags. This shows how sunnypilot fakes a MADS button on a car
  without one.

### 3.3 openpilot side

sunnypilot files:

- `openpilot/sunnypilot/mads/mads.py` (`ModularAssistiveDrivingSystem`: events, UEM, brake modes, lateral
  mismatch counter vs `pandaStates[].controlsAllowedLateral`);
- `mads/state.py` (states `disabled`, `paused`, `enabled`, `softDisabling`, `overriding`; reuses the upstream
  soft-disable timer);
- `mads/helpers.py` (sets `CP.alternativeExperience` MADS bits, limited brands);
- tests `mads/tests/test_mads_state_machine.py`, `test_mads_steering_mode.py`;
- `sunnypilot/selfdrive/selfdrived/events.py` + `events_base.py` (EventsSP);
- `sunnypilot/selfdrive/controls/controlsd_ext.py` (`get_lat_active` uses `selfdriveStateSP.mads.active`,
  builds `CarControlSP.mads`).

Upstream files they patch for MADS:

| File | Change |
|---|---|
| `selfdrive/car/card.py` | `set_alternative_experience()` + `set_car_specific_params()` after fingerprinting; publishes `carParamsSP` / `CarParamsSP` param |
| `selfdrive/selfdrived/selfdrived.py` | creates `self.mads`, `events_sp`, calls `mads.update(CS)`, publishes `selfdriveStateSP.mads` and `onroadEventsSP`. Mutes `canBusMissing` in park while MADS-paused |
| `selfdrive/controls/controlsd.py` | `CC.latActive` from `ControlsExt.get_lat_active()` instead of `selfdriveState.active` |
| `selfdrive/pandad/pandad.cc`, `panda.cc`, `panda.h`, `panda_safety.cc` | heartbeat with `engaged_mads` (`selfdriveStateSP.mads.enabled`), `set_alternative_experience(alt, safety_param_sp)` from `CarParamsSP.safetyParam`, `PandaState.controlsAllowedLateral` from health |
| `selfdrive/monitoring/dmonitoringd.py` | DM active when `carControl.latActive` (see #29) |
| `selfdrive/ui/soundd.py` | `selfdriveState` timeout alert also when MADS is engaged |
| `selfdrive/ui/ui_state.py`, `selfdrive/ui/mici/onroad/{status,torque_bar,confidence_ball}.py` | `UIStatus.LAT_ONLY` / `LONG_ONLY` colours |
| `cereal/custom.capnp`, `log.capnp`, `services.py` | `ModularAssistiveDrivingSystem`, `SelfdriveStateSP`, `CarControlSP`, `OnroadEventSP`, `PandaState.controlsAllowedLateral` |
| `common/params_keys.h` | the 4 MADS params |

### 3.4 What an MG4 hook would need

Our safety mode is `opendbc/safety/modes/mg_canfd.h` (Lukas `mg4-ev-20261111`).

| MADS input | MG4 today | What it would need |
|---|---|---|
| `controls_allowed` rising edge (UEM) | **Available.**<br>• op-long: SET falling edge toggles `enter_controls()`/`exit_controls()`, up falling edge enters (`0x1E1` bits 45 / 63).<br>• stock ACC: `pcm_cruise_check()` from `ACC_CMD 0x16E` bus 2 `AccSysSts` 2..6 | Nothing. UEM works on the panda with no new signals |
| `safety.acc_main_on` | **Not set** by `mg_canfd.h` | Candidates:<br>(a) stock-ACC mode: `ACC_CMD.AccSysSts != 0` (standby or more), already decoded in the RX hook; meaning of 0 vs "main off" is **unverified**.<br>(b) Lukas `mg4-ev-20261203` renames `0x1DA` to `ACC_STATE` and adds `AccMainOn` at bit 246 (bus 2, from the camera); **unverified on our car**, and `0x1DA` is not an RX check in `20261111`.<br>(c) op-long mode: the stock ACC is kept off, so there may be no main state at all unless (b) follows the switch. openpilot's `CS.cruiseState.available` must use the **same** signal, or add a desync check like Hyundai's |
| `safety.mads_button_press` | **No LKAS/LFA button known.** `CRUISE_BUTTONS 481/0x1E1` has only `BtnSet`, `BtnUp`, `BtnDown`, `BtnClick`, `BtnGapLeft`, `BtnGapRight` | Find one during the M1 drive capture: a steering-wheel custom/"star" key, or a lane-assist button if the car has one (**unverified that either exists or is on CAN**). Until then leave it `MADS_BUTTON_UNAVAILABLE` |
| `brake_pressed`, `vehicle_moving` | Set (`0x46` bit 237, `0x13E`) | Nothing |
| `regen_braking` | Not set (one-pedal regen not exposed) | Optional. Without it, "pause on brake" ignores regen-only slowing, which is fine |
| `steering_disengage` | Not set | Nothing (no such MG4 concept known) |
| Lateral TX check | `steer_angle_cmd_checks(...)` on `LKA_CMD 0x89` | With sunnypilot's `lateral.h` it automatically honours `controls_allowed_lateral`. The MG-specific torque-limit and constant-field checks are independent of engagement. No change |
| Long TX check | `get_longitudinal_allowed()` | Stays `controls_allowed`-only, so lateral-only can never send accel/torque. No change |
| `0x1E1` to bus 2 (op-long) | all buttons must be clear | No change |

**MG4 engagement model that works with today's signals** ("limited brand", like Tesla/Rivian):

- Engage both with SET (op-long) or by engaging stock ACC.
- Brake: long drops (`exit_controls`). Lateral follows `MadsSteeringMode`.
  - With **pause** (`ALT_EXP_MADS_PAUSE_LATERAL_ON_BRAKE`), the panda re-requests lateral on brake release
    when the brake was the only reason. This works without any button.
- Lateral off: openpilot drops `engaged_mads` in the heartbeat (the panda follows after 3 mismatches) or
  sends no steering request. A driver gesture is needed for "lateral off": cancel/SET semantics in op-long, or
  a found button. That is an **owner decision** (questions 1 and 2).
- sunnypilot forces limited brands to "disengage on brake" (`helpers.py`). For the MG4 we would want "pause".
  That is allowed by the panda logic above but is a TuxPilot-specific choice, so it must be justified in
  the proposal.

**Changes this implies in `mg_canfd.h`** (for the proposal, no code here):

1. Set `safety.acc_main_on` from one agreed signal, and add it to the RX checks with frequency, checksum and
   counter handling consistent with the existing PDU checks.
2. Optional: `safety.mads_button_press` once a button is found.
3. Optional, for op-long: a desync check if `acc_main_on` is computed on the device, as Hyundai does.
4. Port the core MADS hunks: `safety.h`, `declarations.h`, `lateral.h`, `safety/sunnypilot/mads*.h`,
   `safety/__init__.py`. Port only the MADS lines; sunnypilot's copies also carry unrelated MISRA refactors.
5. Panda firmware: the 6-file `sunnyhaibin/panda` diff. Our MG4 safety already lives in opendbc and is compiled
   into the panda firmware we flash, so this is a firmware *diff*, not a new capability. **Unverified:** how our
   build signs/flashes the internal panda on the comma four. sunnypilot does it, so it is possible.

**Changes on the car / openpilot side:**

- `opendbc/car/mg/carstate.py`: `cruiseState.available` from the same main signal; `ButtonType.lkas` event if a
  button is found (the type already exists upstream in `car.capnp`).
- `carcontroller.py`: in lateral-only, keep `LKA_STATE 0x1DA` forwarding and the hands-on warning handling
  consistent. **Unverified:** whether the MG4 EPS accepts `LKACmdSts = 4` while the stock ACC is off or in
  standby. Test this in the car first.
- openpilot: the files in §3.3, with "mg" added to the limited-brand logic (or our own variant), and a way to set
  the 4 params on the comma four (SSH or a small mici toggle; see question 3).

### 3.5 Test plan

1. **Safety unit tests (CI).** Port `opendbc/safety/tests/mads_common.py` (`MadsSafetyTestBase`, about 40
   tests). Add MADS subclasses to our MG4 safety test for both configs (stock ACC, op-long). Cover:
   - lateral only after a legitimate rising edge (`acc_main_on` / button / `controls_allowed`);
   - each brake mode;
   - RX lag and heartbeat mismatch clear lateral;
   - **long never allowed in lateral-only**;
   - angle command rejected when neither flag is set;
   - MADS off (`alternativeExperience` without 1024) behaves exactly like today.

   Run the opendbc MISRA/cppcheck job.
2. **openpilot unit tests.** Port `sunnypilot/mads/tests/*`. Run process replay on an existing MG4 route with
   `Mads=0`: the outputs must be identical, which proves the port is a no-op when off.
3. **Bench / parked** (owner, no driving). Check:
   - `pandaStates[].controlsAllowedLateral` follows engage, brake, release and cancel;
   - killing `selfdrived` drops lateral within about 3 heartbeat ticks;
   - safety mode / alt-experience survive an ignition cycle.
4. **Car, empty lot, low speed.** Check:
   - EPS response in lateral-only with the stock ACC off/standby;
   - brake pause/resume;
   - door/seatbelt silent pause at standstill;
   - DM alerts in lateral-only.

   Then a short public-road drive.

### 3.6 Effort and risk

- **Effort: L.** Rough split:

  | Part | Effort |
  |---|---|
  | panda fork diff | S |
  | opendbc safety core + MG hooks + tests | M |
  | openpilot MADS module + EventsSP (or upstream events) + custom.capnp structs + 8–10 upstream patches | M–L |
  | comma four settings | S–M |
  | car validation | M (data-gated) |

  Expect each sunnypilot/upstream sync to touch `safety.h`, `lateral.h`, `selfdrived.py`, `controlsd.py` and
  `pandad.cc`. Every one of these goes in PATCHES.md.
- **Risk.**
  - This **changes what the panda allows**: lateral without `controls_allowed`. Per the TuxPilot rules it needs
    a written, approved proposal in `proposals/` before any code.
  - The main hazards:
    - lateral staying active when the driver believes the system is off (UX / alerts);
    - a wrong `acc_main_on` signal letting lateral engage unexpectedly;
    - the MG4 EPS or camera behaving differently with ACC off;
    - forgetting the DM patch, which would leave lateral-only unmonitored.
  - **Biggest-ticket item.** Do it after the low-risk picks and after M1 has looked for a main/LKAS signal.

## 4. Suggested first picks

Low risk, no panda/safety change, useful on the MG4:

1. **Max time offroad** (#25). It is S: one param plus a `power_monitoring.py` hunk. It protects the 12 V
   battery and has no driving impact.
2. **Blinker pause lateral** (#10). It is S: one module plus a small `controlsd` hook. It only makes lateral
   inactive, which is always allowed, and helps on urban turns with angle steering.
3. **Road-edge lane change block** (#8). It is S–M: a model-based guard against lane changes toward a road
   edge. It adds protection while BSM is still missing. Its alert can be an upstream event to avoid EventsSP.
4. **Quiet mode** (#22). It is S: one module plus a hand-adapted `soundd.py` hunk. Warnings and DM prompts still play.
5. **Green light / lead-departure alerts** (#12). It is S–M: alerts only, using vision leads.

Next, tied to M2 (BSM): auto lane change timer + BSM wait (#7, #9).

## 5. Attribution and process

- **Correction (M7):** sunnypilot's own code is under a **custom MIT-style licence** (`LICENSE.md` in their repo,
  copy in `tuxpilot/sunnypilot/LICENSE.md`), not plain MIT. It requires permission for commercial or
  closed-source use, plus the acknowledgments now in the README credits and the top-level README header.
  Keep the sunnypilot copyright header on every file taken
  (`Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.`), and keep `LICENSE.md`
  credit (README Credits already names sunnypilot).
- **One feature per commit.** The commit message names the feature and links the source:
  `sunnypilot/sunnypilot@<sha>` (and `sunnypilot/opendbc@<sha>` / `sunnyhaibin/panda@<sha>` when used).
  Use the SHAs in §1 and §2.
- Every upstream-file hunk goes into [PATCHES.md](PATCHES.md). Prefer new files under `tuxpilot/` (or a
  verbatim `sunnypilot/...` path when it keeps the source recognisable) over edits to upstream files.
- Anything touching safety, CAN TX or panda firmware (MADS, ICBM, speed limit with stock ACC) needs an
  approved proposal in [`proposals/`](proposals/) first.
