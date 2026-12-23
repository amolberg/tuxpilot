# TuxPilot drive test (branch `tuxpilot`)

A candidate build to install on the comma four for one capture drive. It replaces `mg-4-custom` on the device
**only while you test**. Rollback is at the end. `mg-4-custom` itself is not changed by this.

**Install URL:** `installer.comma.ai/amolberg/tuxpilot`

## What's in this build (vs `mg-4-custom`)

Base: stock openpilot 1.0.1 + Lukas Lötkolben's MG4 port `mg4-ev-20261111`, plus **MADS v1 (default off)**.
- opendbc: `amolberg/opendbc` `tuxpilot-mads` `0f6c68b2` = the `tuxpilot` car port `5ab73f11` + the MADS safety core.
  The MG4 safety mode (`mg_canfd.h`), the steering/acceleration limits and what is sent to the car are unchanged.
- panda: `amolberg/panda` `tuxpilot-mads` `98c6483` = commaai's pin + the MADS firmware hunks (heartbeat, health
  byte, MPU guard).

With `Mads` off (the default), MADS was reviewed line by line and tested to behave exactly like stock (a
differential test of the safety code, plus a full-route replay).

| Change | Active by default? | Effect |
|---|---|---|
| TuxPilot branding (home title, "TuxPilot starting", About page, animated mascot) | yes | Display only. Never on the driving view or in alerts |
| Wheel speeds published from the car (`carState.wheelSpeeds`) | yes | Logged only. openpilot's controls don't use it |
| Blind-spot scaffold | **no** (hard-off in code) | Always "no car in blind spot", the same as today. This drive is for collecting the data to turn it on |
| Five sunnypilot features (max time offroad, blinker pause, road-edge lane-change block, quiet mode, green light / lead departure chime) | **no** (params default to stock) | Turn them on one by one in step 4 |
| Car-screen bridge (`tuxbridged`) | **no** (`TuxBridgeEnabled` = 0) | Optional step 6 |
| MADS v1: steering can stay on when speed control drops | **no** (`Mads` = 0) | Step 5, only after the other steps. Approved for this drive test only |
| Panda firmware from the `amolberg/panda` fork | **yes** (it has to be) | **The panda reflashes on the first start** (the health packet changed). With `Mads` = 0 its safety behaviour is stock |

