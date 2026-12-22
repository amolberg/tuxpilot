# TuxPilot branding plan

Status: **v1 implemented (M11, Phase 2)**. Done: the home title "TuxPilot"; the version line left stock (upstream
version visible); "TuxPilot starting"; an About TuxPilot settings page (mascot, tagline **sudo drive**, versions,
credits, sunnypilot acknowledgment); an original penguin mascot. **Mascot v2 (M13)** replaces the v1 clip-art
penguin: a rigged, animated co-pilot (`tuxpilot/assets/mascot/`, static `mascot.svg` + 64/96/180/256/512 px PNGs, and
six clips as sprite sheets shared 1:1 with the MG Utility plugin, see [MASCOT-PLAYER.md](MASCOT-PLAYER.md)). It
animates only on the About page (`wave`, then `idle`) and the offroad "starting" view (`thinking`). Not done (open choices): the startup spinner and the sound pack. Alerts and the onroad HUD are untouched.
Constants live in `tuxpilot/branding.py`. **Not verified on a device and no screenshot**: the mici UI needs built
native parts (msgq, raylib) to render, which this PC doesn't have without a full build. Checks are offline unit
tests (`tuxpilot/tests/test_branding.py`) and `ruff`.

## Tone

- **Linux/Tux meme, tasteful.** This lives on a real-name public GitHub account and in a real car. Playful wording
  in places where nothing's at stake (home screen, about, offroad idle, the TuxPilot settings page). **Zero jokes
  in anything safety-related**: alerts, warnings, disengagement and driver-monitoring texts stay stock word for word.
- Name: **TuxPilot** (capital T and P). Tagline (owner decision, exact text): **sudo drive**
- Mascot: an **original** penguin drawing (flat, 2-3 colors, readable at 64 px), e.g. a penguin with
  comma-style steering wheel or aviator goggles. Credit Tux's creator (Larry Ewing) as the inspiration in the
  README, but don't ship the original Tux artwork itself. No comma.ai logo, and no suggestion that comma.ai
  endorses the fork.

## Where the name/mascot can appear (comma four `mici` UI)

| # | Place | File(s) | Change | Risk |
|---|---|---|---|---|
| 1 | Home screen title ("openpilot", 96 px) | `openpilot/selfdrive/ui/mici/layouts/home.py` (`self._openpilot_label`) | "TuxPilot", plus an optional small mascot icon next to it | Low |
| 2 | Version / branch line on home | `home.py` `_get_version_text()` (reads `Version`, branch, commit) | "TuxPilot 1.0.1 · openpilot 1.0.1 · tuxpilot@abc123". Keep the upstream version visible for support/debugging | Low |
| 3 | Offroad idle on the onroad view ("openpilot starting", "to use openpilot") | `openpilot/selfdrive/ui/mici/onroad/augmented_road_view.py` | "TuxPilot starting" / "booting TuxPilot…". Keep "can't start" texts factual | Low |
| 4 | Status icon row on home (USB, mic, chestnut…) | `home.py` icon list, `openpilot/selfdrive/assets/icons_mici/` | Optional small penguin badge when on a TuxPilot branch | Low |
| 5 | TuxPilot settings page (new) | new `tuxpilot/ui/settings.py`, hooked from `openpilot/selfdrive/ui/mici/layouts/settings/settings.py` | Header with the mascot, "About TuxPilot" (credits, versions, links), later toggles (bridge pairing, sound pack, Kernel Panic) | Low |
| 6 | Startup spinner logo | `openpilot/selfdrive/assets/images/spinner_comma.png` (used by `openpilot/system/ui/spinner.py`) | Penguin in place of the comma mark during the openpilot startup/build spinner. This is openpilot's spinner, **not** the AGNOS boot splash | Low–med (shown during updates too; keep it obviously a loading screen) |
| 7 | Onroad HUD | `openpilot/selfdrive/ui/mici/onroad/*.py` | **Nothing by default.** At most a tiny static mascot when idle, never while engaged. The onroad view stays information-only | Avoid |
| 8 | Alert texts | `openpilot/selfdrive/selfdrived/events.py` | **Unchanged.** "openpilot Unavailable", "TAKE CONTROL" etc. stay stock (clarity, plus upstream merges) | Don't touch |
| 9 | Sounds (sound pack) | `openpilot/selfdrive/assets/sounds/*.wav`, mapped in `openpilot/selfdrive/ui/soundd.py` `sound_list` | Optional TuxPilot pack loaded from `tuxpilot/assets/sounds/<pack>/` (see below) | Medium, needs rules |
| 10 | Release notes / "what's new" | `RELEASES.md` is upstream's; TuxPilot notes go in `docs/tuxpilot/CHANGELOG.md` | Shown in the TuxPilot settings page, not by replacing `RELEASES.md` | Low |
| 11 | Repo/GitHub | top-level `README.md` header (done in M0), repo description, social preview image | The mascot as the social preview | Low |
| 12 | Car-screen app | MG Utility "Comma" plugin (Phase 4) | Uses the same mascot/name; the app's own assets | Low |

