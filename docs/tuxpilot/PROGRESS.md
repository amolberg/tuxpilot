# TuxPilot progress ledger

Updated at every milestone. "Verified" says how the result was checked.

## Phase 1 milestones

| # | Milestone | Status | Commit (openpilot / opendbc) | Verified how |
|---|---|---|---|---|
| M0 | Foundation | DONE | *(this commit)* | Docs only, no functional change. `git diff` shows only `docs/tuxpilot/**` and the README header. Remotes fetched OK |
| M1 | Signal inventory + RE toolkit | TODO | | |
| M2 | Blind spot (data-gated) | TODO | | |
| M3 | sunnypilot feature menu | TODO | | |
| M4 | Car-screen bridge design | TODO | | |
| M5 | Branding plan | TODO | | |

## Open questions for the owner

1. **Sync to Lukas's `mg4-ev-20261203`?** It restructures the port (`mg_canfd.dbc` → `mg4.dbc`,
   `mg_canfd.h` folded into `mg.h`) and changes safety/controller code.
   (a) stay on `20261111` for now, (b) sync in Phase 2 after a diff review, (c) sync now.

## Blocked on car data

*(none yet)*

## Worker threads

| Task spec | Tree | Status |
|---|---|---|
