# TuxPilot CAN reverse-engineering toolkit

Small offline tools to find unknown signals in MG4 CAN FD logs (rlogs from openpilot). They need no SCons build:
just a small Python env, openpilot's `tools/lib` + `cereal` from this repo, and an `opendbc` checkout for the capnp
schema and the DBC.

| tool | what it does |
|---|---|
| `canlog.py` | loads rlogs/qlogs (local files, directories or route ids) into per-(bus, address) arrays + carState ground truth, with an `.npz` cache |
| `can_inventory.py` | per bus/address: count, rate, lengths, DBC name and signals, changing bits, counter/checksum bits, rarely changing bits |
| `can_correlate.py` | ranks bits (and optionally byte/nibble values) against an event timeline or a carState field |
| `timeline.py` | the timeline file parser |

## Setup

From the repo root (`/root/projects/tuxpilot-wt/re-toolkit` or any checkout):

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python pycapnp zstandard numpy tqdm requests pytest
export OPENDBC_REPO=/root/projects/tuxpilot/opendbc_repo   # any opendbc checkout with the MG4 port (read only)
export TUXPILOT_CACHE=/root/projects/tuxpilot-wt/cache     # downloads + .npz cache (default ~/.cache/tuxpilot)
source .venv/bin/activate
```

`OPENDBC_REPO` isn't needed when `opendbc_repo/` (the submodule) is checked out or `opendbc` is already importable.
Run the tools as modules from the repo root (`python -m tuxpilot.tools.<tool>`).

Tests (offline, they build a synthetic rlog in a temp dir):

```bash
python -m pytest tuxpilot/tools/tests            # or: python -m unittest discover -s tuxpilot/tools/tests -t .
```

## Logs

Every tool takes one or more log specs:

- a local `rlog.zst` / `rlog.bz2` / `rlog` file, or a directory (all `*rlog*`/`*qlog*` files below it, in segment order)
- a public route id: `dongle/route`, `dongle|route`, plus an optional segment selection and `/q` for qlogs:
  `73d49d6e14131585/00000122--524c127afa/0:3` (python slice), `.../5`, `.../1,4-6` (inclusive range), `.../3/q`.
  Files are downloaded from comma's API into `$TUXPILOT_CACHE/logs/` and reused.

Segments are concatenated; **t = 0 is the first CAN message of everything loaded** (so with `/5` alone, t = 0 is the
start of segment 5). qlogs carry hardly any CAN (≈150 frames per segment), so use rlogs for RE. qlogs are only good
for a quick look at carState.

Use the frames from openpilot's panda: `src` 0/1/2 are the received buses (MG4: 0 = car side of the camera harness,
2 = camera side, 1 = the extra body/chassis bus). TX echoes (`src` ≥ 128) are skipped unless `--include-tx` is given.
For the first seconds after startup the harness relay passes everything through, so the panda sees the same frames on
bus 0 and bus 2.

Bit numbering is the DBC one everywhere: `byte.bit`, bit 0 = LSB, index = byte*8 + bit (= the start bit of a 1-bit
DBC signal).

```bash
python -m tuxpilot.tools.canlog 73d49d6e14131585/00000122--524c127afa/0:3     # summary: buses, frames, wall clock
```

## can_inventory

```bash
R=73d49d6e14131585/00000122--524c127afa
python -m tuxpilot.tools.can_inventory $R/0:3                                    # Markdown to stdout
python -m tuxpilot.tools.can_inventory $R --bus 0,2 --min-rate 1 --no-diag --annotate --out /tmp/inv/route
```

`--out PREFIX` writes `PREFIX.md`, `PREFIX.csv` (per address), `PREFIX_bits.csv` (per changing bit) and
`PREFIX_rare.csv` (rare bit groups with their change times). Options:

- `--bus 0,2`, `--min-rate HZ`, `--no-diag` (skip 0x7xx / 0x18DAxxxx diagnostics), `--include-tx`
- `--dbc mg_canfd` (opendbc name or a `.dbc` path, `none` to disable), `--dbc-buses 0,2` (buses the DBC describes)
- `--rare-max 20`, `--rare-max-ratio 0.02`: a bit is "rare" if it changed 1..20 times and in ≤ 2 % of its frames
- `--annotate`: match every rare bit against carState ground truths (blinkers, doors, seatbelt, brake, gas, gears,
  standstill, speed) and split the rare list into *unexplained candidates* and *explained by carState*
- `--no-bitmaps`: leave out the per-address bitmaps (`.` constant, `r` rare, `x` changes, `#` noisy,
  `C` counter, `K` checksum; bytes MSB first)

