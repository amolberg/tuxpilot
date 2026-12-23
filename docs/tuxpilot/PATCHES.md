# Upstream patches

Every edit TuxPilot makes to a file that exists upstream is listed here. Code that lives only in
`tuxpilot/`, `docs/tuxpilot/` or (car port) `opendbc/car/mg/` does not need an entry unless it edits
an upstream file. After a rebase or upstream sync, walk this list top to bottom and re-apply.

## openpilot (`amolberg/tuxpilot`, branch `tuxpilot`)

| File | Why | How to re-apply |
|---|---|---|
| `.gitmodules` | Point the `opendbc` submodule at `../../amolberg/opendbc.git` (our MG4 port) | Change `url` of `[submodule "opendbc"]` to `../../amolberg/opendbc.git` |
| `opendbc_repo` (gitlink) | Pin our `amolberg/opendbc` `tuxpilot` commit | `cd opendbc_repo && git checkout <tuxpilot sha>`, then `git add opendbc_repo` in a separate commit |
| `launch_env.sh` | `export FINGERPRINT="MG_4_EV"` forces the MG4 platform (fingerprinting is not reliable on MG4 yet) | Append `export FINGERPRINT="MG_4_EV"` at the end |
| `README.md` | Short TuxPilot header above the upstream text | Re-insert the block between `<!-- tuxpilot:begin -->` and `<!-- tuxpilot:end -->` at the top |
| `.gitattributes` | **TuxPilot assets are never Git LFS.** The upstream `*.png`/`*.svg`/`*.wav`/... LFS rules would put them in LFS, but the device's updater (`tools/lfs.sh` → `lfs.py`) fetches LFS objects from comma's bucket (`OPENPILOT_LFS_BUCKET`, default `commaai/openpilot-lfs`), which doesn't have ours. They would stay pointer files on the comma | Keep `tuxpilot/assets/** -filter -diff -merge binary` **after** the upstream LFS lines. Every future TuxPilot asset (images, sounds) goes under `tuxpilot/assets/`. Check with `git ls-files -- ':(attr:filter=lfs)tuxpilot/'` (must print nothing). `tuxpilot/tests/test_branding.py::test_assets_not_in_lfs` enforces it |
| `.gitattributes` (2) | M13 mascot v2: the previews and design rounds under `docs/tuxpilot/mascot/` are not LFS either (small images reviewed on GitHub). The mascot's sources (`build.py`, `rig.json`, `anim/*.json`, `parts/*.svg`) and the round notes stay diffable text instead of `binary` | Keep `docs/tuxpilot/mascot/** -filter -diff -merge binary` right after the `tuxpilot/assets/**` line, then the four `text diff merge` lines for `tuxpilot/assets/mascot/**/*.{py,json,svg}` and `docs/tuxpilot/mascot/**/*.md` (they don't set `filter`, so they stay out of LFS). Check with `git ls-files -- ':(attr:filter=lfs)tuxpilot/' ':(attr:filter=lfs)docs/tuxpilot/'` (must print nothing); `test_assets_not_in_lfs` covers both directories |
| `openpilot/common/params_keys.h` | Param keys of the M7 sunnypilot features ([M7-FEATURES.md](M7-FEATURES.md)) | Re-add the block after the `// TuxPilot: sunnypilot features (M7)` comment at the end of `keys` (one line per key, same flags/type/default) |
| `openpilot/system/hardware/power_monitoring.py` | M7 #25 Max time offroad: `MaxTimeOffroad` param replaces the fixed 30 h timer (logic in `tuxpilot/system/hardware/max_time_offroad.py`) | Import `max_time_offroad_exceeded` from `tuxpilot.system.hardware.max_time_offroad`; in `should_shutdown` replace `offroad_time > MAX_TIME_OFFROAD_S` with `max_time_offroad_exceeded(self.params, offroad_time, MAX_TIME_OFFROAD_S)` |
| `openpilot/selfdrive/controls/controlsd.py` | M7 #10 Blinker pause lateral: pause lateral below a speed while one blinker is on (logic in `tuxpilot/sunnypilot/selfdrive/controls/lib/blinker_pause_lateral.py`) | Import `BlinkerPauseLateral`; at the end of `Controls.__init__` add `self.blinker_pause_lateral = BlinkerPauseLateral(param_thread=True)`; in `state_control`, directly after the stock `CC.latActive = ...` line add `CC.latActive = self.blinker_pause_lateral.apply(CS, CC.latActive)` (it may only turn lateral off; `test_controlsd_hook` checks the placement) |
| `openpilot/cereal/log.capnp` | TuxPilot `OnroadEvent.EventName` values (M7): `laneChangeRoadEdge @107`, `e2eChime @108` | Re-add the `# TuxPilot events` block at the end of `enum EventName`, each value marked `# TuxPilot`. **If an upstream sync adds EventName values, renumber ours to follow the new upstream maximum** (capnp ordinals must be dense) and update `TUXPILOT_EVENTS` in `tuxpilot/selfdrive/tests/test_tuxpilot_events.py` if names change. Old TuxPilot logs then decode those ordinals as the new upstream events (and our events in them become unknown) |
| `openpilot/selfdrive/selfdrived/events.py` | Alerts for the TuxPilot events: `laneChangeRoadEdge` (WARNING, LOW, `prompt`, plus a shorter mici text) and `e2eChime` (PERMANENT, LOW, `prompt`, 3 s; callback `e2e_chime_alert` picks "Green Light" or "Lead Car Moving") | Re-add the entries marked `# TuxPilot` in `EVENTS` (`laneChangeRoadEdge` before `laneChange`, `e2eChime` at the end), the `e2e_chime_alert` function before `EVENTS`, and the mici `laneChangeRoadEdge` entry after `laneChangeBlocked` in the `EVENTS.update` block |
| `openpilot/selfdrive/controls/lib/desire_helper.py` | M7 #8 RELC: block a lane change toward a detected road edge, like the blindspot block (stays in preLaneChange) | `update()` gets `left_edge_detected=False, right_edge_detected=False`; in preLaneChange compute `edge_detected` per direction and add `and not edge_detected` to the `torque_applied and not blindspot_detected` condition |
| `openpilot/selfdrive/modeld/modeld.py` | M7 #8 RELC: run `RoadEdgeLaneChangeController` (in `tuxpilot/sunnypilot/selfdrive/controls/lib/relc.py`) on each model output and feed it to the DesireHelper | Import it; `RELC = RoadEdgeLaneChangeController(param_thread=True)` next to `DH = DesireHelper()`; before `DH.update(...)` add `left_edge, right_edge = RELC.update_from_model(modelv2_send.modelV2, v_ego)` and pass both to `DH.update` |
| `openpilot/selfdrive/selfdrived/selfdrived.py` | M7 #8 RELC alert: a mirror `RoadEdgeLaneChangeController` fed with every received `modelV2` (same inputs and timers as modeld's; no custom capnp field to carry the result) adds `laneChangeRoadEdge` in preLaneChange | Import it; `self.relc = RoadEdgeLaneChangeController(param_thread=True)` in `__init__`; under `# Handle lane change` update it when `sm.updated['modelV2']`, and add `elif self.relc.blocks(direction): self.events.add(EventName.laneChangeRoadEdge)` between the blindspot branch and the preLaneChange prompts |
| `openpilot/selfdrive/selfdrived/selfdrived.py` (2) | M7 #12 Green light / lead departure chime (logic in `tuxpilot/sunnypilot/selfdrive/controls/lib/e2e_alerts_helper.py`; steps once per received `modelV2`) | Import `E2EAlertsHelper`; `self.e2e_alerts = E2EAlertsHelper(param_thread=True)` in `__init__`; in `update_events`, before `# Handle lane change`: `if self.e2e_alerts.update(self.sm, CS, self.enabled): self.events.add(EventName.e2eChime)` |
| `openpilot/selfdrive/ui/soundd.py` | M7 #22 Quiet mode: mute only engage/disengage/refuse when `QuietMode` is on (logic in `tuxpilot/sunnypilot/selfdrive/ui/quiet_mode.py`; hand-adapted, not sunnypilot's hunk) | Import `QuietMode`; `self.quiet_mode = QuietMode()` at the end of `Soundd.__init__`; in `get_audible_alert` wrap the new alert: `new_alert = self.quiet_mode.filter_alert(sm['selfdriveState'].alertSound.raw)`. The selfdrived-timeout warning path stays unfiltered |
| `openpilot/selfdrive/ui/mici/layouts/home.py` | M11 branding: home title shows `TuxPilot` (the version line below it is unchanged and keeps the upstream openpilot version visible) | Add `from tuxpilot import branding  # TuxPilot`, and replace the `"openpilot"` text of `self._openpilot_label` with `branding.NAME` |
| `openpilot/selfdrive/ui/mici/onroad/augmented_road_view.py` | M11 branding: offroad "starting" text | Import `branding`, and replace `set_text("openpilot starting")` with `set_text(branding.starting_text())`. The "can't start" / "to use openpilot" texts stay stock |
| `openpilot/selfdrive/ui/mici/onroad/augmented_road_view.py` (2) | M13 mascot v2: the animated mascot (`thinking`) in the bottom-right corner of the offroad "TuxPilot starting" view (player in `tuxpilot/ui/mascot.py`). Offroad only, never on the driving view or in alerts | Add `from tuxpilot.ui import mascot  # TuxPilot` under the `branding` import; in `_render`, inside `if not ui_state.started:`, directly after the `self._render_offroad_text(...)` line add `mascot.draw_starting(self.rect, self._offroad_label.text)  # TuxPilot ...` (it draws only while the label is the starting text). `tuxpilot/tests/test_mascot.py::test_starting_hook_is_offroad_only` checks the placement |
| `openpilot/selfdrive/ui/mici/layouts/settings/settings.py` | M11 branding: "tuxpilot" entry opening the About TuxPilot page (`tuxpilot/ui/about.py`). Bridge v1.1: "car screen" entry right before it (`tuxpilot/ui/car_screen.py`: bridge switches, pairing, unpair all) | Import `about_button` from `tuxpilot.ui.about` and `car_screen_button` from `tuxpilot.ui.car_screen`, and append `car_screen_button(SettingsBigButton)` then `about_button(SettingsBigButton)` to the settings scroller list. `tuxpilot/tests/test_car_screen.py::test_settings_hook_next_to_about` checks it |
| `openpilot/common/params_keys.h` (2) | M10 car bridge ([M10-BRIDGE.md](M10-BRIDGE.md)): `TuxBridgeEnabled` (BOOL, default 0), `TuxBridgeInterface` (STRING, default `wlan0`), `TuxBridgePairing` (JSON, CLEAR_ON_MANAGER_START \| DONT_LOG), `TuxBridgeTokens` (JSON, PERSISTENT \| DONT_LOG); bridge v1.1: `TuxBridgeWrites` (BOOL, PERSISTENT, default 0, "allow changes" from the car screen) | Re-add the block after the `// TuxPilot: car-screen bridge (M10)` comment at the end of `keys` (same flags/type/default); `tuxpilot/bridge/tests/test_gate.py` checks them |
| `openpilot/system/manager/process_config.py` | M10 car bridge: start `tuxbridged` (`tuxpilot.bridge.bridged`) onroad and offroad while `TuxBridgeEnabled` is set (default off) | In `procs`, after the `uploader` entry: `PythonProcess("tuxbridged", "tuxpilot.bridge.bridged", lambda started, params, CP: params.get_bool("TuxBridgeEnabled")),  # TuxPilot`; `test_gate.py` checks the gate |

