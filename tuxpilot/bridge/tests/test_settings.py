"""v1.1 settings writes, unit level: every allowlist row (type, range, live/offroad, onroad and unknown onroad
refused), writes disabled, locks, read-only keys, read-back mismatch, and that nothing else can be written."""
import pytest

from tuxpilot.bridge.tests import helpers  # noqa: F401  (env + stubs)
from tuxpilot.bridge import protocol as P
from tuxpilot.bridge.settings import JsonParams, SettingsError, SettingsWriter
from tuxpilot.tests.fake_params import FakeParams, load_param_keys

# The shared contract table (CONTRACT.md 5.3, binding for the app too), copied here on purpose: a change to the
# allowlist has to change this test as well. key: (type, min, max, when, unit, special)
CONTRACT_TABLE = {
  "LongitudinalPersonality": ("int", 0, 2, "live", None, None),
  "IsMetric": ("bool", None, None, "live", None, None),
  "ShowDebugInfo": ("bool", None, None, "offroad", None, None),   # table said live: the UI only reads it at start
  "QuietMode": ("bool", None, None, "live", None, None),
  "GreenLightAlert": ("bool", None, None, "live", None, None),
  "LeadDepartAlert": ("bool", None, None, "live", None, None),
  "IsLdwEnabled": ("bool", None, None, "offroad", None, None),
  "AlwaysOnDM": ("bool", None, None, "offroad", None, "AlwaysOnDMLock"),
  "OpenpilotEnabledToggle": ("bool", None, None, "offroad", None, None),
  "RecordFront": ("bool", None, None, "offroad", None, "RecordFrontLock"),
  "BlinkerPauseLateralControl": ("int", 0, 1, "offroad", None, None),
  "BlinkerMinLateralControlSpeed": ("int", 0, 130, "offroad", "speed", None),
  "BlinkerLateralReengageDelay": ("int", 0, 10, "offroad", "s", None),
  "RoadEdgeLaneChangeEnabled": ("bool", None, None, "offroad", None, None),
  "MaxTimeOffroad": ("int", 0, 1800, "offroad", "min", None),
  "Mads": ("bool", None, None, "offroad", None, "read_only"),
}
WRITABLE = [k for k, row in CONTRACT_TABLE.items() if row[5] != "read_only"]
LIVE = [k for k in WRITABLE if CONTRACT_TABLE[k][3] == "live"]
OFFROAD = [k for k in WRITABLE if CONTRACT_TABLE[k][3] == "offroad"]


def writer(enabled=True, **values):
  p = FakeParams({P.WRITES_KEY: enabled, **values})
  return SettingsWriter(p), p


