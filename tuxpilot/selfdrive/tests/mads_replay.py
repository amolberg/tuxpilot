"""TuxPilot MADS: replay helpers to run selfdrived and controlsd from before MADS and from this tree side by side.

The pre-MADS modules are loaded from git (MADS_DIFF_BASE, default the openpilot `tuxpilot` commit before MADS) next to
the current ones; both import the same rest of the tree. Inputs are rlog events, fed straight into their SubMasters;
outputs are captured from a fake PubMaster.
"""
import ast
import importlib.util
import os
import types
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MADS_DIFF_BASE = os.environ.get("MADS_DIFF_BASE", "7493b9fc1")  # amolberg/tuxpilot `tuxpilot` before MADS


def load_base_module(rel_path: str, name: str, tmp_dir: str):
  """the module at rel_path as of MADS_DIFF_BASE, under its own name; raises CalledProcessError if git can't show it"""
  src = subprocess.run(["git", "-C", str(ROOT), "show", f"{MADS_DIFF_BASE}:{rel_path}"], check=True, capture_output=True).stdout
  path = os.path.join(tmp_dir, f"{name}.py")
  with open(path, "wb") as f:
    f.write(src)
  spec = importlib.util.spec_from_file_location(name, path)
  module = importlib.util.module_from_spec(spec)
  sys.modules[name] = module
  spec.loader.exec_module(module)
  return module


class FakePubMaster:
  def __init__(self, services):
    self.services = list(services)
    self.sent: dict[str, list] = {s: [] for s in self.services}

  def send(self, s, dat):
    assert s in self.sent, s
    msg = dat.as_reader() if hasattr(dat, "as_reader") else dat
    self.sent[s].append(msg)

  def clear(self):
    for s in self.sent:
      self.sent[s] = []

  def wait_for_readers_to_update(self, *args, **kwargs):
    return True


def strip_time(msg) -> dict:
  d = msg.to_dict()
  d.pop("logMonoTime", None)
  return d


def read_rlogs(paths: list[str]):
  """openpilot Events of rlogs (zst, bz2 or raw), in time order per file"""
  import bz2
  import zstandard
  from openpilot.cereal import log
  for path in paths:
    with open(path, "rb") as f:
      dat = f.read()
    if dat.startswith(b"\x28\xB5\x2F\xFD"):
      dat = zstandard.ZstdDecompressor().stream_reader(dat).read()
    elif dat.startswith(b"BZh"):
      dat = bz2.decompress(dat)
    events = []
    for evt in log.Event.read_multiple_bytes(dat):
      try:
        evt.which()
      except Exception:
        continue
      events.append(evt)
    events.sort(key=lambda e: e.logMonoTime)
    yield from events


def route_files(route: str) -> list[Path]:
  if os.path.isdir(route):
    return sorted(Path(route).rglob("rlog*"), key=lambda p: [int(x) if x.isdigit() else x for x in p.parent.name.split("--")] + [p.name])
  return [Path(f) for f in route.split(":")]


def temp_dir():
  return tempfile.TemporaryDirectory()


def stub_modeld() -> None:
  """controlsd imports modeld only for LAT_SMOOTH_SECONDS; without tinygrad, provide that constant from the source"""
  try:
    importlib.import_module("openpilot.selfdrive.modeld.modeld")
  except ImportError:
    tree = ast.parse((ROOT / "openpilot/selfdrive/modeld/modeld.py").read_text())
    value = next(ast.literal_eval(n.value) for n in tree.body
                 if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "LAT_SMOOTH_SECONDS" for t in n.targets))
    mod = types.ModuleType("openpilot.selfdrive.modeld.modeld")
    mod.LAT_SMOOTH_SECONDS = value  # type: ignore[attr-defined]
    sys.modules["openpilot.selfdrive.modeld.modeld"] = mod
