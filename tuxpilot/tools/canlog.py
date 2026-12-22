#!/usr/bin/env python3
"""Load openpilot rlogs/qlogs into a compact per-(bus, address) structure.

    log = load(["73d49d6e14131585/00000122--524c127afa/0:3"])   # route id, downloads into the cache
    log = load(["/path/rlog.zst"])                               # local file(s) or a directory
    ms = log.msgs[(0, 192)]     # MsgSeries: t (s, float64), data (n, maxlen uint8), lens (n,)
    t, v = log.carstate["leftBlinker"]

Times are seconds relative to the first CAN message of everything that was loaded. Segments of one route are
concatenated on logMonoTime, which is continuous across a route.

Run as a script to print a short summary:  python -m tuxpilot.tools.canlog <log>...
"""
from __future__ import annotations

import argparse
import bz2
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

import numpy as np

from tuxpilot.tools import _env  # noqa: F401  (sys.path setup for openpilot/opendbc)

CACHE_VERSION = 1
COMMA_API = "https://api.commadotai.com/v1"

# carState fields kept as ground truth. Dotted names are nested structs.
CARSTATE_FIELDS = (
  "vEgo", "leftBlinker", "rightBlinker", "leftBlindspot", "rightBlindspot", "doorOpen", "seatbeltUnlatched",
  "brakePressed", "gasPressed", "gearShifter", "cruiseState.enabled", "steeringAngleDeg",
)

ROUTE_RE = re.compile(r"^(?P<dongle>[0-9a-f]{16})[|/](?P<log>[0-9a-f]{8}--[0-9a-f]{10}|\d{4}-\d{2}-\d{2}--\d{2}-\d{2}-\d{2})" +
                      r"(?:/(?P<segs>[0-9:,\-]+))?(?:/(?P<kind>[qr]))?$")


def default_cache_dir() -> str:
  return os.environ.get("TUXPILOT_CACHE") or os.path.join(os.path.expanduser("~"), ".cache", "tuxpilot")


def is_diag(addr: int) -> bool:
  """UDS/ISO-TP diagnostics: 11-bit 0x700-0x7FF and 29-bit 0x18DAxxxx / 0x18DBxxxx"""
  return 0x700 <= addr <= 0x7FF or (addr >> 16) in (0x18DA, 0x18DB)


@dataclass
class MsgSeries:
  bus: int
  addr: int
  t: np.ndarray      # (n,) float64 seconds since log start
  data: np.ndarray   # (n, maxlen) uint8, zero padded
  lens: np.ndarray   # (n,) uint8 payload lengths

  @property
  def count(self) -> int:
    return len(self.t)

  @property
  def maxlen(self) -> int:
    return self.data.shape[1]

  def rate(self) -> float:
    if self.count < 2 or self.t[-1] <= self.t[0]:
      return 0.0
    return (self.count - 1) / (self.t[-1] - self.t[0])

  def hold_index(self, grid: np.ndarray) -> np.ndarray:
    """Index of the last frame at or before each grid time (sample-and-hold; the first frame before it)."""
    return np.clip(np.searchsorted(self.t, grid, side="right") - 1, 0, self.count - 1)

  def bits_on_grid(self, grid: np.ndarray) -> np.ndarray:
    """(len(grid), maxlen*8) uint8 bit values, column = byte*8 + bit (bit 0 = LSB, the DBC numbering)."""
    return np.unpackbits(self.data[self.hold_index(grid)], axis=1, bitorder="little")


@dataclass
class CanLog:
  msgs: dict[tuple[int, int], MsgSeries]
  carstate: dict[str, tuple[np.ndarray, np.ndarray]]
  t0_ns: int                       # logMonoTime of the first CAN message
  duration: float                  # seconds, last CAN message
  wall_offset_ns: int | None = None  # wall clock (unix ns) = logMonoTime + wall_offset_ns
  sources: list[str] = field(default_factory=list)
  carstate_enums: dict[str, dict[int, str]] = field(default_factory=dict)  # e.g. gearShifter raw -> name

  @property
  def wall_start(self) -> float | None:
    """Unix time (s) of t=0, if the log carries wall time."""
    if self.wall_offset_ns is None:
      return None
    return (self.t0_ns + self.wall_offset_ns) / 1e9

  def keys(self, buses: Iterable[int] | None = None, include_tx: bool = False, min_rate: float = 0.0,
           diag: bool = True):
    bus_set = set(buses) if buses is not None else None
    out = []
    for key in sorted(self.msgs):
      bus, addr = key
      if not include_tx and bus >= 128:
        continue
      if not diag and is_diag(addr):
        continue
      if bus_set is not None and bus not in bus_set:
        continue
      if self.msgs[key].rate() < min_rate:
        continue
      out.append(key)
    return out

  def carstate_value(self, name: str) -> tuple[np.ndarray, np.ndarray]:
    if name not in self.carstate:
      raise KeyError(f"carState field {name!r} not in log (have: {', '.join(sorted(self.carstate))})")
    return self.carstate[name]


