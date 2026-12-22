"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: adapted from openpilot/sunnypilot/selfdrive/ui/quiet_mode.py (license copy in
tuxpilot/sunnypilot/LICENSE.md). TuxPilot rule, stricter than sunnypilot: quiet mode mutes ONLY engage, disengage
and refuse. Every other AudibleAlert (prompts, driver-monitoring prompts, pre-alerts, warnings and soundd's
critical-max ramp sounds) plays as stock, including values a future upstream sync adds. Changes: an explicit
mute list instead of sunnypilot's ALERTS_ALWAYS_PLAY allow list, injectable Params, a time-based param refresh, and
filter_alert() as the soundd hook.
"""
import time

from openpilot.cereal import log

AudibleAlert = log.SelfdriveState.AudibleAlert

# The only sounds quiet mode may mute. Anything not listed here always plays.
QUIET_MODE_MUTED = frozenset({
  AudibleAlert.engage,
  AudibleAlert.disengage,
  AudibleAlert.refuse,
})

PARAM_REFRESH_S = 2.5  # as sunnypilot (every 50 frames at 20 Hz)


class QuietMode:
  def __init__(self, params=None):
    if params is None:
      from openpilot.common.params import Params
      params = Params()
    self.params = params
    self.enabled: bool = self.params.get_bool("QuietMode")
    self._last_read = time.monotonic()

  def load_param(self, now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    if now - self._last_read >= PARAM_REFRESH_S:
      self._last_read = now
      try:
        self.enabled = self.params.get_bool("QuietMode")
      except Exception:
        pass  # keep the last value

  @staticmethod
  def is_muted(enabled: bool, alert: int) -> bool:
    return bool(enabled) and alert in QUIET_MODE_MUTED

  def should_play_sound(self, current_alert: int) -> bool:
    return current_alert != AudibleAlert.none and not self.is_muted(self.enabled, current_alert)

  def filter_alert(self, alert: int) -> int:
    """soundd hook: the alert to play, AudibleAlert.none if quiet mode mutes it."""
    self.load_param()
    return AudibleAlert.none if self.is_muted(self.enabled, alert) else alert