## What stays stock (and why)

- **AGNOS boot splash/logo** (bootloader + AGNOS image, not in this repo): we don't build or flash AGNOS.
- **Setup/installer screens** (`openpilot/system/ui/mici_setup.py`, `tici_setup.py`): they run before our branch is
  installed, and they're comma's installer flow.
- **All alert/event texts and alert sounds' semantics** (`events.py`, alert timing, which sound plays for which
  alert).
- **Driver-monitoring UI and texts.**
- **comma.ai names, trademarks and legal texts** (FCC modal `openpilot/selfdrive/assets/offroad/mici_fcc.html`,
  terms, training guide).
- **Translations** (`openpilot/selfdrive/ui/translations/`): no new strings in the translation files. TuxPilot
  strings are English-only literals in TuxPilot files.

## Sound pack rules (Phase 3)

- Format required by `soundd`: **mono, 16-bit PCM WAV, 48 kHz** (asserted in `soundd.load_sounds`).
- One file per stock sound name (`engage.wav`, `disengage.wav`, `refuse.wav`, `warning.wav`, `pre_alert.wav`,
  `critical.wav`, `critical_max.wav`, `dm_warning.wav`, `dm_critical.wav`, `dm_critical_max.wav`). A missing file
  falls back to stock.
- **Only `engage`, `disengage`, `refuse` and `pre_alert` may be swapped for fun ones** (e.g. a short "boot" chime
  for engage, a soft "logout" for disengage). Warnings, critical and every driver-monitoring sound **stay stock**,
  because they have to stay instantly recognizable as urgent. Similar length (±30 %), similar loudness (normalized
  so peak level is no lower than stock's).
- Implementation idea: a `TuxSoundPack` param selects a directory, and `soundd` loads from it with per-file
  fallback. That's a small patch to `soundd.load_sounds`, listed in PATCHES.md. It's not a proposal-gate item
  (nothing is sent to the car), but it gets the same review rigor.
- Sounds must be original or properly licensed (CC0/CC-BY with credit in `docs/tuxpilot/README.md`). No ripped
  meme audio.

## Implementation sketch (Phase 3, for scoping)

1. `tuxpilot/branding.py`: constants (name, tagline, version string builder, asset paths), all in one place.
2. Small upstream patches: `home.py` (title + version text), `augmented_road_view.py` (two idle strings),
   `settings.py` (add the TuxPilot page), optionally `spinner.py` (texture path) and `soundd.py` (pack loader).
   Each one gets a PATCHES.md entry. Keep every patch a one-to-three-line call into `tuxpilot/branding.py`, so
   upstream merges stay trivial.
3. Assets in `tuxpilot/assets/` (mascot: `tuxpilot/assets/mascot/`, static PNGs at 64/96/180/256/512 px and the
   animated sprite sheets; a spinner would use the 512 px one).
4. A UI screenshot check with openpilot's UI test tooling (`openpilot/selfdrive/ui/tests/`), so the branded
   screens render.

## Open questions for the owner

1. Home title: (a) "TuxPilot", (b) "TuxPilot" + small mascot, (c) keep "openpilot" and add a "TuxPilot" sub-line.
2. Startup spinner: (a) penguin, (b) keep the comma spinner.
3. Sound pack scope: (a) engage/disengage/refuse/pre-alert only (recommended), (b) no sound changes, (c) discuss more.