# ---------------------------------------------------------------- reading events

def _iter_events(path: str) -> Iterator:
  """capnp Event readers from an rlog/qlog. openpilot's LogReader if importable, else a minimal reader."""
  try:
    from openpilot.tools.lib.logreader import LogReader
  except ImportError:
    LogReader = None
  if LogReader is not None:
    yield from LogReader(path, sort_by_time=False)
    return

  from openpilot.cereal import log as capnp_log
  with open(path, "rb") as f:
    dat = f.read()
  if dat.startswith(b"BZh"):
    dat = bz2.decompress(dat)
  elif dat.startswith(b"\x28\xb5\x2f\xfd"):
    import zstandard
    dat = zstandard.ZstdDecompressor().stream_reader(dat).read()
  yield from capnp_log.Event.read_multiple_bytes(dat)


def _get_path(obj, dotted: str):
  for part in dotted.split("."):
    obj = getattr(obj, part)
  return obj


def read_logs(paths: list[str]) -> CanLog:
  frames: dict[tuple[int, int], tuple[list[int], list[bytes]]] = {}
  cs_t: list[int] = []
  cs_v: dict[str, list[float]] = {f: [] for f in CARSTATE_FIELDS}
  enums: dict[str, dict[int, str]] = {}
  wall_offsets: list[int] = []
  gps_offsets: list[int] = []

  for path in paths:
    for evt in _iter_events(path):
      which = evt.which()
      if which == "can":
        mono = evt.logMonoTime
        for f in evt.can:
          key = (f.src, f.address)
          lst = frames.get(key)
          if lst is None:
            lst = frames[key] = ([], [])
          lst[0].append(mono)
          lst[1].append(f.dat)
      elif which == "carState":
        cs = evt.carState
        cs_t.append(evt.logMonoTime)
        for name in CARSTATE_FIELDS:
          v = _get_path(cs, name)
          if hasattr(v, "raw"):  # capnp enum
            enums.setdefault(name, {})[v.raw] = str(v)
            v = v.raw
          cs_v[name].append(float(v))
      elif which == "clocks":
        wall_offsets.append(evt.clocks.wallTimeNanos - evt.logMonoTime)
      elif which == "gpsLocationExternal":
        g = evt.gpsLocationExternal
        if g.unixTimestampMillis > 0 and getattr(g, "hasFix", True):
          gps_offsets.append(g.unixTimestampMillis * 1_000_000 - evt.logMonoTime)

  if not frames:
    raise ValueError(f"no CAN messages in {paths}")

  t0 = min(lst[0][0] for lst in frames.values())
  msgs = {}
  t_last = 0.0
  for key, (monos, dats) in frames.items():
    order = np.argsort(np.asarray(monos, dtype=np.int64), kind="stable")
    t = (np.asarray(monos, dtype=np.int64)[order] - t0) / 1e9
    lens = np.fromiter((len(d) for d in dats), dtype=np.int32, count=len(dats))[order]
    maxlen = max(int(lens.max()), 1)
    buf = b"".join(d.ljust(maxlen, b"\0") for d in dats)
    data = np.frombuffer(buf, dtype=np.uint8).reshape(len(dats), maxlen)[order].copy()
    msgs[key] = MsgSeries(key[0], key[1], t, data, lens.astype(np.uint8))
    t_last = max(t_last, float(t[-1]))

  carstate = {}
  if cs_t:
    t = (np.asarray(cs_t, dtype=np.int64) - t0) / 1e9
    order = np.argsort(t, kind="stable")
    for name, vals in cs_v.items():
      carstate[name] = (t[order], np.asarray(vals, dtype=np.float64)[order])

  offs = wall_offsets or gps_offsets
  wall_offset = int(np.median(offs)) if offs else None
  return CanLog(msgs, carstate, int(t0), t_last, wall_offset, [os.path.abspath(p) for p in paths], enums)


# ---------------------------------------------------------------- npz cache

