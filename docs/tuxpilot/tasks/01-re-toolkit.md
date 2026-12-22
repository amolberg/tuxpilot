# Task 01: MG4 CAN reverse-engineering toolkit (M1)

You are a worker on TuxPilot, a personal openpilot fork for an MG4 EV 2022 (comma four).
Your tree: `/root/projects/tuxpilot-wt/re-toolkit` (git worktree, branch `wt/re-toolkit`, based on `tuxpilot`).
You are the only writer in this tree.

## Rules (non-negotiable)
- Commit on `wt/re-toolkit` only. **Never push. Never touch `mg-4-custom`.** No amend/rebase of others' commits.
- Never write personal names other than the commit identity and credited authors anywhere (real-name public account). Git identity is already set; check it with `git config user.email`
  (must be `271960157+amolberg@users.noreply.github.com`; if not, set name `Alex Molberg` and that email locally).
- No device/car/LAN access. Internet only for git hosts and comma's public API/blob storage (route download).
- Do not edit upstream openpilot files. All new code goes in `tuxpilot/tools/` (+ `tuxpilot/__init__.py` if needed).
  Docs go in `docs/tuxpilot/`.
- No SCons build. Use a small, isolated Python env (e.g. `uv venv /root/projects/tuxpilot-wt/re-toolkit/.venv` with
  only what you need: `pycapnp`, `zstandard`, `numpy`, `tqdm`, `requests`, etc., plus an editable/path import of
  opendbc). Do not commit the venv. Shared box: 10 cores / 20 GB RAM. Keep downloads under ~3 GB, in
  `/root/projects/tuxpilot-wt/cache/` (not in git), and delete anything you don't need when done.
- Never leave background jobs running when you finish.

## Context
- openpilot logs: `openpilot/tools/lib/logreader.py` (`LogReader`), `openpilot/tools/lib/route.py`; cereal schema
  in `openpilot/cereal/`. CAN frames are `can` events (`address`, `dat`, `src` = bus) at `logMonoTime` (ns).
  CAN FD: MG4 frames can be up to 64 bytes. openpilot's `carState` events in the same log are a ground truth source.
- opendbc with the MG4 port: the openpilot worktree's `opendbc_repo` submodule may be empty; use
  `/root/projects/tuxpilot/opendbc_repo` (read-only!) on `PYTHONPATH` or symlink it. MG4 DBC:
  `opendbc/dbc/mg_canfd.dbc`, carstate `opendbc/car/mg/carstate.py`, values `opendbc/car/mg/values.py` (bus layout).
- Public MG4 route (Lukas Lötkolben's car, 27 segments, rlogs + qlogs public):
  `73d49d6e14131585/00000122--524c127afa`. File URLs: `https://api.commadotai.com/v1/route/73d49d6e14131585%7C00000122--524c127afa/files`
  (signed blob URLs; `LogReader("73d49d6e14131585/00000122--524c127afa/0")` may also work directly). Try openpilot's
  `tools/lib` first; if that's impractical without a full build, write a minimal reader (zstd/bz2 + capnp with
  `openpilot/cereal/log.capnp`) and say so in your report.

## Deliverables
1. **`tuxpilot/tools/canlog.py`**: loader that turns an rlog/qlog (local path, or route/segment id) into a compact
   in-memory structure: per `(bus, address)` an array of timestamps (s, relative to the first CAN message) and
   payload bytes (padded to max length). Add an optional on-disk cache (`.npz`) so re-runs are fast. Also extract
   selected `carState` fields (vEgo, leftBlinker, rightBlinker, leftBlindspot, rightBlindspot, doorOpen,
   seatbeltUnlatched, brakePressed, gasPressed, gearShifter, cruiseState.enabled, steeringAngleDeg) as time
   series to use as ground truth.
2. **`tuxpilot/tools/can_inventory.py`** (CLI, task a): for each bus and address, print or write (Markdown + CSV)
   the message count, rate (Hz), payload length(s), DBC name if it's in `mg_canfd.dbc` (and which signals),
   the number of bits that ever change, and per-bit change counts. Flag counter/checksum-like bits, and flag
   "rarely changing" bits (changed between 1 and N times) as the most interesting candidates for event signals.
   Options: `--bus`, `--min-rate`, `--dbc`, `--out`.
3. **`tuxpilot/tools/can_correlate.py`** (CLI, task b): input is a log plus an event timeline file, output is a
   ranked list of candidate bits (and optionally small multi-bit fields / byte values) that best explain each
   event label.
   - Timeline format (document it, and keep it easy to write by hand on a phone): CSV
     `label,start_s,end_s[,note]` where times are seconds into the route/segment (also accept `HH:MM:SS` wall
     clock plus a `--clock-offset` for notes taken with a phone clock; openpilot logs carry wall time via
     `clocks` / `gpsLocation*` events). A point event has `end_s` empty, and the CLI applies a `--window`.
   - Scoring: build a 0/1 indicator per label on a common time grid, compare it against each bit's value series
     (sample-and-hold), and rank with a score that is robust to class imbalance (e.g. Matthews correlation or
     F1; also report the best lag within ±2 s). Exclude counters/checksums. Report the top N per label with
     bus/address/byte/bit, DBC name if known, the score, and the lag.
   - Also accept `--from-carstate <field>` to auto-build a timeline from a carState field in the same log
     (for self-validation).
4. **Tests** in `tuxpilot/tools/tests/` (pytest *or* unittest, runnable with the small venv and no network): a
   synthetic log fixture (generate frames in code; don't commit large binaries) with an injected event bit.
   Assert that the inventory flags it and the correlator ranks it #1. Also cover the timeline parsing.
5. **Validation on the real route** (at least 2–3 segments, more if cheap):
   - Run the inventory. Write a summary report to `docs/tuxpilot/re/route-73d49d6e-00000122.md`: per bus, the
     list of addresses with rate/len/DBC-name/#changing bits. Highlight addresses **not** in the DBC, and list
     the "rarely changing bit" candidates. Keep it readable (tables, not raw dumps; a CSV next to it is fine if
     < 200 KB).
   - Self-check: correlate against `--from-carstate leftBlinker` / `rightBlinker` and confirm the known DBC
     blinker bits (`TURN_SIGNALS.TurnIndLeft/Right`, address 192) rank at or near the top. Do the same for doors
     or seatbelt if they change in the route. Put the results in the report. This proves the tool works before
     we have blind-spot data.
   - If anything in the route looks like a blind-spot / lane-change-assist candidate (e.g. rarely changing bits
     on an address not in the DBC, behind the rear radars), list it with a short note. Don't claim it's BSD.
6. **`tuxpilot/tools/README.md`**: install/run instructions (env setup in 3–5 commands), examples, and the
   timeline format.

## Report checklist (end your final message with this, filled in)
- [ ] Commits on `wt/re-toolkit` (list `git log --oneline tuxpilot..wt/re-toolkit`)
- [ ] How the log is loaded (openpilot LogReader or minimal reader) and why
- [ ] Test command + output (the `Ran/OK` lines or the pytest summary)
- [ ] Segments downloaded, cache path, disk used, cleanup done
- [ ] Self-check results (blinker bit rank/score; other ground truths)
- [ ] Blind-spot candidates seen (or "none obvious")
- [ ] Anything upstream you had to touch (should be none)
- [ ] Open issues / limitations
