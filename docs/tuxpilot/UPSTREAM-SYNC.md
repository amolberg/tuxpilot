# Upstream sync

TuxPilot pulls from three sources: **commaai** (openpilot + opendbc), **Lukas Lötkolben's MG4 port**
(dated `mg4-ev-YYYYMMDD` branches), and **sunnypilot** (cherry-picked features). Our own work is kept
small and isolated (see [PATCHES.md](PATCHES.md)) so syncs stay mechanical.

## Remotes (fetch-only, push URL set to `DISABLED`)

openpilot checkout (`/root/projects/tuxpilot`):

| Remote | URL | Branches fetched |
|---|---|---|
| `origin` | `amolberg/tuxpilot` | all (ours) |
| `upstream` | `commaai/openpilot` | `master`, `release-mici`, `release-tizi`, `nightly` |
| `lukas` | `lukasloetkolben/openpilot` | `mg*` |
| `sunnypilot` | `sunnypilot/sunnypilot` | `master`, `dev` |

opendbc submodule (`opendbc_repo`):

| Remote | URL | Branches fetched |
|---|---|---|
| `origin` | `amolberg/opendbc` | all (ours) |
| `upstream` | `commaai/opendbc` | `master` |
| `lukas` | `lukasloetkolben/opendbc` | `mg*` (dated `mg4-ev-YYYYMMDD`, plus rolling `mg4-ev`) |
| `sunnypilot` | `sunnypilot/opendbc` | `master` |

All remotes use `blob:none` partial clone and `--no-tags`. To re-create them on a fresh clone:

```bash
add() {  # add <name> <url> <branch-glob>...
  local n=$1 u=$2; shift 2
  git remote add "$n" "$u"; git remote set-url --push "$n" DISABLED
  git config remote.$n.partialclonefilter blob:none; git config remote.$n.promisor true; git config remote.$n.tagopt --no-tags
  git config --unset-all remote.$n.fetch
  for b in "$@"; do git config --add remote.$n.fetch "+refs/heads/$b:refs/remotes/$n/$b"; done
}
# openpilot
add upstream   https://github.com/commaai/openpilot.git master release-mici release-tizi nightly
add lukas      https://github.com/lukasloetkolben/openpilot.git 'mg*'
add sunnypilot https://github.com/sunnypilot/sunnypilot.git master dev
# opendbc_repo
(cd opendbc_repo && add upstream https://github.com/commaai/opendbc.git master \
  && add lukas https://github.com/lukasloetkolben/opendbc.git 'mg*' && add sunnypilot https://github.com/sunnypilot/opendbc.git master)
```

## What we track

- **openpilot: commaai `master` at release points**, i.e. the `release: openpilot X.Y` / `bump to X.Y.Z`
  commits that correspond to `release-mici` (the comma four release branch). We do *not* merge
  `release-mici` itself. Release branches are squashed, prebuilt snapshots with unrelated history.
  `master` at the release commit is the same source with real history, so merges and cherry-picks work.
  Current base: `1b90e8067 bump to 1.0.1` (just after `release: openpilot 1.0`).
- **opendbc: whatever commaai opendbc commit Lukas's dated branch is based on.** We do not move opendbc
  independently of the MG4 port. The MG4 port is a rebased stack of about 4 commits on top of commaai
  opendbc, and Lukas rebases and re-dates it as upstream moves.
- **sunnypilot: individual features only**, never a merge. sunnypilot `master` is the source for
  cherry-picks (see below).

## Procedure A: new commaai release (openpilot side)

1. `git fetch upstream lukas` (both repos).
2. Find the release commit on `upstream/master` (`git log --oneline upstream/master | grep -E "release: openpilot|bump to"`).
3. Create a sync branch from `tuxpilot`: `git switch -c sync/op-<version> tuxpilot`.
4. `git merge <release commit>`. Merge, not rebase: we never rewrite pushed history.
5. Resolve conflicts using [PATCHES.md](PATCHES.md) as the checklist. Check that every listed edit is
   still present.
6. Check whether the new openpilot release needs a newer opendbc (compare upstream's `opendbc_repo`
   gitlink). If it does, do Procedure B first and point the gitlink at the result.
7. Run the test gate (below), then merge the sync branch into `tuxpilot` and push.

