# 0001 MADS v1 for the MG4: review sheet

This sheet is for a line-by-line human review of the MADS v1 implementation. It covers [proposal 0001](0001-mads-mg4.md),
approved with all recommended defaults: UEM, brake disengages, no MG4 safety-mode change, `customReservedRawData0`,
a panda fork, sunnypilot paths, and params over SSH.

**Status: review branches only. Nothing goes to the car.** `Mads` is off by default. With it off, the panda safety and
openpilot behave exactly as before. The MADS-off proof below shows how this was checked.

## Branch heads

| Repo | Branch | Head | Base (`tuxpilot`) |
|---|---|---|---|
| `amolberg/opendbc` | `tuxpilot-mads` | `0f6c68b2` (worker head `53a14a21` + the lead's codespell commit, see below) | `5ab73f11` |
| `amolberg/panda` | `tuxpilot-mads` | `98c6483` (worker head `baf82978` + the lead's licence commit, see below) | `2ac5253d` (commaai pin) |
| `amolberg/tuxpilot` | `tuxpilot-mads` | the branch head: the two gitlink commits after this sheet pin the opendbc and panda heads above | `7493b9fc1` |

Push order: opendbc and panda first, then openpilot. The openpilot gitlinks point at the two heads above.

## How to enable (after a review, on the bench only)

```bash
echo -n 1 > /data/params/d/Mads     # read once per onroad start; rm or echo -n 0 to turn off
```

`MadsSteeringMode` and `MadsUnifiedEngagementMode` are registered, but the MG4 v1 forces them to 2 (disengage on
brake) and 1 (UEM). `MadsMainCruiseAllowed` is not registered.

## Safety and firmware: every hunk

Line numbers refer to the files on the `tuxpilot-mads` heads.

### opendbc `opendbc/safety/sunnypilot/mads_declarations.h` (new, verbatim from sunnypilot opendbc `4cae2ae0`)

| Lines | What it does |
|---|---|
| 1-6 | sunnypilot copyright header (licence: `sunnypilot/LICENSE.md` next to it) |
| 14-18 | `ButtonState`: the MADS button is unavailable (-1), not pressed (0) or pressed (1). The MG4 v1 is always unavailable |
| 20-24 | `EdgeTransition`: no change, rising, falling |
| 26-35 | `DisengageReason` bits: brake, lag, button, ACC main off, main desync, heartbeat mismatch, steering disengage |
| 41-43 | Alternative-experience bits: 1024 enables MADS, 2048 drops lateral on a brake press, 4096 pauses lateral while braking |
| 45 | `MISMATCH_DEFAULT_THRESHOLD`, unused by the MG4 |
| 51-54 | `DisengageState`: the reason that ended lateral, and every reason seen since |
| 56-66 | Edge-tracking structs for the button and for on/off inputs |
| 68-83 | `MADSState`: moving, button, ACC main, `controls_allowed` and braking edges, disengage reasons, the three mode flags, and "lateral requested" |
| 89-103 | `extern` prototypes. They make the `inline` definitions in `mads.h` real functions (MISRA 8.10) |

### opendbc `opendbc/safety/sunnypilot/mads.h` (new, verbatim from sunnypilot opendbc `4cae2ae0`)

| Lines | What it does |
|---|---|
| 1-6 | sunnypilot copyright header |
| 16-28 | `m_get_edge_transition`: compares now vs before and returns rising, falling or no change |
| 30-51 | `m_mads_state_init`: clears every MADS edge, reason and flag, and sets `controls_allowed_lateral = false`. The `= NULL` on two bools is a verbatim sunnypilot quirk that stores false |
| 53-58 | `m_update_button_state`: tracks button edges only if the button is available. Never on the MG4 v1 |
| 60-63 | `m_update_binary_state`: computes this frame's edge and remembers the value |
| 71 | `allowed = true`: start of the per-frame decision |
| 74-79 | A rising edge of ACC main, the button or `controls_allowed` **requests** lateral and resets the MADS heartbeat-mismatch count. MG4 v1: only `controls_allowed`, since the other two never change |
| 82-85 | ACC main falling edge: drop lateral, no grant this frame. Never on the MG4 v1 |
| 87-90 | Steering-disengage rising edge: drop lateral. Never on the MG4 |
| 92-95 | Disengage mode (2048) and a brake **rising edge**: drop lateral (reason brake), no grant this frame. **This is the MG4 v1 brake rule** |
| 98-112 | Pause mode (4096, not used by the MG4 v1): a brake rising edge drops lateral. Release re-requests it if the brake was the only reason. While braking, no grant |
| 116-121 | **The only place lateral is granted.** It needs a pending request, nothing blocking this frame, lateral not already on, and `system_enabled` (bit 1024). Without bit 1024 `controls_allowed_lateral` can never become true |
| 124-133 | `mads_heartbeat_engaged_check` (1 Hz): if lateral is on but openpilot's heartbeat says MADS is off, count. The third miss in a row drops lateral. A match resets the count |
| 139-146 | `mads_set_alternative_experience`: reads bits 1024/2048/4096 into the MADS flags |
| 148-153 | `mads_set_system_state`: resets the MADS state (lateral off), then stores the three flags |
| 155-164 | `mads_exit_controls`: records the reason. If lateral was on, turns it off and clears the request |
| 166-181 | `mads_state_update`, once per RX frame: takes the inputs (moving, ACC main, `controls_allowed`, braking, steering disengage), updates the edges, runs the decision |

### opendbc `opendbc/safety/declarations.h`

| Lines | What it does |
|---|---|
| 8 | Includes the MADS types |
| 257-259 | Prototypes for the two new entry points: set the MADS flags from the alternative experience, and set `heartbeat_engaged_mads` |
| 355-360 | Five new fields at the **end** of `SafetyState`: button state, `m_mads_state`, `controls_allowed_lateral`, `heartbeat_engaged_mads`, its mismatch count. Being last keeps every earlier field at the same offset, which the MADS-off proof relies on |

### opendbc `opendbc/safety/safety.h`

| Lines | What it does |
|---|---|
| 200 | After the generic gas/brake checks of every RX frame, feeds the MADS state machine: moving, `acc_main_on`, `controls_allowed`, brake or regen, steering disengage. The update happens whether or not the frame is valid, as in sunnypilot |
| 290 | 1 Hz tick: an RX check that lags or is invalid (bad checksum or counter) now also drops lateral, right after `exit_controls()` |
| 307-308 | 1 Hz heartbeat check: also runs the MADS heartbeat check |
| 378-381 | On a safety-mode change, remembers the three MADS flags first. pandad sets the alternative experience before the mode |
| 387-388 | The reset state keeps `heartbeat_engaged_mads` (like `heartbeat_engaged`) and sets the button to unavailable |
| 391 | Puts the remembered flags back. This also clears lateral, so a mode change always drops lateral |
| 466-472 | `safety_mads_alternative_experience()`: applies the bits to both safety copies (B, then A) |
| 474-477 | `safety_heartbeat_mads()`: writes the heartbeat value into both copies |

Not ported from sunnypilot's `safety.h`: `safety_param_sp`, the gas interceptor, and `ignore_frequency_check`.

### opendbc `opendbc/safety/lateral.h` (identical to sunnypilot's `lateral.h` at `4cae2ae0`)

| Lines | What it does |
|---|---|
| 5 | Includes `mads.h` |
| 78 | Torque checks: the limits are enforced when `controls_allowed` **or** `controls_allowed_lateral` |
| 113 | Torque: a non-zero torque request without either permission is a violation |
| 155 | Torque: without either permission, the rate-limit history is reset |
| 225 | Angle (common): steering enabled without either permission is a violation. **The MG4 path** |
| 229 | Angle (common): without either permission, the last desired angle follows the measured angle. **The MG4 path** |
| 240 | Angle: the rate limits are checked when steering is enabled with either permission. **The MG4 path** |
| 272 | Curvature: limits checked with either permission |
| 342, 347 | Curvature: the steer-power wind-down and the "no curvature without permission" rules use either permission |
| 384 | Angle with vehicle model (Tesla, BYD): limits checked with either permission |

The limits do not change. The test file `test_mads.py` re-runs the steering tests of one mode per function with the
permission coming from `controls_allowed_lateral` and gets the same results.

### opendbc `opendbc/safety/__init__.py`

| Lines | What it does |
|---|---|
| 10-14 | `ALTERNATIVE_EXPERIENCE.ENABLE_MADS = 1024`, `MADS_DISENGAGE_LATERAL_ON_BRAKE = 2048`, `MADS_PAUSE_LATERAL_ON_BRAKE = 4096` for openpilot |

### opendbc tests under `opendbc/safety/tests/` (test code, not on the car)

| File:lines | What it does |
|---|---|
| `misra/main.c:23-24` | References the two new entry points, so MISRA 8.7 does not ask for internal linkage |
| `common.py` `_rx_invalid` | An invalid frame may change the RX status and, now, the MADS edge bytes. Nothing else |
| `libsafety/libsafety_py.py:60-61, 75-76` | Declares the MADS types to cffi. Packed enums are one byte |
| `libsafety/safety.c` | `SAFETY_RUN` (both copies, B first), the MADS getters/setters, MADS reset in `init_tests()` (MADS starts disabled in every test) |
| `mads_common.py` | sunnypilot's `MadsSafetyTestBase`, verbatim |
| `test_mg_canfd.py` (end) | `MgCanfdMadsSafetyTestBase` + `TestMgCanfdStockMadsSafety` + `TestMgCanfdLongitudinalMadsSafety`: proposal section 8.1 cases 1-9 through real MG4 frames |
| `test_mads.py` | Case 10 (limits unchanged with the lateral permission, on MG4 stock/op-long, Tesla, Hyundai, Toyota torque/LTA, VW MEB, Ford) and case 11 (`TestMadsOffDifferential`) |

**No change** to any safety mode (`modes/*.h`, including `mg_canfd.h`) or to `longitudinal.h`.

### panda `board/health.h`

| Lines | What it does |
|---|---|
| 36 | `uint8_t controls_allowed_sp_pkt` appended to the health packet. This changes `HEALTH_PACKET_VERSION` (a hash of this file), so the host library and the firmware must match. pandad reflashes on a mismatch |

### panda `board/main_comms.h`

| Lines | What it does |
|---|---|
| 60-61 | Health byte: bit0 = lateral **or** full control allowed, bit1 = full control allowed |
| 263 | `0xdf` (alternative experience, only accepted outside a car safety mode): also applies the MADS bits |
| 304-310 | `0xee` (MPU self-test): param1 = 1 flips `controls_allowed_lateral` from outside the safety code, to prove the MPU guard trips. Any other value flips `controls_allowed` as before |
| 398 | `0xf3` (heartbeat): param2 is `engaged_mads`. Stock openpilot always sent 0 there |

### panda `board/main.c`

| Lines | What it does |
|---|---|
| 128 | Power loss (< 6 V) while engaged **or MADS-engaged**: start the siren early |
| 206 | Heartbeat lost while engaged **or MADS-engaged**: siren |
| 218 | Heartbeat lost: clear `heartbeat_engaged_mads` too, so the next check drops lateral. The safety also goes SILENT, as before |

### panda `board/stm32h7/llmpu.h`

| Lines | What it does |
|---|---|
| 13 | Comment: the guard covers `controls_allowed_lateral` too |
| 18 | A copy of `controls_allowed_lateral` taken when the safety region closes |
| 53-56 | On the next open: if `controls_allowed_lateral` changed while the region was closed, record it as an MPU violation |
| 68, 82 | Refresh the copy when the region closes and at MPU init |

### panda `python/__init__.py` (host library, used by openpilot's pandad.py and tools)

| Lines | What it does |
|---|---|
| 561-562 | `health()` decodes the new byte into `controls_allowed_lateral` / `controls_allowed_longitudinal` |
| 692-693 | `inject_mpu_fault(lateral=False)`: sends 0xee with param1 = lateral |
| 792-793 | `send_heartbeat(engaged=True, engaged_mads=False)`: param2 = `engaged_mads` |

### openpilot `openpilot/selfdrive/pandad/` (C++)

| File:lines | What it does |
|---|---|
| `panda.h:74` | `send_heartbeat(engaged, engaged_mads)` |
| `panda.cc:118-119` | Sends `engaged_mads` as 0xf3 param2 |
| `pandad.cc:26-35` | `process_mads_heartbeat()`: true only if the MADS state on `customReservedRawData0` is alive (within 0.1 s), valid, a known version-1 payload, and has "available" and "enabled" set (paused counts as enabled). Otherwise false, which is what stock pandad sends |
| `pandad.cc:135-137` | Copies the health byte into the reserved `PandaState.controlsAllowedRESERVED1` (lateral or full) and `RESERVED2` (full). `log.capnp` is unchanged |
| `pandad.cc:261, 268` | `engaged_mads` goes through `process_panda_state()` into the heartbeat |
| `pandad.cc:361, 365, 381, 385` | The main loop subscribes to the MADS state and computes `engaged_mads` at 10 Hz next to `engaged` |

The exit path ("close the relay if onroad and not engaged") is unchanged, as in sunnypilot.

## Tests (commands and results)

All runs are on this machine, offline except git and package indexes.

**opendbc** (`/root/projects/tuxpilot-wt/mads-opendbc`, venv from `uv sync --all-extras --all-groups`, `PYTHONPATH=$PWD`):

| Command | Result |
|---|---|
| `ruff check .` | `All checks passed!` |
| `ty check` | `All checks passed!` |
| `python -m unittest discover -s opendbc/safety/tests -p 'test_*.py'` | `Ran 4349 tests` / `OK (skipped=442)`. The base had 4084 tests, all still pass |
| `python -m unittest opendbc.safety.tests.test_mg_canfd opendbc.safety.tests.test_mads` | `Ran 367 tests` / `OK (skipped=40)`. Skips: the main/button cases (no such MG4 input in v1), the regen and RT tests the base already skips |
| `python -m unittest opendbc.safety.tests.test_release_build` | `Ran 2 tests` / `OK` |
| `opendbc/safety/tests/misra/test_misra.sh` | `Success!` (cppcheck 2.21 MISRA, `mads.h` included). A violation planted in `mads.h` is reported (misra-c2012-14.4) |
| `python -m unittest opendbc/safety/tests/misra/test_mutation.py` | `Ran 1 test` / `OK` |
| `python opendbc/safety/tests/mutation.py -j 8` | `total: 2026, killed: 2026, survived: 0, uncovered: 0` (33 mutants in `mads.h`, 125 in `lateral.h`, 115 in `safety.h`) |
| `opendbc/safety/tests/test.sh` (coverage gate) | Tests OK. Branch coverage: `lateral.h 100%`, `sunnypilot/mads.h 100%`. The gate fails only on `modes/mg_canfd.h:91` (99%), which fails the same way on the `tuxpilot` base (pre-existing, not MADS) |
| `codespell` (lefthook) | 5 hits, all "Wen" (the sunnypilot copyright holder's name) in the two verbatim headers and `LICENSE.md`. The base has 0. sunnypilot ignores the word with a `.codespellignore` file. Fix: add `wen` to `ignore-words-list` in `pyproject.toml` (outside this scope; for the lead) |

Hand-mutation checks (each reverted): removing the `system_enabled` gate, letting angle checks ignore the lateral
permission, removing the brake disengage, the lag exit, the heartbeat check, or keeping `heartbeat_engaged_mads`
across a mode change. Each one makes MG4 MADS tests fail.

**panda** (`/root/projects/tuxpilot-wt/mads-panda`, `PYTHONPATH=<mads-opendbc>:<dir with panda symlink>`):

| Command | Result |
|---|---|
| `scons -j8` (pip `comma-deps-gcc-arm-none-eabi`) | Firmware, bootstub and body build for the H7 against `mads-opendbc`. `panda_h7.bin.signed` is signed with the debug cert, `text 71192 data 3080 bss 433289` |
| `ruff check .` | `All checks passed!` |
| `python -W error -m unittest discover -s tests` | `Ran 64 tests`, 48 skipped (HITL, need hardware), 1 failure: `misra.test_mutation_0` |
| `tests/misra/test_misra.sh` | Fails on MISRA 8.7 in opendbc's `ignition.h`. **Pre-existing:** the same failure with the `tuxpilot` panda and the `tuxpilot` opendbc. sunnypilot suppresses it (`misra-c2012-8.7:*/ignition.h`). With that one suppression added temporarily: `Success!` for both base and MADS, so the MADS hunks add no MISRA violation |
| `tests/usbprotocol/test_mads_host_api.py` | `OK` (4 tests): health byte decode, `HEALTH_STRUCT` = the compiler's `sizeof(health_t)`, heartbeat param2, MPU-fault param1 |

**openpilot** (`/root/projects/tuxpilot-wt/mads-op`, `PYTHONPATH=$PWD:<mads-opendbc>`). Scratch-only builds: `libparams_c.so`
(params_c + params + swaglog + util with json11) and the capnp C++ headers. No SCons build:

| Command | Result |
|---|---|
| `python -m pytest tuxpilot` | `270 passed, 4 skipped`. The M7 baseline was `140 passed, 2 skipped`. The 2 new skips are the route replay without `MADS_DIFF_ROUTE` |
| `MADS_DIFF_ROUTE=<route dir> python -m pytest -s tuxpilot/selfdrive/tests/test_mads_replay.py` | `2 passed` (27 rlogs, 163 s). The numbers are under the proof below |
| `python -m pytest openpilot/selfdrive/monitoring/test_monitoring.py openpilot/selfdrive/selfdrived/tests/` | `32 passed` (upstream DM, alerts, alert manager and state machine tests, with the new events) |
| `g++ -std=c++1z -fsyntax-only -Wunused -Werror -Wshadow=local` (openpilot's CCFLAGS) on `pandad.cc`, `panda.cc` | Clean against the new panda `health.h` and the generated cereal headers. With `-Wall -Wextra -Wshadow`, the MADS lines add no warning |
| `ruff check` on the changed files | `All checks passed!` |

openpilot MADS tests:
- `tuxpilot/sunnypilot/mads/tests/`: transport encode/decode, the freshness check and the 100 Hz service; the ported
  state machine and steering-mode tests; card's bits.
- `tuxpilot/selfdrive/tests/test_mads_dm.py`: the DM cases, DM escalation in lateral-only, and the DM differential.
- `tuxpilot/sunnypilot/selfdrive/ui/tests/test_mads_ui.py`: the UI status and soundd's timeout alarm.
- `tuxpilot/selfdrive/tests/test_tuxpilot_events.py`: event ordinals and alerts, including the quiet-mode check.
- `test_controlsd_hook`: latActive with the MADS base, blinker pause still after it.

## MADS-off proof

**Panda safety (opendbc `test_mads.py::TestMadsOffDifferential`).** The test builds libsafety twice:

- from the pre-MADS commit (`git archive 5ab73f11 opendbc/safety`);
- from this tree.

It loads both libraries into one process and checks that a write to one is not seen by the other. Both get the same
input, set up as pandad does it (alternative experience first, then the mode). After every input it compares:

- every RX valid, TX allowed and forward decision;
- `safety_redundancy_fault`;
- **every byte of both safety copies that existed before MADS**. MADS only appends fields to `SafetyState`, so this
  is the full old state.

`controls_allowed_lateral` must stay false throughout. The inputs:

- Random: seeded MG4 sequences, stock ACC and op-long, with alternative experiences without the enable bit (0, 8, 16,
  2048, 4096, 2048|4096, 16|2048). They cover speed, brake, gas, angle, every stock ACC state, the cruise buttons, the
  four TX messages, corrupted frames, wrong buses, ticks and heartbeats. Result: **57,333 inputs, 20,284 with controls
  allowed, 0 differences.**
- Route: all CAN of the 27 public-route rlogs, both configs. Result: **5,370,836 RX frames per config, 0 differences**
  (op-long engaged in 104,373 events). This route's rlogs carry no `sendcan`, so TX comes from the random part only.
- The test catches real changes: it fails when the `system_enabled` gate is removed, when the MADS update touches a
  stock field, or when a lateral decision changes.

**openpilot (`test_mads_replay.py::test_mads_off_identical`, `test_mads_dm.py::test_mads_off_identical_to_base`).**

- The pre-MADS `selfdrived.py` and `controlsd.py` (git `7493b9fc1`) and the current ones run as two selfdrived ->
  controlsd chains. Both get the same 27 rlogs, with CarParams as card makes them with `Mads = 0`. card's
  `set_alternative_experience` is called and must leave 0.
- Result: **158,796 selfdriveState, carControl and controlsState messages and 2,163 onroadEvents messages identical**
  (logMonoTime aside), with 104,163 engaged frames and 102,581 `latActive` frames. **No MADS state is published.**
- The DM policy: pre-MADS vs current over 8,000 random steps (always-on off and on), `driverMonitoringState` identical.
- By construction: with `Mads = 0`, card sets no bit. selfdrived's MADS module returns at once and publishes nothing.
  controlsd, pandad, dmonitoringd, soundd and the UI all read "MADS off" from a missing message. pandad then sends
  heartbeat param2 = 0, as before. The firmware's lateral fields are never set without bit 1024.

**MADS on, same route (`test_mads_on_smoke`, Mads = 1, a small panda model for the lateral bit):**

- 8 speed-control ends. 6 kept steering on, each with "Steering still on / Control your speed"
  (`manualLongitudinalRequired`, after the op-long SET cancel). 2 ended both, by brake (`lkasDisable`, stock disengage
  sound).
- 8,778 lateral-only frames, all with `latActive`, none with `longActive`.
- 0 lateral mismatches.

## Deviations from the proposal

None changes the approved behaviour. Small ones, with the reason:

1. **opendbc `opendbc/safety/sunnypilot/LICENSE.md`** (not in section 5.1). It is sunnypilot's custom licence: the
   verbatim headers point at it, and opendbc's root licence is comma's MIT.
2. **opendbc `tests/test_mads.py`**. It is where section 8.1 cases 10 and 11 live. The lateral-permission re-runs on
   other brands keep `lateral.h`/`mads.h` at 100% branch coverage without mixing MADS into every brand.
3. **MG4 MADS class bases**: `TestMgCanfdStockMadsSafety(MgCanfdMadsSafetyTestBase, TestMgCanfdStockSafety)`, with
   the shared base deriving from `MadsSafetyTestBase`. In the order the proposal wrote, sunnypilot's `setUp` never runs
   (`SafetyTestBase.setUp` does not chain), and `ty` cannot type a mixin.
4. **panda `tests/usbprotocol/test_mads_host_api.py`** (allowed: "plus their tests").
5. **card**: the hook sits after the `CP.passive` block, a few lines below "line 112", so passive configs never get
   the bits.
6. **selfdrived** takes MADS on/off and the brake mode from `CP.alternativeExperience`, the bits the panda got, not
   from params. MG4 forcing (UEM, disengage) is done by reading, not by writing params as sunnypilot does.
7. **Events vs sunnypilot**:
   - `pcmEnable`/`buttonEnable` are not removed when UEM blocks them, so re-engaging speed keeps the stock engage sound.
   - `pcmDisable`/`buttonCancel`/`pedalPressed` are removed only while MADS is enabled, so the stock alerts play
     otherwise.
   - A user or immediate disable wins over a silent pause, so the brake always turns steering off, as in the panda.
   - A gas disengage (DisengageOnAccelerator) also counts as a driver cancel (`prompt`).
   - The two "steering still on" alerts are `Priority.MID`.
8. **DM**: the gas still counts as driver engagement when **fully disengaged** (sunnypilot: no). Otherwise `Mads = 0`
   would not be stock.
9. **mici UI**: besides sunnypilot's hunks, `long_indicator.py` and the set speed in `hud_renderer.py` show
   lateral-only like disengaged, so speed control never looks on while it is off. The lateral-only colour is
   sunnypilot's cyan, on the confidence ball.
10. **Stock-ACC MG4**: it publishes no button events, so a driver's SET cancel in stock-ACC mode plays `warningSoft`
    (`cruiseDroppedLateralOn`), not `prompt`. The text is the same. The proposal expected this.
11. **Tests not run as written**:
    - openpilot's `process_replay`/`compare_logs` needs a full build. It is replaced by the selfdrived -> controlsd
      replay harness above, on the same route.
    - The optional HITL `test_6_safety.py` MADS cases need a panda, so they were not ported.

## Findings for the reviewer (not deviations)

- **A bad checksum drops lateral only at the next 1 Hz tick (up to about 1 s)**, while it drops `controls_allowed` at
  once. This is sunnypilot's design and matches proposal invariant 3. `test_bad_checksum_clears_lateral` pins it.
- **Engaging at a standstill with the brake held grants lateral** in disengage mode: there is no brake edge. On the
  openpilot side `pedalPressed` blocks engaging only while moving. Moving with the brake held gives no lateral (same
  frame exit). `test_engage_with_brake_held` covers both.
- The panda fork carries sunnypilot hunks under their custom licence. **Lead decision:** `LICENSE.sunnypilot.md`
  was added in panda `98c6483` (a new file, no code). The licence requires its notice on redistribution, and this
  is the only file outside the proposal's panda list.
- The panda fork's own `pyproject.toml` still pins commaai opendbc, so the panda repo alone (its CI) cannot build it.
  It builds inside openpilot against `opendbc_repo`. The proposal did not take sunnypilot's URL change.

## Lead additions after the worker (no behaviour change)

| Repo | Commit | What |
|---|---|---|
| opendbc | `0f6c68b2` | `pyproject.toml` codespell: add `wen` to `ignore-words-list`. The verbatim sunnypilot headers name the copyright holder "Haibin Wen", which codespell flagged. It is a tooling config line, not code |
| panda | `98c6483` | `LICENSE.sunnypilot.md`: a copy of sunnypilot's licence for the MADS hunks (licence compliance) |
| openpilot | (after this sheet) | gitlinks moved to opendbc `0f6c68b2` and panda `98c6483` |

Pre-existing gates that are red on `tuxpilot` too (not caused by MADS, left for a separate fix): the opendbc 100 %
coverage gate at `mg_canfd.h:91` (Lukas's code), and panda MISRA rule 8.7 in opendbc's `ignition.h`. sunnypilot
suppresses that rule.

## What only the car can prove

- **The EPS accepts `LKA_CMD` (`LKACmdSts = 4`) in lateral-only**:
  - op-long, with the stock ACC kept in standby (the route gives weak evidence);
  - stock ACC with the ACC cancelled or "off" (`AccSysSts` 0/1/7). Fully **unverified**.
  - Watch for EPS/LKA faults: `steerFaultTemporary` is not decoded on the MG4.
- **Hands-on warning in op-long lateral-only.** op-long does not forward or modify `LKA_STATE`, so the stock camera
  may nag or fault.
- **Brake-disengage feel**, and the stock disengage sound in lateral-only.
- **Alert audibility**: `prompt` after a SET cancel, `warningSoft` after a stock-ACC drop, with Quiet mode on and off.
- **The real panda**:
  - the debug-signed image flashes, with a `HEALTH_PACKET_VERSION` change and a reflash by `pandad.py`;
  - `controlsAllowedRESERVED1/2` follow engage, SET cancel and brake;
  - killing `selfdrived` drops lateral within about 3 s (heartbeat mismatch);
  - killing `pandad` loses the heartbeat: SILENT and the siren while MADS-engaged;
  - power loss raises the siren;
  - the 0xee lateral MPU self-test trips.
- **Timing on the device**: the MADS state is sent right before `selfdriveState`, so controlsd always uses the same
  frame. Check that latActive never lags the panda by a frame at a brake (a blocked TX would show in
  `safety_tx_blocked`).
- **DM escalation in lateral-only** on the device, and the `tooDistracted` lockout blocking re-engage.
- **UI on the comma four**: the cyan lateral-only ball, the dimmed speed icons, and the "paused" (override) look in P
  or with a door open.
- **Silent pause/resume** with door, seatbelt, P/R, brake hold and park brake, at a standstill.
- The alternative-experience bits and `Mads` across an ignition cycle. `Mads = 0` must give no MADS bits.
