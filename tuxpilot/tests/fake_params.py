"""In-memory stand-in for openpilot.common.params.Params, for offline unit tests.

Defaults and types are read from openpilot/common/params_keys.h, so a test that relies on a default also checks
that the key is registered there with that default. No libparams_c build is needed.
"""
import json
import re
from pathlib import Path

PARAMS_KEYS_H = Path(__file__).resolve().parents[2] / "openpilot" / "common" / "params_keys.h"
_ENTRY = re.compile(r'\{"(\w+)",\s*\{([^,}]+),\s*(\w+)(?:,\s*(?:"([^"]*)"|(std::to_string\([^{}"]*\))))?\}\}')
# defaults written as C++ expressions instead of string literals
_EXPR_DEFAULTS = {"cereal::LongitudinalPersonality::STANDARD": "1"}


def _expr_default(expr: str | None) -> str | None:
  if expr is None:
    return None
  return next((v for k, v in _EXPR_DEFAULTS.items() if k in expr), None)


def load_param_keys(path: Path = PARAMS_KEYS_H) -> dict[str, tuple[str, str, str | None]]:
  """key -> (flags, type, default string or None)"""
  return {m[1]: (m[2].strip(), m[3], m[4] if m[4] is not None else _expr_default(m[5]))
          for m in _ENTRY.finditer(path.read_text())}


def _cast(t: str, value: str | None):
  if value is None:
    return None
  if t == "BOOL":
    return value == "1"
  if t == "INT":
    return int(value)
  if t == "FLOAT":
    return float(value)
  if t == "JSON":
    return json.loads(value)
  return value


class FakeParams:
  def __init__(self, values: dict | None = None):
    self.keys = load_param_keys()
    self.store: dict[str, str] = {}
    self.reads = 0
    for k, v in (values or {}).items():
      self.put(k, v)

  def _check(self, key: str) -> str:
    if key not in self.keys:
      raise KeyError(f"unknown param {key}")
    return self.keys[key][1]

  def put(self, key: str, value, block: bool = False) -> None:
    self._check(key)
    if isinstance(value, bool):
      self.store[key] = "1" if value else "0"
    elif isinstance(value, (dict, list)):  # JSON params, like Params.put
      self.store[key] = json.dumps(value)
    else:
      self.store[key] = str(value)

  def put_bool(self, key: str, value: bool, block: bool = False) -> None:
    self.put(key, bool(value))

  def remove(self, key: str) -> None:
    self.store.pop(key, None)

  def get(self, key: str, block: bool = False, return_default: bool = False):
    t = self._check(key)
    self.reads += 1
    default = _cast(t, self.keys[key][2]) if return_default else None
    if key not in self.store:
      return default
    try:
      return _cast(t, self.store[key])
    except ValueError:
      return default

  def get_bool(self, key: str, block: bool = False) -> bool:
    self._check(key)
    self.reads += 1
    return self.store.get(key) == "1"
