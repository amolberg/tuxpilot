# M7: sunnypilot features

Five sunnypilot features ported by hand onto upstream structures (no `CarParamsSP`, `EventsSP`, `custom.capnp`
or sunnylink). Every feature is controlled by a param, and every default is stock behaviour: with no params
changed, TuxPilot behaves like upstream. Param names and meanings follow sunnypilot, so their docs apply,
except where noted below.

Upstream file edits are listed in [PATCHES.md](PATCHES.md). The code is under `tuxpilot/sunnypilot/` (sunnypilot's
relative paths) and `tuxpilot/system/hardware/max_time_offroad.py`.

## Setting params over SSH

Params are files in `/data/params/d/`. The value is plain text without a newline: `1`/`0` for BOOL, a decimal
number for INT. Prefer setting them while offroad.

```bash
echo -n 1 > /data/params/d/QuietMode        # set
cat /data/params/d/QuietMode; echo          # read
rm /data/params/d/QuietMode                 # unset: manager writes the default back on the next boot
```

Or from Python on the device (handles the types):

```bash
cd /data/openpilot && PYTHONPATH=. python3 -c "from openpilot.common.params import Params; Params().put('MaxTimeOffroad', 120, block=True)"
```

`python -m openpilot.common.params <Key> <value>` only works for STRING params. For the INT/BOOL params here
it raises a `TypeError`, so use one of the ways above.

When a change takes effect: `MaxTimeOffroad` on the next shutdown check (every 0.5 s). The blinker, road-edge and
green-light params within 3 s. `QuietMode` within 2.5 s. No restart is needed. Only the on-device effect is
**unverified** (no drive yet). The reload logic is covered by unit tests.

## 1. Max time offroad (#25)

| Param | Type | Unit | Default | Values |
|---|---|---|---|---|
| `MaxTimeOffroad` | INT | minutes | `1800` (= 30 h, stock) | `0` = no time limit; `N > 0` = shut down after N minutes offroad. Negative or unreadable values fall back to 30 h |

- What you see: nothing. The device just shuts down after the set time without ignition, instead of after 30 h.
- The other shutdown reasons still apply, including with `0`: the low car-battery voltage (< 11.8 V filtered,
  after 60 s), the estimated car-battery capacity running out, and the 5 min minimum offroad time
  (`DELAY_SHUTDOWN_TIME_S`). So a value below 5 minutes acts like 5 minutes.
