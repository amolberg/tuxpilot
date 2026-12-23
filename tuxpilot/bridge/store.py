"""Persistent storage for the bridge's own keys only: `TuxBridgeTokens` and `TuxBridgePairing`.

Together with settings.py (the v1.1 settings allowlist) this is the only place the bridge writes Params. ParamsStore
refuses every other key at runtime, and tests/test_safety.py checks statically that no other bridge module calls a
Params writer.
"""
from __future__ import annotations

import json
import os
import tempfile

TOKENS_KEY = "TuxBridgeTokens"
PAIRING_KEY = "TuxBridgePairing"
WRITABLE_KEYS = (TOKENS_KEY, PAIRING_KEY)


def _check(key: str) -> None:
  if key not in WRITABLE_KEYS:
    raise PermissionError(f"tuxbridge may only write {WRITABLE_KEYS}, not {key}")


class ParamsStore:
  """openpilot Params (device). Both keys are JSON params, see params_keys.h."""

  def __init__(self, params):
    self.params = params

  def get_json(self, key: str):
    _check(key)
    val = self.params.get(key)
    if isinstance(val, (str, bytes)):  # tolerate a raw string (e.g. a FakeParams without JSON support)
      try:
        val = json.loads(val)
      except ValueError:
        return None
    return val

  def put_json(self, key: str, value) -> None:
    _check(key)
    self.params.put(key, value)

  def remove(self, key: str) -> None:
    _check(key)
    self.params.remove(key)


class JsonFileStore:
  """One JSON file per key in a directory (mock mode and PC tests; no libparams needed)."""

  def __init__(self, directory: str):
    self.dir = directory
    os.makedirs(directory, mode=0o700, exist_ok=True)

  def _path(self, key: str) -> str:
    _check(key)
    return os.path.join(self.dir, key + ".json")

  def get_json(self, key: str):
    path = self._path(key)
    try:
      with open(path) as f:
        return json.load(f)
    except (OSError, ValueError):
      return None

  def put_json(self, key: str, value) -> None:
    path = self._path(key)
    fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-")
    with os.fdopen(fd, "w") as f:
      json.dump(value, f)
    os.replace(tmp, path)

  def remove(self, key: str) -> None:
    try:
      os.unlink(self._path(key))
    except FileNotFoundError:
      pass


class MemoryStore:
  """In-memory store for unit tests."""

  def __init__(self):
    self.data: dict[str, str] = {}

  def get_json(self, key: str):
    _check(key)
    return json.loads(self.data[key]) if key in self.data else None

  def put_json(self, key: str, value) -> None:
    _check(key)
    self.data[key] = json.dumps(value)

  def remove(self, key: str) -> None:
    _check(key)
    self.data.pop(key, None)
