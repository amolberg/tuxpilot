"""TuxPilot: mascot v2 tests (M13). Offline, no UI build and no renderer needed: the sprite-sheet player runs with an
injected fake texture loader, draw function and clock; the build's rig and clips are checked as data."""
import hashlib
import importlib.util
import json
import os
import struct
import tempfile
import unittest

from tuxpilot import branding
from tuxpilot.ui import mascot

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MASCOT_DIR = branding.MASCOT_DIR
DOCS_MASCOT = os.path.join(REPO, "docs", "tuxpilot", "mascot")
CLIPS = {"idle": True, "wave": False, "happy": False, "thinking": True, "sleep": True, "alert-sad": False}  # name -> loop
SIZE_BUDGET = 3 * 1000 * 1000  # bytes, "about 3 MB" for all sheets, and for docs/tuxpilot/mascot/


def png_size(path: str) -> tuple[int, int]:
  with open(path, "rb") as f:
    head = f.read(24)
  assert head[:8] == branding.PNG_MAGIC, path
  return struct.unpack(">II", head[16:24])


def load_build():
  spec = importlib.util.spec_from_file_location("tuxpilot_mascot_build", os.path.join(MASCOT_DIR, "build.py"))
  mod = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(mod)
  return mod


def dir_bytes(path: str) -> int:
  return sum(os.path.getsize(os.path.join(d, f)) for d, _, files in os.walk(path) for f in files)


class FakeTexture:
  def __init__(self, width: int, height: int):
    self.width, self.height = width, height


class FakeClock:
  def __init__(self):
    self.t = 100.0

  def __call__(self) -> float:
    return self.t


class Recorder:
  """Fake texture loader + draw function."""
  def __init__(self, size_override=None, raise_on_load=False):
    self.loads: list[str] = []
    self.draws: list[tuple] = []
    self.size_override = size_override
    self.raise_on_load = raise_on_load

  def load(self, path: str):
    self.loads.append(path)
    if self.raise_on_load:
      raise RuntimeError("GPU says no")
    w, h = png_size(path)
    return FakeTexture(*(self.size_override or (w, h)))

  def draw(self, tex, src, dst):
    self.draws.append((tex, src, dst))


class Rect:
  def __init__(self, x, y, width, height):
    self.x, self.y, self.width, self.height = x, y, width, height


