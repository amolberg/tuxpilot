"""Latest-value store of every topic: rebuilt from the source at most MAX_HZ, only for topics someone wants.

A snapshot carries `seq` (incremented on every rebuild of that topic), `change_seq` (seq of the last rebuild whose
data differed from the previous one, drives "on change" subscriptions) and `src_mono` (monotonic seconds of the
newest source message, drives `age_ms` / `stale`).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from tuxpilot.bridge.context import ContextTracker
from tuxpilot.bridge.protocol import MAX_HZ
from tuxpilot.bridge.topics import TOPICS, build_device

log = logging.getLogger("tuxbridge")


@dataclass
class Snapshot:
  seq: int
  change_seq: int
  src_mono: float
  data: dict


class Hub:
  def __init__(self, sm, device_info: dict | None = None, clock=time.monotonic, context: ContextTracker | None = None):
    self.sm = sm
    self.device_info = device_info or {}
    self.clock = clock
    self.context = context or ContextTracker()
    self.snaps: dict[str, Snapshot] = {}
    self._built_recv: dict[str, float] = {}
    self._built_at: dict[str, float] = {}
    self._errors: set[str] = set()

  def snapshot(self, topic: str) -> Snapshot | None:
    return self.snaps.get(topic)

  def _store(self, name: str, data: dict, src_mono: float) -> None:
    prev = self.snaps.get(name)
    if prev is None:
      self.snaps[name] = Snapshot(1, 1, src_mono, data)
    else:
      seq = prev.seq + 1
      self.snaps[name] = Snapshot(seq, seq if data != prev.data else prev.change_seq, src_mono, data)

  def update(self, wanted: set[str] | None = None) -> bool:
    """Rebuild topics with new source data (all, or only `wanted`). Returns True if context.quiet changed."""
    now = self.clock()
    seen, recv = self.sm.seen, self.sm.recv_time
    for name, topic in TOPICS.items():
      if topic.build is None or (wanted is not None and name not in wanted):
        continue
      if not seen.get(topic.primary):
        continue
      newest = max(recv[s] for s in topic.services if seen.get(s))
      if newest <= self._built_recv.get(name, -1.0) or now - self._built_at.get(name, -1e9) < 0.9 / MAX_HZ:
        continue
      try:
        data = build_device(self.sm, self.device_info) if name == "device" else topic.build(self.sm)
      except Exception:
        if name not in self._errors:  # log once per topic, keep serving the others
          log.exception("tuxbridge: building topic %s failed", name)
          self._errors.add(name)
        continue
      self._built_recv[name], self._built_at[name] = newest, now
      self._store(name, data, recv[topic.primary])

    changed = self.context.update(self.sm, now)
    self._store("context", self.context.data, now)
    return changed