Counters are 4-bit nibbles (or whole bytes) that mostly step by +1; the MG4's 0..14 counters with repeats/skips are
covered. A checksum byte changes in ≥ 90 % of frames of a message that has a counter. DBC signals named
`*COUNTER*`/`*CHECKSUM*` are flagged as well.

## can_correlate

```bash
# self-check against openpilot's own carState (should find TURN_SIGNALS.TurnIndLeft, 0x0C0 16.7)
python -m tuxpilot.tools.can_correlate $R --from-carstate leftBlinker --envelope 1.0 --expect 0:0xC0:16.7

# your notes
python -m tuxpilot.tools.can_correlate $R/10:20 --timeline notes.csv --tz Europe/Berlin --clock-offset 2 \
  --envelope 1.0 --fields --top 15 --out /tmp/bsd
```

For each label a 0/1 indicator goes on a common grid (`--dt 0.05` s). Every bit is sampled onto it (sample-and-hold)
and scored with the **Matthews correlation coefficient**, which stays meaningful when the event covers 1 % of the
drive. The indicator is shifted by every lag within `--max-lag 2` s and the best |MCC| wins. A positive lag means the
bit follows your note, a negative MCC means an active-low bit. Counter/checksum bits are excluded. Bits with an
identical grid series (the same signal on two buses or at two PDU positions) are merged into one row ("also at").

- `--envelope 1.0`: also score "this bit changed within the last 1 s". Blinking lamps and flashing warnings then
  score like a steady state. Use it for anything that might blink.
- `--fields`: also score `byte == value` and `nibble == value` for bytes/nibbles with 3..16 values (enums).
- `--from-carstate EXPR` (repeatable): `field`, `field=value` (enum names work: `gearShifter=reverse`), `field>x`,
  `field<x`. Fields: vEgo, leftBlinker, rightBlinker, leftBlindspot, rightBlindspot, doorOpen, seatbeltUnlatched,
  brakePressed, gasPressed, gearShifter, cruiseState.enabled, steeringAngleDeg.
- `--expect [LABEL@]BUS:ADDR:BYTE.BIT`: print the rank of a known bit (validation).
- `--t-min/--t-max`, `--bus`, `--min-rate`, `--no-diag`, `--label`, `--print-intervals`, `--top`, `--out PREFIX`.

## Timeline format

CSV, one event per line: `label,start_s,end_s[,note]`. Easy to type on a phone:

```csv
# lines starting with # are comments; blank lines are ignored; the header is optional
label,start_s,end_s,note
bsd_left,14:03:22,14:03:26,truck overtaking on the left
bsd_left,14:07:10,,point event (no end)
bsd_right,812.5,815,seconds since log start
door_open,12m30,12m41,minutes + seconds since log start
```

- **label**: any word. Each label is scored on its own, so one file can hold several kinds of events.
- **start_s / end_s**: one of
  - seconds since t = 0: `812.5`
  - the same with units: `12m30`, `12m30.5s`, `1h2m3s`, `45s`
  - wall clock time of day: `HH:MM:SS` or `H:MM:SS[.f]`. It's interpreted in `--tz` (default `UTC`, use e.g.
    `Europe/Berlin` or `+01:00` for phone notes) and converted with the log's wall clock (`clocks`/GPS events).
    `--clock-offset S` = how many seconds the clock you read was *ahead* of the car's log (phone 2 s fast → `2`).
    The date is the one that puts the time closest to the log.
- **end_s** empty = point event: it becomes `[start - window/2, start + window/2]` (`--window 2` s).
- **note**: free text (may contain commas), ignored by the scoring.

Tip: run with `--print-intervals` to see how your times were resolved, and keep the lag search (±2 s) in mind:
notes that are a second late are fine. Notes a minute off aren't.
