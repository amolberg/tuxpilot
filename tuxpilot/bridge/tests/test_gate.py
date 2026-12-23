"""The process-config gate: tuxbridged runs only with TuxBridgeEnabled (default off), onroad and offroad."""
import pytest

from tuxpilot.bridge.tests import helpers  # noqa: F401  (env + stubs)
from tuxpilot.tests.fake_params import FakeParams, load_param_keys


@pytest.fixture(scope="module")
def proc():
  from openpilot.system.manager.process_config import managed_processes, procs
  assert len(procs) == len(managed_processes)
  return managed_processes["tuxbridged"]


def test_registered_as_python_process(proc):
  from openpilot.system.manager.process import PythonProcess
  assert isinstance(proc, PythonProcess) and proc.module == "tuxpilot.bridge.bridged" and proc.enabled


@pytest.mark.parametrize("started", [False, True])
def test_off_by_default(proc, started):
  assert proc.should_run(started, FakeParams(), None) is False


@pytest.mark.parametrize("started", [False, True])
def test_runs_onroad_and_offroad_when_enabled(proc, started):
  assert proc.should_run(started, FakeParams({"TuxBridgeEnabled": True}), None) is True
  assert proc.should_run(started, FakeParams({"TuxBridgeEnabled": False}), None) is False


def test_param_keys():
  keys = load_param_keys()
  assert keys["TuxBridgeEnabled"] == ("PERSISTENT", "BOOL", "0")
  assert keys["TuxBridgeInterface"] == ("PERSISTENT", "STRING", "wlan0")
  assert keys["TuxBridgeTokens"] == ("PERSISTENT | DONT_LOG", "JSON", None)
  assert keys["TuxBridgePairing"] == ("CLEAR_ON_MANAGER_START | DONT_LOG", "JSON", None)
  assert keys["TuxBridgeWrites"] == ("PERSISTENT", "BOOL", "0")  # v1.1 "allow changes", off by default


def test_bridged_exits_when_disabled(monkeypatch):
  import asyncio
  from tuxpilot.bridge import bridged

  def boom(*a, **kw):
    raise AssertionError("must not start the server when disabled")

  monkeypatch.setattr(asyncio, "run", boom)
  bridged.main()  # the stubbed Params (FakeParams) has TuxBridgeEnabled = default 0
