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
| `openpilot/selfdrive/ui/mici/layouts/settings/settings.py` | M11 branding: "tuxpilot" entry opening the About TuxPilot page (`tuxpilot/ui/about.py`) | Import `about_button` from `tuxpilot.ui.about`, and append `about_button(SettingsBigButton)` to the settings scroller list |
| `openpilot/common/params_keys.h` (2) | M10 car bridge ([M10-BRIDGE.md](M10-BRIDGE.md)): `TuxBridgeEnabled` (BOOL, default 0), `TuxBridgeInterface` (STRING, default `wlan0`), `TuxBridgePairing` (JSON, CLEAR_ON_MANAGER_START \| DONT_LOG), `TuxBridgeTokens` (JSON, PERSISTENT \| DONT_LOG) | Re-add the block after the `// TuxPilot: car-screen bridge (M10)` comment at the end of `keys` (same flags/type/default); `tuxpilot/bridge/tests/test_gate.py` checks them |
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
