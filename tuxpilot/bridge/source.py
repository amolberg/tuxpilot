"""Where cereal messages come from: openpilot's SubMaster on the device, or a FeedSM fed by replay/synthetic data.

Both look the same to the hub and the extractors: `sm[service]` (capnp reader), `sm.seen`, `sm.recv_time`
(time.monotonic() seconds of the last message).
"""
from __future__ import annotations

import time

from tuxpilot.bridge.topics import CORE_SERVICES


class _Default:
  """Lazily created default (all-zero) messages for services not received yet, like SubMaster's."""
  _cache: dict[str, object] = {}

  @classmethod
  def get(cls, service: str):
    if service not in cls._cache:
      from openpilot.cereal import log
      evt = log.Event.new_message()
      try:
        evt.init(service)
      except Exception:  # list services (onroadEvents) need a size
        evt.init(service, 0)
      cls._cache[service] = getattr(evt.as_reader(), service)
    return cls._cache[service]


class FeedSM:
  """A SubMaster look-alike that is fed messages instead of reading sockets (mock, replay, tests)."""

  def __init__(self, services=CORE_SERVICES + ("gpsLocationExternal",), clock=time.monotonic):
    self.services = tuple(services)
    self.clock = clock
    self.data: dict[str, object] = {}
    self.seen = dict.fromkeys(self.services, False)
    self.recv_time = dict.fromkeys(self.services, 0.0)
    self.updated = dict.fromkeys(self.services, False)

  def feed(self, service: str, msg, t: float | None = None) -> None:
    """msg: the service's capnp struct (e.g. evt.carState), not the Event."""
    if service not in self.seen:
      return
    self.data[service] = msg
    self.seen[service] = True
    self.updated[service] = True
    self.recv_time[service] = self.clock() if t is None else t

  def feed_event(self, evt, t: float | None = None) -> None:
    which = evt.which()
    if which in self.seen:
      self.feed(which, getattr(evt, which), t)

  def update(self, timeout: int = 0) -> None:
    self.updated = dict.fromkeys(self.services, False)

  def reset(self) -> None:
    """Forget everything (e.g. when a replay loops back to the start of the route)."""
    self.data.clear()
    self.seen = dict.fromkeys(self.services, False)
    self.recv_time = dict.fromkeys(self.services, 0.0)

  def __getitem__(self, service: str):
    if service in self.data:
      return self.data[service]
    return _Default.get(service)


class DeviceSM:
  """openpilot SubMaster(s) on the device: core services always, gpsLocationExternal only while a client wants it.

  Read-only by construction: only sub sockets (conflated) are created, never a PubMaster.
  """

  def __init__(self):
    from openpilot.cereal import messaging
    self._messaging = messaging
    self.core = messaging.SubMaster(list(CORE_SERVICES))
    self.gps = None

  def want_gps(self, want: bool) -> None:
    if want and self.gps is None:
      self.gps = self._messaging.SubMaster(["gpsLocationExternal"])
    elif not want and self.gps is not None:
      self.gps = None  # sockets are closed when the SubMaster is garbage collected

  def update(self, timeout: int = 0) -> None:
    self.core.update(timeout)
    if self.gps is not None:
      self.gps.update(0)

  def _sm(self, service: str):
    if service == "gpsLocationExternal":
      return self.gps
    return self.core

  def __getitem__(self, service: str):
    sm = self._sm(service)
    return sm[service] if sm is not None else _Default.get(service)

  @property
  def seen(self) -> dict:
    d = dict(self.core.seen)
    d["gpsLocationExternal"] = bool(self.gps and self.gps.seen["gpsLocationExternal"])
    return d

  @property
  def recv_time(self) -> dict:
    d = dict(self.core.recv_time)
    d["gpsLocationExternal"] = self.gps.recv_time["gpsLocationExternal"] if self.gps else 0.0
    return d
