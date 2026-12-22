"""TuxPilot mascot sprite-sheet player for the comma four (mici, raylib) UI.

Plays the clips from tuxpilot/assets/mascot/sheets/ (sheets.json + PNG sprite sheets made by build.py). The MG Utility
plugin ships the same files and uses the same timing rule (docs/tuxpilot/MASCOT-PLAYER.md):

  frame = floor(t * fps) mod frames      (loop)
  frame = min(floor(t * fps), frames - 1) (one-shot: holds the last frame)

t is wall-clock time (time.monotonic) the clip has been visible: the clock pauses while the player isn't drawn.
Only used on the About page and the offroad "starting" view, never on the onroad/driving view or in alerts.
A missing or corrupt manifest or sheet means no mascot (nothing drawn), never a crash.
"""
import json
import math
import os
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from tuxpilot import branding

SHEETS_DIR = os.path.join(branding.ASSETS_DIR, "mascot", "sheets")
MANIFEST = os.path.join(SHEETS_DIR, "sheets.json")
MAX_GAP_S = 0.25  # a longer gap between two draws means the player was hidden: that time doesn't count
STARTING_SIZE = 128  # px, the offroad "starting" view; drawn 1:1 from the 128 px sheet (crisp and cheap on the CPU)


@dataclass(frozen=True)
class Sheet:
  path: str
  frame_w: int
  frame_h: int
  cols: int
  rows: int
  width: int
  height: int


@dataclass(frozen=True)
class Clip:
  name: str
  fps: int
  frames: int
  loop: bool
  sheets: dict[int, Sheet]

  @property
  def duration(self) -> float:
    return self.frames / self.fps


def _pos_int(v: Any) -> int:
  if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
    raise ValueError(f"not a positive int: {v!r}")
  return v


def load_manifest(path: str = MANIFEST) -> dict[str, Clip] | None:
  """Parse sheets.json. None if it is missing, not JSON or not in the expected shape."""
  try:
    with open(path) as f:
      data = json.load(f)
    if data.get("version") != 1:
      raise ValueError("unknown manifest version")
    base = os.path.dirname(os.path.abspath(path))
    clips = {}
    for name, c in data["clips"].items():
      sheets = {}
      for size, s in c["sheets"].items():
        sheet = Sheet(os.path.join(base, os.path.basename(str(s["file"]))), _pos_int(s["frame_w"]), _pos_int(s["frame_h"]),
                      _pos_int(s["cols"]), _pos_int(s["rows"]), _pos_int(s["width"]), _pos_int(s["height"]))
        if sheet.cols * sheet.frame_w != sheet.width or sheet.rows * sheet.frame_h != sheet.height:
          raise ValueError(f"{name}@{size}: grid doesn't match the sheet size")
        sheets[int(size)] = sheet
      clip = Clip(str(name), _pos_int(c["fps"]), _pos_int(c["frames"]), bool(c["loop"]), sheets)
      if not sheets or any(s.cols * s.rows < clip.frames for s in sheets.values()):
        raise ValueError(f"{name}: sheet has fewer cells than frames")
      clips[clip.name] = clip
    return clips
  except (OSError, ValueError, KeyError, TypeError, AttributeError):
    return None


def frame_index(t: float, fps: int, frames: int, loop: bool) -> int:
  """The shared timing rule (identical in the MG Utility player)."""
  n = max(0, math.floor(t * fps))
  return n % frames if loop else min(n, frames - 1)


def pick_size(sizes, want: float) -> int:
  """The smallest sheet size that is at least `want` px, else the largest one."""
  sizes = sorted(sizes)
  return next((s for s in sizes if s >= want), sizes[-1])


