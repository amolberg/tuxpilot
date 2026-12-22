"""Replay recorded rlogs/qlogs into a FeedSM at real time (or --speed N), looping.

Logs are resolved with tuxpilot/tools/canlog.py (local files, directories, or public route ids downloaded into
$TUXPILOT_CACHE/logs) and read with openpilot's LogReader. Each segment is decoded in a worker thread, filtered to
the services the bridge reads and thinned to <= 20 Hz per service (what a conflated SubMaster at the bridge's
20 Hz loop sees anyway), and copied out so the decompressed segment can be freed. The next segment is prefetched
while the current one plays.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from tuxpilot.bridge.topics import SERVICES

MIN_SPACING_NS = 45_000_000  # keep <= ~20 Hz per service
KEEP_ALL = {"onroadEvents"}  # sparse and event-like: never thinned


def load_segment(path: str) -> list[tuple[int, str, bytes]]:
  """[(logMonoTime ns, service, Event bytes)] sorted by time."""
  from tuxpilot.tools.canlog import _iter_events
  wanted = set(SERVICES)
  last: dict[str, int] = {}
  out: list[tuple[int, str, bytes]] = []
  for evt in _iter_events(path):
    try:
      which = evt.which()
    except Exception:  # an event type this schema doesn't know
      continue
    if which not in wanted:
      continue
    mono = evt.logMonoTime
    if which not in KEEP_ALL and mono - last.get(which, -MIN_SPACING_NS) < MIN_SPACING_NS:
      continue
    last[which] = mono
    out.append((mono, which, evt.as_builder().to_bytes()))
  out.sort(key=lambda e: e[0])
  return out


def _reader(dat: bytes):
  from openpilot.cereal import log
  with log.Event.from_bytes(dat, traversal_limit_in_words=2 ** 64 - 1) as evt:
    return evt


class LogReplay:
  def __init__(self, specs: list[str], speed: float = 1.0, loop: bool = True, cache_dir: str | None = None,
               clock: Callable[[], float] = time.monotonic, log: Callable[[str], None] = print):
    from tuxpilot.tools.canlog import resolve
    self.paths = resolve(specs, cache_dir)
    if not self.paths:
      raise ValueError("no logs to replay")
    self.speed = speed
    self.loop = loop
    self.clock = clock
    self.log = log
    self.played = 0

  async def run(self, sm, stop: asyncio.Event) -> None:
    while not stop.is_set():
      nxt = asyncio.ensure_future(asyncio.to_thread(load_segment, self.paths[0]))
      t0_log: int | None = None
      t0 = self.clock()
      for i, path in enumerate(self.paths):
        events = await nxt
        if i + 1 < len(self.paths):
          nxt = asyncio.ensure_future(asyncio.to_thread(load_segment, self.paths[i + 1]))
        self.log(f"replay: {path} ({len(events)} events)")
        for mono, which, dat in events:
          if stop.is_set():
            return
          if t0_log is None:
            t0_log = mono
          target = t0 + (mono - t0_log) / 1e9 / self.speed
          delay = target - self.clock()
          if delay > 0:
            try:
              await asyncio.wait_for(stop.wait(), delay)
              return
            except TimeoutError:
              pass
          evt = _reader(dat)
          sm.feed(which, getattr(evt, which))
          self.played += 1
      if not self.loop:
        return
      self.log("replay: looping")
