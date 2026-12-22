"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: sunnypilot's PowerMonitoring.max_time_offroad_exceeded, moved out of power_monitoring.py so the
upstream hook is one line.
"""

# MaxTimeOffroad param, in minutes (sunnypilot semantics):
# - the registered default 1800 min (= 30 h, written by manager on boot) equals upstream MAX_TIME_OFFROAD_S;
# - 0 = no time limit (the low-voltage and battery-capacity shutdowns still apply);
# - unset, negative or unreadable values fall back to the stock limit passed in by power_monitoring.
PARAM = "MaxTimeOffroad"


def max_time_offroad_exceeded(params, offroad_time: float, stock_limit_s: float) -> bool:
  try:
    minutes = params.get(PARAM)
  except Exception:
    minutes = None
  if isinstance(minutes, int) and minutes >= 0:
    return 0 < minutes * 60 <= offroad_time
  return offroad_time > stock_limit_s
