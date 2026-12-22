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
