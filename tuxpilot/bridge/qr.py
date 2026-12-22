"""ASCII QR codes for the pairing CLI, reusing openpilot's own encoder (openpilot/common/qrcode.py).

That module imports raylib at the top for its UI texture helper; we only need the pure-Python encoder, so on a PC
without raylib a stand-in module is injected just for the import (the UI helper is never called).
"""
from __future__ import annotations

import importlib
import sys
import types


def _qrcode():
  try:
    return importlib.import_module("openpilot.common.qrcode")
  except ImportError as e:
    if "raylib" not in str(e):
      raise
  stand_in = types.ModuleType("raylib_nb")
  stand_in.__getattr__ = lambda name: object  # type: ignore[method-assign]  (only used in annotations at import)
  sys.modules["raylib_nb"] = stand_in
  try:
    return importlib.import_module("openpilot.common.qrcode")
  finally:
    del sys.modules["raylib_nb"]


def matrix(data: str) -> list[list[bool]]:
  """QR modules (True = dark), byte mode, error correction level L, smallest version that fits (<= 20)."""
  q = _qrcode()
  raw = data.encode()
  for version in range(1, 21):
    count_bits = 8 if version <= 9 else 16
    if 4 + count_bits + len(raw) * 8 <= q._capacity(version) * 8:
      return q._Qr(version, raw).modules
  raise ValueError("pairing payload too long for a QR code")


def to_ascii(modules: list[list[bool]], border: int = 2, dark_terminal: bool = True) -> str:
  """Two module rows per text line with half blocks. On a dark terminal the light modules are printed as blocks,
  so phones read it as dark-on-light."""
  size = len(modules)
  n = size + 2 * border

  def dark(x: int, y: int) -> bool:
    x, y = x - border, y - border
    return 0 <= x < size and 0 <= y < size and modules[y][x]

  def ink(x: int, y: int) -> bool:  # True = print a block here
    return (not dark(x, y)) if dark_terminal else dark(x, y)

  lines = []
  for y in range(0, n, 2):
    row = []
    for x in range(n):
      top, bot = ink(x, y), (ink(x, y + 1) if y + 1 < n else False)
      row.append("█" if top and bot else "▀" if top else "▄" if bot else " ")
    lines.append("".join(row))
  return "\n".join(lines)
