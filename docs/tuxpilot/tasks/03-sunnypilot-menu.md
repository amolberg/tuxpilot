# Task 03: sunnypilot feature menu (M3, docs only)

You are a worker on TuxPilot, a personal openpilot fork for an MG4 EV 2022 (comma four). It is stock openpilot
(commaai master at the 1.0.1 release point) plus Lukas Lötkolben's MG4 port in opendbc. The owner wants to
cherry-pick useful sunnypilot (MIT) features *without* merging sunnypilot. Your job is a decision menu.
**No code changes.**

Your tree: `/root/projects/tuxpilot-wt/sp-menu` (git worktree, branch `wt/sp-menu`, based on `tuxpilot`).
You are the only writer in this tree.

## Rules (non-negotiable)
- Commit on `wt/sp-menu` only. **Never push. Never touch `mg-4-custom`.**
- Never write personal names other than the commit identity and credited authors anywhere (real-name public account). Check `git config user.email` is
  `271960157+amolberg@users.noreply.github.com` (set name `Alex Molberg` + that email locally if not).
- No device/car/LAN access. Internet only for git hosts.
- Only add/modify `docs/tuxpilot/SUNNYPILOT-MENU.md` (and, if useful, `docs/tuxpilot/re/` notes).
- Shared box: keep clones blobless (`--filter=blob:none`). Put scratch clones under
  `/root/projects/tuxpilot-wt/scratch/` and delete them when done. Never leave background jobs running.

## Sources
- sunnypilot openpilot side: `https://github.com/sunnypilot/sunnypilot` (`master`; also `dev`). The main
  checkout `/root/projects/tuxpilot` already has these fetched as `sunnypilot/master` and `sunnypilot/dev` (blobless).
  You can `git -C /root/projects/tuxpilot show sunnypilot/master:<path>` or `git ls-tree` from your worktree
  (worktrees share the object store and remotes).
- sunnypilot opendbc side: `https://github.com/sunnypilot/opendbc` `master`, fetched as `sunnypilot/master` in
  `/root/projects/tuxpilot/opendbc_repo` (use `git -C ... show`; **read-only, don't check out anything there**).
- Our MG4 port for comparison: `/root/projects/tuxpilot/opendbc_repo/opendbc/car/mg/`,
  `opendbc/safety/modes/mg_canfd.h`, `opendbc/dbc/mg_canfd.dbc` (read-only).
- Note: sunnypilot is based on a different openpilot version. For each feature, estimate how far it is from our
  base: do its files exist in our tree? Does it depend on sunnypilot-wide infrastructure (`sunnypilot/` params,
  `custom.capnp` / cereal additions, UI framework)?

## Deliverable: `docs/tuxpilot/SUNNYPILOT-MENU.md`
1. Short intro: sunnypilot version/commit inspected, how features are laid out in their tree (e.g.
   `sunnypilot/` dir, `opendbc/sunnypilot/`, `opendbc/safety/sunnypilot/`, params, cereal custom structs, UI),
   and the shared infrastructure most features depend on (and what porting that costs us).
2. **Main table**, one row per feature worth considering (aim for 15–30): name | what it does (1 line) | main
   files/dirs | depends on shared infra (which) | touches safety/CAN TX? (y/n + what) | effort S/M/L |
   MG4 relevance (high/med/low/none + why) | recommendation (take / later / skip).
   Cover at least: MADS, the sunnypilot params/settings UI, Neural Network Lateral Control (NNLC), custom
   longitudinal tuning / speed limit control / speed limit assist / map data, dynamic experimental control,
   auto lane change timer / lane change without nudge, blind-spot-related features (BSM display, lane-change
   blocking), torque lateral tuning tools, turn-signal-based behaviors, developer UI / onroad info panels
   (e.g. "developer UI", visual info), model selector/switching, sound/alert customization, quiet mode,
   hide/brightness settings, offroad features (e.g. forced offroad, max time offroad), Sunnylink / backups (note
   privacy and cloud aspects), OSM/map-based features, fleet/upload controls, and car-specific "sunnypilot
   car" hooks they use per brand.
3. **MADS in detail** (most important section):
   - What MADS does for the driver (engagement model, the main cruise button / LKAS button, disengage on brake
     or not, "unified engagement", pause lateral on blinker, etc.), and which settings exist.
   - Panda side: `opendbc/safety/sunnypilot/mads.h` (or wherever it lives on their master). How it hooks into
     the generic safety (`controls_allowed` vs lateral-only allowed, the flags/params, `safety_param` bits),
     and what each brand's safety mode must do (which callbacks / button detection per brand). Show one or two
     real brand examples (e.g. Hyundai CAN-FD, Toyota) with file paths.
   - openpilot side: `sunnypilot/mads/` (or current path): state machine, selfdrived/controlsd integration,
     events/alerts, params, UI toggles. List the files and the upstream files they patch.
   - **What an MG4 hook would need**: which MG4 CAN signals (from our `mg_canfd.dbc` / carstate: cruise buttons
     `CRUISE_BUTTONS` 481, ACC main state, LKA button?) would drive MADS engagement, what's missing (e.g. is there
     a known LKAS button signal?), what changes in `mg_canfd.h` safety it implies, and the test plan. This feeds a
     future safety proposal; don't write code.
   - Effort estimate and risk notes (safety review needed, this is the biggest-ticket item).
4. A short "suggested first picks" list (3–5 items, low risk, high value for the MG4), with reasoning.
5. Attribution reminder: MIT, keep headers, one feature per commit, the commit links the source commit.

Be concrete: cite file paths and commit SHAs you inspected. Mark anything you're unsure of as "unverified".

## Report checklist (end your final message with this, filled in)
- [ ] Commit(s) on `wt/sp-menu` (`git log --oneline tuxpilot..wt/sp-menu`)
- [ ] sunnypilot commits inspected (openpilot + opendbc SHAs)
- [ ] Number of features in the table; top 3–5 picks
- [ ] MADS: hook points found for MG4; missing signals
- [ ] Scratch cleaned up (paths deleted)
- [ ] Open questions for the owner (numbered, answerable with a letter)
