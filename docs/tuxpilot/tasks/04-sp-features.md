# Task 04: port five sunnypilot features (M7)

You are a worker on TuxPilot, a personal openpilot fork for an MG4 EV 2022 (comma four). Base: commaai openpilot
master at the 1.0.1 release point + Lukas Lötkolben's MG4 port in opendbc. The owner approved porting these
sunnypilot (MIT) features. Background, file paths and source SHAs: `docs/tuxpilot/SUNNYPILOT-MENU.md`
(rows #25, #10, #8, #22, #12). Process rules: `docs/tuxpilot/UPSTREAM-SYNC.md` (Procedure C), `PATCHES.md`.

Your tree: `/root/projects/tuxpilot-wt/sp-features` (git worktree, branch `wt/sp-features`, based on `tuxpilot`).
You are the only writer in this tree.

## Rules (non-negotiable)
- Commit on `wt/sp-features` only. **Never push. Never touch `mg-4-custom`.** No amend/rebase after a commit is made
  (fix-ups are new commits).
- Never write personal names or aliases of the owner or the assistant anywhere; identity is preconfigured, check
  `git config user.email` (must be `271960157+amolberg@users.noreply.github.com`; if not, set name `Alex Molberg`
  and that email locally).
- No device/car/LAN access. Internet only for git hosts.
- **No changes to panda, `opendbc/safety/**`, `carcontroller.py`, CAN TX, steering/accel limits, or anything under
  `opendbc_repo`.** openpilot-side only.
- **Do not port sunnypilot's shared plumbing**: no `CP_SP`/`CarParamsSP`/`CarStateSP`/`CarControlSP`, no
  `EventsSP`/`OnroadEventSP`, no `custom.capnp` structs, no sunnylink. Hand-adapt to upstream structures.
- No full SCons build. If you need `openpilot/common/libparams_c.so` for tests, build only that target (a targeted
  `scons` target or a direct `g++` of `params.cc`/`params_c.cc` + deps) and do not commit the artifact. Otherwise
  inject/mock `Params` in unit tests. Use a small venv in your tree (not committed). The opendbc submodule in your
  worktree may be empty: use `/root/projects/tuxpilot/opendbc_repo` (read-only) on `PYTHONPATH`.
- Read-only access to sunnypilot: `git show sunnypilot/master:<path>` (remote already fetched in the shared object
  store; commit `fa0c401a4cea7abcf46ba3cafc656e5d1be38d88`). Don't check anything out into the main checkout.
- Never leave background jobs running.

## The five features, in this order, ONE COMMIT EACH
Each feature:
- is controlled by a **Param that defaults to stock behaviour** (feature off / stock value). Reuse sunnypilot's param
  names and semantics where sensible (so their docs apply), registered in `openpilot/common/params_keys.h`
  (PERSISTENT, with an explicit default);
- keeps sunnypilot's copyright header on any file taken or derived from them
  (`Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.` + MIT note as in their file);
- puts new logic in `tuxpilot/` (e.g. `tuxpilot/selfdrive/...`) or in sunnypilot's original relative path under
  `tuxpilot/sunnypilot/...`, whichever keeps the upstream hook smallest; upstream files get minimal hooks only;
- has unit tests (pytest or unittest, runnable offline from your venv) covering: default = stock behaviour, the
  feature's main behaviour, and edge cases listed below;
- commit message: `TuxPilot M7: <feature>` + one paragraph + `Source: https://github.com/sunnypilot/sunnypilot/commit/<sha>`
  (the latest sunnypilot commit that touched the feature on master; find it with `git log sunnypilot/master -- <path>`).
- adds its upstream-file edits to `docs/tuxpilot/PATCHES.md` in the same commit (file, why, how to re-apply).

1. **Max time offroad** (#25). `openpilot/system/hardware/power_monitoring.py`: configurable shutdown timer
   (`MaxTimeOffroad`, sunnypilot semantics; default must keep the stock 30 h behaviour). Tests: default = 30 h, a
   set value shuts down after that time, "no limit" semantics if you port it (state clearly what 0 means).
2. **Blinker pause lateral** (#10). Pause lateral (latActive False) while exactly one blinker is on below a speed,
   re-engage after a delay (`BlinkerPauseLateralControl` default off, `BlinkerMinLateralControlSpeed`,
   `BlinkerLateralReengageDelay`). Hook into `openpilot/selfdrive/controls/controlsd.py` where `CC.latActive` is
   computed; it may only ever turn lateral **off**, never on. Read (don't change) `opendbc/car/mg/carcontroller.py`
   to confirm a latActive False→True transition is handled cleanly by the MG4 port (angle ramps from the measured
   angle etc.) and note what you found in your report. Tests: off by default; pause only with one blinker and
   below speed; hazards (both blinkers) don't pause; re-engage delay; never forces latActive True.
3. **Road-edge lane change block** (#8, RELC). Block a lane change toward a road edge using modelV2 road-edge
   std / lane-line probabilities, as sunnypilot does. **Use an upstream event** (add one `EventName` in
   `openpilot/cereal/log.capnp` `OnroadEvent.EventName` + an alert in `openpilot/selfdrive/selfdrived/events.py`),
   not EventsSP. Put the new enum value at the end and mark it `# TuxPilot` in a comment; document in PATCHES.md
   that an upstream sync adding enum values must renumber ours (and that old TuxPilot logs then decode that event
   differently). Wire it into the lane-change logic (`openpilot/selfdrive/controls/lib/desire_helper.py`) like the
   existing blindspot block (lane change stays in preLaneChange). Param default off. Tests: default off; blocks
   toward an edge side only; doesn't block when the model says there's a lane; desire helper stays in
   preLaneChange while blocked.
4. **Quiet mode** (#22). `QuietMode` param, default off. **Warnings and driver-monitoring prompts must still play.**
   TuxPilot rule (stricter than sunnypilot): quiet mode may mute **only** `engage`, `disengage` and `refuse`;
   every other `AudibleAlert` (prompt, promptRepeat, promptDistracted, preAlert, warningSoft,
   warningImmediate*, and the critical-max ramps our `soundd.py` has) plays as stock. Hand-adapt into
   `openpilot/selfdrive/ui/soundd.py` (our soundd differs from sunnypilot's; do not cherry-pick the hunk). Tests:
   default plays everything; with QuietMode only those three are muted; table-driven check over every
   `AudibleAlert` value so a new upstream alert is not silently muted (default = plays).
5. **Green light / lead-departure alerts** (#12). From sunnypilot's `e2e_alerts_helper.py`: a chime when the
   light turns green / the lead drives off while we're stopped. Separate params (sunnypilot names), default off.
   Use upstream events (same enum rules as #3; keep it to the minimum number of new events), low-priority
   alerts with an existing non-urgent `AudibleAlert`. Must not fire while moving, and must not fire when openpilot
   is engaged and already starting. Tests: default off; fires once per stop on the trigger; doesn't repeat; doesn't
   fire while moving.

After the 5 commits, one more commit is allowed for `docs/tuxpilot/M7-FEATURES.md`: per feature, the param names,
values/units, default, how to set them over SSH (`echo -n 1 > /data/params/d/<Key>` or the Params CLI), and what
the driver sees/hears.

## Verify
- All your new tests pass; list the exact commands.
- `ruff check` with the repo config on the files you touched.
- Any existing upstream tests next to the files you changed that can run without a full build (e.g.
  `openpilot/selfdrive/controls/tests/test_*desire*`, `openpilot/selfdrive/selfdrived/tests/test_alerts.py` if it
  runs, `openpilot/system/hardware/tests/test_power_monitoring.py`): run them; if one can't run without a build,
  say which and why.
- capnp: load `openpilot/cereal/log.capnp` with pycapnp after your enum change to prove it parses.

## Report checklist (end your final message with this, filled in)
- [ ] Commits on `wt/sp-features` (`git log --oneline tuxpilot..wt/sp-features`), one per feature
- [ ] Per feature: params (name, default), upstream files touched, sunnypilot source commit
- [ ] Test commands + output (Ran/OK or pytest summary), ruff, capnp parse check
- [ ] Upstream tests run / not runnable (why)
- [ ] MG4 carcontroller latActive transition finding (read-only)
- [ ] New `EventName` values and their ordinals
- [ ] Anything that might change what is sent to the car (should be only: lateral may be paused by #2)
- [ ] Build artifacts / scratch cleaned up, no background jobs
