# Task 05: MADS for MG4, written proposal only (M8)

You are a worker on TuxPilot, a personal openpilot fork for an MG4 EV 2022 (comma four). The owner wants MADS
(sunnypilot's Modular Assistive Driving System) evaluated for the MG4 as a **written safety proposal**.
**No code.** This document is what the reviewer and owner will approve or reject before any MADS code exists.

Your tree: `/root/projects/tuxpilot-wt/mads-proposal` (git worktree, branch `wt/mads-proposal`, based on `tuxpilot`).
You are the only writer in this tree.

## Rules (non-negotiable)
- Commit on `wt/mads-proposal` only. **Never push. Never touch `mg-4-custom`.**
- Never write personal names or aliases of the owner or the assistant anywhere; identity is preconfigured, check
  `git config user.email` (must be `271960157+amolberg@users.noreply.github.com`; if not, set name `Alex Molberg`
  and that email locally).
- No device/car/LAN access. Internet only for git hosts.
- Only add `docs/tuxpilot/proposals/0001-mads-mg4.md` (and optionally small notes under `docs/tuxpilot/re/`).
- Read-only sources: sunnypilot (`git show sunnypilot/master:<path>` in this repo; sunnypilot opendbc
  `git -C /root/projects/tuxpilot/opendbc_repo show sunnypilot/master:<path>`; their panda fork: clone blobless to
  `/root/projects/tuxpilot-wt/scratch-mads/` and delete it when done). Our MG4 port:
  `/root/projects/tuxpilot/opendbc_repo` (`opendbc/safety/modes/mg_canfd.h`, `opendbc/car/mg/`,
  `opendbc/dbc/mg_canfd.dbc`, `opendbc/safety/tests/test_mg_canfd.py`) and Lukas's newer branch
  `lukas/mg4-ev-20261203` there (has `ACC_STATE.AccMainOn`). **Do not check out or modify anything in
  `/root/projects/tuxpilot/opendbc_repo`**; use `git show`.
- Start from `docs/tuxpilot/SUNNYPILOT-MENU.md` §3 (MADS deep-dive), `docs/tuxpilot/SIGNALS.md`,
  `docs/tuxpilot/proposals/README.md` (template).
- Never leave background jobs running.

## Deliverable: `docs/tuxpilot/proposals/0001-mads-mg4.md` (Status: DRAFT)
Follow the template in `proposals/README.md`, and include at least:
1. **Summary and driver-facing behaviour** for MG4: engagement/disengagement model, what each MG4 control does
   (cruise buttons in stock-ACC and op-long modes, brake, gas, blinker, cancel), alerts/UI states, and the
   default params. Recommend a default for: unified engagement, brake behaviour (pause vs disengage vs remain),
   and how the driver turns lateral off without an LKAS button. Present alternatives as lettered options.
2. **MG4 button/brake/main-switch mapping table**: signal, message/address/bus, DBC name, confirmed vs unverified,
   what MADS uses it for. Cover `CRUISE_BUTTONS` 0x1E1, brake (`GAS_PEDAL.BrkPdlSw`), `ACC_CMD.AccSysSts`,
   Lukas's `ACC_STATE.AccMainOn` (0x1DA bit 246 in 20261203), and the missing LKAS button (data-gated: what the
   drive capture must find).
3. **Panda safety diff plan** (no code, but concrete): which files change in opendbc (`safety.h`, `declarations.h`,
   `lateral.h`, new `safety/sunnypilot/mads*.h` or a TuxPilot-named equivalent, `mg_canfd.h` RX hook additions),
   which sunnypilot commits/hunks they come from (SHAs), the exact invariants:
   lateral-only can never send accel/torque requests; lateral allowed only after a legitimate rising edge;
   heartbeat/RX-lag/brake behaviour; how `alternativeExperience` / `safety_param` bits select it; what happens
   with MADS disabled (must be byte-identical behaviour to today). Panda firmware diff (sunnypilot's panda fork:
   heartbeat `engaged_mads`, health `controls_allowed_lateral`): files and size, and how it would be built/flashed
   on the comma four (state what's unverified).
4. **openpilot-side plan**: files (selfdrived, controlsd, card, pandad, dmonitoringd, soundd, UI status colours),
   how to avoid `CP_SP`/`CarParamsSP`/`EventsSP`/custom.capnp (hand-adapted: upstream events, params, the
   reserved `PandaState.controlsAllowedRESERVED*` fields), and the driver-monitoring requirement (lateral-only
   must stay monitored).
5. **Interaction with existing TuxPilot work**: blindspot scaffold (M2), blinker pause lateral (M7 #2), quiet mode,
   op-long alpha vs stock ACC, the `LKA_STATE` forwarding / hands-on warning handling in `carcontroller.py`.
6. **Test plan**: safety unit tests (port `mads_common.py`, MG4 subclasses for stock-ACC and op-long, list the
   cases), MISRA/cppcheck, openpilot unit tests, process replay on the public MG4 route with MADS off (identical
   outputs), bench/parked checks, empty-lot checks (EPS accepts LKA with ACC off/standby?), then road.
7. **Risks and failure modes** (wrong main signal, stale signal, EPS behaviour with ACC off, driver confusion,
   DM gaps, upstream sync burden) with mitigations; **rollback** plan.
8. **Effort** broken down, and **open questions** for the owner (numbered, answerable with a letter).
9. **Data needed before code**: precise drive-capture additions (buttons to press, states to log).

Cite file paths and commit SHAs. Mark anything not verified as "unverified".

## Report checklist (end your final message with this, filled in)
- [ ] Commit on `wt/mads-proposal` (`git log --oneline tuxpilot..wt/mads-proposal`)
- [ ] Sources inspected (SHAs)
- [ ] Recommended defaults (engagement, brake, lateral-off gesture)
- [ ] Signals: confirmed vs unverified vs missing
- [ ] Open questions for the owner
- [ ] Scratch cleaned up, no background jobs
