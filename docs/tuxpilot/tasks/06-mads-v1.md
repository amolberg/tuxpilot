# Task 06: MADS v1 for MG4, review branches (M9)

You are a worker on TuxPilot (personal openpilot fork, MG4 EV 2022, comma four). Proposal
`docs/tuxpilot/proposals/0001-mads-mg4.md` was **APPROVED with all recommended defaults** (§13: Q1 a, Q2 a brake
disengages, Q3 a no extra gesture, Q4 a `customReservedRawData0`, Q5 a panda fork, Q6 a sunnypilot paths, Q7 c,
Q8 a, Q9 a params over SSH, Q10 a, Q11 a MADS first). Implement **v1 exactly as the proposal describes** (§4–§8).
Read the proposal, `docs/tuxpilot/SUNNYPILOT-MENU.md` §3 and `docs/tuxpilot/M7-FEATURES.md` first.
This approval covers code + tests on **review branches only**. Nothing goes to the car.

## Trees (you are the only writer in each; branch `tuxpilot-mads` everywhere)
- opendbc: `git clone --filter=blob:none -b tuxpilot https://github.com/amolberg/opendbc.git /root/projects/tuxpilot-wt/mads-opendbc`, then `git switch -c tuxpilot-mads`.
- panda: `git clone --filter=blob:none -b tuxpilot https://github.com/amolberg/panda.git /root/projects/tuxpilot-wt/mads-panda` (tuxpilot = commaai pin `2ac5253dd`), then `git switch -c tuxpilot-mads`.
- openpilot: `/root/projects/tuxpilot-wt/mads-op` (already created: git worktree, branch `tuxpilot-mads` from `tuxpilot`).
- In each tree set `git config user.name "Alex Molberg"` and `git config user.email 271960157+amolberg@users.noreply.github.com`.
- sunnypilot sources (read-only): `git -C /root/projects/tuxpilot show sunnypilot/master:<path>`; sp opendbc
  `git -C /root/projects/tuxpilot/opendbc_repo show sunnypilot/master:<path>`; sp panda fork: add it as a fetch-only
  remote in your panda clone (`https://github.com/sunnyhaibin/panda.git`, fetch only the pinned commit
  `bb6cef0d604324b515f60f48cf1aba281b3f4e9d` / `c0cc96fb`).

## Rules (non-negotiable)
- **Never push** (the lead pushes the review branches). Never touch `mg-4-custom` or `tuxpilot` in any repo. No
  amend/rebase after committing; fix-ups are new commits.
- Never write personal names or aliases of the owner or the assistant anywhere; identity is preconfigured, check
  `git config user.email`.
- No device/car/LAN access. Internet only for git hosts and package indexes (PyPI for test tools like `cppcheck`).
- **Scope = the proposal.** panda diff limited to the files in proposal §5.4 (`board/main_comms.h`,
  `board/health.h`, `board/main.c`, `board/stm32h7/llmpu.h`, `python/__init__.py`, plus their tests if needed).
  opendbc changes limited to §5.1 (v1: **no change to `mg_canfd.h`**). openpilot side per §6. No CP_SP/CarParamsSP/
  EventsSP/new custom.capnp structs (state transport via `customReservedRawData0` per Q4 a).
- **MADS off by default** (`Mads` param = 0 / no `ALT_EXP_ENABLE_MADS` bit). With it off, panda safety and
  openpilot behaviour must be **byte-for-byte stock**. Prove it with tests (e.g. the full existing MG4 + all-brand
  safety suite unchanged; a test that the safety state/outputs with MADS off equal the pre-change library; an
  openpilot-side test that CarControl/latActive/events are identical with `Mads=0`).
- Keep sunnypilot copyright headers (custom MIT-style licence, see `tuxpilot/sunnypilot/LICENSE.md` in openpilot);
  one logical change per commit; commit messages link source commits
  (`https://github.com/sunnypilot/opendbc/commit/<sha>`, `.../sunnyhaibin/panda/commit/<sha>`, `.../sunnypilot/sunnypilot/commit/<sha>`).
- Every upstream-file hunk gets an entry in `docs/tuxpilot/PATCHES.md` **on the openpilot `tuxpilot-mads` branch**
  (a "MADS (review branch)" section covering all three repos).
- In the openpilot `tuxpilot-mads` tree: `.gitmodules` points `panda` at `../../amolberg/panda.git` (and
  `opendbc` stays `../../amolberg/opendbc.git`). The gitlinks for `panda` and `opendbc_repo` must point at your
  final `tuxpilot-mads` commits in those repos; make the gitlink bumps separate commits at the end (the lead pushes
  opendbc/panda first, then openpilot).
- No full openpilot SCons build. Targeted builds are fine: the opendbc safety test library (`opendbc/safety/tests/
  libsafety`), `libparams_c.so`, panda's python lib. Do not commit build artifacts. Check `df -h /` (keep ≥ 20 GB free).
- Never leave background jobs running. Delete scratch you create.

## Required tests (report the exact commands and outputs)
1. opendbc: `ruff check .`; the full safety suite (`python -m unittest discover -s opendbc/safety/tests -p 'test_*.py'`
   or the repo's `test.sh` equivalent), including the new MG4 MADS classes built on the ported `mads_common.py`
   (stock-ACC and op-long variants, proposal §8.1 list), `test_release_build.py`, MISRA (`opendbc/safety/tests/misra/
   test_misra.sh`; install the `cppcheck` python package if needed), and mutation tests
   (`opendbc/safety/tests/misra/test_mutation.py`) if they can run here; if not, say exactly why.
2. The MADS-off proof (see above).
3. panda: whatever python/unit tests in the panda repo cover the touched python/health code and can run without
   hardware; a firmware compile of the changed board files if the arm toolchain is available (pip
   `comma-deps-gcc-arm-none-eabi` or similar); otherwise say so.
4. openpilot: unit tests for the MADS state machine/params/events (port sp `mads/tests/*`), the brake-disengage
   rule, the TuxPilot "alert always plays when cruise cancels while steering continues" rule (proposal §4.5),
   DM-in-lateral-only (§6.5), and `customReservedRawData0` encode/decode. Run the M7 tests too
   (`python -m pytest tuxpilot`) to show nothing regressed.

## Deliverable at the end: `docs/tuxpilot/proposals/0001-mads-mg4-REVIEW.md` (openpilot `tuxpilot-mads`)
For a line-by-line human review:
- Branch heads (SHA) in all three repos.
- **Every safety/firmware file changed** (opendbc `safety/**`, panda `board/**`, `python/__init__.py`, openpilot
  `pandad`): for each hunk, file:line range and a **short plain-language "what this line does"**.
- Test results (command + summary lines) for everything in "Required tests".
- The MADS-off proof and how it works.
- Deviations from the proposal (should be none; if any, why).
- **What only the car can prove** (EPS accepts LKA with ACC off/standby, brake-disengage feel, alert audibility,
  heartbeat/siren behaviour on the real panda, etc.).

## Report checklist (end your final message with this, filled in)
- [ ] Commits per repo (`git log --oneline tuxpilot..tuxpilot-mads` in each)
- [ ] Files changed per repo (vs `tuxpilot`) and confirmation they're within proposal scope
- [ ] Test commands + summaries (safety suite, MADS tests, MISRA, release build, mutation, panda, openpilot)
- [ ] MADS-off byte-for-byte proof result
- [ ] Deviations from the proposal
- [ ] Disk/scratch cleanup, no background jobs