def source_rect(sheet: Sheet, i: int) -> tuple[int, int, int, int]:
  """Pixel rect (x, y, w, h) of frame i in a row-major grid sheet."""
  return (i % sheet.cols) * sheet.frame_w, (i // sheet.cols) * sheet.frame_h, sheet.frame_w, sheet.frame_h


def _load_texture(path: str):
  from openpilot.system.ui.lib.application import gui_app
  return gui_app.texture(path)  # native size; an absolute path wins over gui_app's asset dir


def _draw(texture, src: tuple, dst: tuple) -> None:
  import raylib_nb as rl
  rl.draw_texture_pro(texture, rl.Rectangle(*src), rl.Rectangle(*dst), rl.Vector2(0, 0), 0.0, rl.WHITE)


class MascotPlayer:
  """Plays `sequence` (e.g. ("wave", "idle")): each one-shot clip once, then the next; the last clip loops (or holds
  its last frame). Call render(rect) every frame while visible. With restart_on_show the sequence starts over when the
  player comes back after being hidden (the About page waves every time it opens); otherwise it resumes."""

  def __init__(self, sequence: Sequence[str], size: float, manifest: str = MANIFEST, restart_on_show: bool = False,
               load_texture: Callable[[str], Any] = _load_texture, draw: Callable[[Any, tuple, tuple], None] = _draw,
               clock: Callable[[], float] = time.monotonic):
    self._sequence = tuple(sequence)
    self._size = size
    self._manifest = manifest
    self._restart_on_show = restart_on_show
    self._load_texture = load_texture
    self._draw = draw
    self._clock = clock
    self._clips: dict[str, Clip] | None = None
    self._loaded = False
    self._textures: dict[str, Any] = {}  # clip name -> texture, or None if it failed to load
    self._idx = 0
    self._t = 0.0
    self._last: float | None = None

  def _ensure_loaded(self) -> dict[str, Clip] | None:
    if not self._loaded:
      self._loaded = True
      clips = load_manifest(self._manifest)
      if clips is not None and all(name in clips for name in self._sequence) and self._sequence:
        self._clips = clips
    return self._clips

  def _texture(self, clip: Clip, sheet: Sheet):
    if clip.name not in self._textures:
      tex = None
      if branding.is_png(sheet.path):  # an LFS pointer or a missing file is not
        try:
          tex = self._load_texture(sheet.path)
          if tex is not None and (getattr(tex, "width", sheet.width), getattr(tex, "height", sheet.height)) != (sheet.width, sheet.height):
            tex = None  # corrupt or not the sheet the manifest describes
        except Exception:
          tex = None
      self._textures[clip.name] = tex
    return self._textures[clip.name]

  def reset(self) -> None:
    self._idx, self._t, self._last = 0, 0.0, None

  def pause(self) -> None:
    """Not visible: the next render() continues (or restarts) without counting the hidden time."""
    self._last = None

  def tick(self) -> tuple[Clip, int] | None:
    """Advance the visible-time clock; the current clip and frame index, or None if there is no mascot."""
    clips = self._ensure_loaded()
    if clips is None:
      return None
    now = self._clock()
    if self._last is None or now - self._last > MAX_GAP_S:
      if self._restart_on_show and self._last is not None:
        self._idx, self._t = 0, 0.0
      dt = 0.0
    else:
      dt = now - self._last
    self._last = now
    self._t += dt
    clip = clips[self._sequence[self._idx]]
    while not clip.loop and self._idx < len(self._sequence) - 1 and self._t >= clip.duration:
      self._t -= clip.duration
      self._idx += 1
      clip = clips[self._sequence[self._idx]]
    return clip, frame_index(self._t, clip.fps, clip.frames, clip.loop)

  def render(self, rect) -> bool:
    """Draw the current frame centered in rect (scaled to fit). False if nothing was drawn (no mascot)."""
    state = self.tick()
    if state is None:
      return False
    clip, i = state
    sheet = clip.sheets[pick_size(clip.sheets, self._size)]
    tex = self._texture(clip, sheet)
    if tex is None:
      return False
    side = min(rect.width, rect.height)
    dst = (rect.x + (rect.width - side) / 2, rect.y + (rect.height - side) / 2, side, side)
    self._draw(tex, source_rect(sheet, i), dst)
    return True


_starting_player: MascotPlayer | None = None


def draw_starting(rect, offroad_text: str) -> None:
  """Offroad "TuxPilot starting" view only (augmented_road_view hook, inside its `not ui_state.started` branch): the
  `thinking` clip in the bottom-right corner. Any other offroad text ("can't start", "start the car") pauses it."""
  global _starting_player
  if _starting_player is None:
    _starting_player = MascotPlayer(("thinking",), STARTING_SIZE)
  if offroad_text != branding.starting_text():
    _starting_player.pause()
    return
  side = min(STARTING_SIZE, rect.height * 0.6)
  _starting_player.render(_Rect(rect.x + rect.width - side - 8, rect.y + rect.height - side - 4, side, side))


@dataclass(frozen=True)
class _Rect:
  x: float
  y: float
  width: float
  height: float
