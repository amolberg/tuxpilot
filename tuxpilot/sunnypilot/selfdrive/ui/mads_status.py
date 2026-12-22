"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: the MADS part of sunnypilot's selfdrive/ui/sunnypilot/ui_state.py:update_status at fa0c401a, for the
TuxPilot MADS state (no selfdriveStateSP, no longitudinal-only status in v1).
"""
from tuxpilot.sunnypilot.mads.transport import MadsStatus, MadsState

LAT_ONLY = "lat_only"
OVERRIDE = "override"


def mads_ui_status(selfdrive_enabled: bool, mads: MadsStatus) -> str | None:
  """the UIStatus value while openpilot is disengaged and MADS is engaged, None to keep the stock status"""
  if selfdrive_enabled or not mads.enabled:
    return None
  # sunnypilot shows a paused or overriding MADS like override
  if mads.state in (MadsState.paused, MadsState.overriding) or not mads.active:
    return OVERRIDE
  return LAT_ONLY