- Example: `echo -n 120 > /data/params/d/MaxTimeOffroad` shuts down after 2 h parked.
- Source: sunnypilot `7461f70fdb6471eb84561393f1a28e39f0c3f00d` (latest change to the logic, a sync merge).
  The feature itself is `f1d703e6e` (#796). The commit message of `TuxPilot M7: max time offroad` names
  `560cde61a` by mistake. This line corrects it.

## 2. Blinker pause lateral (#10)

| Param | Type | Unit | Default | Meaning |
|---|---|---|---|---|
| `BlinkerPauseLateralControl` | INT | - | `0` (off) | `1` = on |
| `BlinkerMinLateralControlSpeed` | INT | mph, or km/h when `IsMetric` is set | `20` | Pause only below this speed |
| `BlinkerLateralReengageDelay` | INT | seconds | `0` | Keep pausing this long after the blinker goes off (or the speed goes above the limit) |

- What you feel: below the speed, with **exactly one** blinker on, openpilot stops steering (the wheel is yours
  for the turn). It steers again after the delay. Hazards (both blinkers) never pause. openpilot stays engaged
  and longitudinal is not affected. There is no alert or sound for the pause.
- It can only switch lateral **off**: the hook ANDs the stock `latActive`.
- MG4: when lateral is off, the MG4 car controller sends the measured steering angle with `LKACmdSts` 0 and no
  torque limit. On resume, the angle ramps from the measured angle with the normal rate limits. This is the same
  path as a normal engagement.
- Example (km/h car): `echo -n 1 > .../BlinkerPauseLateralControl; echo -n 30 > .../BlinkerMinLateralControlSpeed;
  echo -n 1 > .../BlinkerLateralReengageDelay`.
- Source: sunnypilot `560cde61aeb5dcd9321798743a86af00916f84a1`.

## 3. Road-edge lane change block (#8, RELC)

| Param | Type | Default | Meaning |
|---|---|---|---|
| `RoadEdgeLaneChangeEnabled` | BOOL | `0` (off) | `1` = block lane changes toward a road edge |

- Above 20 mph (32 km/h), if the model sees a road edge on one side for 1 s, a lane change toward that side does
  not start. The model must also see no lane line beyond the adjacent one on that side, and the edge must be within
  3.7 m of the car's side. The lane change stays in "pre lane change", like the blindspot block.
- What you see/hear: instead of "Steer Left/Right to Start Lane Change", the alert reads
  **"Lane Change Unavailable: Road Edge"** (comma four: **"Road Edge Detected"**). It plays the single `prompt`
  sound, like the blindspot block. It clears 0.3 s after the model stops seeing the edge, and a held nudge then
  starts the lane change.
- The blindspot alert has priority over this one.
- New upstream event: `OnroadEvent.EventName.laneChangeRoadEdge = 107`.
- Source: sunnypilot `2d859a8ca610bc20f48b0b3e4f7d570a80b59c29`.

## 4. Quiet mode (#22)

| Param | Type | Default | Meaning |
|---|---|---|---|
| `QuietMode` | BOOL | `0` (off) | `1` = mute the engage, disengage and refuse sounds |

- What you hear: no engage/disengage/refuse chimes. **Everything else plays as stock**: prompts (`prompt`,
  `promptRepeat`), driver-monitoring prompts (`promptDistracted`, `preAlert`), all warnings (`warningSoft`,
  `warningImmediateSystem`, `warningImmediateUser`) including the ramp to the max-volume critical sounds, and any
  sound a future upstream version adds.
- This is stricter than sunnypilot, whose quiet mode also mutes `prompt` and `preAlert`.
- Visual alerts are unchanged.
- Source: sunnypilot `24aba1d40f9b6ddadf107c9c298b0a060dcd27c7` (hand-adapted, not their `soundd.py` hunk).

## 5. Green light / lead departure alerts (#12)

| Param | Type | Default | Meaning |
|---|---|---|---|
| `GreenLightAlert` | BOOL | `0` (off) | Chime when the model's plan extends past 30 m while stopped with no lead (light turned green) |
| `LeadDepartAlert` | BOOL | `0` (off) | Chime when a lead that was closer than 8 m pulls away by more than 1 m |

- Only while **stopped and not engaged**: no chime while moving, within 2 s of stopping, with the gas pressed, or
  while openpilot is engaged. It fires **once per stop**, and the next stop re-arms it. As in sunnypilot, it also
  stays silent at an engaged standstill.
- What you see/hear: a small alert **"Green Light"** or **"Lead Car Moving"** for 3 s with the single `prompt`
  sound (not muted by quiet mode).
- Leads come from radard, which uses the vision model on the MG4 (no radar).
- New upstream event: `OnroadEvent.EventName.e2eChime = 108`.
- Source: sunnypilot `560cde61aeb5dcd9321798743a86af00916f84a1`.

## Event numbering

`laneChangeRoadEdge @107` and `e2eChime @108` sit at the end of `OnroadEvent.EventName`, marked `# TuxPilot`. If an
upstream sync adds EventName values, renumber ours after the new upstream maximum (see PATCHES.md). TuxPilot logs
recorded before that then decode 107/108 as whatever upstream assigned.

## Licence

sunnypilot's `LICENSE.md` is a **custom** MIT-style licence, not plain MIT. It requires permission for
commercial or closed-source use. Redistributions must keep its notice and the acknowledgment "This software is
licensed under a custom license requiring permission for use." A project that uses it must visibly mention "This
project uses software from Haibin Wen and SUNNYPILOT LLC and is licensed under a custom license requiring
permission for use." A copy is in [`tuxpilot/sunnypilot/LICENSE.md`](../../tuxpilot/sunnypilot/LICENSE.md). It also
covers `tuxpilot/system/hardware/max_time_offroad.py`. Every ported file keeps sunnypilot's header. The visible
acknowledgment is in the top-level README header and in `docs/tuxpilot/README.md` Credits.

## Tests

```bash
export PYTHONPATH=$PWD:/path/to/opendbc_repo
python -m pytest tuxpilot/system tuxpilot/sunnypilot tuxpilot/selfdrive
```

They run offline without a SCons build. `tuxpilot/tests/fake_params.py` reads keys and defaults from
`params_keys.h`. `tuxpilot/tests/stubs.py` stands in for `libparams_c` and `msgq` only when those are not built.