**Car port: deliberately the current one.** This build uses exactly the MG4 car port that `mg-4-custom` runs
(Lukas Lötkolben's `mg4-ev-20261111`: `mg-4-custom`'s opendbc `42904d39` + two read-only TuxPilot commits + the MADS
core, which is off by default). It is **not** built on the sync branch `tuxpilot-sync-20261222` (Lukas's newer `mg4-ev-20261203`). The
newer port changes how stock ACC engagement is detected (sync doc E2), when cruise counts as available (E3), and drops
the ACC fault alert (E5). Those changes need their own separate car check, so they must not be mixed into this test.
Anything you notice here is about TuxPilot's additions, not about a new car port.

**Not in this build:** the Lukas `mg4-ev-20261203` sync (`tuxpilot-sync-20261222`, waiting for the owner's
answers), and confirmed blind-spot detection.

## Before you start

- Know how you'll roll back (end of this page). Have SSH working to the comma (the device maintainer has this).
- Note which longitudinal mode you drive: **stock ACC** or **openpilot longitudinal**. Say it in the notes. It matters
  for the next sync decision.
- Daylight, dry road. A passenger for marking events is strongly recommended.

## Test order

### 1. Install and parked checks (car parked, Wi-Fi)

1. On the comma: Settings → Software → Uninstall (or the device maintainer reinstalls). Enter the install URL above.
   The first boot builds the software on the device. That takes several minutes, with a spinner.
   **The panda firmware then reflashes automatically** (this build's panda fork changes the health packet, so
   `pandad` updates it). That takes up to a minute. Keep the device powered and don't unplug it. It happens again
   when you roll back to `mg-4-custom`.
2. Checks, car on, parked:
   - The home screen shows **TuxPilot** with the openpilot version `1.0.1` underneath.
   - Settings → **tuxpilot** opens the About page: the mascot waves, the tagline **sudo drive**, versions and credits.
   - The offroad "TuxPilot starting" view shows the thinking mascot while it boots.
   - No new offroad alerts, nothing crashes or restarts. If anything looks wrong: photo, and the maintainer pulls the logs.
3. All TuxPilot params are at their defaults after install (table in step 4). Don't change anything yet.

### 2. Capture, parked part (about 5 min, car on, parked)

Follow **Capture checklist B** below. Start the voice memo and the "sync" bookmark first.

### 3. Drive 1: everything at defaults (behaviour = `mg-4-custom`)

- Engage and drive exactly as you normally do. Steering, speed control, alerts and lane changes should feel
  **identical to `mg-4-custom`**. Anything different is a finding. Note the time.
- During this drive do **Capture checklist A** (blind spot, 10+ passes per side) on a multi-lane road.

### 4. Drive 2: turn the sunnypilot features on one at a time

Set them over SSH **while parked/offroad**, one feature per stretch of driving. Values are plain text in
`/data/params/d/<Key>` (`1`/`0` for on/off, a number for the others). Each one takes effect within about 3 s, with
no restart. Details: [M7-FEATURES.md](M7-FEATURES.md).

| Order | Feature | Set (SSH) | Default (stock) | What to check |
|---|---|---|---|---|
| a | Quiet mode | `echo -n 1 > /data/params/d/QuietMode` | `0` | Engage, disengage and "refuse" chimes are silent. **Every warning and driver-monitoring sound still plays** |
| b | Max time offroad | `echo -n 120 > /data/params/d/MaxTimeOffroad` (minutes) | `1800` (30 h) | The comma shuts down about 2 h after parking (check the next day). `0` = no time limit |
| c | Blinker pause lateral | `echo -n 1 > /data/params/d/BlinkerPauseLateralControl` (optional: `BlinkerMinLateralControlSpeed`, default `20` km/h with metric units; `BlinkerLateralReengageDelay`, default `0` s) | `0` | In town, below 20 km/h with the blinker on, steering lets go (the wheel goes free). It comes back when the blinker is off. Above the speed nothing changes. Hazards don't pause |
| d | Road-edge lane-change block | `echo -n 1 > /data/params/d/RoadEdgeLaneChangeEnabled` | `0` | On a road with a hard edge (no lane) on one side: blinker toward the edge plus a nudge shows "Lane Change Unavailable: Road Edge" and no lane change happens. Toward a real lane it works normally |
| e | Green light / lead departure chime | `echo -n 1 > /data/params/d/GreenLightAlert`, `echo -n 1 > /data/params/d/LeadDepartAlert` | `0`, `0` | Stopped and **not engaged** behind a car at a light: one chime when the light turns green or the car ahead drives off. Never while moving or engaged |

To put a feature back to stock, write the default value from the table (or `rm` the file and reboot).

### 5. MADS (only after steps 1–4 went fine; empty lot first, passenger present)

MADS lets steering stay on while speed control is off. This build has v1 with fixed settings: **engaging cruise
engages steering too, and steering stays on when speed control drops** (SET to cancel, or the stock ACC dropping
out). **The brake turns both off.** Parking (P) or turning the car off also ends it. There is no separate steering
button on the MG4.

1. Parked, offroad: `echo -n 1 > /data/params/d/Mads`. It's read at the **next onroad start**, so turn the car off
   and on again. (`MadsSteeringMode` and `MadsUnifiedEngagementMode` exist, but v1 on the MG4 forces them to 2 =
   brake disengages and 1 = unified engagement.)
2. **Empty lot, low speed:**
   - Engage as usual. Steering and speed both work.
   - Press SET to cancel speed control. Steering must **stay on**, with the "Steering still on / Control your speed"
     alert and sound. The comma shows the lateral-only state (cyan, dimmed speed icons).
   - Check that the car really steers now (MG4 EPS with ACC in standby/off is **unverified**). Watch for any steering
     or LKA fault on the cluster.
   - Press the brake: steering and speed both turn off with the normal disengage sound.
   - With stock ACC: let the ACC drop out by itself, if you can do so safely. Steering stays on with a warning
     sound.
3. Only if 2 was clean: a short normal-road drive with MADS on. Driver monitoring works as when engaged. Note any
   camera "hands on wheel" nag or fault.
4. Turn it off: `echo -n 0 > /data/params/d/Mads`, then the next onroad start.

Everything that only the car can prove is listed in
[0001-mads-mg4-REVIEW.md](proposals/0001-mads-mg4-REVIEW.md#what-only-the-car-can-prove).

### 6. Optional: car-screen bridge (head unit app)

Only if the MG Utility plugin build is ready. Parked: turn on comma tethering, then
`echo -n 1 > /data/params/d/TuxBridgeEnabled` and pair with `python -m tuxpilot.bridge.pair` (from
`/data/openpilot`). Full steps: [M10-BRIDGE.md](M10-BRIDGE.md). The bridge in this build (v1.0) is read-only and
can't change anything in the car. (v1.1, not in this build, can change a few settings, but only after "allow
changes" is switched on at the comma; it is off by default.) Turn it off with `echo -n 0 > /data/params/d/TuxBridgeEnabled`.

### 7. After the drives

- The maintainer pulls the **rlogs** of every route (full CAN logs), plus the voice memo / CSV (see capture
  "After the drive").
- Write down any finding with the approximate time.
- Put the params back to the defaults (step 4 table), or roll back.

## Capture checklist (merged from [DRIVE-CAPTURE.md](DRIVE-CAPTURE.md))

**Safety first:** the driver drives. A **passenger** does the marking and note-taking. If you're alone, only do the
steps marked 🅿️ (parked) and the voice memo. Never look at the phone or the comma while driving.

### Before you leave (2 min, parked)

1. In the car's settings (head unit → driving assistance), make sure **Blind Spot Detection** and **Lane Change
   Assist** are **ON**. (Optional, later in the drive: RCTA and door-open warning ON too.)
2. Phone: start a **voice memo** (or have the passenger open a notes app). Leave it running for the whole drive.
3. Turn the car on (comma screen goes onroad). As the **first mark**, swipe **left** on the comma's onroad screen
   (the bookmark gesture) and at the same moment say "**sync**" into the voice memo.

### Marking events

Each time one of the events below happens, the passenger swipes left on the comma screen (bookmark) **and** says
the label out loud (e.g. "left blind spot on", "left blind spot off"). If you're alone and driving, only speak.
Say **on** when it starts and **off** when it ends. A rough second is fine.

### A. Blind spot (most important): aim for 10+ passes per side

Multi-lane road (motorway or dual carriageway), normal traffic.

| Label | When | What we learn |
|---|---|---|
| `left BSD on/off` | The **left mirror warning lamp lights steady** (a car is in your left blind spot) / goes out | Left BSD level 1 |
| `right BSD on/off` | Same, right mirror | Right BSD level 1 |
| `left LCA on/off` | Blinker **left** while the left lamp is lit (lamp **flashes** / chimes). Only signal; don't change lanes | Left level 2 (BSD + blinker) |
| `right LCA on/off` | Same, right | Right level 2 |
| `blinker left, clear` | Blinker left with **no** car in the blind spot | Negative example |
| `blinker right, clear` | Same, right | Negative example |

Also useful: a few passes where a car **overtakes you quickly**, and a few where **you overtake** a car.

### B. Other signals (parked 🅿️, car on; about 5 min)

Do each one **3 times**, with ~3 s between on and off, and say the label each time.

| Label | Action |
|---|---|
| `door FL/FR/RL/RR open/close` | Open and close each door |
| `trunk open/close`, `hood open/close` | Tailgate; bonnet if easy |
| `belt driver/passenger off/on` | Unbuckle / buckle |
| `hazards on/off` | Hazard switch |
| `low beam on/off`, `high beam on/off`, `fog rear on/off` | Light switch / stalk (light switch on manual, not AUTO) |
| `wipers int/low/high/off`, `washer` | Wiper stalk positions; one washer squirt |
| `brake press/release` | Firm brake pedal press, parked (brake lights) |
| `EPB on/off` | Electronic parking brake switch (foot on brake) |
| `auto hold on/off` | Auto-hold button. Also do a few normal stops with auto hold on while driving |
| `gear P/R/N/D` | Shift through, foot on brake |
| `drive mode eco/normal/sport`, `regen 1/2/3/one-pedal` | Change drive mode / regen level |
| `LKA button`, `star button`, `cruise main` | **Every** steering-wheel button not already decoded (needed for MADS v2) |
| `RCTA` | (optional) Reverse out of a parking space with traffic passing behind |

### After the drive

1. Note the **date and approximate start time** of the drive, how long it was, and stock ACC vs openpilot
   longitudinal.
2. Turn the car off and wait for the comma to go offroad. The maintainer pulls the **rlogs**.
3. Send the voice memo (or a transcript), or type the labels into a CSV with memo times (seconds after "sync") or
   phone clock times (`HH:MM:SS` + time zone):

   ```csv
   label,start_s,end_s,note
   bsd_left,312.0,315.5,truck overtaking
   lca_left,402.0,404.0,
   blinker_right_clear,450.0,453.0,
   door_fl,14:32:10,14:32:13,parked (clock time)
   ```

## Roll back to `mg-4-custom`

`mg-4-custom` is untouched, so going back is just reinstalling it.

1. Optional, to leave no TuxPilot settings behind (over SSH, offroad):
   ```bash
   cd /data/params/d && rm -f QuietMode MaxTimeOffroad BlinkerPauseLateralControl BlinkerMinLateralControlSpeed \
     BlinkerLateralReengageDelay RoadEdgeLaneChangeEnabled GreenLightAlert LeadDepartAlert \
     TuxBridgeEnabled TuxBridgeInterface TuxBridgePairing TuxBridgeTokens Mads MadsSteeringMode MadsUnifiedEngagementMode
   rm -rf /data/params/tuxbridge
   ```
   (`mg-4-custom` doesn't know these keys and ignores them, so this is only tidying up.)
2. Reinstall: Settings → Software → Uninstall, then the install URL **`installer.comma.ai/amolberg/mg-4-custom`**.
   Or, faster, over SSH:
   ```bash
   cd /data/openpilot && git fetch origin mg-4-custom && git checkout -f -B mg-4-custom FETCH_HEAD \
     && git submodule update --init --recursive && sudo reboot
   ```
   The first boot rebuilds (several minutes), and the panda reflashes back to the stock firmware (up to a
   minute; keep it powered).
3. Check: the home screen shows **openpilot** again (not TuxPilot), and Settings → Software shows branch `mg-4-custom`.

Note: `installer.comma.ai/amolberg/<branch>` clones `github.com/amolberg/openpilot`, which redirects to the renamed
`amolberg/tuxpilot`. If that redirect ever stops working (e.g. a new repo named `openpilot` is created on the
account), install with the SSH method instead.
