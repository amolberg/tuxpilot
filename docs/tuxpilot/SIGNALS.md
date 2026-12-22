# MG4 EV signal inventory

Sources: `opendbc/dbc/mg_canfd.dbc`, `opendbc/car/mg/{carstate,values,fingerprints,mgcanfd,radar_interface}.py`,
`opendbc/safety/modes/mg_canfd.h` on `amolberg/opendbc` `tuxpilot` (= Lukas Lötkolben's `mg4-ev-20261111`).
Naming hints come from the older-MG DBC `opendbc/dbc/mg.dbc` (`*_HSC2_*`) and the head-unit firmware decomp
(names only: the head unit sits on a different bus). Route observations are in
[`re/route-73d49d6e-00000122.md`](re/route-73d49d6e-00000122.md) (generated with `tuxpilot/tools/` from Lukas's
public route `73d49d6e14131585/00000122--524c127afa`, all 27 rlogs).

## Bus layout (comma four, `vw_a` harness at the front camera FVCM)

| openpilot bus | What | Notes |
|---|---|---|
| 0 (`Bus.pt`) | Vehicle side of the camera connector (CAN FD) | Everything the FVCM receives from the car: ESP, EPS/SAS, gas/brake, gear, doors, BCM, cruise buttons |
| 2 (`Bus.cam`) | Camera side (FVCM output) | `LKA_CMD` 0x89, `ACC_CMD` 0x16E, `LKA_STATE` 0x1DA, `RADAR_OBJ` 0x359 (the camera's fused ACC target) |
| 1 | **Not used by the port, but live**: a gatewayed body/chassis bus (68 addresses on the public route, none in the DBC) | Repeats many bus 0 signals under other IDs (blinker lamps `0x0F1`, `BrkPdlSw` `0x08A`, gear `0x1F5`, seatbelt `0x163`, driver door `0x362`). The best place to look for body-side signals (mirror BSD lamps, lights, wipers). The FW query targets bus 1, but the MG4 doesn't answer it (`FINGERPRINT=MG_4_EV` is forced in `launch_env.sh`) |

The CAN FD frames are AUTOSAR containers of 12-byte PDUs. Protected PDUs carry CRC8 (J1850, poly 0x1D) in PDU
byte 0 and a 0–14 counter in PDU byte 1. **Implication for reverse engineering:** within any 12-byte PDU, bits
in bytes 0–1 are checksum/counter, and a frame can hold several unrelated PDUs.

## Decoded messages and what carstate uses

✅ = used by `carstate.py` (CAN FD path), ◻ = decoded in the DBC but unused, ⇄ = sent/forwarded by openpilot.

| Addr | Name | Len | Bus | Signals | Used for |
|---|---|---|---|---|---|
| 0x046 (70) | `GAS_PEDAL` | 48 | 0 | `GasPdlPos` ✅, `GasPdlPos2` ◻, `BrkPdlSw` ✅ | `gasPressed` (> 5 %), `brakePressed`. Safety RX check |
| 0x089 (137) | `LKA_CMD` | 24 | 2→0 ⇄ | `LKACmdSts`, `LKACmd` (angle), `LKAReqToqA/B` (EPS torque limits) | openpilot replaces it (lateral). Safety TX |
| 0x0A5 (165) | `BRAKE_PRESSURE` | 12 | 0 | `BrkPdlDrvrAppdPrs` ◻ (kPa) | unused |
| 0x0AB (171) | `STEER_ANGLE` | 48 | 0 | `StrgWhlAng` ✅, `StrgWhlAngRate` ✅, `AccActive` ◻ | `steeringAngleDeg`, `steeringRateDeg`. Safety RX |
| 0x0C0 (192) | `TURN_SIGNALS` | 24 | 0 | `TurnIndLeft/Right` ✅ (lamps), `DriverTorque` ✅ | `left/rightBlinker` (lamp, 50-frame hold), `steeringTorque`, `steeringPressed` |
| 0x13E (318) | `ESP_SPEED` | 64 | 0 | `VehSpdAvg` ✅, `Standstill` ◻, `DrvrSbltUnbuckled` ✅, `DrvrSbltBuckled` ◻ | `vEgoRaw`, `standstill` (< 0.1 km/h), `seatbeltUnlatched`. Safety RX (speed) |
| 0x13F (319) | `ESP_ACCEL` | 48 | 0 | `YawRate` ✅, `LatAccel` ◻, `WhlSpdFL/FR/RL/RR` ✅ | `yawRate`, `wheelSpeeds` (TuxPilot M6). `WhlSpdFR` has a coarser resolution (0.03125 km/h), but its scale matches `VehSpdAvg` like the other wheels (checked on the public route) |
| 0x16E (366) | `ACC_CMD` | 48 | 2 (⇄ to 0 with op long) | `AccSysSts`, `AccSetSpeed`, `AccFault`, `AccLeadDetected(2)`, `AccGapBars`, accel/torque requests | Stock long: `cruiseState.enabled/available/speed`. Always: `accFaulted`. Op long: openpilot sends it |
| 0x194 (404) | `GEAR` | 12 | 0 | `ShftLvrPos` ✅ (1 P, 2 R, 3 N, 4 D) | `gearShifter` |
| 0x1C3 (451) | `CLUSTER_SPEED` | 24 | 0 | `VehSpdDisplay` ✅ | `vEgoCluster` |
| 0x1DA (474) | `LKA_STATE` | 48 | 2 ⇄ | `TjaSts` (0 off, 1 standby, 2 active), `HandsOnWarnLvl`, `Raw00..11` | Forwarded by openpilot to hide the stock hands-on warning (stock long). Not mapped to CarState |
| 0x1E1 (481) | `CRUISE_BUTTONS` | 12 | 0 (⇄ to 2 with op long) | `BtnSet`, `BtnUp`, `BtnDown`, `BtnClick`, `BtnGapLeft/Right` | Op long: `buttonEvents` (engage/set/cancel). Safety RX for engagement |
| 0x1F1 (497) | `EHBS_HOLD` | 48 | 0 | `BrkHoldActive` | Read into `self.brake_hold` (used by the controller). **Not** published as `brakeHoldActive`: on the public route it's also set while driving and braking (up to 71 km/h), so it isn't the auto-hold state |
| 0x32C (812) | `DOORS` | 48 | 0 | `DrvrDoorOpen`, `FrontPsngDoorOpen`, `RearLeftDoorOpen`, `RearRightDoorOpen` ✅, `TrunkOpen` ◻ | `doorOpen` (any of 4 doors; trunk ignored) |
| 0x359 (857) | `RADAR_OBJ` | 48 | 2 | `LeadDist`, `LeadVrel`, `LeadLat`, `LeadStatus` | Radar interface (single fused target). `radarUnavailable = True` in `interface.py`, so it's not used today |
| 0x3FB (1019) | `BCM` | 24 | 0 | `DircnIndSwSts` ◻ (0 off, 1 tap, 2 latched) | unused. This is the turn-signal **stalk** position, not the lamp |

### Seen on bus 0 (fingerprint) but not in the DBC

`fingerprints.py` lists these addresses on bus 0 as well: **0x22B (555)/12, 0x32E (814)/48, 0x39C (924)/24,
0x3F0 (1008)/12, 0x476 (1142)/24, 0x4C0 (1216)/8, 0x548 (1352)/48, 0x54E (1358)/12**. They are the first places
to look for undecoded body/ADAS signals (0x32E sits next to `DOORS` 0x32C). See the route report for rates and
bit-change statistics.

## Blind spot (BSD/LCA): what we know

Head-unit VHAL property names (from `android.car.hardware.CarAdvancedAssistedDrivingManager` /
`YFVehicleProperty` in the head-unit decomp) show how SAIC names the signals:

| VHAL property | ID | Values | Likely CAN signal name (SAIC style) |
|---|---|---|---|
| `AAD_RDA_LBSDANDLCAWRNNG` | 0x2140a15d | 0 no warning, 1 level 1, 2 level 2 | `RDA_LBSDAndLCAWrnng` (left) |
| `AAD_RDA_RBSDANDLCAWRNNG` | 0x2140a15c | same | `RDA_RBSDAndLCAWrnng` (right) |
| `AAD_LRCTAWRNNG` / `AAD_RRCTAWRNNG` | 0x2140a15f / 0x2140a15e | 0/1/2 | rear cross-traffic alert L/R |
| `AAD_LDOW_WRNNG` / `AAD_RDOW_WRNNG` | 0x2140a177 / 0x2140a176 | | door-open warning L/R |
| `AAD_BLIND_DETECTION_BSD` | 0x2140a10d | 0 on, 1 off, 2 disabled (RX); 1/2 switch off/on (TX) | BSD feature on/off setting |
| `AAD_LANE_CHG_ASST_LCA` | 0x2140a10e | same pattern | LCA feature on/off setting |
| `AAD_REAR_TRAFFIC_WARN_RCTA` / `AAD_STOP_WARN_DOW` | 0x2140a10f / 0x2140a160 | | RCTA / DOW settings |

Interpretation (unverified until we have a drive log):
- The warning comes from **RDA** (Rear Drive Assist, the rear corner radars). It is a **2-bit field per side**:
  level 1 = object in the blind spot (steady mirror lamp), level 2 = object in the blind spot while the blinker is on
  (flashing lamp / LCA warning). For openpilot, `leftBlindspot = LBSDAndLCAWrnng != 0`.
- The head-unit settings menu calls the setting "blindSpotDetection" / "LaneChangeAsst" (`VehicleSettingBinder`).
  The setting must be **on** in the car for the warning signal to ever be non-zero.
- **Open risk:** we only see what reaches the front camera connector. If the gateway doesn't route RDA frames to
  the FVCM's CAN FD bus, the signal isn't visible to the comma at all. In that case we'd need a different tap point,
  which is out of scope. The drive capture will tell.

Search strategy for the drive log (with `tuxpilot/tools/can_correlate.py --timeline notes.csv --envelope 1.0 --fields`):
1. Look for a **2-bit field** (values 0/1/2) on bus 1, 2 or 0, at a low/medium rate (10–50 Hz), that is 0 most
   of the time. It goes to 1 while a car is in the blind spot, and to 2 if the blinker is on at the same time.
   There should be two such fields (L/R), probably in the same PDU.
2. Candidates already flagged on the public route (pulse-like bits that match nothing in carState; details in the
   [route report](re/route-73d49d6e-00000122.md#blind-spot--lane-change-assist-candidates)):
   bus 1 `0x362` 33.0 (body frame that also carries the driver door), bus 2 `0x2D5` 7.2/9.6–9.7 (pulses right
   after a lane change), bus 2 `0x3F3` bytes 6 and 29–35, and bus 1 `0x0C6` 20.5 / `0x047` 18.6–18.7. Then the
   undecoded fingerprint addresses above.
3. Confirm by playback: the candidate is 1 on every noted pass, 0 otherwise, and goes to 2 only with the blinker on.
4. Which bus it's on matters for M2. Bus 1 needs a third parser in `get_can_parsers` (still RX only).
   `BlindspotSignals.bus` takes a `Bus` key, so a bus-1 parser would need its own key.

Lukas's newer `mg4-ev-20261203` branch has no BSD signal either. It renames 0x1DA to `ACC_STATE` and adds
`AccMainOn` (relevant for MADS, see SUNNYPILOT-MENU.md).

Other findings from the route: bus 0 `0x32E` 18.6/18.7 is a steady left/right "indicator active" state (MCC 0.94
against `leftBlinker`), which is a good DBC addition for a non-blinking blinker signal.

## Gap list: what openpilot's `CarState` can carry vs. what MG4 fills

| `CarState` field | MG4 today | Candidate source | Effort |
|---|---|---|---|
| **`leftBlindspot` / `rightBlindspot`** | never set (always False) | RDA BSD/LCA warning (above). **Needs a drive log** | M (data-gated) |
| `wheelSpeeds` | **set (M6)** | `ESP_ACCEL.WhlSpd*`, all four wheels | done |
| `brakeHoldActive` | not set | **Not** `EHBS_HOLD.BrkHoldActive` (that bit is set while moving and braking). The real auto-hold state is unknown: use the `auto hold on/off` marks in the drive capture | M (data) |
| `parkingBrake` (EPB) | not set | unknown (EPB status; likely an ESP/EPB frame on bus 0) | M (data) |
| `steeringTorqueEps` | not set | unknown on MG4 (the old MG has `EPS_HSC2_FrP03.ChLKARespToqHSC2`) | M (data) |
| `steerFaultTemporary/Permanent` | TODO in carstate | EPS/LKA status. `LKA_STATE.TjaSts` / an EPS status frame | M (data) |
| `stockLkas` / `invalidLkasSetting` | not set | `LKA_STATE.TjaSts`; LKA on/off setting | S–M |
| `stockFcw` / `stockAeb` | not set | FVCM/radar FCW/AEB frames (VHAL `AAD_FCW_WARNING_LEVEL_SIGNAL`, `AAD_AEB_*` hint at names) | M (data) |
| `espDisabled` / `espActive` | not set | ESP status (TCS/ESC off button, intervention flag) | M (data) |
| `regenBraking` | not set | one-pedal/regen level; EV-specific frame | M (data) |
| `cruiseState.speedCluster`, `vCruiseCluster` | not set | `ACC_CMD.AccSetSpeed` (display) | S |
| `cruiseState.standstill` | not set | `AccSysSts` 5/6 (standstill active/wait) | S |
| `buttonEvents` (stock long) | only with op long | `CRUISE_BUTTONS` (decoded) | S |
| `fuelGauge` (SOC 0–1), `charging` | not set | BMS SOC. Undecoded (VHAL has `BMS_*` names) | M (data) |
| `genericToggle` | not set | e.g. steering-wheel custom (star) button | M (data) |
| `lowSpeedAlert`, `carFaultedNonCritical`, `vehicleSensorsInvalid` | not set | n/a for now | — |
| `doorOpen` | 4 doors | + `DOORS.TrunkOpen` (decoded), hood unknown | S |
| `seatbeltUnlatched` | driver | passenger belts unknown | M (data) |

### Not in `CarState` (would need a TuxPilot-side message)

openpilot's `CarState` has no fields for these. If we want them (car-screen bridge, Kernel Panic mode context),
they'd go into a TuxPilot-specific cereal struct (e.g. one of `custom.capnp`'s reserved structs) published by a
small TuxPilot service. Per-door/trunk/hood status, wipers, headlights/high beam/fog, brake lamps, hazard lights,
TPMS pressures/warnings, SOC/range/battery temperature, outside temperature, odometer, drive mode
(Eco/Normal/Sport), regen level, RCTA/DOW warnings, the BSD/LCA settings state, and the turn-signal stalk
(`BCM.DircnIndSwSts`) as distinct from the lamp.

Most of these are probably on bus 0 (forwarded by the gateway), but only the ones the FVCM consumes. Body signals
the camera doesn't need (TPMS, SOC, wipers) may not be on this bus at all. The inventory of a long drive will tell.
