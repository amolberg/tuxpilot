# Task 08: upstream sync prep (M12), branch `tuxpilot-sync-20261222`, NOT merged

You are a worker on TuxPilot (personal openpilot fork, MG4 EV 2022, comma four). Prepare, test and **explain** a
sync of our trees onto the newest upstreams. Nothing gets merged into `tuxpilot`; the owner decides from your
document. Read `docs/tuxpilot/UPSTREAM-SYNC.md` (Procedures A/B, test gate), `docs/tuxpilot/PATCHES.md`,
`docs/tuxpilot/SIGNALS.md`, `docs/tuxpilot/proposals/0001-mads-mg4.md` §3 (AccMainOn notes) first.

## Inputs
- Ours: openpilot `tuxpilot` (base commaai `1b90e8067 bump to 1.0.1` + TuxPilot), opendbc `amolberg/opendbc`
  `tuxpilot` = Lukas `mg4-ev-20261111` stack on commaai opendbc + TuxPilot RX-only commits (`42ee571a` blindspot
  scaffold, `5ab73f11` wheel speeds).
- Lukas's newest dated MG4 branch: `mg4-ev-20261203` (`870d8f1b`; check `git ls-remote
  https://github.com/lukasloetkolben/opendbc.git` and `.../openpilot.git` for anything newer and use the newest).
  It restructures the port: `mg_canfd.dbc` → `mg4.dbc`, `safety/modes/mg_canfd.h` folded into `mg.h`,
  `test_mg_canfd.py` → `test_mg4.py`, `mgcanfd.py` → `mgcan.py`.
- commaai: openpilot `master` (and the release point on it matching `release-mici`), opendbc `master`.

## Trees (only writer in each; branch `tuxpilot-sync-20261222`)
- opendbc: `git clone --filter=blob:none -b tuxpilot https://github.com/amolberg/opendbc.git /root/projects/tuxpilot-wt/sync-opendbc`,
  add fetch-only remotes `lukas` (https://github.com/lukasloetkolben/opendbc.git) and `upstream`
  (https://github.com/commaai/opendbc.git), push URL `DISABLED`. Create the branch from Lukas's newest dated branch
  and port our TuxPilot opendbc commits onto it (cherry-pick `-x` where they apply; hand-adapt where the files
  moved, e.g. blindspot/wheel speeds into the restructured carstate and `mg4.dbc` names). This is a new branch,
  so nothing pushed is rewritten.
- openpilot: `/root/projects/tuxpilot-wt/sync-op` (git worktree, branch `tuxpilot-sync-20261222` from `tuxpilot`,
  already created). Merge (not rebase) the commaai release point/master you choose, resolve per PATCHES.md,
  then point `opendbc_repo` at your opendbc sync commit in a separate final commit. Check whether the newer
  openpilot needs a newer commaai opendbc than Lukas's branch is based on, and say so.
- Set `git config user.name "Alex Molberg"` / `user.email 271960157+amolberg@users.noreply.github.com` in each tree.

## Rules (non-negotiable)
- **Never push. Never touch `tuxpilot`, `mg-4-custom` or `tuxpilot-mads` anywhere.** No amend/rebase after
  committing.
- Never write personal names or aliases of the owner or the assistant anywhere; identity is preconfigured, check
  `git config user.email`. (Upstream authors' names in upstream commits are of course fine.)
- No device/car/LAN access. Internet only for git hosts / PyPI test tools.
- You only **adopt** upstream code here; you write no new behaviour. Any conflict you resolve in safety,
  `carcontroller.py`, limits or CAN TX must be called out in the document with the exact resolution.
- No full openpilot SCons build. Targeted builds only (opendbc safety test lib, `libparams_c.so` if needed).
  Keep `df -h /` ≥ 20 GB free; delete scratch you create. Never leave background jobs running.

## Tests (report commands + summaries)
- opendbc sync branch: `ruff check .`; the full safety suite including `test_mg4` (or whatever the MG4 safety test
  is now), `test_mg`, `test_release_build`, `opendbc.can.tests.test_checksums`, `opendbc.car.tests.test_car_interfaces`,
  our `opendbc/car/mg/tests/*` (adapted); MISRA if it runs here (`cppcheck` from PyPI).
- **Replay comparison** on the public MG4 route (cached rlogs in `/root/projects/tuxpilot-wt/cache/logs/`): run
  `CarInterface.update` over a few segments with the current `tuxpilot` opendbc and with the sync branch and
  diff the key `CarState` fields (vEgo, steeringAngleDeg, steeringTorque, steeringPressed, gas/brake pressed,
  blinkers, gear, doorOpen, seatbelt, cruiseState.*, wheelSpeeds, canValid). Optionally run both
  `CarController`s on the same `CarControl` sequence and diff the emitted CAN frames. Explain every difference.
- openpilot sync branch: the `tuxpilot/` tests (`python -m pytest tuxpilot`) and any upstream tests touched by
  conflicts that can run without a full build.

## Deliverable: `docs/tuxpilot/sync/20261222.md` (on the openpilot sync branch)
Plain language first, for a non-developer owner, then details:
1. Summary: what we'd move to (exact upstream SHAs), what it brings, recommendation (sync / partial / wait), risk.
2. **Every behaviour change to steering, acceleration/braking, engagement and safety**, line-referenced
   (`file:line` in the sync branch, plus the old location), e.g. angle limits, torque limits, rate limits, safety
   RX/TX checks, checksum/counter handling, engagement/cancel logic, ACC_CMD/LKA_CMD/LKA_STATE contents,
   op-long tuning, fingerprint/params changes. For each: what it did before, what it does now, why it matters
   when driving, and whether only the car can confirm it.
3. Signal/DBC changes (renames, new signals like `ACC_STATE.AccMainOn`, the 0x1DA field disagreement), and what
   they mean for our SIGNALS.md, the M2 blind-spot scaffold and MADS (proposal 0001 v2).
4. How every PATCHES.md entry was carried over (or why not), and the impact on the `tuxpilot-mads` review branch
   (MADS v1 touches `safety.h`/`lateral.h`; does it rebase cleanly onto the new safety layout?).
5. Test and replay results.
6. Open questions for the owner, numbered, answerable with a letter.

## Report checklist (end your final message with this, filled in)
- [ ] Branch heads (opendbc + openpilot) and `git log --oneline` of what you added
- [ ] Upstream SHAs chosen and why
- [ ] Test results + replay diff summary
- [ ] Safety/steering/accel behaviour changes (count + the most important ones)
- [ ] Conflicts resolved in safety-relevant files (exact)
- [ ] Scratch cleaned, no background jobs
