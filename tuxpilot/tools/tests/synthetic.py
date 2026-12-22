"""Synthetic rlog fixture: MG4-like CAN FD frames with a known injected event bit (generated, nothing committed).

Messages (DBC-style bit numbers, byte*8 + bit):
  bus 0 0x123 100 Hz 24 B  byte 4 CRC-like, byte 5 low nibble counter 0..14, byte 6 noisy analog,
                           EVENT bit 16.3 (set during each event, 0.3 s after it starts and ends), byte 10 bit 0
                           decoy toggling every 13 s
  bus 0 0x0C0 100 Hz 24 B  TURN_SIGNALS address: TurnIndLeft 16.7 blinks (0.4 s on/off) while carState.leftBlinker
  bus 1 0x456  50 Hz 12 B  byte 2 bit 0 decoy lamp blinking on its own schedule, byte 3 noise, bit 7.7 flips once
  bus 2 0x789  10 Hz  8 B  constant
plus carState (leftBlinker, vEgo, gearShifter) at 20 Hz and clocks at 1 Hz.
"""
from __future__ import annotations

import datetime

import numpy as np
import zstandard

from tuxpilot.tools import _env  # noqa: F401

DURATION = 180.0
T0_NS = 5_000_000_000
WALL_START = datetime.datetime(2026, 12, 3, 19, 41, 0, tzinfo=datetime.UTC).timestamp()
EVENT_ADDR, EVENT_BIT, EVENT_LAG = 0x123, 16 * 8 + 3, 0.3
EVENTS = [(12.0, 16.0), (40.0, 43.0), (61.5, 66.0), (95.0, 99.5), (130.0, 133.0), (160.0, 165.0)]
BLINKS = [(25.0, 31.0), (80.0, 86.0), (140.0, 147.0)]
DECOY_BLINKS = [(50.0, 56.0), (110.0, 118.0)]
RARE_DECOY_T = 100.0


def _in(t: float, ivs) -> bool:
  return any(a <= t < b for a, b in ivs)


def _blink(t: float, ivs, period: float = 0.8) -> bool:
  for a, b in ivs:
    if a <= t < b:
      return ((t - a) % period) < period / 2
  return False


def frames(seed: int = 0):
  """yield (t, [(bus, addr, bytes), ...]) every 10 ms"""
  rng = np.random.default_rng(seed)
  counter = {0x123: 0, 0x0C0: 0}
  analog = 100.0
  for i in range(int(DURATION * 100)):
    t = i / 100
    out = []
    for addr in (0x123, 0x0C0):
      d = bytearray(24)
      counter[addr] = (counter[addr] + 1) % 15
      d[5] = counter[addr]
      if addr == 0x123:
        analog = float(np.clip(analog + rng.normal(0, 4), 0, 255))
        d[6] = int(analog)
        d[7] = 0x5A
        if _in(t, [(a + EVENT_LAG, b + EVENT_LAG) for a, b in EVENTS]):
          d[16] |= 1 << 3
        if int(t // 13) % 2:
          d[10] |= 1
      else:
        if _blink(t, BLINKS):
          d[16] |= 1 << 7
        d[6] = 0x80
      d[4] = (sum(d[5:]) * 31 + d[5] * 97 + addr) & 0xFF  # checksum-like, changes with the counter
      out.append((0, addr, bytes(d)))
    if i % 2 == 0:
      d = bytearray(12)
      d[2] = int(_blink(t, DECOY_BLINKS, 1.0))
      d[3] = int(rng.integers(0, 256))
      d[7] = 0x80 if t >= RARE_DECOY_T else 0
      out.append((1, 0x456, bytes(d)))
    if i % 10 == 0:
      out.append((2, 0x789, bytes([1, 2, 3, 4, 5, 6, 7, 8])))
    yield t, out


def write_rlog(path: str, seed: int = 0) -> str:
  from openpilot.cereal import log as capnp_log
  chunks = []
  for t, fr in frames(seed):
    mono = T0_NS + int(round(t * 1e9))
    e = capnp_log.Event.new_message()
    e.logMonoTime = mono
    can = e.init("can", len(fr))
    for k, (bus, addr, dat) in enumerate(fr):
      can[k].src, can[k].address, can[k].dat = bus, addr, dat
    chunks.append(e.to_bytes())
    i = int(round(t * 100))
    if i % 5 == 0:
      e = capnp_log.Event.new_message()
      e.logMonoTime = mono + 1000
      cs = e.init("carState")
      cs.leftBlinker = _in(t, BLINKS)
      cs.vEgo = 20.0
      cs.gearShifter = "drive"
      chunks.append(e.to_bytes())
    if i % 100 == 0:
      e = capnp_log.Event.new_message()
      e.logMonoTime = mono + 2000
      e.init("clocks").wallTimeNanos = int(WALL_START * 1e9) + (mono + 2000 - T0_NS)
      chunks.append(e.to_bytes())
  with open(path, "wb") as f:
    f.write(zstandard.ZstdCompressor().compress(b"".join(chunks)))
  return path
