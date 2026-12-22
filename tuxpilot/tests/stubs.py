"""Import stubs so TuxPilot unit tests run offline without a SCons build.

Only installed when the real module cannot be imported: on a full build (device, CI) the real modules are used.
- openpilot.common.params: needs the compiled libparams_c; replaced by FakeParams.
- msgq: needs the compiled msgq IPC; only its names are needed to import openpilot.cereal.messaging.
"""
import importlib
import sys
import types

from tuxpilot.tests.fake_params import FakeParams


def _stub_params() -> None:
  try:
    importlib.import_module("openpilot.common.params")
  except OSError:
    mod = types.ModuleType("openpilot.common.params")
    mod.Params = FakeParams  # type: ignore[attr-defined]
    sys.modules["openpilot.common.params"] = mod


class _Dummy:
  def __init__(self, *args, **kwargs):
    pass

  def __call__(self, *args, **kwargs):
    return _Dummy()

  def __getattr__(self, name):
    return _Dummy()


def _msgq_attr(attr: str):
  if attr.startswith("__"):
    raise AttributeError(attr)
  if attr.endswith("Error"):
    return type(attr, (Exception,), {})
  return type(attr, (_Dummy,), {}) if attr[:1].isupper() else _Dummy()


def _stub_msgq() -> None:
  try:
    importlib.import_module("msgq")
  except ImportError:
    for name in ("msgq", "msgq.visionipc"):
      mod = types.ModuleType(name)
      mod.__getattr__ = _msgq_attr  # type: ignore[method-assign]
      sys.modules[name] = mod
    sys.modules["msgq"].visionipc = sys.modules["msgq.visionipc"]  # type: ignore[attr-defined]


def install() -> None:
  _stub_params()
  _stub_msgq()
