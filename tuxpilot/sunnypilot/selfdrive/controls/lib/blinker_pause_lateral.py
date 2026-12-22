"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: adapted from openpilot/sunnypilot/selfdrive/controls/lib/blinker_pause_lateral.py (license copy in
tuxpilot/sunnypilot/LICENSE.md). Changes: injectable Params, params are refreshed in a background thread instead
of the 100 Hz loop, the timer resets while the feature is off, and apply() is the controlsd hook, which can only
turn lateral off.
"""
import threading
import time

from opendbc.car.structs import car

from openpilot.common.constants import CV
from openpilot.common.realtime import DT_CTRL

PARAMS_UPDATE_PERIOD = 3  # seconds, as sunnypilot


class BlinkerPauseLateral:
  def __init__(self, params=None, param_thread: bool = False):
    if params is None:
      from openpilot.common.params import Params
      params = Params()
    self.params = params

    self.enabled = False
    self.is_metric = False
    self.min_speed = 0
    self.reengage_delay = 0
    self.blinker_off_timer = 0.0
    self.get_params()

    if param_thread:
      threading.Thread(target=self._param_loop, daemon=True, name="blinker_pause_params").start()

  def _param_loop(self) -> None:
    while True:
      time.sleep(PARAMS_UPDATE_PERIOD)
      try:
        self.get_params()
      except Exception:
        pass  # keep the last values; never take controlsd down for a param read

  def get_params(self) -> None:
    self.enabled = self.params.get_bool("BlinkerPauseLateralControl")
    self.is_metric = self.params.get_bool("IsMetric")
    self.min_speed = self.params.get("BlinkerMinLateralControlSpeed", return_default=True) or 0
    self.reengage_delay = self.params.get("BlinkerLateralReengageDelay", return_default=True) or 0

  def update(self, CS: car.CarState, DT_CTRL: float = DT_CTRL) -> bool:
    """True while lateral should be paused."""
    if not self.enabled:
      self.blinker_off_timer = 0.0
      return False

    one_blinker = CS.leftBlinker != CS.rightBlinker
    speed_factor = CV.KPH_TO_MS if self.is_metric else CV.MPH_TO_MS
    min_speed_ms = self.min_speed * speed_factor

    below_speed = CS.vEgo < min_speed_ms

    if one_blinker and below_speed:
      self.blinker_off_timer = self.reengage_delay
    elif self.blinker_off_timer > 0:
      self.blinker_off_timer -= DT_CTRL

    return bool((one_blinker and below_speed) or self.blinker_off_timer > 0)

  def apply(self, CS: car.CarState, lat_active: bool) -> bool:
    """controlsd hook, call once per control frame: lat_active with the pause applied. Never turns lateral on."""
    paused = self.update(CS)
    return bool(lat_active) and not paused
