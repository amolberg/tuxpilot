"""The bridge can only observe: no publishing, no CAN, no Params writes except its own keys, never 0.0.0.0."""
import ast
import glob
import os
import subprocess
import sys

import pytest

from tuxpilot.bridge.tests import helpers  # noqa: F401  (env + stubs)
from tuxpilot.bridge import netif
from tuxpilot.bridge.topics import SERVICES

BRIDGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCES = sorted(p for p in glob.glob(os.path.join(BRIDGE_DIR, "*.py")))
REPO = os.path.abspath(os.path.join(BRIDGE_DIR, "..", ".."))


def _code(path):
  with open(path) as f:
    return f.read()


FORBIDDEN_MODULES = ("panda", "opendbc.car", "openpilot.selfdrive.car", "openpilot.selfdrive.pandad",
                     "openpilot.selfdrive.controls", "openpilot.selfdrive.selfdrived", "openpilot.tools.joystick")
FORBIDDEN_NAMES = {"PubMaster", "pub_sock", "sendcan", "can_send", "testJoystick"}
PARAM_WRITERS = {"put", "put_bool", "put_nonblocking", "remove", "clear_all"}


def _ast(path):
  return ast.parse(_code(path), path)


def test_no_publishing_or_can_in_bridge_code():
  """Checked on the syntax tree (imports + identifiers), so comments and docs may still mention them."""
  for path in SOURCES:
    tree = _ast(path)
    mods = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    mods += [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module]
    bad = [m for m in mods if any(m == f or m.startswith(f + ".") for f in FORBIDDEN_MODULES)]
    assert not bad, f"{os.path.basename(path)} imports {bad}"
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert not names & FORBIDDEN_NAMES, f"{os.path.basename(path)} uses {names & FORBIDDEN_NAMES}"


def test_params_writes_only_in_store():
  hits = set()
  for path in SOURCES:
    for n in ast.walk(_ast(path)):
      if isinstance(n, ast.Attribute) and n.attr in PARAM_WRITERS:
        target = n.value.attr if isinstance(n.value, ast.Attribute) else getattr(n.value, "id", "")
        if "params" in target.lower():
          hits.add(os.path.basename(path))
  assert hits == {"store.py"}, hits


def test_import_graph_has_no_can_or_control_modules():
  code = (
    "import sys\n" +
    "from tuxpilot.tools import _env\n" +
    "from tuxpilot.tests import stubs; stubs.install()\n" +
    "import tuxpilot.bridge.bridged, tuxpilot.bridge.server, tuxpilot.bridge.hub, tuxpilot.bridge.source\n" +
    "import tuxpilot.bridge.mock, tuxpilot.bridge.replay, tuxpilot.bridge.synthetic, tuxpilot.bridge.pair\n" +
    "import openpilot.cereal.messaging\n" +
    "bad = [m for m in sys.modules if m == 'panda' or m.startswith(('panda.', 'opendbc.car', 'openpilot.selfdrive.car'," +
    " 'openpilot.selfdrive.pandad', 'openpilot.selfdrive.controls', 'openpilot.selfdrive.selfdrived'))]\n" +
    "print(bad)\n"
  )
  out = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=60,
                       env={**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, (REPO, os.environ.get("PYTHONPATH"))))})
  assert out.returncode == 0, out.stderr
  assert out.stdout.strip() == "[]"


def test_device_source_only_subscribes(monkeypatch):
  from openpilot.cereal import messaging
  from tuxpilot.bridge.source import DeviceSM
  subs = []

  class FakeSM:
    def __init__(self, services, *a, **kw):
      subs.append(list(services))
      self.seen = dict.fromkeys(services, False)
      self.recv_time = dict.fromkeys(services, 0.0)

    def update(self, timeout=0):
      pass

  def no_pub(*a, **kw):
    raise AssertionError("the bridge must never publish")

  monkeypatch.setattr(messaging, "SubMaster", FakeSM)
  monkeypatch.setattr(messaging, "PubMaster", no_pub)
  monkeypatch.setattr(messaging, "pub_sock", no_pub)
  dsm = DeviceSM()
  assert "gpsLocationExternal" not in subs[0]           # GPS only on request
  dsm.want_gps(True)
  assert subs[1] == ["gpsLocationExternal"]
  assert dsm.seen["gpsLocationExternal"] is False
  dsm.want_gps(False)
  assert dsm.gps is None and not dsm.seen["gpsLocationExternal"]
  assert {s for group in subs for s in group} <= set(SERVICES)


@pytest.mark.parametrize("addr", ["0.0.0.0", "::"])
def test_never_binds_unspecified(addr):
  with pytest.raises(netif.BindRefused):
    netif.resolve_bind_address(addr, on_device=True)
  with pytest.raises(netif.BindRefused):
    netif.resolve_bind_address(addr, on_device=False)


def test_bind_address_resolution():
  assert netif.resolve_bind_address("192.168.43.1", on_device=True) == "192.168.43.1"
  assert netif.resolve_bind_address("lo", on_device=False) == "127.0.0.1"   # interface name -> its IPv4
  with pytest.raises(netif.BindRefused):
    netif.resolve_bind_address("lo", on_device=True)                       # loopback is useless on the device
  assert netif.resolve_bind_address("nonexistent0", on_device=True) is None  # interface down -> wait
  assert netif.iface_ipv4("x" * 40) is None


def test_mock_refuses_on_device(monkeypatch, capsys):
  from tuxpilot.bridge import mock
  monkeypatch.setattr(mock, "on_comma_device", lambda: True)
  assert mock.main(["--insecure-no-tls", "--dev-token", "x"]) == 2
  assert "must not run on a comma device" in capsys.readouterr().err