def valid_values(key):
  t, lo, hi = CONTRACT_TABLE[key][:3]
  return [True, False] if t == "bool" else sorted({lo, hi, (lo + hi) // 2})


def invalid_values(key):
  t, lo, hi = CONTRACT_TABLE[key][:3]
  if t == "bool":
    return [1, 0, "true", "1", None, 1.0, [True], {"v": True}]
  return [True, False, lo - 1, hi + 1, float(lo), str(lo), None, [lo]]


def code_of(fn, *a):
  with pytest.raises(SettingsError) as e:
    fn(*a)
  return e.value.code


def test_allowlist_is_the_contract_table():
  assert set(P.PARAMS_ALLOWLIST) == set(CONTRACT_TABLE)
  for key, (t, lo, hi, when, unit, special) in CONTRACT_TABLE.items():
    spec = P.PARAMS_ALLOWLIST[key]
    assert (spec.type, spec.minimum, spec.maximum, spec.when, spec.unit) == (t, lo, hi, when, unit), key
    assert spec.read_only == (special == "read_only"), key
    assert spec.lock_key == (special if special not in (None, "read_only") else None), key


def test_every_key_is_a_real_param_of_that_type():
  keys = load_param_keys()
  for key, spec in P.PARAMS_ALLOWLIST.items():
    assert keys[key][1] == {"bool": "BOOL", "int": "INT"}[spec.type], key
    if spec.lock_key:
      assert keys[spec.lock_key][1] == "BOOL"
  assert keys[P.WRITES_KEY] == ("PERSISTENT", "BOOL", "0")


def test_never_writable_keys_are_not_on_the_allowlist():
  for key in ("AlphaLongitudinalEnabled", "JoystickDebugMode", "LongitudinalManeuverMode", "LateralManeuverMode",
              "SshEnabled", "AdbEnabled", "GithubUsername", "GithubSshKeys", "CarParamsPersistent", "CalibrationParams",
              "DongleId", "UpdaterTargetBranch", "TuxBridgeEnabled", "TuxBridgeWrites", "TuxBridgeTokens",
              "TuxBridgePairing", "TuxBridgeInterface", "AlwaysOnDMLock", "RecordFrontLock", "MadsSteeringMode"):
    assert key not in P.PARAMS_ALLOWLIST
    w, p = writer(AlwaysOnDMLock=False)
    before = dict(p.store)
    assert code_of(w.write, key, True, False) == "not_allowed"
    assert code_of(w.write, key, 1, False) == "not_allowed"
    assert p.store == before


@pytest.mark.parametrize("key", WRITABLE)
def test_valid_values_written_offroad_and_read_back(key):
  w, p = writer()
  for v in valid_values(key):
    assert w.write(key, v, onroad=False, who="t") == v
    assert w.read(key) == v and type(w.read(key)) is type(v)
    assert p.get(key) == v


@pytest.mark.parametrize("key", WRITABLE)
def test_invalid_values_refused(key):
  w, p = writer()
  before = dict(p.store)
  for v in invalid_values(key):
    assert code_of(w.write, key, v, False) == "invalid_value", (key, v)
  assert p.store == before


@pytest.mark.parametrize("key", LIVE)
@pytest.mark.parametrize("onroad", [True, None])
def test_live_keys_writable_onroad_and_unknown(key, onroad):
  w, _ = writer()
  v = valid_values(key)[-1]
  assert w.write(key, v, onroad=onroad) == v
  assert w.status(key, onroad) == (True, None)


@pytest.mark.parametrize("key", OFFROAD)
@pytest.mark.parametrize("onroad", [True, None])
def test_offroad_keys_refused_onroad_and_unknown(key, onroad):
  w, p = writer()
  before = dict(p.store)
  assert code_of(w.write, key, valid_values(key)[0], onroad) == "not_writable_onroad"
  assert p.store == before
  assert w.status(key, onroad) == (False, "onroad")
  assert w.status(key, False) == (True, None)


@pytest.mark.parametrize("key", list(CONTRACT_TABLE))
def test_writes_disabled_refuses_everything(key):
  w, p = writer(enabled=False)
  before = dict(p.store)
  for onroad in (False, True, None):
    assert code_of(w.write, key, valid_values(key if key in WRITABLE else "IsMetric")[0], onroad) == "not_supported"
  assert p.store == before
  assert w.status(key, False) == (False, "locked" if key == "Mads" else "writes_disabled")


def test_unset_writes_flag_counts_as_off():
  w = SettingsWriter(FakeParams())
  assert not w.enabled()
  assert code_of(w.write, "QuietMode", True, False) == "not_supported"


@pytest.mark.parametrize("key,lock", [("AlwaysOnDM", "AlwaysOnDMLock"), ("RecordFront", "RecordFrontLock")])
def test_locked_keys(key, lock):
  w, p = writer(**{lock: True, key: False})
  assert code_of(w.write, key, True, False) == "locked"
  assert p.get(key) is False
  assert w.status(key, False) == (False, "locked")
  p.put_bool(lock, False)
  assert w.write(key, True, False) is True


def test_mads_is_read_only_always():
  w, p = writer(Mads=False)
  for onroad in (False, True, None):
    for v in (True, False, 1, "x"):
      assert code_of(w.write, "Mads", v, onroad) == "locked"
    assert w.status("Mads", onroad) == (False, "locked")
  assert p.get("Mads") is False


def test_reason_order():
  w, _ = writer(enabled=False, AlwaysOnDMLock=True)
  assert w.status("AlwaysOnDM", True) == (False, "locked")          # locked beats writes_disabled
  assert w.status("IsLdwEnabled", True) == (False, "writes_disabled")  # writes_disabled beats onroad
  assert w.status("IsLdwEnabled", True, enabled=True) == (False, "onroad")


class StuckParams(FakeParams):
  """A Params whose writes don't stick for one key (another writer, a full disk, ...)."""

  def put(self, key, value, block=False):
    if key != "QuietMode":
      super().put(key, value, block)


def test_read_back_mismatch_is_write_failed():
  p = StuckParams({P.WRITES_KEY: True})
  p.store["QuietMode"] = "0"
  w = SettingsWriter(p)
  with pytest.raises(SettingsError) as e:
    w.write("QuietMode", True, onroad=False, who="'mg' (ab12)")
  assert e.value.code == "write_failed" and "read back false" in e.value.msg


def test_audit_log_line(caplog):
  w, _ = writer(QuietMode=False)
  with caplog.at_level("INFO", logger="tuxbridge"):
    w.write("QuietMode", True, onroad=True, who="'MG4 head unit' (1a2b3c4d)")
  assert "params.set by 'MG4 head unit' (1a2b3c4d): QuietMode False -> True" in caplog.text


def test_bad_key_type():
  w, _ = writer()
  assert code_of(w.write, 5, True, False) == "bad_request"


def test_json_params_for_the_mock(tmp_path):
  jp = JsonParams(str(tmp_path), {"QuietMode": False, P.WRITES_KEY: True})
  w = SettingsWriter(jp)
  assert w.write("QuietMode", True, False) is True
  assert w.write("MaxTimeOffroad", 60, False) == 60
  again = JsonParams(str(tmp_path), {"QuietMode": False})       # restart: kept in the state dir
  assert again.get("QuietMode") is True and again.get("MaxTimeOffroad") == 60
  assert P.WRITES_KEY not in open(again.path).read()             # the switch is never persisted by the mock