def _cache_key(paths: list[str]) -> str:
  h = hashlib.sha1(f"v{CACHE_VERSION}".encode())
  for p in paths:
    st = os.stat(p)
    h.update(f"{os.path.abspath(p)}|{st.st_size}|{int(st.st_mtime)}".encode())
  return h.hexdigest()[:16]


def save_npz(log: CanLog, path: str) -> None:
  arrays: dict[str, np.ndarray] = {}
  keys = sorted(log.msgs)
  arrays["keys"] = np.asarray(keys, dtype=np.int64).reshape(-1, 2)
  for i, key in enumerate(keys):
    ms = log.msgs[key]
    arrays[f"m{i}_t"], arrays[f"m{i}_d"], arrays[f"m{i}_l"] = ms.t, ms.data, ms.lens
  cs_names = sorted(log.carstate)
  for i, name in enumerate(cs_names):
    arrays[f"c{i}_t"], arrays[f"c{i}_v"] = log.carstate[name]
  meta = {"version": CACHE_VERSION, "t0_ns": log.t0_ns, "duration": log.duration, "wall_offset_ns": log.wall_offset_ns,
          "sources": log.sources, "carstate": cs_names,
          "enums": {k: {str(a): b for a, b in v.items()} for k, v in log.carstate_enums.items()}}
  arrays["meta"] = np.frombuffer(json.dumps(meta).encode(), dtype=np.uint8)
  tmp = path + ".tmp.npz"
  np.savez(tmp, **arrays)
  os.replace(tmp, path)


def load_npz(path: str) -> CanLog:
  with np.load(path) as z:
    meta = json.loads(z["meta"].tobytes().decode())
    if meta.get("version") != CACHE_VERSION:
      raise ValueError("cache version mismatch")
    msgs = {}
    for i, (bus, addr) in enumerate(z["keys"].tolist()):
      msgs[(bus, addr)] = MsgSeries(bus, addr, z[f"m{i}_t"], z[f"m{i}_d"], z[f"m{i}_l"])
    carstate = {name: (z[f"c{i}_t"], z[f"c{i}_v"]) for i, name in enumerate(meta["carstate"])}
  enums = {k: {int(a): b for a, b in v.items()} for k, v in meta["enums"].items()}
  return CanLog(msgs, carstate, meta["t0_ns"], meta["duration"], meta["wall_offset_ns"], meta["sources"], enums)


# ---------------------------------------------------------------- route ids / downloads

def parse_segments(spec: str | None, n_avail: int) -> list[int]:
  """'3' -> [3], '0:3' -> [0,1,2] (python slice), '1,4,7' -> list, '2-4' -> [2,3,4] (inclusive), None -> all."""
  if not spec:
    return list(range(n_avail))
  out: list[int] = []
  for part in spec.split(","):
    if ":" in part:
      a, b = part.split(":", 1)
      out.extend(range(n_avail)[slice(int(a) if a else None, int(b) if b else None)])
    elif "-" in part:
      a, b = part.split("-", 1)
      out.extend(range(int(a), int(b) + 1))
    else:
      out.append(int(part))
  return out


def _http_get_json(url: str):
  req = urllib.request.Request(url, headers={"User-Agent": "tuxpilot-re-toolkit"})
  with urllib.request.urlopen(req, timeout=60) as r:
    return json.loads(r.read().decode())


def _download(url: str, dest: str, tries: int = 4) -> None:
  for attempt in range(tries):
    try:
      req = urllib.request.Request(url, headers={"User-Agent": "tuxpilot-re-toolkit"})
      with urllib.request.urlopen(req, timeout=300) as r, open(dest + ".part", "wb") as f:
        while chunk := r.read(1 << 20):
          f.write(chunk)
      os.replace(dest + ".part", dest)
      return
    except OSError as e:
      if attempt == tries - 1:
        raise
      print(f"retrying download ({e})", file=sys.stderr)
      time.sleep(2 * (attempt + 1))