def frames_drawn(draws: list[tuple], sheet: mascot.Sheet) -> list[int]:
  """Frame indices back from the source rects that were drawn."""
  return [(src[1] // sheet.frame_h) * sheet.cols + src[0] // sheet.frame_w for _, src, _ in draws]


class TestManifestOnDisk(unittest.TestCase):
  def test_sheets_json_matches_files(self):
    with open(mascot.MANIFEST) as f:
      data = json.load(f)
    self.assertEqual(set(data["clips"]), set(CLIPS))
    self.assertEqual(data["sizes"], [64, 128, 256])
    total = 0
    for name, c in data["clips"].items():
      self.assertEqual(c["fps"], 30, name)
      self.assertEqual(c["loop"], CLIPS[name], name)
      self.assertEqual(set(c["sheets"]), {"64", "128", "256"}, name)
      for size, s in c["sheets"].items():
        path = os.path.join(mascot.SHEETS_DIR, s["file"])
        with open(path, "rb") as f:
          blob = f.read()
        self.assertEqual(hashlib.sha256(blob).hexdigest(), s["sha256"], f"{path} is stale, rerun build.py")
        self.assertEqual(len(blob), s["bytes"], path)
        self.assertEqual(png_size(path), (s["width"], s["height"]), path)
        self.assertEqual((s["frame_w"], s["frame_h"]), (int(size), int(size)))
        self.assertEqual((s["cols"] * s["frame_w"], s["rows"] * s["frame_h"]), (s["width"], s["height"]))
        self.assertGreaterEqual(s["cols"] * s["rows"], c["frames"])
        self.assertLess((s["rows"] - 1) * s["cols"], c["frames"])  # no spare row
        self.assertLessEqual(s["width"], 4096)
        total += len(blob)
    # nothing on disk that the manifest doesn't list
    listed = {s["file"] for c in data["clips"].values() for s in c["sheets"].values()} | {"sheets.json"}
    self.assertEqual(set(os.listdir(mascot.SHEETS_DIR)), listed)
    self.assertLess(total, SIZE_BUDGET)

  def test_manifest_matches_clip_sources(self):
    clips = mascot.load_manifest()
    self.assertIsNotNone(clips)
    for name in CLIPS:
      with open(os.path.join(MASCOT_DIR, "anim", f"{name}.json")) as f:
        src = json.load(f)
      self.assertEqual((clips[name].fps, clips[name].frames, clips[name].loop), (src["fps"], src["frames"], src["loop"]), name)

  def test_docs_previews(self):
    for name in [*CLIPS, "preview"]:
      ext = "png" if name == "preview" else "gif"
      self.assertTrue(os.path.isfile(os.path.join(DOCS_MASCOT, f"{name}.{ext}")), name)
    for n in (1, 2, 3):
      self.assertTrue(os.path.isfile(os.path.join(DOCS_MASCOT, "rounds", f"round{n}.png")))
    self.assertTrue(os.path.isfile(os.path.join(DOCS_MASCOT, "rounds", "NOTES.md")))
    self.assertLess(dir_bytes(DOCS_MASCOT), SIZE_BUDGET)


class TestRigAndClips(unittest.TestCase):
  """build.py's rig and clip data (pure Python; rendering itself needs the dev venv)."""
  @classmethod
  def setUpClass(cls):
    cls.build = load_build()
    cls.rig = cls.build.Rig()
    cls.clips = cls.build.load_clips(cls.rig)

  def svg(self, clip: str, frame: int) -> str:
    return self.build.compose_svg(self.rig, self.clips[clip].pose(self.rig, frame))

  def test_loops_are_seamless(self):
    for name, loop in CLIPS.items():
      if loop:
        clip = self.clips[name]
        self.assertEqual(self.svg(name, 0), self.svg(name, clip.frames), name)

  def test_one_shots_end_at_rest(self):
    # wave hands over to idle without a jump; happy and alert-sad end where idle starts too
    for name in ("wave", "happy", "alert-sad"):
      self.assertEqual(self.svg(name, self.clips[name].frames - 1), self.svg("idle", 0), name)

  def test_brief_clip_lengths(self):
    idle = self.clips["idle"]
    self.assertTrue(3.0 <= idle.frames / idle.fps <= 5.0)  # one blink per loop: every 3-5 s
    blink = idle.tracks["eyes_closed"]["opacity"]
    self.assertEqual(sum(1 for k in blink if k[1] == 1), 1)

  def test_parts_are_original_and_complete(self):
    for name in ("body", "belly", "head", "eye_L", "eye_R", "pupil_L", "pupil_R", "lid_L", "lid_R", "beak_upper",
                 "beak_lower", "flipper_L", "flipper_R", "feet", "goggles", "wheel"):
      self.assertIn(name, self.rig.parts)
      with open(os.path.join(MASCOT_DIR, self.rig.parts[name]["file"])) as f:
        self.assertIn("Original artwork drawn for TuxPilot", f.read())


class TestTiming(unittest.TestCase):
  def test_frame_index(self):
    self.assertEqual(mascot.frame_index(0.0, 30, 120, True), 0)
    self.assertEqual(mascot.frame_index(0.999 / 30, 30, 120, True), 0)
    self.assertEqual(mascot.frame_index(1 / 30, 30, 120, True), 1)
    self.assertEqual(mascot.frame_index(4.0, 30, 120, True), 0)  # wraps after 120 frames
    self.assertEqual(mascot.frame_index(4.5, 30, 120, True), 15)
    self.assertEqual(mascot.frame_index(10.0, 30, 48, False), 47)  # one-shot holds its last frame
    self.assertEqual(mascot.frame_index(-1.0, 30, 48, False), 0)

  def test_pick_size_and_source_rect(self):
    self.assertEqual(mascot.pick_size([64, 128, 256], 96), 128)
    self.assertEqual(mascot.pick_size([256, 64, 128], 64), 64)
    self.assertEqual(mascot.pick_size([64, 128, 256], 999), 256)
    sheet = mascot.Sheet("x.png", 128, 128, 32, 4, 4096, 512)
    self.assertEqual(mascot.source_rect(sheet, 0), (0, 0, 128, 128))
    self.assertEqual(mascot.source_rect(sheet, 33), (128, 128, 128, 128))


class TestLoadManifest(unittest.TestCase):
  def write(self, tmp: str, data) -> str:
    path = os.path.join(tmp, "sheets.json")
    with open(path, "w") as f:
      f.write(data if isinstance(data, str) else json.dumps(data))
    return path

  def good(self):
    return {"version": 1, "clips": {"idle": {"fps": 30, "frames": 3, "loop": True, "sheets": {
      "64": {"file": "idle_64.png", "frame_w": 64, "frame_h": 64, "cols": 3, "rows": 1, "width": 192, "height": 64}}}}}

  def test_parse(self):
    with tempfile.TemporaryDirectory() as tmp:
      clips = mascot.load_manifest(self.write(tmp, self.good()))
      self.assertEqual(clips["idle"].sheets[64].path, os.path.join(tmp, "idle_64.png"))
      self.assertAlmostEqual(clips["idle"].duration, 0.1)

  def test_bad_manifests_give_none(self):
    with tempfile.TemporaryDirectory() as tmp:
      self.assertIsNone(mascot.load_manifest(os.path.join(tmp, "missing.json")))
      self.assertIsNone(mascot.load_manifest(self.write(tmp, "{not json")))
      self.assertIsNone(mascot.load_manifest(self.write(tmp, "version https://git-lfs.github.com/spec/v1\n")))
      self.assertIsNone(mascot.load_manifest(self.write(tmp, [1, 2])))
      for breakit in (lambda d: d.update(version=2),
                      lambda d: d["clips"]["idle"].update(fps=0),
                      lambda d: d["clips"]["idle"].update(frames="3"),
                      lambda d: d["clips"]["idle"].update(frames=4),  # more frames than cells
                      lambda d: d["clips"]["idle"]["sheets"]["64"].update(width=200),  # grid doesn't match
                      lambda d: d["clips"]["idle"].update(sheets={}),
                      lambda d: d["clips"]["idle"].pop("loop")):
        data = self.good()
        breakit(data)
        self.assertIsNone(mascot.load_manifest(self.write(tmp, data)), data)


class TestPlayer(unittest.TestCase):
  def setUp(self):
    self.clock = FakeClock()
    self.rec = Recorder()
    self.clips = mascot.load_manifest()

  def player(self, sequence=("wave", "idle"), size=96, **kw):
    kw.setdefault("load_texture", self.rec.load)
    return mascot.MascotPlayer(sequence, size, draw=self.rec.draw, clock=self.clock, **kw)

  def step(self, p, seconds: float, rect=None):
    self.clock.t += seconds
    return p.render(rect or Rect(0, 0, 96, 96))

  def test_wave_then_idle(self):
    p = self.player()
    wave = self.clips["wave"]
    self.assertTrue(p.render(Rect(0, 0, 96, 96)))
    self.step(p, 0.5 / 30)  # sample mid-frame from here on, away from the floor() boundaries
    for _ in range(wave.frames + 30):  # 30 fps draws: the whole wave and one second of idle
      self.step(p, 1 / 30)
    self.assertTrue(all(path.endswith("_128.png") for path in self.rec.loads))  # 96 px -> the 128 px sheets
    self.assertEqual([os.path.basename(x) for x in self.rec.loads], ["wave_128.png", "idle_128.png"])
    names = [tex for tex, _, _ in self.rec.draws]
    first_idle = next(i for i, tex in enumerate(names) if tex is not names[0])
    self.assertEqual(first_idle, wave.frames + 1)  # frame 0 drawn twice (t=0 and mid-frame), then one draw per frame
    self.assertEqual(frames_drawn(self.rec.draws[1:first_idle], wave.sheets[128]), list(range(wave.frames)))
    idle_sheet = self.clips["idle"].sheets[128]
    _, src, _ = self.rec.draws[first_idle]
    self.assertEqual(src[:2], (0, 0))  # idle starts at its frame 0
    self.assertIs(self.rec.draws[-1][0], self.rec.draws[first_idle][0])
    self.assertEqual(self.rec.draws[-1][1][2:], (idle_sheet.frame_w, idle_sheet.frame_h))

  def test_wall_clock_not_frame_count(self):
    p = self.player(("idle",), 64)
    p.render(Rect(0, 0, 64, 64))
    self.step(p, 0.21)  # one slow UI frame of 210 ms advances 6 animation frames
    self.assertEqual(self.rec.draws[-1][1][:2], (6 * 64, 0))

  def test_paused_while_hidden(self):
    p = self.player(("idle",), 64)
    p.render(Rect(0, 0, 64, 64))
    self.step(p, 0.11)  # frame 3
    self.step(p, 30.0)  # hidden for 30 s: doesn't count
    self.assertEqual(self.rec.draws[-1][1][:2], (3 * 64, 0))
    p.pause()
    self.step(p, 0.11)  # explicitly paused: the gap doesn't count either
    self.assertEqual(self.rec.draws[-1][1][:2], (3 * 64, 0))
    self.step(p, 0.11)  # 0.22 s visible: frame 6
    self.assertEqual(self.rec.draws[-1][1][:2], (6 * 64, 0))

  def test_restart_on_show(self):
    p = self.player(restart_on_show=True)
    p.render(Rect(0, 0, 96, 96))
    for _ in range(60):  # 2 s: past the wave, into idle
      self.step(p, 1 / 30)
    self.assertTrue(self.rec.draws[-1][0] is not self.rec.draws[0][0])
    self.step(p, 5.0)  # page closed and opened again: waves again from frame 0
    self.assertIs(self.rec.draws[-1][0], self.rec.draws[0][0])
    self.assertEqual(self.rec.draws[-1][1][:2], (0, 0))

  def test_fit_and_center(self):
    p = self.player(("idle",), 128)
    p.render(Rect(10, 20, 300, 100))
    self.assertEqual(self.rec.draws[-1][2], (10 + 100, 20, 100, 100))

  def test_missing_manifest_draws_nothing(self):
    with tempfile.TemporaryDirectory() as tmp:
      p = self.player(manifest=os.path.join(tmp, "sheets.json"))
      self.assertFalse(p.render(Rect(0, 0, 96, 96)))
      self.assertIsNone(p.tick())
    self.assertEqual((self.rec.loads, self.rec.draws), ([], []))

  def test_unknown_clip_draws_nothing(self):
    self.assertFalse(self.player(("moonwalk",)).render(Rect(0, 0, 96, 96)))
    self.assertFalse(self.player(()).render(Rect(0, 0, 96, 96)))

  def test_lfs_pointer_sheet_draws_nothing(self):
    with tempfile.TemporaryDirectory() as tmp:
      with open(mascot.MANIFEST) as f:
        data = json.load(f)
      with open(os.path.join(tmp, "sheets.json"), "w") as f:
        json.dump(data, f)
      with open(os.path.join(tmp, "idle_64.png"), "w") as f:
        f.write("version https://git-lfs.github.com/spec/v1\noid sha256:" + "0" * 64 + "\nsize 1\n")
      p = self.player(("idle",), 64, manifest=os.path.join(tmp, "sheets.json"))
      for _ in range(3):
        self.assertFalse(self.step(p, 1 / 30))
    self.assertEqual((self.rec.loads, self.rec.draws), ([], []))  # never handed to the texture loader

  def test_wrong_size_texture_draws_nothing(self):
    self.rec.size_override = (10, 10)
    p = self.player(("idle",), 64)
    self.assertFalse(p.render(Rect(0, 0, 64, 64)))
    self.assertFalse(self.step(p, 1 / 30))
    self.assertEqual(len(self.rec.loads), 1)  # not retried every frame

  def test_texture_load_error_draws_nothing(self):
    self.rec.raise_on_load = True
    p = self.player(("idle",), 64)
    self.assertFalse(p.render(Rect(0, 0, 64, 64)))
    self.assertFalse(self.step(p, 1 / 30))
    self.assertEqual(len(self.rec.loads), 1)
    self.assertEqual(self.rec.draws, [])


class TestStartingView(unittest.TestCase):
  def setUp(self):
    self.clock = FakeClock()
    self.rec = Recorder()
    self._saved = mascot._starting_player
    mascot._starting_player = mascot.MascotPlayer(("thinking",), mascot.STARTING_SIZE, load_texture=self.rec.load,
                                                  draw=self.rec.draw, clock=self.clock)

  def tearDown(self):
    mascot._starting_player = self._saved

  def test_only_on_starting_text(self):
    screen = Rect(0, 0, 536, 240)
    for text in ("start the car", "openpilot can't start", ""):
      mascot.draw_starting(screen, text)
    self.assertEqual(self.rec.draws, [])
    mascot.draw_starting(screen, branding.starting_text())
    self.assertEqual(len(self.rec.draws), 1)
    _, src, dst = self.rec.draws[0]
    self.assertEqual(src, (0, 0, 128, 128))  # thinking, frame 0, the 128 px sheet drawn 1:1
    self.assertEqual(dst, (536 - 128 - 8, 240 - 128 - 4, 128, 128))  # bottom-right corner, inside the screen
    self.assertTrue(self.rec.loads[0].endswith("thinking_128.png"))


class TestHooks(unittest.TestCase):
  def read(self, *parts: str) -> str:
    with open(os.path.join(REPO, *parts)) as f:
      return f.read()

  def test_starting_hook_is_offroad_only(self):
    src = self.read("openpilot", "selfdrive", "ui", "mici", "onroad", "augmented_road_view.py").splitlines()
    hooks = [i for i, line in enumerate(src) if "mascot." in line]
    self.assertEqual(len(hooks), 1)
    i = hooks[0]
    self.assertIn("mascot.draw_starting(self.rect, self._offroad_label.text)", src[i])
    # inside `if not ui_state.started:` of _render, before that branch's `return` (so never on the driving view)
    start = max(j for j in range(i) if src[j].strip() == "if not ui_state.started:")
    end = next(j for j in range(i, len(src)) if src[j].strip() == "return")
    self.assertTrue(start < i < end)
    self.assertGreater(len(src[i]) - len(src[i].lstrip()), len(src[start]) - len(src[start].lstrip()))
    self.assertTrue(all("def " not in src[j] for j in range(start, end)))

  def test_no_mascot_in_alerts_or_hud(self):
    onroad = os.path.join(REPO, "openpilot", "selfdrive", "ui", "mici", "onroad")
    for f in os.listdir(onroad):
      if f.endswith(".py") and f != "augmented_road_view.py":
        self.assertNotIn("mascot", self.read(onroad, f).lower(), f)
    self.assertNotIn("mascot", self.read("openpilot", "selfdrive", "selfdrived", "events.py").lower())

  def test_about_page_uses_wave_then_idle(self):
    about = self.read("tuxpilot", "ui", "about.py")
    self.assertIn('MascotPlayer(("wave", "idle")', about)
    self.assertIn("restart_on_show=True", about)


if __name__ == "__main__":
  unittest.main()
