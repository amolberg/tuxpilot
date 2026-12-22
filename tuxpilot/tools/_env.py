"""Make `openpilot` and `opendbc` importable without a SCons build.

openpilot: the repo root (two levels above this package) is put on sys.path.
opendbc:   $OPENDBC_REPO, else <repo>/opendbc_repo if the submodule is checked out.
"""
import importlib.util
import os
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def setup() -> None:
  if importlib.util.find_spec("openpilot") is None and REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
  if importlib.util.find_spec("opendbc") is None:
    for cand in (os.environ.get("OPENDBC_REPO"), os.path.join(REPO_ROOT, "opendbc_repo")):
      if cand and os.path.isdir(os.path.join(cand, "opendbc")):
        sys.path.insert(0, cand)
        break
    else:
      raise ImportError("opendbc not found: set OPENDBC_REPO=/path/to/opendbc_repo (or put it on PYTHONPATH)")


setup()