## opendbc (`amolberg/opendbc`, branch `tuxpilot`)

The base is commaai `opendbc` master plus Lukas Lötkolben's MG4 commits (currently `mg4-ev-20261111`:
platform/DBC/carstate, radar, lateral + safety, longitudinal). Those commits are imported, not ours.
They are re-applied by taking Lukas's newer dated branch (see [UPSTREAM-SYNC.md](UPSTREAM-SYNC.md)).

TuxPilot's own edits on top:

| File | Why | How to re-apply |
|---|---|---|
| `opendbc/car/mg/carstate.py` (Lukas's file) | Publish `leftBlindspot`/`rightBlindspot` from `blindspot.py` (False until confirmed) | In `update_canfd`, before `return ret`: `ret.leftBlindspot, ret.rightBlindspot = update_blindspot(can_parsers)`, plus `from opendbc.car.mg.blindspot import update_blindspot`. After a sync to `mg4-ev-20261203`+, the CAN FD path lives in the restructured carstate: apply in the MG4 branch there |
| `opendbc/car/mg/carstate.py` (Lukas's file) | Publish `wheelSpeeds` from `ESP_ACCEL.WhlSpd*` (M6) | In `update_canfd`, after `ret.yawRate = ...`: four lines `ret.wheelSpeeds.<fl/fr/rl/rr> = cp.vl["ESP_ACCEL"]["WhlSpd<FL/FR/RL/RR>"] * CV.KPH_TO_MS`. After a sync to `mg4-ev-20261203`+, re-check the signal names in `mg4.dbc` |

TuxPilot-only files (no conflicts expected, keep on sync): `opendbc/car/mg/blindspot.py`,
`opendbc/car/mg/tests/` (`test_blindspot.py`, `test_carstate_tux.py`; the `mg` dir is the car port, but these files are ours).

## MADS (review branch)

MADS v1 ([proposal 0001](proposals/0001-mads-mg4.md), review in [0001-mads-mg4-REVIEW.md](proposals/0001-mads-mg4-REVIEW.md)).
Branch `tuxpilot-mads` in all three repos. Every hunk is marked `TuxPilot MADS` (openpilot) or is a verbatim/MADS-only
sunnypilot hunk (opendbc, panda). After any upstream sync, run the MADS-off differential tests first
(opendbc `test_mads.py::TestMadsOffDifferential`, openpilot `tuxpilot/selfdrive/tests/test_mads_dm.py` and, with a route,
`test_mads_replay.py`), and bump `MADS_DIFF_BASE` to the new pre-MADS commit.

### openpilot (`amolberg/tuxpilot`, branch `tuxpilot-mads`)

| File | Why | How to re-apply |
|---|---|---|
| `.gitmodules` | The panda firmware needs the MADS hunks: `panda` comes from `../../amolberg/panda.git` | Change `url` of `[submodule "panda"]` to `../../amolberg/panda.git` |
| `panda` (gitlink) | Pin `amolberg/panda` `tuxpilot-mads` | `cd panda && git checkout <tuxpilot-mads sha>`, then `git add panda` in a separate commit |
| `opendbc_repo` (gitlink) | Pin `amolberg/opendbc` `tuxpilot-mads` (MADS safety) | As the `tuxpilot` row above, with the `tuxpilot-mads` sha |
| `openpilot/common/params_keys.h` | `Mads` (BOOL 0), `MadsSteeringMode` (INT 2), `MadsUnifiedEngagementMode` (BOOL 1) | Re-add the block after `// TuxPilot: MADS v1` at the end of `keys` |
| `openpilot/cereal/log.capnp` | `OnroadEvent.EventName` `lkasEnable @109`, `lkasDisable @110`, `manualLongitudinalRequired @111`, `cruiseDroppedLateralOn @112`, `controlsMismatchLateral @113`, each `# TuxPilot MADS` | Same rule as the M7 row: after M7's values, renumber after an upstream sync that adds EventName values, update `TUXPILOT_EVENTS` in `tuxpilot/selfdrive/tests/test_tuxpilot_events.py` |
| `openpilot/cereal/services.py` | `customReservedRawData0` (the MADS state, `tuxpilot/sunnypilot/mads/transport.py`) at `100.` instead of `0.`, so SubMaster readers see a stale sender | Change its frequency to `100.` (one line) |
| `openpilot/selfdrive/selfdrived/events.py` | Alerts of the five MADS events | Re-add the `# TuxPilot MADS` entries at the end of `EVENTS` (after `e2eChime`) |
| `openpilot/selfdrive/selfdrived/selfdrived.py` (MADS) | Run MADS after openpilot's state machine and publish its state | Imports `mads_enabled_in_car_params`, `ModularAssistiveDrivingSystem`, `transport as mads_transport`; `PubMaster` gets `mads_transport.SERVICE` when `mads_enabled_in_car_params(self.CP)`; `self.mads = ModularAssistiveDrivingSystem(self)` after `self.e2e_alerts`; in `update_events`, before the personality block: `self.mads.mute_can_bus_missing_in_park(CS)`; at the top of `publish_selfdriveState`: send the MADS state if `self.mads.enabled_toggle`; in `step`, right after `self.state_machine.update(...)`: `self.mads.update(CS)` (not inside the `if`) |
| `openpilot/selfdrive/car/card.py` | Set the MADS alternative-experience bits (MG4 + `Mads` only) | Import `set_alternative_experience as set_mads_alternative_experience` from `tuxpilot.sunnypilot.mads.helpers`; call it right after the `if self.CP.passive:` block (`test_helpers.py` checks the placement) |
| `openpilot/selfdrive/controls/controlsd.py` (MADS) | Lateral-only steers; extends the M7 row above | Import `transport as mads_transport`; add `mads_transport.SERVICE` to the SubMaster with `ignore_alive/ignore_avg_freq/ignore_valid=mads_transport.IGNORE_CHECKS`; `self.lat_active_base = False` in `__init__`; in `state_control` the base line `self.lat_active_base = self.sm['selfdriveState'].active or mads_transport.read(self.sm).active` and `CC.latActive = self.lat_active_base and ...` (M7's blinker line stays right after it); in `publish` `if self.lat_active_base:` instead of `if self.sm['selfdriveState'].active:` |
| `openpilot/selfdrive/pandad/panda.h`, `panda.cc` | `send_heartbeat(engaged, engaged_mads)`, `engaged_mads` in `0xf3` param2 | Add the parameter, pass it as the third `control_write` argument |
| `openpilot/selfdrive/pandad/pandad.cc` | Heartbeat `engaged_mads` from the MADS state; the panda's lateral bits in `controlsAllowedRESERVED1/2` | Re-add `process_mads_heartbeat()` after `ExitHandler do_exit;`; the two `setControlsAllowedRESERVED1/2` lines at the end of `fill_panda_state`; `engaged_mads` through `process_panda_state()`; `customReservedRawData0` in the main-loop SubMaster |
| `openpilot/selfdrive/monitoring/dmonitoringd.py` | Lateral-only is monitored | `mads_lateral_only(sm)`; `carControl` and the MADS service in the SubMaster, both in its ignore lists; `DM.run_step(sm, demo=demo_mode, lat_only=mads_lateral_only(sm))` |
| `openpilot/selfdrive/monitoring/policy.py` | Lateral-only like engaged, gas is not driver engagement there | `run_step(..., lat_only=False)`; `enabled = ... or lat_only`; `driver_engaged = steeringPressed or (gasPressed and not lat_only)` |
| `openpilot/selfdrive/ui/soundd.py` | selfdrived-timeout alarm also while MADS is enabled | Import the transport; `or mads_transport.read_last(sm).enabled` in `check_selfdrive_timeout_alert`; the service in the SubMaster (ignore lists) |
| `openpilot/selfdrive/ui/ui_state.py` | `UIStatus.LAT_ONLY` and the MADS status | `LAT_ONLY = "lat_only"`; the service in the SubMaster; `engaged` includes the MADS state; at the end of the `selfdriveState` branch of `_update_status`: `mads_ui_status(...)` (logic in `tuxpilot/sunnypilot/selfdrive/ui/mads_status.py`) |
| `openpilot/selfdrive/ui/mici/onroad/status.py` | LAT_ONLY takes the engaged color by default | First line of `StatusFade.color`: `colors = {UIStatus.LAT_ONLY: colors[UIStatus.ENGAGED], **colors}` |
| `openpilot/selfdrive/ui/mici/onroad/torque_bar.py` | Steering bar like engaged in lateral-only | `engaged = weight(ENGAGED) + weight(LAT_ONLY)` |
| `openpilot/selfdrive/ui/mici/onroad/hud_renderer.py` | Wheel like engaged, no set speed in lateral-only | `_draw_steering_wheel`: `engaged = weight(ENGAGED) + weight(LAT_ONLY)`; `_draw_set_speed`: `engaged = 1 - weight(DISENGAGED) - weight(LAT_ONLY)` |
| `openpilot/selfdrive/ui/mici/onroad/long_indicator.py` | Speed icons dimmed in lateral-only | `disengaged = weight(DISENGAGED) + weight(LAT_ONLY)` |
| `openpilot/selfdrive/ui/mici/onroad/confidence_ball.py` | Distinct lateral-only color (cyan) | `LAT_ONLY_DOT` before the class; LAT_ONLY branch in `_update_state` (steering-override prediction only); `UIStatus.LAT_ONLY: lat` in the dot colors |

TuxPilot-only files: `tuxpilot/sunnypilot/mads/` (`helpers.py`, `state.py`, `mads.py` with sunnypilot headers;
`transport.py`; tests), `tuxpilot/sunnypilot/selfdrive/ui/mads_status.py` (+ tests), `tuxpilot/selfdrive/tests/`
(`test_mads_dm.py`, `test_mads_replay.py`, `mads_replay.py`), `tuxpilot/tools/mads_state.py` (decodes the MADS state from
rlogs). M7's `test_blinker_pause_lateral.py::test_controlsd_hook` checks the MADS base line.

### opendbc (`amolberg/opendbc`, branch `tuxpilot-mads`)

| File | Why | How to re-apply |
|---|---|---|
| `opendbc/safety/declarations.h` | MADS state in `SafetyState`, two entry points | `#include "opendbc/safety/sunnypilot/mads_declarations.h"` after `can.h`; prototypes `safety_mads_alternative_experience`, `safety_heartbeat_mads` after `safety_alternative_experience`; the five MADS fields at the end of `SafetyState` (they must stay last: the MADS-off differential compares everything before them) |
| `opendbc/safety/safety.h` | MADS hooks | `mads_state_update(...)` after `generic_rx_checks()` in `rx_hook_copy`; `mads_exit_controls(MADS_DISENGAGE_REASON_LAG)` after `exit_controls()` in `tick_copy`; `mads_heartbeat_engaged_check()` at the end of `heartbeat_check_copy`; `set_hooks_copy` keeps the three MADS flags and `heartbeat_engaged_mads` (`.mads_button_press = MADS_BUTTON_UNAVAILABLE`) and calls `mads_set_system_state(...)`; `safety_mads_alternative_experience()` and `safety_heartbeat_mads()` after `safety_alternative_experience()`. Same lines as sunnypilot's `safety.h` minus `safety_param_sp`, gas interceptor and `ignore_frequency_check` |
| `opendbc/safety/lateral.h` | Lateral checks accept `controls_allowed_lateral` | Take sunnypilot's `lateral.h` hunks verbatim: `#include "opendbc/safety/sunnypilot/mads.h"` and the ten `safety.controls_allowed` -> `(safety.controls_allowed \|\| safety.controls_allowed_lateral)` (identical to sunnypilot at `4cae2ae0`) |
| `opendbc/safety/__init__.py` | `ALTERNATIVE_EXPERIENCE.ENABLE_MADS/MADS_DISENGAGE_LATERAL_ON_BRAKE/MADS_PAUSE_LATERAL_ON_BRAKE` | Re-add the `# sunnypilot` block |
| `opendbc/safety/tests/misra/main.c` | The two new entry points are used (MISRA 8.7) | Two `SAFETY_UNUSED(...)` lines |
| `opendbc/safety/tests/common.py` | `_rx_invalid` ignores the MADS edge bytes | sunnypilot's `mads_start/mads_end` lines in `_rx_invalid` |
| `opendbc/safety/tests/libsafety/libsafety_py.py` | cdef `mads_declarations.h`, packed enums as `uint8_t` | sunnypilot's regex line and the extra header in the `cdef_from_files` call |
| `opendbc/safety/tests/libsafety/safety.c` | MADS test hooks | `SAFETY_RUN`, the MADS getters/setters before `init_tests`, the MADS reset at the end of `init_tests` |
| `opendbc/safety/tests/test_mg_canfd.py` (Lukas's file) | The two MG4 MADS classes (proposal section 8.1) | Re-add `MgCanfdMadsTests`, `TestMgCanfdStockMadsSafety`, `TestMgCanfdLongitudinalMadsSafety` at the end and the `mads_common` import. After the Lukas `20261203` sync, adapt `_engage/_cancel` to `mg.h` |

TuxPilot/sunnypilot-only files: `opendbc/safety/sunnypilot/{mads.h,mads_declarations.h,LICENSE.md}` (verbatim, take
sunnypilot's newer versions as plain diffs), `opendbc/safety/tests/mads_common.py` (verbatim), `opendbc/safety/tests/test_mads.py`
(lateral-permission re-runs and the MADS-off differential; `MADS_DIFF_BASE` = the pre-MADS commit). No safety mode
(`modes/*.h`, including `mg_canfd.h`) and not `longitudinal.h`.

### panda (`amolberg/panda`, branch `tuxpilot-mads`, from commaai `2ac5253`)

| File | Why | How to re-apply |
|---|---|---|
| `board/main_comms.h` | `0xf3` param2 -> `safety_heartbeat_mads()`; `0xdf` -> `safety_mads_alternative_experience()`; health `controls_allowed_sp_pkt`; `0xee` param1 1 toggles `controls_allowed_lateral` | sunnypilot's hunks from `sunnyhaibin/panda` `bb6cef0d`, without `safety_param_sp(req->param2)` |
| `board/health.h` | `uint8_t controls_allowed_sp_pkt;` at the end of `health_t` (changes `HEALTH_PACKET_VERSION`) | Append the field |
| `board/main.c` | Sirens on power loss / heartbeat loss also with `heartbeat_engaged_mads`; heartbeat loss clears it | sunnypilot's three hunks |
| `board/stm32h7/llmpu.h` | The MPU guard also tracks `controls_allowed_lateral` | sunnypilot's hunks |
| `python/__init__.py` | `health()` decodes the byte, `send_heartbeat(engaged, engaged_mads)`, `inject_mpu_fault(lateral)` | sunnypilot's hunks |

TuxPilot-only: `tests/usbprotocol/test_mads_host_api.py`. The fork builds against openpilot's `opendbc_repo`; its own
`pyproject.toml` still pins commaai opendbc, so the panda repo alone (its CI) cannot build it.
