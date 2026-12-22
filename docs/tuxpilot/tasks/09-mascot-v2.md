# Task 09: TuxPilot mascot v2, animated, identical on comma four and MG Utility (M13)

You are a worker on TuxPilot (personal openpilot fork, MG4 EV 2022, comma four). The owner rejected the v1 mascot
(`tuxpilot/assets/mascot.svg`, a flat clip-art penguin with goggles) as low quality. Build v2.

**The binding brief is `.ref/MASCOT.md` in the main checkout: `/root/projects/tuxpilot/.ref/MASCOT.md` (it is not
in git; read it from that path). Read it fully and implement all of it.** This spec adds process rules only.

Your tree: `/root/projects/tuxpilot-wt/mascot` (git worktree, branch `wt/mascot`, based on `tuxpilot`). Only writer.

## Rules (non-negotiable)
- Commit on `wt/mascot` only. **Never push. Never touch `mg-4-custom`.** No amend/rebase after committing.
- Never write personal names or aliases of the owner or the assistant anywhere; identity is preconfigured, check
  `git config user.email` (`271960157+amolberg@users.noreply.github.com`; set name `Alex Molberg` locally if needed).
- No device/car/LAN access. Internet only for git hosts / PyPI (dev-only renderer deps).
- **Original artwork only.** Don't copy, trace or derive from the Larry Ewing Tux artwork or any other existing
  mascot/character art. Draw it yourself in SVG.
- **Never Git LFS** under `tuxpilot/assets/**` (already overridden in `.gitattributes`). The docs previews under
  `docs/tuxpilot/mascot/` must not be LFS either. The upstream `*.png`/`*.svg`/`*.gif` rules would catch them, so add
  a `.gitattributes` override for `docs/tuxpilot/mascot/** -filter -diff -merge binary` after the LFS lines (same
  style as the existing `tuxpilot/assets/**` line) and list it in `docs/tuxpilot/PATCHES.md`. Before each commit
  check `git ls-files -- ':(attr:filter=lfs)tuxpilot/' ':(attr:filter=lfs)docs/tuxpilot/'` prints nothing.
  Size budget: all sprite sheets ≤ ~3 MB total; previews and rounds small (keep docs/tuxpilot/mascot/ ≤ ~3 MB too).
- Renderer and image tools (cairosvg/resvg, Pillow, oxipng, etc.) only in a dev venv inside your tree (not
  committed). The device never needs them: it only loads the committed PNG sheets and `sheets.json`.
- Keep the existing public API working: `tuxpilot.branding.mascot_path(size)` (returns None unless a real PNG) and
  `tuxpilot/tests/test_branding.py` (update the tests for the new assets; keep the LFS and PNG-magic tests).
  Replace the v1 files (`mascot.svg`, `mascot_{64,96,180}.png`) with v2 exports as the brief lists.
- comma four UI: animations only on the About page and the offroad "starting" view, **never** on the onroad/driving
  view or in alerts. Keep the upstream hooks one-liners and list any upstream edit in PATCHES.md.
- No full SCons build; the mici UI can't be rendered here. Test the player logic with unit tests (fake texture /
  draw callables injected), as the brief says.
- **Review loop (required):** at least 3 render rounds. After each round, **open your own contact sheet PNG and look
  at it critically** against the brief's quality bar (silhouette at 64 px, eyes/highlights, beak, proportions with
  the head about 45 %, shading, outline consistency, goggles/headset detail, animation readability across frames).
  Write a short self-critique per round in `docs/tuxpilot/mascot/rounds/NOTES.md`, and keep
  `rounds/round{1,2,3}.png`. Don't stop at 3 if it still looks amateurish.
- Never leave background jobs running. Delete scratch outside your tree.

## Deliverables (summary; details in the brief)
- `tuxpilot/assets/mascot/`: part SVGs, `rig.json`, `anim/*.json`, `build.py`, the sprite sheets (64/128/256 px per
  frame) + `sheets.json`, static `mascot.svg` + `mascot_{64,96,180,256,512}.png` (put the static exports where
  `branding.py` expects them, or update `branding.py` accordingly).
- `tuxpilot/ui/mascot.py` sprite-sheet player + tests; wired into the About page (`wave` then `idle`) and the offroad
  "starting" view (`thinking`).
- `docs/tuxpilot/MASCOT-PLAYER.md` (manifest format, timing rule `frame = floor(t*fps) mod n`, a reference Compose
  snippet; no Kotlin files).
- `docs/tuxpilot/mascot/preview.png`, a GIF/WebP per clip, `rounds/`.
- A reproducible build: `python tuxpilot/assets/mascot/build.py` regenerates sheets, manifest, statics and previews
  byte-identically (or document why not), plus a test that `sheets.json` matches the files on disk.

## Report checklist (end your final message with this, filled in)
- [ ] Commits on `wt/mascot` (`git log --oneline tuxpilot..wt/mascot`)
- [ ] Rounds: what changed between round 1, 2, 3 (+ more), with the contact sheet paths
- [ ] Asset sizes (sheets total, docs/mascot total) and the LFS check output
- [ ] Test commands + output (player tests, branding tests, full `pytest tuxpilot`)
- [ ] Upstream files touched
- [ ] Renderer/tools used (dev-only), how to rebuild
- [ ] Scratch cleaned up, no background jobs
