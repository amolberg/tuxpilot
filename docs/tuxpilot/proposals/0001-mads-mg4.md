# 0001: MADS for the MG4 (steering without ACC engagement)
Status: DRAFT

MADS (sunnypilot's Modular Assistive Driving System) lets openpilot's lateral control (lane centring) stay
engaged while longitudinal control (speed) is off. This proposal covers the panda safety change, the panda
firmware change and the openpilot-side change needed to run it on the MG4 EV 2022 (comma four). **No code exists
yet.** Nothing here may be implemented before an explicit go (see [README](README.md)).

Background and the generic MADS analysis are in [SUNNYPILOT-MENU.md §3](../SUNNYPILOT-MENU.md#3-mads-in-detail).
This document does not repeat them. It turns them into an MG4 plan.

Anything marked **unverified** comes from reading code or from one public route, not from a test on our car.

Where the template sections are: "What changes on the wire / in safety" → §1 and §5; "Why" → §2; "Limits and
failure modes" → §3 and §9; "Tests" → §8; "Rollback" → §10.

## 0. Sources inspected

| Repo | Ref | Commit |
|---|---|---|
| `sunnypilot/sunnypilot` | `master` | `fa0c401a4cea7abcf46ba3cafc656e5d1be38d88` (2026-12-20) |
| `sunnypilot/opendbc` | `master` | `4cae2ae05b4d861867e2716f353925c4faadd579` (2026-12-18) |
| `sunnyhaibin/panda` | sp `master` submodule pin | `bb6cef0d604324b515f60f48cf1aba281b3f4e9d` (2026-11-28) |
| `commaai/panda` | our submodule pin | `2ac5253ddb7f7533b7f082796cb7016ef71fdd1e` |
| ours: `amolberg/opendbc` | `tuxpilot` | `5ab73f11` (Lukas `mg4-ev-20261111` + TuxPilot RX-only commits). The merge-base with sp opendbc is commaai `66b40028` |
| ours: `amolberg/tuxpilot` | `tuxpilot` | `1dc25a60f` (branch point). M7 hooks are cited at `538e9e922` (M7 merge) |
| Lukas `opendbc` | `mg4-ev-20261203` | `870d8f1bba20` |
| Public route | `73d49d6e14131585/00000122--524c127afa` | all 27 rlogs. Findings: [re/mads-acc-signals-73d49d6e.md](../re/mads-acc-signals-73d49d6e.md) |

sunnypilot commits the port is based on (opendbc unless noted):

| Commit | What |
|---|---|
| `c44f9424` | Migrate MADS car safety to opendbc (origin of `safety/sunnypilot/mads*.h`) |
| `484a9b08` (#77) | MADS safety migration fixes |
| `8aa76c8d` (#155) | Steering disengage input |
| `709841e2` (#157) | `controls_allowed` also allows lateral (`lateral.h`) |
| `a0517547` (#156) | Steering mode on brake (pause / disengage / remain) |
| `83d7cf4f` (#173) | Universal angle checks honour lateral |
| `ded06883` (#456) | Dedicated `controls_allowed_lateral`, heartbeat check (current `lateral.h` form) |
| `f95f996f` | cppcheck MISRA 8.7 suppression |
| `3b4d6af8` (#516) | Update the MADS state once per RX frame |
| `878f2a6f` (#562) | Reset heartbeat mismatches on engage |
| `d1565d19`, `fbb2d75b` | `mads_common.py` test cleanups |
| `4dad7b09` (#465) | Rivian: suppress the hold-the-wheel warning only during MADS lateral (precedent for our `LKA_STATE`, §6.4) |
| panda `c0cc96fb` (#113) | `heartbeat_engaged_mads`, `controls_allowed_sp_pkt` in health, MPU copy of `controls_allowed_lateral` |
| sp `ee120a148` (#2031) | openpilot side: pause when the brake is already held (latest change to `openpilot/sunnypilot/mads/`) |
| sp `0102a1c704` (#845), `452aa67581` (#1594) | DM uses `carControl.latActive` |

The port takes the **tip state** of these files (sp-opendbc `4cae2ae0`, sp `fa0c401a`, sp-panda `bb6cef0d`), not
the commits one by one.

## 1. Summary

**What changes on the wire.** With MADS on, openpilot may send `LKA_CMD` (0x89) with `LKACmdSts = 4`
(steering) while `controls_allowed` is false. This happens only after the panda has granted a new permission,
`controls_allowed_lateral`, on a legitimate rising edge. Nothing else changes on the wire:

- `ACC_CMD` (0x16E) and `CRUISE_BUTTONS` (0x1E1) TX rules, steering limits, torque limits and the forwarded
  messages stay exactly as they are today;
- with MADS off, panda behaviour is identical to today, and §8 says how we prove that.

**v1 scope (recommended): no change to `mg_canfd.h`.** The MG4 has no LKAS button and no confirmed ACC-main
signal (§3). So v1 engages lateral only from the `controls_allowed` rising edge that exists today. This is
sunnypilot's Unified Engagement Mode (UEM), and the same model sunnypilot uses for Rivian. Rivian's safety mode
(`rivian.h` at sp-opendbc `4cae2ae0`) has **no** MADS lines at all. v1 is therefore:

- the brand-agnostic MADS core in opendbc safety;
- a small panda firmware diff;
- the openpilot-side state machine.

A **v2** that adds a main switch and/or a lateral button in `mg_canfd.h` is data-gated (§11) and would be a
separate revision of this proposal.

## 2. Why

- In town, in heavy traffic or on roads where the driver wants to set the speed, the driver can keep lane centring
  and control the speed with the pedals. Today the only options are "everything" or "nothing".
- It removes a re-engage cycle in a common case: the driver cancels speed control (SET) for a moment and loses
  steering too.
- It is sunnypilot's most-used feature, and the panda/safety side is mature (about 2 years, 39 shared safety tests).

## 3. MG4 signals: buttons, brake and main switch

All from `opendbc/dbc/mg_canfd.dbc` and `opendbc/safety/modes/mg_canfd.h` at opendbc `5ab73f11`, unless noted.
"Confirmed" means it is decoded and used by carstate or safety today and checked against `carState` on the public
route (SIGNALS.md, route report).

| MADS input | Message / addr / bus | DBC name | Status | MADS use (v1) | MADS use (v2) |
|---|---|---|---|---|---|
| SET (engage/cancel toggle) | `CRUISE_BUTTONS` 0x1E1, bus 0, 20 Hz, bit 45 | `BtnSet` | **Confirmed** (op-long engagement in safety and carstate) | op-long: SET release toggles `controls_allowed`, and the resulting `controls_allowed` rising edge requests lateral (UEM). In lateral-only, SET re-engages speed control | same |
| Resume/up | 0x1E1 bit 63 | `BtnUp` | **Confirmed** (op-long) | op-long: release enters controls, so it is a UEM edge | same |
| Down / click / gap L/R | 0x1E1 bits 50, 51, 54, 44 | `BtnDown`, `BtnClick`, `BtnGapLeft/Right` | Decoded. Used by carstate in op-long only | not used | candidate "hold to turn steering off" gesture (option 3B in §4.4), op-side only |
| Brake pedal | `GAS_PEDAL` 0x46, bus 0, 100 Hz, bit 237 | `BrkPdlSw` | **Confirmed** (MCC 1.000 vs `brakePressed`, RX-checked with CRC) | `brake_pressed` sets the MADS brake mode (§4.3) | same |
| Regen braking | none | none | **Missing** (one-pedal regen not exposed) | `regen_braking` stays false: lifting off the accelerator never pauses or disengages | same |
| Stock ACC state | `ACC_CMD` 0x16E, bus 2, 50 Hz, bits 45–47 | `AccSysSts` | **Confirmed** for "engaged" = 2..6 (`pcm_cruise_check` in stock-ACC mode). 0 vs "main off" is **unverified**. On the public route it is never 0, and 7 appears at standstill/brake | stock-ACC mode: the `pcm_cruise_check` rising edge is the UEM edge | candidate `acc_main_on = AccSysSts != 0` in stock-ACC mode. **Unverified** |
| Lukas `AccMainOn` | 0x1DA, bus 2, 50 Hz, bit 246 (= byte 30 bit 6), `mg4-ev-20261203` only | `ACC_STATE.AccMainOn` | **Unverified**. It is declared in `mg4.dbc` (`870d8f1b`) but read by neither carstate nor safety there. **Always 0** on the public route, even while the camera says ACC standby | not used | candidate main signal, only if the capture shows it follows a driver action |
| 0x1DA state field | 0x1DA bus 2 bits 141–143 (byte 17 bits 5–7) | ours `LKA_STATE.TjaSts` (0 off/1 standby/2 active). Lukas `20261203`: `ACC_STATE.AccSts` (0 off/1 ACC/2 ACC+TJA), used for `pcm_cruise_check` | **Unverified. The two DBCs disagree.** Always 0 on the public route (op-long) | not used | possible main/TJA state |
| LKAS / lane-assist / "star" button | unknown | none | **Missing**. It is not in 0x1E1. Whether the MG4 has such a key on CAN is unknown | `mads_button_press` stays `MADS_BUTTON_UNAVAILABLE` | the capture must find a bit that toggles once per press, parked and driving, on bus 0 or 1, with no other driver action. It must then be added to safety RX checks (CRC + frequency) |
| `vehicle_moving` | `ESP_SPEED` 0x13E bit field | `VehSpdAvg` | **Confirmed** | MADS state input (`is_vehicle_moving`) | same |
| Steering disengage | none | none | not applicable | false | false |

**Why v1 uses no main signal.** In sunnypilot, a **rising edge** of `acc_main_on` *requests* lateral. A wrongly
decoded or flapping main bit (for example 0x1DA bits that mean something else, or `AccSysSts` dropping to 0 for a
frame on a fault) would grant lateral permission without any driver action. The UEM edge (`controls_allowed`)
already has its own tests and is driven by SET or by the stock ACC engaging. v1 relies on that edge alone.

## 4. Driver-facing behaviour

### 4.1 Engagement model (recommended: A)

- **A. Unified engagement (UEM)** *(recommended, the only option without new signals).* Engaging cruise engages
  both speed and steering:
  - op-long: SET or resume;
  - stock ACC: the car's own engage.

  After speed control drops, steering stays on until the brake, park, the car turning off, or a fault. Matches
  sunnypilot's "limited brand" config (`helpers.py:set_car_specific_params`, Rivian/Tesla).
- **B. Main-switch engagement** (`MadsMainCruiseAllowed`): steering on when the ACC main turns on. **Blocked on
  data** (no trustworthy main signal, §3).
- **C. Separate steering button**: steering on/off with an LKAS-type button, independent of cruise. **Blocked on
  data** (no button known).

### 4.2 What each control does (v1, recommended defaults)

| Control | op-long (TuxPilot alpha long) | Stock ACC |
|---|---|---|
| SET (not engaged) | Engages speed + steering | Engages the stock ACC. openpilot follows (`pcmEnable`) with steering |
| SET (engaged) | Cancels **speed only**. Steering stays (lateral-only) | Cancels the stock ACC (stock toggle). openpilot keeps steering (lateral-only) |
| SET or resume (lateral-only) | Re-engages speed control. The panda sees a new `controls_allowed` rising edge | Stock ACC re-engages. openpilot follows |
| Brake pedal | Disengages **both** (recommended brake mode B, §4.3) | Stock ACC cancels. openpilot disengages **both** |
| Gas pedal | Override, as today. Speed control resumes on release, steering continues | Stock override, as today |
| Blinker | Lane change as today (torque nudge). With M7 #2 enabled, lateral pauses while one blinker is on below `BlinkerMinLateralControlSpeed` | same |
| Car drops speed control by itself (ACC fault, stock auto-cancel) | n/a | **Steering stays, and an audible alert says "control speed"** (§4.5). `accFaulted` itself is `IMMEDIATE_DISABLE` and drops both |
| Gear to P/R, door open or seatbelt off at standstill | Steering pauses silently. It resumes when the condition clears, as in sunnypilot `mads.py:update_events` | same |
| Car off | Everything off | same |

### 4.3 Brake behaviour (recommended: B)

- **A. Pause**: steering is off while the brake is held and comes back on release. The panda re-requests lateral
  on release if the brake was the only reason (`mads.h`, `ALT_EXP_MADS_PAUSE_LATERAL_ON_BRAKE`).
- **B. Disengage** *(recommended for v1)*: the brake turns steering off. A new SET or engage is needed.
- **C. Remain**: steering stays on while braking.

Why B for v1:

- **The MG4 has no button to turn steering off.** With A or C, the driver has no quick physical way to end
  steering while moving (§4.4).
- B keeps the stock openpilot muscle memory: brake = everything off.
- It is sunnypilot's forced setting for button-less brands (`helpers.py:read_steering_mode_param`), so it is the
  combination sunnypilot actually runs on cars like ours.
- A has a specific MG4 hazard: after a stop at a junction, steering wakes up on brake release while the driver is
  already turning the wheel by hand (angle control ramps from the measured angle, so it is not violent, but it is
  a surprise).

Revisit A in v2, together with a found button (button = off, brake = pause).

### 4.4 Turning steering off without an LKAS button (recommended: A)

- **A. Brake** (with brake mode B), plus **park / car off** *(recommended)*. No new signal and no new code path.
  The panda drops `controls_allowed_lateral` on the brake rising edge in the same RX frame (`mads.h`
  `m_update_control_state`).
- **B. Hold a cruise button** (for example a gap button, ≥ 1 s) while speed control is off. op-side only:
  - openpilot stops steering at once (`LKACmdSts = 0`);
  - the panda follows within about 3 s through the `engaged_mads` heartbeat mismatch.

  Possible later, after the capture confirms which button is free and unambiguous in both modes. Not v1.
- **C. On-screen button** on the comma four: op-side only, like B. Not recommended (eyes off the road).
- **D. A found LKAS/"star" button** (v2, data-gated). It would be the natural toggle, and it would let brake mode A
  come back.

Note that **SET is not a steering-off gesture**. In lateral-only it re-engages speed control: in the panda, a SET
release while `controls_allowed` is false calls `enter_controls()`.

### 4.5 Alerts and UI states

| State / transition | What the driver sees / hears |
|---|---|
| Engaged (speed + steering) | Stock engaged colours and sounds |
| **Lateral-only** | A distinct "steering only" status colour on the comma four (sunnypilot `UIStatus.LAT_ONLY` in `ui_state.py` and the mici `status.py`/`torque_bar.py`/`confidence_ball.py`). **Required, not cosmetic:** without it, lateral-only looks "disengaged" while the wheel is being steered |
| Speed control cancelled by the driver, steering stays | Alert "Steering still on: control your speed" (`manualLongitudinalRequired`, §6.3), sound `prompt` (not mutable by Quiet mode) |
| Speed control dropped by the car, steering stays | Same text (`cruiseDroppedLateralOn`), sound `warningSoft` |
| Steering off (brake) | Stock disengage alert and chime |
| Silent pause / resume (gear, door, belt at standstill) | No sound. The status shows "paused" |
| Panda and openpilot disagree on lateral for 2 s (`controlsMismatchLateral`) | Immediate-disable alert, `warningImmediate` |
| DM in lateral-only | Same DM alerts as engaged (§6.5) |

sunnypilot gap we fix: sp removes `pcmDisable` and `buttonCancel` in MADS mode (`mads.py:update_events`). It only
adds `manualLongitudinalRequired` on a `ButtonType.cancel` event. Stock-ACC MG4 publishes no button events, so a
stock-ACC cancel or auto-drop would be **silent** in sp's logic. TuxPilot rule: **whenever speed control ends while
steering continues, an audible alert plays.**

### 4.6 Default params

Same names and semantics as sunnypilot, so their docs apply. The keys go in `openpilot/common/params_keys.h`
(PERSISTENT).

| Param | sp meaning | MG4 v1 default | Notes |
|---|---|---|---|
| `Mads` | MADS on/off | **0 (off)** | Opt-in. Off = today's behaviour, bit for bit (§8.1) |
| `MadsUnifiedEngagementMode` | UEM | **1, forced** | Like sp limited brands. The only engagement path in v1 |
| `MadsSteeringMode` | 0 remain, 1 pause, 2 disengage | **2 (disengage), forced in v1** | Unforced in v2 if a button is found |
| `MadsMainCruiseAllowed` | engage on main | **removed / unsupported** | Like sp `MADS_NO_ACC_MAIN_BUTTON`. Returns in v2 only with a confirmed main signal |

MADS is offered only for `CP.brand == "mg"` with the CAN FD flag. The alternative-experience bits are never set
for another brand or for a passive/dashcam config.

## 5. Panda safety diff plan (opendbc)

### 5.1 Files

Paths are in `amolberg/opendbc` `tuxpilot`. Line counts are estimates.

| File | Change | Source |
|---|---|---|
| `opendbc/safety/sunnypilot/mads.h` (new) | Verbatim from sp-opendbc `4cae2ae0` (MIT header kept): edge tracking, `m_update_control_state`, `mads_exit_controls`, `mads_heartbeat_engaged_check`, `mads_set_system_state` | `c44f9424` … `878f2a6f` |
| `opendbc/safety/sunnypilot/mads_declarations.h` (new) | Verbatim: `ALT_EXP_ENABLE_MADS 1024`, `ALT_EXP_MADS_DISENGAGE_LATERAL_ON_BRAKE 2048`, `ALT_EXP_MADS_PAUSE_LATERAL_ON_BRAKE 4096`, `MADSState`, disengage reasons | same |
| `opendbc/safety/declarations.h` | `#include` of `mads_declarations.h`. `SafetyState` gains `mads_button_press`, `m_mads_state`, `controls_allowed_lateral`, `heartbeat_engaged_mads`, `heartbeat_engaged_mads_mismatches`. New prototypes: `safety_heartbeat_mads()` (and `safety_mads_alternative_experience()` with option 5.4A). **Not** ported: the sp brand flags, `gas_interceptor_prev`, Hyundai fields, `ignore_frequency_check` | `ded06883` |
| `opendbc/safety/safety.h` | `rx_hook_copy`: one `mads_state_update(...)` call after `generic_rx_checks()`. `tick_copy`: `mads_exit_controls(MADS_DISENGAGE_REASON_LAG)` next to `exit_controls()`. `heartbeat_check_copy`: `mads_heartbeat_engaged_check()`. `set_hooks_copy`: keep the three MADS flags and `heartbeat_engaged_mads` across a mode change, then `mads_set_system_state(...)`. New `safety_heartbeat_mads()` that writes both copies. **Not** ported: `ignore_frequency_check` (`4ec5a35e`, `e3f1487d`), `enable_gas_interceptor` | `ded06883`, `3b4d6af8`, `878f2a6f` |
| `opendbc/safety/lateral.h` | `#include "opendbc/safety/sunnypilot/mads.h"`. Ten `safety.controls_allowed` → `(safety.controls_allowed \|\| safety.controls_allowed_lateral)` substitutions in the torque/angle/curvature checks. The MG4 uses `steer_angle_cmd_checks` → `steer_angle_cmd_common_checks` (3 of the 10) | `709841e2`, `ded06883` |
| `opendbc/safety/longitudinal.h` | **No change.** `get_longitudinal_allowed()` stays `controls_allowed && !gas_pressed_prev` | none |
| `opendbc/safety/__init__.py` | `ALTERNATIVE_EXPERIENCE.ENABLE_MADS = 1024`, `MADS_DISENGAGE_LATERAL_ON_BRAKE = 2048`, `MADS_PAUSE_LATERAL_ON_BRAKE = 4096` | sp-opendbc tip |
| `opendbc/safety/modes/mg_canfd.h` | **v1: no change.** `acc_main_on` stays false, `mads_button_press` stays unavailable, as in Rivian. v2: set `safety.acc_main_on` / `safety.mads_button_press` in `mg_canfd_rx_hook` from the confirmed signal and add that message to `mg_canfd_rx_checks` / `mg_canfd_long_rx_checks` (frequency, CRC like the other PDU checks); for op-long, add a desync check if main is computed on the device (like sp `hyundai_common.h:hyundai_common_acc_main_on_sync`) | v2 only |
| `opendbc/safety/tests/mads_common.py` (new) | `MadsSafetyTestBase`, 39 tests, verbatim | `4cae2ae0` |
| `opendbc/safety/tests/libsafety/safety.c` | The MADS test hooks only: `set_mads_params`, `get/set_controls_allowed_lateral`, `get/set_controls_requested_lateral`, `set_mads_button_press`, `set_acc_main_on`, `set_heartbeat_engaged_mads`, `mads_heartbeat_check`, `tick_mads_state`, `mads_get/set_current_disengage_reason`, `get_enable_mads`, `get_disengage/pause_lateral_on_brake`, `get_mads_acc_main`. About 120 of sp's 189 added lines | `ded06883` + later |
| `opendbc/safety/tests/libsafety/libsafety_py.py` | cdef `mads_declarations.h` and map the packed enums to `uint8_t` (cffi otherwise sizes them as `int`) | tip |
| `opendbc/safety/tests/common.py` | `_rx_invalid` ignores the `m_mads_state` byte range, like sp. MADS tests are mixed into the **MG4 classes only**, not into `CarSafetyTest` for every brand as sp does | tip, adapted |
| `opendbc/safety/tests/test_mg_canfd.py` | Two new classes: `TestMgCanfdStockMadsSafety`, `TestMgCanfdLongitudinalMadsSafety` (§8.1) | new |

Total: 2 new headers (about 250 lines, verbatim), about 40 lines across `safety.h`/`declarations.h`/`lateral.h`/
`__init__.py`, plus tests. Each upstream-file hunk gets a PATCHES.md entry.

**Naming (question 6):** (A) keep sunnypilot's paths `safety/sunnypilot/mads*.h` verbatim *(recommended: their
fixes then apply as plain diffs, and SUNNYPILOT-MENU §5 allows verbatim sp paths)*; (B) rename to
`safety/tuxpilot/mads*.h`.

### 5.2 Invariants (each is a test in §8.1)

1. **Lateral-only never sends speed requests.** MG4 `ACC_CMD` TX passes only if it is standby with no request,
   or if `get_longitudinal_allowed()` holds. That function reads `controls_allowed` only, which MADS never sets.
   The same goes for `AccTorqueReq`/`AccTorqueAct` (drive torque), `AccAccelReq`, `AccDecelReq` and `AccGoReq`.
   `CRUISE_BUTTONS` TX stays "all buttons clear". The `LKAReqToqA/B` EPS torque limits are part of lateral and keep
   today's rule (≤ 200 only while `LKACmdSts = 4`).
2. **Lateral needs a legitimate rising edge.** `controls_allowed_lateral` becomes true only when:
   - MADS is enabled (`system_enabled`, from alternative-experience bit 1024), **and**
   - there was a rising edge of `controls_allowed` (v1). In v2 it may also be a rising edge of `acc_main_on` or of
     the MADS button.

   It is never granted from a level, from the heartbeat, or from openpilot.

   Pause mode re-grants on brake release only if the brake was the only disengage reason. That release is itself
   an edge after a grant.
3. **Lateral is removed** on:
   - a brake rising edge (mode B; in mode A, while held);
   - any RX check lagging or failing CRC (`tick_copy`, about 1 s);
   - 3 consecutive 1 Hz heartbeat checks with `engaged_mads = false` (about 3 s);
   - a safety-mode change (`m_mads_state_init` clears it);
   - heartbeat lost, which sets the panda to SILENT (firmware, unchanged);
   - (v2) an ACC-main falling edge.

   Gas and steering override do not remove it.
4. **Steering limits are unchanged.** The same `MG_CANFD_STEERING_LIMITS` (90°, rate tables), the same torque-limit
   and constant-field checks, whether the permission comes from `controls_allowed` or `controls_allowed_lateral`.
5. **Dual computation covers MADS.** The MADS state is part of `SafetyState`, so it exists in both `safety_a` and
   `safety_b`. Every MADS entry point writes both copies (as sp's `safety_mads_alternative_experience` and
   `safety_heartbeat_mads` do). A divergence trips `safety_redundancy_fault`.
6. **MADS disabled = today.** With bit 1024 clear, `controls_allowed_lateral` can never become true. The write is
   gated on `system_enabled`, and init clears the flag. Every lateral check `controls_allowed ||
   controls_allowed_lateral` then reduces to `controls_allowed`. The extra state updates never feed a TX, RX or
   forwarding decision. The proof is the differential test in §8.1.

### 5.3 How it is selected

- `CP.alternativeExperience` (Int16) gets `1024 | 2048` (v1: enable + disengage on brake) in `card.py` after
  fingerprinting, only for the MG4 and only if `Mads` is set (§6.1).
- pandad already sends `alternativeExperience` to the panda (`panda_safety.cc` → `0xdf`) **before**
  `set_safety_model`. `set_hooks_copy` keeps the MADS flags across the mode change (sp's design).
- `safetyParam` (MG flag `LONG_CONTROL = 1`) is unchanged.
- **No second safety param.** sp's `safety_param_sp` / `CarParamsSP.safetyParam` (0xdf `param2`) only carries
  brand flags (Hyundai, Tesla, ...). The MG4 needs none, so we skip it.

### 5.4 Panda firmware diff (fork of commaai/panda at our pin `2ac5253`)

From `sunnyhaibin/panda` `c0cc96fb` (#113), as it stands at `bb6cef0d`. MADS-only hunks:

| File | Change | Lines |
|---|---|---|
| `board/main_comms.h` | `0xf3` heartbeat: `safety_heartbeat_mads(req->param2 == 1U)`. Health: `controls_allowed_sp_pkt` (bit0 lateral or full, bit1 full). `0xee` test hook: `param1 == 1` toggles `controls_allowed_lateral` (MPU self-test). With option A below, also `0xdf` → `safety_mads_alternative_experience()` | +9/−2 (+2 with A) |
| `board/health.h` | `uint8_t controls_allowed_sp_pkt;` appended to `health_t` | +1 |
| `board/main.c` | The siren on power loss and on heartbeat loss also fires if `heartbeat_engaged_mads`; clear `heartbeat_engaged_mads` on heartbeat loss | +3/−2 |
| `board/stm32h7/llmpu.h` | The MPU write-guard copy also tracks `controls_allowed_lateral`, so a write from outside the safety code is caught like `controls_allowed` | +7/−2 |
| `python/__init__.py` | `health()` decodes byte 21. `send_heartbeat(engaged, engaged_mads)`. `inject_mpu_fault(lateral)` | +6/−4 |

**Not taken:** `F4Config` (`python/constants.py`), the `pyproject.toml` opendbc URL, `tests/safety/mads_common.py`
(a stale copy) and the SConscript env tweak. Optional: the HITL `tests/hitl/test_6_safety.py` hunk (+35).

- **(A) sp-compatible** *(recommended)*: `0xdf` calls `safety_mads_alternative_experience()`, exactly as in sp.
- (B) No `0xdf` change: call the MADS setter from inside opendbc's `safety_alternative_experience()` instead. It
  saves 2 firmware lines but diverges from sp's API.

**Total: 5 files, about +26/−10.** This needs a panda fork (`amolberg/panda`, branch `tuxpilot`) and a
`.gitmodules` URL change + gitlink pin in openpilot, both PATCHES.md entries (question 5).

**Build and flash on the comma four:**

- `panda/SConscript` signs non-`RELEASE` builds with the debug cert (`board/crypto/certs/debug`). The bootstub
  carries both the debug and the release key (`board/obj/cert.h`).
- At every start, `openpilot/selfdrive/pandad/pandad.py` checks `Panda.up_to_date()` (signature of the running app
  vs the built image) and reflashes through DFU recovery if they differ.
- The MG4 safety mode itself is compiled into this firmware from our opendbc. The car already runs Lukas's
  `mg_canfd` safety, which is not in commaai's release firmware. So the device already builds and flashes a custom
  panda image. This is **inferred from the code, not observed on the device**.
- `HEALTH_PACKET_VERSION` is a hash of `board/health.h`, so the struct change bumps it. pandad and the firmware
  come from the same submodule, so they stay consistent. An old image is reflashed by the signature check.
- **Unverified:** the exact image name and flash timing on the comma four's internal panda. Check on the bench
  (§8.3).

## 6. openpilot-side plan

New logic goes in `tuxpilot/` (for example `tuxpilot/sunnypilot/mads/{mads,state,helpers}.py`, sp headers kept).
Upstream files get minimal hooks, each listed in PATCHES.md.

### 6.1 Files

| File | Change |
|---|---|
| `tuxpilot/sunnypilot/mads/{mads,state,helpers}.py` (new) | Port of sp `openpilot/sunnypilot/mads/*` at `fa0c401a` (`ee120a148` is the last MADS change), hand-adapted: no `CP_SP`, no `EventsSP`. `helpers.py` sets the alt-exp bits for MG only, with v1 forcing (UEM = 1, steering mode = 2) |
| `openpilot/selfdrive/car/card.py` | After `self.CP.alternativeExperience = 0` (line 112): call `helpers.set_alternative_experience(self.CP, params)` |
| `openpilot/selfdrive/selfdrived/selfdrived.py` | Create the MADS module. Call `mads.update(CS)` after `state_machine.update()`. Publish the MADS state (§6.2). Add the MADS events to `self.events`. Mute `canBusMissing` in P while MADS is paused (sp hunk) |
| `openpilot/selfdrive/controls/controlsd.py` | Line 103 (at `tuxpilot` `538e9e922`): `CC.latActive` uses `selfdriveState.active or mads.active` (from §6.2), still AND-ed with the fault/standstill terms. M7 #2's `CC.latActive = self.blinker_pause_lateral.apply(CS, CC.latActive)` (line 105) stays after it unchanged, so the blinker pause also applies to lateral-only. Line 183 `if self.sm['selfdriveState'].active:` uses the lat-active base value. `CC.enabled` and `CC.longActive` are unchanged (speed stays tied to `selfdriveState.enabled`) |
| `openpilot/selfdrive/pandad/panda.{h,cc}` | `send_heartbeat(engaged, engaged_mads)` → `0xf3` `param2` |
| `openpilot/selfdrive/pandad/pandad.cc` | `engaged_mads` = MADS enabled (includes paused), only if the MADS state message is alive, valid and fresh. Health byte → `PandaState.controlsAllowedRESERVED1` (lateral or full) and `controlsAllowedRESERVED2` (full) |
| `openpilot/selfdrive/monitoring/{dmonitoringd,policy}.py` | DM active if `selfdriveState.enabled or carControl.latActive`. Gas only counts as driver engagement while long is engaged (sp `0102a1c704`, `452aa67581`), plus their `test_monitoring.py` cases |
| `openpilot/selfdrive/ui/soundd.py` | The `selfdriveState`-timeout critical alert also plays while MADS is enabled |
| `openpilot/selfdrive/ui/ui_state.py`, `ui/mici/onroad/{status,torque_bar,confidence_ball,hud_renderer}.py` | `LAT_ONLY` status and colours (sp's mici hunks only; TIZI layouts are not used on the comma four) |
| `openpilot/selfdrive/selfdrived/events.py`, `openpilot/cereal/log.capnp` | The five new events of §6.3 |
| `openpilot/common/params_keys.h` | The MADS params (§4.6) |

### 6.2 Avoiding `CP_SP`, `CarParamsSP`, `EventsSP` and new `custom.capnp` structs

- **`CP_SP` / `CarParamsSP`:** not needed. MADS only reads `CP.brand`, `CP.flags` and params, and writes
  `CP.alternativeExperience` (an upstream field). No `safety_param_sp` (§5.3).
- **PandaState:** write the health byte into the **existing reserved fields**
  `PandaState.controlsAllowedRESERVED1 @38` and `controlsAllowedRESERVED2 @39` (`openpilot/cereal/log.capnp`).
  Upstream added them for forks in `f170440f4` (#37747). We do not rename them, so the schema stays
  byte-identical to upstream.
- **MADS state transport** (selfdrived → controlsd, pandad, soundd, UI), question 4:
  - **A.** *(recommended)* Publish a tiny TuxPilot-versioned payload on the **existing** `customReservedRawData0`
    service (`Event.customReservedRawData0 @124 :Data`, already in `services.py`). It is logged, needs no schema
    change and no new service:
    - byte 0: format version (1);
    - byte 1: flags (bit0 available, bit1 enabled, bit2 active);
    - byte 2: state enum (disabled, paused, enabled, softDisabling, overriding).

    It is sent with every `selfdriveState` (100 Hz). `services.py` declares that service with frequency `0.`, so
    the SubMaster alive check would not catch a stale sender. Either patch that line to `100.` (a one-line
    PATCHES.md entry, recommended) or check freshness explicitly in every reader. Downside: the payload is opaque
    in plotjuggler/cabana (we document it in PATCHES.md and add a decoder to `tuxpilot/tools`).
  - **B.** Copy sp's `ModularAssistiveDrivingSystem` / `SelfdriveStateSP` structs into a `custom.capnp` reserved
    slot with sp's IDs (logs readable by sp tools). Rejected for v1: it pulls in sp's shared plumbing
    (SUNNYPILOT-MENU "C") and adds schema churn on every sync.
  - **C.** Overload upstream `selfdriveState.active` for lateral. Rejected: `active` is read with "engaged"
    semantics elsewhere.
- **Events:** no `EventsSP`. Silent pause handling (gear, door, belt) reads `CarState` inside the MADS module
  instead of swapping in sp's `silent*` events. This saves 6 events.

### 6.3 New upstream events

Same rule as M7 #3/#5: append to `OnroadEvent.EventName` **after** M7's values, comment `# TuxPilot`, and record
in PATCHES.md that an upstream sync adding enum values must renumber ours (old TuxPilot logs then decode them
differently). sp names are kept.

| EventName (provisional ordinal) | Event types | Alert / sound |
|---|---|---|
| `lkasEnable @109` | `ENABLE` (MADS state machine only) | none (the engage alert comes from the cruise engage) |
| `lkasDisable @110` | `USER_DISABLE` (MADS) | stock disengage |
| `manualLongitudinalRequired @111` | `WARNING` | Driver cancelled speed control: "Steering still on: control your speed", `prompt` |
| `cruiseDroppedLateralOn @112` (TuxPilot-only name) | `WARNING` | The car dropped speed control: same text, `warningSoft`. A separate event because an alert callback cannot tell who cancelled |
| `controlsMismatchLateral @113` | `IMMEDIATE_DISABLE` (MADS) | "Controls mismatch", `warningImmediate` |

M7 (merged in `538e9e922`) already uses `laneChangeRoadEdge @107` and `e2eChime @108`. The final ordinals are set
at implementation time, after any other TuxPilot events that land first.

### 6.4 MG4 car-port code

- **v1: none in `carstate.py` / `carcontroller.py`.** `CC.latActive` already drives `LKA_CMD` (`LKACmdSts`, torque
  limits) independently of `CC.enabled`. In op-long, `CS.enabled = CC.enabled` keeps the SET semantics right:
  in lateral-only, SET → `decelCruise` → engage.
- Stock-ACC mode forwards `LKA_STATE` 0x1DA with `HandsOnWarnLvl = 1` **every frame**, engaged or not. So the car's
  own hands-on nag is always masked while the comma runs, lateral-only included.
- op-long does not forward or modify 0x1DA (it is not in `MG_CANFD_LONG_TX_MSGS` at `5ab73f11`). Whether the stock
  camera raises a hands-on warning while openpilot steers lateral-only is **unverified** (§11).
- Optional follow-up, not v1, its own TX change (question 10): gate the `HandsOnWarnLvl` override on
  `CC.latActive`, as sp did for Rivian in `4dad7b09`.

### 6.5 Driver monitoring

Lateral-only **must stay monitored**. On the MG4 this matters more than usual, because the car's own hands-on
warning is masked (§6.4).

The sp DM patch makes `DriverMonitoring` treat `carControl.latActive` as engaged. That covers:

- the alert escalation;
- the `tooDistracted` lockout (`NO_ENTRY`, which also blocks MADS re-engage);
- the always-on policy.

Gas no longer counts as "driver engaged" in lateral-only. Tests: port sp's parametrised `test_monitoring.py` cases
(`selfdrive_enabled`, `lat_active`, steering, gas), plus a replay check that `driverMonitoringState` is active
during lateral-only.

**Gap to note:** in lateral-only nobody controls speed, so the upstream DM response has no speed-related part. We
keep sp's behaviour (alerts, then lockout). A stricter policy is question 8.

## 7. Interaction with existing TuxPilot work

| Item | Interaction | Plan |
|---|---|---|
| **M2 blind spot** (`blindspot.py`, `confirmed=False`) | Lane changes in lateral-only use the same `desire_helper` path. `laneChangeBlocked` relies on `leftBlindspot`/`rightBlindspot`, which are always False today | No change. Lane change still needs the driver's torque nudge. Note in the driver docs that BSD blocking is not active yet |
| **M7 #2 blinker pause lateral** (merged, `af3c47e12`) | Both touch `CC.latActive` in `controlsd.py`. M7 applies `self.blinker_pause_lateral.apply(CS, CC.latActive)` on the line after the base expression | MADS changes only the base expression (line 103). The blinker pause line stays after it, so it applies to lateral-only too and stays "only ever off". Extend the existing PATCHES.md `controlsd.py` row |
| **M7 #4 Quiet mode** (merged, `7c190d2f1`; `QUIET_MODE_MUTED` = `engage`, `disengage`, `refuse`) | `manualLongitudinalRequired` and `cruiseDroppedLateralOn` must never be muted | They use `prompt` / `warningSoft`, which quiet mode does not touch. `lkasDisable` uses `disengage` (muted, consistent with stock disengage). Add the new events to M7's table-driven soundd test |
| **M7 #3/#5 new EventNames** (merged: `laneChangeRoadEdge @107`, `e2eChime @108`) | Same enum tail | MADS events go after them (§6.3). Same renumbering note. The road-edge block also applies to lane changes in lateral-only |
| **op-long alpha vs stock ACC** | Both work with UEM (§4.2). Differences: op-long blocks buttons to the camera, keeps the stock ACC in standby, and does not forward 0x1DA. Stock-ACC mode has car-initiated drops (§4.5) and forwards 0x1DA always | Test both configs (two safety test classes, two bench runs). For the first car test, prefer the mode the owner already drives (question 7) |
| **`LKA_STATE` forwarding / hands-on** | §6.4 | v1 unchanged. Optional gating = question 10 |
| **Lukas `mg4-ev-20261203` sync** (PROGRESS Q1) | It restructures `mg_canfd.h` → `mg.h`, renames 0x1DA to `ACC_STATE` (`AccSts`, `AccMainOn`), puts 0x1DA in both TX lists, and changes `ACC_CMD` semantics | v1 touches no MG file, so the MADS core is independent of the sync. v2 hooks must be written against whichever MG safety file we are on (question 11) |
| **Car-screen bridge** (CAR-BRIDGE.md) | Read-only | Later: expose the MADS state in the live feed |

## 8. Tests

### 8.1 Safety unit tests (opendbc CI, offline)

- Port `mads_common.py` (39 tests) and mix it into two new classes:
  - `TestMgCanfdStockMadsSafety(TestMgCanfdStockSafety, MadsSafetyTestBase)`;
  - `TestMgCanfdLongitudinalMadsSafety(TestMgCanfdLongitudinalSafety, MadsSafetyTestBase)`.

  In v1, `_acc_state_msg` and `_lkas_button_msg` raise `NotImplementedError`, so the main/button tests skip (as sp
  does for brands without them). The remaining tests cover the heartbeat, brake modes, UEM edges, the lateral/long
  split, init and tick.
- MG4-specific cases (both configs unless noted):
  1. `LKA_CMD` with `LKACmdSts = 4` is accepted only after a `controls_allowed` rising edge with MADS enabled, and
     still accepted after `controls_allowed` drops. It is rejected with MADS disabled.
  2. Lateral-only (`controls_allowed_lateral = 1`, `controls_allowed = 0`): every `ACC_CMD` that is not standby, or
     that carries any request (accel, decel, go, torque act, torque ≠ idle), is blocked. A standby/inactive frame is
     accepted (op-long). In the stock config `ACC_CMD` is not in the TX list at all.
  3. Lateral-only: the `CRUISE_BUTTONS` TX rule is unchanged (op-long).
  4. op-long: SET release while engaged drops `controls_allowed` and keeps lateral. SET release in lateral-only
     restores `controls_allowed`. Up release in lateral-only does the same.
  5. Stock ACC: `AccSysSts` 1 → 2 grants lateral. 2 → 1 keeps lateral.
  6. Brake, each mode (disengage, pause, remain), moving and at standstill, including the brake already held at
     engagement (sp `test_engage_with_brake_pressed`).
  7. RX lag and bad CRC for each MG4 RX check (`0xAB`, `0x13E`, `0x46`, `0x16E` bus 2, and `0x1E1` in op-long)
     clear lateral.
  8. `heartbeat_engaged_mads = false`: 2 checks keep lateral, 3 clear it. A new engage resets the count (`878f2a6f`).
  9. Safety-mode re-init clears lateral. Alt-exp set before the mode keeps the MADS flags.
  10. Every existing angle-limit test is re-run with the permission from `controls_allowed_lateral` instead of
      `controls_allowed`, and must give the same result (limits unchanged).
  11. **MADS-disabled differential test.** Build libsafety from the pre-MADS commit and from the MADS commit. Feed
      both the same input:
      - the public route's CAN (`safety_replay/replay_drive.py` path);
      - a seeded random sequence of MG4 RX/TX frames (both configs, with brake/gas/buttons/speed variation).

      Assert that every RX valid/invalid, TX allow/block and forward decision, and `controls_allowed` after every
      frame, are identical.
- The **whole** opendbc safety suite (every brand, since `safety.h`/`lateral.h` are shared), `test_misra.sh`
  (cppcheck MISRA, with sp's `f95f996f` suppression), mutation testing (`test_mutation.py`) and the coverage table.
- Panda repo: the firmware build for the H7, `python` health decode test, and (if available) the HITL
  `test_6_safety.py` MADS cases.

### 8.2 openpilot tests (offline)

- Port `tuxpilot/sunnypilot/mads/tests/test_mads_state_machine.py` and `test_mads_steering_mode.py` to our events.
- New tests:
  - transport payload encode/decode and the freshness check;
  - `card` sets the alt-exp bits only for the MG4 with `Mads = 1`;
  - `controlsd` lat-active combination: MADS off = stock, and blinker pause still forces off;
  - DM: `latActive` counts as engaged (sp cases);
  - soundd: timeout alert while MADS is enabled;
  - quiet mode never mutes `manualLongitudinalRequired`;
  - `test_alerts.py` for the new events;
  - the pycapnp parse of `log.capnp`.
- **Process replay on the public MG4 route with `Mads = 0`:** `card`, `selfdrived` and `controlsd` outputs are
  identical to the pre-MADS baseline (`process_replay/compare_logs.py`). This proves the openpilot side is a no-op
  when off.
- With `Mads = 1` on the same route: no crash, and lateral-only appears after each SET cancel. The route has op-long
  engage/cancel events.

### 8.3 Bench / parked (owner, car on, parked, no driving)

- The firmware is flashed (version and signature change logged by `pandad.py`).
- `pandaStates[].controlsAllowedRESERVED1/2` follow: engage, SET cancel (lateral stays), brake (both off).
- Killing `selfdrived` drops lateral within about 3 s (heartbeat mismatch). Killing `pandad` → heartbeat lost →
  SILENT.
- The alt-exp bits and params survive an ignition cycle. `Mads = 0` → `alternativeExperience` has no MADS bits.
- UI: the lateral-only colour shows. Alerts and sounds play (Quiet mode on and off).

### 8.4 Empty lot (owner, low speed, passenger present, only after APPROVED)

- **Gate: does the EPS accept `LKA_CMD` in lateral-only?**
  - (a) with the stock ACC in standby (main on, not engaged);
  - (b) with the ACC main off, if the car has such a state.

  Log the rlogs. Watch the cluster for EPS/LKA fault icons or hands-on warnings. The public route gives weak
  evidence for (a) in op-long ([re note](../re/mads-acc-signals-73d49d6e.md) §2). (b) is fully **unverified**.
- SET cancel → lateral-only → SET re-engage. Brake → both off. Gas override. Gear P/R pause and resume.
  Door/belt at standstill.
- The DM escalates in lateral-only. Do this at low speed with the passenger watching the road, or keep it parked
  with DM forced on through the existing DM test tooling.

### 8.5 Road

A short familiar route, passenger present, in the mode chosen in question 7, before any daily use. Then the other
mode.

## 9. Risks, failure modes and mitigations

| Risk | Failure mode | Mitigation |
|---|---|---|
| Wrong main signal | A flapping or misdecoded main bit requests lateral without driver intent | **v1 uses no main signal.** v2 needs a confirmed signal (capture), an RX check with CRC/frequency and a desync check |
| Stale signal | Brake or speed frame stops arriving | All MADS inputs come from RX-checked messages. Lag or bad CRC clears lateral within about 1 s (`tick_copy`) |
| Stale MADS state on the openpilot side | pandad keeps sending `engaged_mads = true` from an old message | Freshness check on the transport (§6.2). The panda still drops lateral if `selfdrived` dies (3 s), and on heartbeat loss |
| EPS behaviour with ACC off | The EPS ignores or faults on `LKA_CMD` when the ACC is not active. Worst case: a steering fault in lateral-only | Empty-lot gate (§8.4). `steerFaultTemporary` is not decoded on the MG4 (SIGNALS gap list), so faults show only as poor tracking or cluster icons. Watch both |
| Driver confusion | The driver thinks everything is off while steering continues, or thinks speed is controlled when it is not | Brake = all off (§4.3), a distinct lateral-only colour, an audible alert whenever speed control ends and steering stays (fixes the sp silent-`pcmDisable` gap), and `Mads` off by default |
| Car-initiated speed drop | The stock ACC cancels itself (standstill timeout, fault) while steering continues | `warningSoft` alert (§4.5). `accFaulted` remains `IMMEDIATE_DISABLE` for both |
| DM gaps | Lateral-only not monitored. The car's hands-on nag is masked by the 0x1DA forwarding | Port the DM patch, test it, and keep `tooDistracted` blocking re-engage. Question 8 for a stricter policy |
| Heartbeat window | After `selfdrived` decides "lateral off", the panda still permits lateral for up to about 3 s | openpilot stops sending `LKACmdSts = 4` at once. The window is only defence-in-depth (same as sp and as upstream's `heartbeat_engaged`) |
| Mode-change edge cases | Switching op-long ↔ stock ACC, or a safety-mode re-init, while lateral-only | Re-init clears lateral (test 9). A new engage is needed |
| Upstream sync burden | Every commaai/sp sync touches `safety.h`, `lateral.h`, `declarations.h`, `selfdrived.py`, `controlsd.py`, `pandad.cc`, `panda.cc/.h`, `soundd.py`, `ui_state.py`, mici onroad files, `log.capnp` (enum tail), `params_keys.h`, `card.py`, DM `policy.py`, and the panda fork | Verbatim sp headers, one PATCHES.md entry per hunk, the MADS-disabled differential test as the first check after each sync |
| Panda fork maintenance | `commaai/panda` moves, and our fork must be rebased | 5-file diff. Rebase at each panda bump. The `HEALTH_PACKET_VERSION` hash makes a mismatch fail loudly |
| Quiet mode | A MADS alert gets muted | Alert sounds chosen outside the muted set (§7). Table-driven test |
| Lane change without BSD | A lane change in lateral-only toward an occupied lane | Same as engaged today (torque nudge needed, BSD not confirmed). No new exposure |

## 10. Rollback

1. **Immediate:** set `Mads = 0` (SSH: `echo -n 0 > /data/params/d/Mads`, or the param tool). From the next
   onroad start, `card` sets no MADS bits, the panda's `system_enabled` is false, and behaviour is identical to
   today (§8.1 test 11, §8.2 replay).
2. **Code:** revert the MADS commits (openpilot, opendbc, panda fork, and the `.gitmodules`/gitlinks). At the next
   start, `pandad.py` sees the signature change and reflashes the stock-pinned panda image automatically.
3. The car branch `mg-4-custom` is untouched throughout. Going back to it is the same reflash path.

## 11. Data needed before code

**v1 needs no new signals.** Every input it uses is already confirmed. It does need the empty-lot EPS gate (§8.4)
before road use, and that gate comes after approval.

For **v2** (main switch, lateral button, brake pause), add a section to [DRIVE-CAPTURE.md](../DRIVE-CAPTURE.md).
**Important:** do it with the **stock-ACC** configuration (`alpha long` off). op-long keeps the stock ACC in
standby and blanks the buttons to the camera, so the camera states never move (see the
[re note](../re/mads-acc-signals-73d49d6e.md)).

| Label | Action (3× each, about 3 s apart, say the label) | What we learn |
|---|---|---|
| `button <name> press/release` 🅿️ | Every steering-wheel key that is not decoded yet (any lane-assist / LKA / "star" / custom key, voice key, the cruise on/off key if there is one), car on, in P | A lateral-button candidate: a bit that toggles once per press, with no other change |
| `acc main on/off` 🅿️ and driving | If the MG4 has an ACC/MG Pilot on/off control (key or head-unit menu), switch it. Also note the cluster icon state (grey/white/green) | `AccSysSts` 0 vs 1, the 0x1DA bits 141–143, bit 246: which one is "main" |
| `acc engage / cancel / resume` (driving) | Engage stock ACC, cancel with SET, resume; once with the brake | `AccSysSts` values per state, and how 0x1DA follows |
| `acc standstill` (driving) | Stop behind a car with stock ACC, wait over 3 s, resume | Meaning of `AccSysSts` 4–7 (7 seen at standstill/brake) |
| `lka setting on/off` 🅿️ | Head unit: toggle Lane Keep Assist / ICA / TJA settings | Whether 0x1DA or a bus-1 frame carries the LKA setting (`invalidLkasSetting`) |
| `tja active` (driving) | Let the stock lane centring (MG Pilot ICA/TJA) engage and disengage | Confirms what 0x1DA byte 17 bits 5–7 mean (our `TjaSts` vs Lukas `AccSts`) |
| `hands-on warning` (driving, stock ACC + TJA, passenger notes) | Note when the cluster asks for hands on the wheel | `HandsOnWarnLvl` timing |
| `auto hold on/off`, `EPB on/off` 🅿️ | Already in the checklist | Silent-pause inputs (`brakeHoldActive`, `parkingBrake`) for v2 |

After approval, for the empty-lot test (§8.4), log the rlogs and note in the timeline:
`madsLatOnly start/end`, `acc standby`, `acc off`, and any cluster warning.

## 12. Effort

| Part | Effort |
|---|---|
| opendbc MADS core (verbatim headers + `safety.h`/`declarations.h`/`lateral.h`/`__init__.py` hunks) | S |
| opendbc test port (`mads_common.py`, libsafety hooks, `common.py`) + MG4 MADS classes + differential test | M |
| Panda fork: 5-file diff, build, signature/flash check | S |
| openpilot MADS module (state machine, events, helpers, card) hand-adapted without sp plumbing | M |
| Transport + pandad heartbeat/health + controlsd + soundd + DM | S–M |
| mici UI lateral-only status colours | S |
| openpilot tests + process replay | M |
| Bench + empty lot + road validation (owner time, data-gated) | M |
| **Total v1** | **L** (similar to SUNNYPILOT-MENU's estimate; the v1 scope removes the MG hook work) |
| v2 (main/button hooks in `mg_canfd.h`/`mg.h`, desync check, brake pause) | M, after the capture |

## 13. Open questions for the owner

These supersede PROGRESS.md questions 5 and 6.

1. **Scope:** (a) approve v1 as proposed: UEM, brake disengages, no MG4 safety-mode change (recommended);
   (b) wait for the stock-ACC drive capture and do v1+v2 together; (c) drop MADS.
2. **Brake:** (a) disengage steering (recommended for v1); (b) pause and resume on release; (c) steering stays on.
3. **Extra steering-off gesture** (besides brake/park): (a) none in v1 (recommended); (b) hold a cruise button,
   once the capture shows which is free; (c) an on-screen button.
4. **MADS state transport:** (a) `customReservedRawData0` + one-line `services.py` frequency patch (recommended);
   (b) sp-compatible `custom.capnp` structs.
5. **Panda firmware:** (a) fork `amolberg/panda` (`tuxpilot` branch, commaai pin + 5 files) and point
   `.gitmodules` at it (recommended); (b) no firmware change. That means no `engaged_mads` heartbeat and no lateral
   health byte, which loses the 3 s defence-in-depth and the mismatch detection. Not recommended.
6. **File layout:** (a) sp paths `opendbc/safety/sunnypilot/mads*.h` verbatim (recommended);
   (b) `opendbc/safety/tuxpilot/`.
7. **First car-test mode:** (a) op-long (the route already shows the EPS following with `ACC_CMD` standby);
   (b) stock ACC; (c) whichever you drive daily (recommended, so the test matches real use).
8. **DM in lateral-only:** (a) same as engaged, like sp (recommended); (b) stricter (for example the always-on
   policy whenever MADS is enabled).
9. **Settings on the comma four** (ties to PROGRESS Q7): (a) params over SSH for v1 (recommended);
   (b) a small mici toggle.
10. **Hands-on warning masking:** (a) keep today's behaviour (stock-ACC mode always masks it) (recommended for v1);
    (b) gate the `HandsOnWarnLvl` override on `latActive` like sp's Rivian `4dad7b09` (a separate TX change).
11. **Order vs the Lukas `20261203` sync:** (a) MADS v1 core first; it touches no MG file (recommended);
    (b) sync first, then MADS.