def fetch_route(spec: str, cache_dir: str | None = None, verbose: bool = True) -> list[str]:
  """Download the rlogs (or qlogs with a trailing /q) of a public route id into the cache, return local paths."""
  m = ROUTE_RE.match(spec)
  if not m:
    raise ValueError(f"not a route id: {spec}")
  dongle, log_id, segs, kind = m["dongle"], m["log"], m["segs"], m["kind"] or "r"
  cache_dir = cache_dir or default_cache_dir()
  files = _http_get_json(f"{COMMA_API}/route/{dongle}%7C{log_id}/files")
  key, fname = ("logs", "rlog") if kind == "r" else ("qlogs", "qlog")
  by_seg = {}
  for url in files.get(key, []):
    sm = re.search(r"/(\d+)/" + fname, urllib.parse.urlparse(url).path)
    if sm:
      by_seg[int(sm.group(1))] = url
  n_avail = max(by_seg) + 1 if by_seg else 0
  paths = []
  for seg in parse_segments(segs, n_avail):
    if seg not in by_seg:
      print(f"warning: segment {seg} has no {fname} on the API, skipped", file=sys.stderr)
      continue
    url = by_seg[seg]
    ext = os.path.splitext(urllib.parse.urlparse(url).path)[1]
    dest = os.path.join(cache_dir, "logs", dongle, log_id, str(seg), fname + ext)
    if not os.path.exists(dest):
      os.makedirs(os.path.dirname(dest), exist_ok=True)
      if verbose:
        print(f"downloading {dongle}/{log_id}/{seg}/{fname}{ext}", file=sys.stderr)
      _download(url, dest)
    paths.append(dest)
  if not paths:
    raise ValueError(f"no {fname} files for {spec}")
  return paths


def _seg_sort_key(path: str):
  nums = [int(x) for x in re.findall(r"\d+", path)]
  return (nums, path)


def resolve(specs: Iterable[str], cache_dir: str | None = None) -> list[str]:
  """Local files, directories (all rlog*/qlog* inside, recursively) and route ids -> list of local log files."""
  paths: list[str] = []
  for spec in specs:
    if os.path.isfile(spec):
      paths.append(spec)
    elif os.path.isdir(spec):
      found = []
      for root, _, names in os.walk(spec):
        found += [os.path.join(root, n) for n in names if re.search(r"[rq]log(\.(zst|bz2))?$", n)]
      if not found:
        raise ValueError(f"no rlog/qlog files in {spec}")
      paths += sorted(found, key=_seg_sort_key)
    elif ROUTE_RE.match(spec):
      paths += fetch_route(spec, cache_dir)
    else:
      raise ValueError(f"not a file, directory or route id: {spec}")
  return paths


def load(specs: str | Iterable[str], cache_dir: str | None = None, use_cache: bool = True, verbose: bool = True) -> CanLog:
  """Load one or more logs (files, directories, route ids) as one CanLog, using the .npz cache if enabled."""
  if isinstance(specs, str):
    specs = [specs]
  cache_dir = cache_dir or default_cache_dir()
  paths = resolve(specs, cache_dir)
  npz = os.path.join(cache_dir, "npz", f"canlog-{_cache_key(paths)}.npz")
  if use_cache and os.path.exists(npz):
    try:
      return load_npz(npz)
    except Exception as e:  # stale or corrupt cache: rebuild
      print(f"warning: ignoring cache {npz}: {e}", file=sys.stderr)
  if verbose:
    print(f"reading {len(paths)} log file(s)", file=sys.stderr)
  log = read_logs(paths)
  if use_cache:
    os.makedirs(os.path.dirname(npz), exist_ok=True)
    save_npz(log, npz)
  return log


def add_load_args(p: argparse.ArgumentParser) -> None:
  p.add_argument("logs", nargs="+", help="rlog/qlog files, directories, or route ids " +
                 "(dongle/route[/segments][/q], e.g. 73d49d6e14131585/00000122--524c127afa/0:3)")
  p.add_argument("--cache-dir", default=None, help="downloads + .npz cache (default $TUXPILOT_CACHE or ~/.cache/tuxpilot)")
  p.add_argument("--no-cache", action="store_true", help="don't read or write the .npz cache")


def load_from_args(args) -> CanLog:
  return load(args.logs, cache_dir=args.cache_dir, use_cache=not args.no_cache)


def main(argv=None):
  p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  add_load_args(p)
  args = p.parse_args(argv)
  log = load_from_args(args)
  n = sum(ms.count for ms in log.msgs.values())
  print(f"{len(log.sources)} file(s), {log.duration:.1f} s, {n} CAN frames, {len(log.msgs)} (bus, address) pairs")
  if log.wall_start is not None:
    import datetime
    print("t=0 at", datetime.datetime.fromtimestamp(log.wall_start, datetime.UTC).isoformat())
  for bus in sorted({k[0] for k in log.msgs}):
    keys = [k for k in log.msgs if k[0] == bus]
    print(f"bus {bus}: {len(keys)} addresses, {sum(log.msgs[k].count for k in keys)} frames")
  print("carState fields:", ", ".join(sorted(log.carstate)) or "none")


if __name__ == "__main__":
  main()