## Procedure B: new Lukas MG4 dated branch (opendbc side)

Lukas publishes `mg4-ev-YYYYMMDD` branches: the MG4 stack rebased onto a newer commaai opendbc.

1. `cd opendbc_repo && git fetch lukas upstream`.
2. Review what changed in the port:
   `git diff lukas/mg4-ev-<old>..lukas/mg4-ev-<new> -- opendbc/car/mg opendbc/dbc/mg* opendbc/safety/modes/mg* opendbc/safety/tests/test_mg*`.
   Anything under `opendbc/safety/` or `carcontroller.py` changes what is sent to the car. Summarize it
   for the owner before it goes anywhere near the car.
3. List TuxPilot's own opendbc commits (`git log --oneline lukas/mg4-ev-<old>..tuxpilot`).
4. Create `sync/mg4-<new>` from `lukas/mg4-ev-<new>`, then cherry-pick our commits from step 3 one by one
   (`git cherry-pick -x`). This branch is new, so cherry-picking onto it rewrites nothing that was pushed.
5. Run the opendbc test gate, then push `sync/mg4-<new>` to `origin` for review.
6. Updating `tuxpilot` itself: since we never force-push, either merge `sync/mg4-<new>` into
   `tuxpilot` (the history stays honest but carries both old and new MG4 stacks), or publish it as a
   new branch and move the openpilot gitlink to it. Pick one per sync and record it in PROGRESS.md.
7. Push opendbc first, then bump the `opendbc_repo` gitlink on openpilot `tuxpilot` in a separate commit.

> Known pending: `mg4-ev-20261203` restructures the port (`mg_canfd.dbc` → `mg4.dbc`, `mg_canfd.h`
> folded into `mg.h`, new `test_mg4.py`). We are on `mg4-ev-20261111`. Syncing changes safety code,
> so it needs the owner's go. See PROGRESS.md open questions.

## Procedure C: cherry-pick a sunnypilot feature

1. Pick the feature from [SUNNYPILOT-MENU.md](SUNNYPILOT-MENU.md) (the owner chooses).
2. Find the source commits on `sunnypilot/master` (and `sunnypilot/opendbc` `master` if it has a car side).
3. Branch `feat/<name>` from `tuxpilot`. Port **one feature per commit**. Keep sunnypilot's
   copyright/attribution headers. The commit message links the source commit(s), e.g.
   `Source: https://github.com/sunnypilot/sunnypilot/commit/<sha>`.
4. Prefer putting the code under `tuxpilot/` (or keep sunnypilot's `sunnypilot/` path if many files
   reference it). Every upstream file touched goes into PATCHES.md.
5. If the feature touches panda safety, CAN TX, or steering/accel limits (MADS does), write a proposal
   in `proposals/` first and wait for an explicit go.

## Test gate (before anything reaches the car)

Nothing is promoted to `mg-4-custom` until all of these pass:

1. **opendbc**: in `opendbc_repo`:
   ```bash
   export PYTHONPATH=$PWD UV_PROJECT_ENVIRONMENT=$PWD/.venv; uv sync --all-extras --all-groups --inexact; source .venv/bin/activate
   ruff check .
   python -m unittest opendbc.safety.tests.test_mg_canfd opendbc.safety.tests.test_mg \
     opendbc.can.tests.test_checksums opendbc.car.tests.test_car_interfaces 2>&1 | grep -E '^(Ran|OK|FAILED)'
   ```
   Add the TuxPilot MG tests (`opendbc/car/mg/tests/`) to that list as they land. After a sync to
   `mg4-ev-20261203`+, `test_mg_canfd` becomes `test_mg4`.
2. **TuxPilot unit tests**: `python -m pytest tuxpilot/` (or `unittest`, depending on the module).
3. **Replay check**: run carstate over a recorded MG4 route and compare the key `CarState` fields
   against the previous build (toolkit in `tuxpilot/tools/`). The goal is no unexpected diffs.
4. **Diff review**: every change under `opendbc/safety/`, `carcontroller.py` or anything else that sends
   to the car is listed and explained in the promotion note.
5. **Owner OK**, then the branch is promoted to `mg-4-custom` (by the device maintainer, not by dev threads).
