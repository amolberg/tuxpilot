# MADS signal check on the public route (for proposal 0001)

Route: Lukas's public `73d49d6e14131585/00000122--524c127afa`, all 27 rlogs (cached in
`/root/projects/tuxpilot-wt/cache/logs/`). The route was driven with **openpilot longitudinal**
(`carParams.pcmCruise = False`, `openpilotLongitudinalControl = True`). The stock ACC was kept in standby and its
buttons were blocked, so this route says nothing about how the camera signals behave in stock-ACC mode.

Method: one pass over the rlogs with `tuxpilot.tools.canlog._iter_events`. It holds the last value of each signal
and samples it at each CAN event (column 1) or `carState` event (columns 2 and 3). Bit numbers follow the DBC
convention (`byte.bit`, bit 0 = LSB). The scripts were throwaway and were deleted with the scratch directory. The
logic is in the tables.

## 1. Camera-side ACC state (bus 2)

| Signal | Decoding | Values seen over the whole route |
|---|---|---|
| `ACC_CMD.AccSysSts` (0x16E) | `data[5] >> 5` | **1** (121 502 samples), **7** (37 811), 2 (162), 3 (46). **Never 0** |
| 0x1DA byte 17 bits 5–7 (ours: `LKA_STATE.TjaSts`, Lukas `20261203`: `ACC_STATE.AccSts`) | `data[17] >> 5` | **always 0** |
| 0x1DA bit 246 (Lukas `20261203`: `ACC_STATE.AccMainOn`) | `(data[30] >> 6) & 1` | **always 0** |

- `AccSysSts` 2/3 appear only at 6.3–8.4 s after start. At that point the relay probably still passed the stock
  frames through. After that it toggles between 1 and 7.
- `AccSysSts = 7` against `carState` (100 Hz samples): 25 960 at standstill with openpilot disengaged, 3 980 with
  the brake pressed, 6 204 while moving with openpilot engaged. It looks like an "unavailable / inhibited" state
  (standstill, brake), but that is **unverified**.
- `AccMainOn` stays 0 the whole time, while `AccSysSts` says standby and openpilot is engaged. On this route it
  therefore **does not** follow "ACC available". Lukas's `20261203` declares it in `mg4.dbc` but neither
  `carstate.py` nor `safety/modes/mg.h` reads it. Its meaning is **unverified**.

## 2. Does the EPS follow `LKA_CMD` while `ACC_CMD` says standby?

openpilot sends `ACC_CMD` with `AccSysSts = 1` (standby) during gas override, and lateral stays active. This is
the closest the route gets to "lateral-only with ACC not active". Below is the angle tracking error,
`|carState.steeringAngleDeg − carOutput.actuatorsOutput.steeringAngleDeg|`. It only counts samples with
`latActive`, `vEgo > 5 m/s` and no `steeringPressed`, and they are grouped by the `AccSysSts` openpilot sent
(from `sendcan`):

| `ACC_CMD.AccSysSts` sent | gas | samples | median | p90 | p99 |
|---|---|---|---|---|---|
| 2 (active) | no | 80 308 | 0.24° | 0.91° | 3.40° |
| 1 (standby) | yes | 856 | 0.21° | 0.59° | 1.32° |
| 1 (standby) | no | 19 | 0.19° | 0.58° | 0.94° |

The tracking error is the same with `ACC_CMD` in standby. This is **weak evidence** that the MG4 EPS keeps
following `LKA_CMD` when the ACC command is not active: it covers only about 8.6 s, mostly short gas overrides,
and the EPS response itself (`steeringTorqueEps`) is not decoded. It does **not** cover "ACC main off"
(`AccSysSts = 0`), which never occurs on this route. The empty-lot test in proposal 0001 §9 is still required.
