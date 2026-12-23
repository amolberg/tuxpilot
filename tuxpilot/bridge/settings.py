"""Settings writes from the car screen (protocol v1.1): the only path from the bridge to openpilot's own params.

Everything a `params.set` needs is decided here, and the allowlist is enforced here, not by the caller:

- the key must be on `protocol.PARAMS_ALLOWLIST` and not `read_only`; nothing else can ever be written (the
  bridge's own TuxBridge* keys included: those go through store.py only),
- "allow changes" (`TuxBridgeWrites`) must be on, re-read on every write,
- the key's lock param (e.g. `AlwaysOnDMLock`) must be clear,
- the value must have the key's type and range (a bool is not an int, an int is not a bool),
- `offroad` keys only while the device is known to be offroad (unknown = onroad),
- after the write the value is read back; a different value is `write_failed`.

The per-client rate limit (1 write/s) lives in the server session, which calls `check()` then `write()`; `write()`
repeats every check, so it is safe on its own. tests/test_safety.py checks that this module and store.py are the
only bridge modules that call a Params writer.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile

from tuxpilot.bridge.protocol import PARAMS_ALLOWLIST, WRITES_KEY, AllowedParam

log = logging.getLogger("tuxbridge")


class SettingsError(Exception):
  """A refused or failed write; `code` is a protocol error code (protocol.ERRORS)."""

  def __init__(self, code: str, msg: str, **extra):
    super().__init__(msg)
    self.code, self.msg, self.extra = code, msg, extra


def coerce(spec: AllowedParam, raw):
  """A value read from Params as the key's JSON type, or None (unset/unreadable)."""
  if raw is None:
    return None
  try:
    if isinstance(raw, bytes):
      raw = raw.decode()
    if spec.type == "bool":
      return raw if isinstance(raw, bool) else str(raw).strip() in ("1", "true", "True")
    return int(raw)
  except (TypeError, ValueError):
    return None


def validate(spec: AllowedParam, value):
  """The value if it has the key's type and range, else SettingsError invalid_value."""
  if spec.type == "bool":
    if not isinstance(value, bool):
      raise SettingsError("invalid_value", f"{spec.key} needs true or false")
    return value
  if isinstance(value, bool) or not isinstance(value, int):
    raise SettingsError("invalid_value", f"{spec.key} needs an integer")
  if (spec.minimum is not None and value < spec.minimum) or (spec.maximum is not None and value > spec.maximum):
    raise SettingsError("invalid_value", f"{spec.key} must be {spec.minimum}..{spec.maximum}")
  return value


class SettingsWriter:
  """Reads and writes the allowlisted keys of one Params-like object (device Params, FakeParams or JsonParams)."""

  def __init__(self, params):
    self.params = params

  # ------------------------------------------------------------ state

  def enabled(self) -> bool:
    """`TuxBridgeWrites` ("allow changes" on the comma). Unreadable counts as off."""
    try:
      return bool(self.params.get_bool(WRITES_KEY))
    except Exception:
      log.exception("tuxbridge: reading %s failed", WRITES_KEY)
      return False

  def _flag(self, key: str) -> bool:
    try:
      return bool(self.params.get_bool(key))
    except Exception:
      return True  # an unreadable lock counts as locked

  def locked(self, spec: AllowedParam) -> bool:
    return spec.read_only or (spec.lock_key is not None and self._flag(spec.lock_key))

  def read(self, key: str):
    spec = PARAMS_ALLOWLIST[key]
    try:
      return coerce(spec, self.params.get(key))
    except Exception:
      log.exception("tuxbridge: reading %s failed", key)
      return None

  def status(self, key: str, onroad: bool | None, enabled: bool | None = None) -> tuple[bool, str | None]:
    """(writable now, reason if not). `onroad` None = unknown = onroad. Reasons in order: locked, writes_disabled,
    onroad."""
    spec = PARAMS_ALLOWLIST[key]
    if self.locked(spec):
      return False, "locked"
    if not (self.enabled() if enabled is None else enabled):
      return False, "writes_disabled"
    if spec.when != "live" and onroad is not False:
      return False, "onroad"
    return True, None

  # ------------------------------------------------------------ writes

  def check(self, key, value, onroad: bool | None):
    """Every rule except the rate limit. Returns (spec, validated value) or raises SettingsError."""
    if not self.enabled():
      raise SettingsError("not_supported", "settings changes are off on the comma (no params.write feature)")
    if not isinstance(key, str):
      raise SettingsError("bad_request", "`key` must be a string")
    if key not in PARAMS_ALLOWLIST:
      raise SettingsError("not_allowed", "not on the allowlist", keys=[key])
    spec = PARAMS_ALLOWLIST[key]
    if spec.read_only:
      raise SettingsError("locked", f"{key} is read-only over the bridge; change it on the comma")
    if spec.lock_key is not None and self._flag(spec.lock_key):
      raise SettingsError("locked", f"{key} is locked on the comma ({spec.lock_key})")
    value = validate(spec, value)
    if spec.when != "live" and onroad is not False:
      raise SettingsError("not_writable_onroad", f"{key} can only be changed while parked (offroad)" +
                          ("" if onroad else "; the onroad state is unknown right now"))
    return spec, value

  def write(self, key, value, onroad: bool | None, who: str = "?"):
    """Check, write, read back. Returns the value read back. Blocking (Params writes are synchronous)."""
    spec, value = self.check(key, value, onroad)
    old = self.read(key)
    if spec.type == "bool":
      self.params.put_bool(key, value, block=True)
    else:
      self.params.put(key, value, block=True)
    new = self.read(key)
    log.info("tuxbridge: params.set by %s: %s %r -> %r", who, key, old, new)
    if new != value or type(new) is not type(value):
      log.warning("tuxbridge: params.set %s: wrote %r, read back %r", key, value, new)
      raise SettingsError("write_failed", f"{key}: wrote {json.dumps(value)}, read back {json.dumps(new)}")
    return new


class JsonParams:
  """A Params look-alike for the PC mock: values in one JSON file (`params.json` in the mock's state dir), falling
  back to `defaults`. The mock keeps TuxBridgeWrites in `defaults` only (from --allow-writes / the `writes`
  command); SettingsWriter never writes it, so it never lands in the file."""

  FILE = "params.json"

  def __init__(self, directory: str, defaults: dict | None = None):
    self.dir = directory
    self.path = os.path.join(directory, self.FILE)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    self.defaults = dict(defaults or {})

  def _load(self) -> dict:
    try:
      with open(self.path) as f:
        data = json.load(f)
      return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
      return {}

  def _save(self, data: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-params-")
    with os.fdopen(fd, "w") as f:
      json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, self.path)

  def get(self, key: str, block: bool = False, return_default: bool = False):
    data = self._load()
    return data[key] if key in data else self.defaults.get(key)

  def get_bool(self, key: str, block: bool = False) -> bool:
    return self.get(key) is True

  def put(self, key: str, value, block: bool = False) -> None:
    data = self._load()
    data[key] = value
    self._save(data)

  def put_bool(self, key: str, value: bool, block: bool = False) -> None:
    self.put(key, bool(value))
