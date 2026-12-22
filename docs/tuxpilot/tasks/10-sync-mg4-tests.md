# Task 10: MG4 safety test classes on opendbc's shared suites (sync branch, test-only)

You are a worker on TuxPilot (personal openpilot fork, MG4 EV 2022, comma four). Decision on sync doc
`docs/tuxpilot/sync/20261222.md` (openpilot branch `tuxpilot-sync-20261222`, worktree
`/root/projects/tuxpilot-wt/sync-op`), question 5 = **b**: before the new Lukas MG4 port (`mg4-ev-20261203`) can go
near the car, give it MG4 safety test classes built on opendbc's shared test suites, as a **test-only** change.
Read the sync doc first (§2 behaviour changes E1…, test section), and the current MG4 safety code/tests there.

Tree: `/root/projects/tuxpilot-wt/sync-opendbc` (branch `tuxpilot-sync-20261222`, head `e273665c`, already exists;
you are the only writer). Its `origin` push URL is `DISABLED` on purpose.

## Rules (non-negotiable)
- **Test-only.** Change only files under `opendbc/safety/tests/` (and, if strictly necessary, the test helper
  `opendbc/safety/tests/libsafety/` hooks). **No change** to `opendbc/safety/modes/**`, `safety.h`, `lateral.h`,
  `longitudinal.h`, `opendbc/car/**` or any DBC. If a shared-suite test fails because the safety code behaves
  differently, **do not fix the safety code**: mark that test with `@unittest.expectedFailure` or a skip with a
  reason string `"TuxPilot sync finding: ..."`, and list it as a finding.
- Commit on `tuxpilot-sync-20261222` only. **Never push.** No amend/rebase after committing. One commit (plus
  fix-up commits if needed).
- Never write personal names or aliases of the owner or the assistant anywhere; identity is preconfigured, check
  `git config user.email` (`271960157+amolberg@users.noreply.github.com`). Upstream authors in upstream history are fine.
- No device/car/LAN access. Internet only for git hosts / PyPI.
- Don't touch `tuxpilot`, `mg-4-custom`, `tuxpilot-mads` anywhere, nor the openpilot sync worktree except reading.
- Keep memory modest (no big parallel test runs). Never leave background jobs running. Keep `df -h /` ≥ 20 GB.

## What to build
- New MG4 test classes (e.g. in `opendbc/safety/tests/test_mg4.py` next to Lukas's existing 26 tests, or a new
  `test_mg4_shared.py`) for both configs the port supports (stock ACC and openpilot longitudinal), built on the
  shared suites opendbc offers for this kind of car, e.g. `common.CarSafetyTest`, `common.AngleSteeringSafetyTest`
  (or whatever the angle-steering suite is named there), `common.LongitudinalAccelSafetyTest` /
  the longitudinal gas/brake suite, `common.PandaCarSafetyTest`/relay/forwarding/RX-check tests, button/cancel tests,
  as applicable. Model them on how other angle-steering CAN-FD brands use those suites (Tesla, Rivian, Ford, PSA).
  Use the MG4 packer/DBC (`mg4.dbc`) and the real message layouts (PDU checksums/counters).
- Cover at least: RX checks (checksum/counter/frequency for every RX-checked message), relay malfunction / TX
  blocking, forwarding rules (incl. the ACC_CMD forwarding change E-numbered in the sync doc), engage/disengage edges
  (stock ACC and op-long buttons), gas/brake disengage, angle limits (rate up/down, max angle, inactive frames),
  LKA torque-limit checks, accel limits (note the safety max is +1.5 m/s² in the new code), TX message whitelist.
- Run: the full safety suite, `ruff check .`, and the coverage/MISRA gates if they run here; report whether the new
  tests change the MG4 branch coverage (the sync doc says 84 %).

## Deliverable
Append a section to the sync doc? **No** (that's another tree). Instead write
`opendbc/safety/tests/TUXPILOT_MG4_TESTS.md` (test-only doc) listing every new test class, what it covers, and every
expected-failure/skip with the finding in plain language (what the safety code does vs what the shared suite expects,
and whether that matters when driving).

## Report checklist (end your final message with this, filled in)
- [ ] Commits (`git log --oneline e273665c..HEAD`) and files changed (must be tests only)
- [ ] Test classes added and test counts (before/after)
- [ ] Full safety suite result, ruff, coverage (MG4 file) before/after, MISRA if run
- [ ] Findings: every expected failure / skip, plain language
- [ ] No background jobs, scratch cleaned
