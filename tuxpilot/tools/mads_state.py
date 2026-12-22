#!/usr/bin/env python3
"""Decode the TuxPilot MADS state (customReservedRawData0) from rlogs, next to selfdriveState and the panda's view.

    python -m tuxpilot.tools.mads_state <log>...        # same log specs as canlog.py (files, directories, route ids)

Prints one line per change of (MADS status, selfdriveState.enabled, pandaStates[0].controlsAllowed/RESERVED1).
The payload format is in tuxpilot/sunnypilot/mads/transport.py.
"""
import argparse

from tuxpilot.tools import _env  # noqa: F401  (sys.path setup for openpilot/opendbc)
from tuxpilot.tools.canlog import _iter_events, resolve
from tuxpilot.sunnypilot.mads.transport import SERVICE, decode


def changes(paths: list[str]):
  """(seconds since the first event, MADS status, openpilot enabled, panda controls allowed, panda lateral) on change"""
  t0 = None
  mads = decode(None)
  enabled = controls_allowed = lateral = False
  last = None
  for path in paths:
    for evt in _iter_events(path):
      try:
        which = evt.which()
      except Exception:
        continue
      t0 = evt.logMonoTime if t0 is None else t0
      if which == SERVICE:
        mads = decode(bytes(getattr(evt, SERVICE)))
      elif which == "selfdriveState":
        enabled = evt.selfdriveState.enabled
      elif which == "pandaStates" and len(evt.pandaStates):
        controls_allowed = evt.pandaStates[0].controlsAllowed
        lateral = evt.pandaStates[0].controlsAllowedRESERVED1
      else:
        continue
      cur = (mads, enabled, controls_allowed, lateral)
      if cur != last:
        last = cur
        yield ((evt.logMonoTime - t0) / 1e9, *cur)


def main(argv=None):
  p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  p.add_argument("logs", nargs="+")
  p.add_argument("--cache-dir")
  args = p.parse_args(argv)
  for t, mads, enabled, controls_allowed, lateral in changes(resolve(args.logs, args.cache_dir)):
    flags = f"available={int(mads.available)} enabled={int(mads.enabled)} active={int(mads.active)}"
    panda = f"controls_allowed={int(controls_allowed)} lateral_or_full={int(lateral)}"
    print(f"{t:9.2f}s  mads={mads.state.name:<13} {flags}  openpilot_enabled={int(enabled)}  panda: {panda}")


if __name__ == "__main__":
  main()
