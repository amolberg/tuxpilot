"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: adapted from openpilot/sunnypilot/selfdrive/controls/lib/e2e_alerts_helper.py (license copy in
tuxpilot/sunnypilot/LICENSE.md). The trigger logic and state machine are unchanged. Changes: it runs in selfdrived
(not plannerd) and steps once per received modelV2 so the DT_MDL timers keep their meaning; update() returns True
on the frame a chime should play (the caller adds the upstream e2eChime event) instead of adding to EventsSP;
"engaged" is passed in by the caller; injectable Params with an optional background refresh (param_thread).
"""
import threading
import time

from openpilot.common.realtime import DT_MDL

GREEN_LIGHT_X_THRESHOLD = 30
LEAD_DEPART_DIST_THRESHOLD = 1.0
TRIGGER_TIMER_THRESHOLD = 0.3
PARAMS_UPDATE_PERIOD = 3  # seconds, as sunnypilot


class E2EStates:
  INACTIVE = 0
  ARMED = 1
  CONSUMED = 2


class E2EAlertsHelper:
  def __init__(self, params=None, param_thread: bool = False):
    if params is None:
      from openpilot.common.params import Params
      params = Params()
    self._params = params
    self._param_thread = param_thread
    self.frame = -1
    self.green_light_state = E2EStates.INACTIVE
    self.prev_green_light_state = E2EStates.INACTIVE
    self.lead_depart_state = E2EStates.INACTIVE
    self.prev_lead_depart_state = E2EStates.INACTIVE

    self.green_light_alert = False
    self.lead_depart_alert = False
    self.green_light_alert_enabled = False
    self.lead_depart_alert_enabled = False
    self.read_params()

    self.green_light_trigger_timer = 0
    self.lead_depart_trigger_timer = 0
    self.last_lead_distance = -1
    self.last_moving_frame = -1

    self.allowed = False
    self.last_allowed = False
    self.has_lead = False

    self.lead_depart_arm_timer = 0
    self.lead_depart_confirmed_lead = False
    self.lead_depart_armed = False

    if param_thread:
      threading.Thread(target=self._param_loop, daemon=True, name="e2e_alerts_params").start()

  def _param_loop(self) -> None:
    while True:
      time.sleep(PARAMS_UPDATE_PERIOD)
      try:
        self.read_params()
      except Exception:
        pass  # keep the last values

  def read_params(self) -> None:
    self.green_light_alert_enabled = self._params.get_bool("GreenLightAlert")
    self.lead_depart_alert_enabled = self._params.get_bool("LeadDepartAlert")

  def _read_params(self) -> None:
    if not self._param_thread and self.frame % int(PARAMS_UPDATE_PERIOD / DT_MDL) == 0:
      self.read_params()

  def update_alert_trigger(self, CS, model_v2, radar_state, enabled: bool):
    model_x = model_v2.position.x
    max_idx = len(model_x) - 1
    self.has_lead = radar_state.leadOne.present
    lead_dRel = radar_state.leadOne.dRel

    standstill = CS.standstill
    moving = not standstill and CS.vEgo > 0.1

    if moving:
      self.last_moving_frame = self.frame
    recent_moving = self.last_moving_frame == -1 or (self.frame - self.last_moving_frame) * DT_MDL < 2.0

    self.allowed = not moving and not CS.gasPressed and not enabled and not recent_moving

    # Green Light Alert
    green_light_trigger = False
    if self.green_light_state == E2EStates.ARMED:
      if max_idx >= 0 and model_x[max_idx] > GREEN_LIGHT_X_THRESHOLD:
        self.green_light_trigger_timer += 1
      else:
        self.green_light_trigger_timer = 0

      if self.green_light_trigger_timer * DT_MDL > TRIGGER_TIMER_THRESHOLD:
        green_light_trigger = True
    elif self.green_light_state != E2EStates.ARMED:
      self.green_light_trigger_timer = 0

    # Lead Departure Alert
    close_lead_valid = self.has_lead and lead_dRel < 8.0
    if self.allowed and not self.last_allowed and close_lead_valid:
      self.lead_depart_confirmed_lead = True
    elif not self.allowed:
      self.lead_depart_confirmed_lead = False

    if self.allowed and self.lead_depart_confirmed_lead and close_lead_valid:
      self.lead_depart_arm_timer += 1

      if self.lead_depart_arm_timer * DT_MDL >= 1.0:
        self.lead_depart_armed = True
    else:
      self.lead_depart_arm_timer = 0
      self.lead_depart_armed = False

    lead_depart_trigger = False
    if self.lead_depart_state == E2EStates.ARMED:
      if self.last_lead_distance == -1 or lead_dRel < self.last_lead_distance:
        self.last_lead_distance = lead_dRel

      if self.last_lead_distance != -1 and (lead_dRel - self.last_lead_distance > LEAD_DEPART_DIST_THRESHOLD):
        self.lead_depart_trigger_timer += 1
      else:
        self.lead_depart_trigger_timer = 0

      if self.lead_depart_trigger_timer * DT_MDL > TRIGGER_TIMER_THRESHOLD:
        lead_depart_trigger = True
    elif self.lead_depart_state != E2EStates.ARMED:
      self.last_lead_distance = -1
      self.lead_depart_trigger_timer = 0

    self.last_allowed = self.allowed

    return green_light_trigger, lead_depart_trigger

  @staticmethod
  def update_state_machine(state: int, enabled: bool, allowed: bool, triggered: bool) -> tuple[int, bool]:
    if state != E2EStates.INACTIVE:
      if not allowed or not enabled:
        state = E2EStates.INACTIVE

      else:
        if state == E2EStates.ARMED:
          if triggered:
            state = E2EStates.CONSUMED

        elif state == E2EStates.CONSUMED:
          pass

    elif state == E2EStates.INACTIVE:
      if allowed and enabled:
        state = E2EStates.ARMED

    return state, triggered

  def step(self, CS, model_v2, radar_state, enabled: bool) -> bool:
    """One model frame. Returns True when a chime should play."""
    self._read_params()

    green_light_trigger, lead_depart_trigger = self.update_alert_trigger(CS, model_v2, radar_state, enabled)

    self.prev_green_light_state = self.green_light_state
    self.prev_lead_depart_state = self.lead_depart_state

    self.green_light_state, self.green_light_alert = self.update_state_machine(
      self.green_light_state,
      self.green_light_alert_enabled,
      self.allowed and not self.has_lead,
      green_light_trigger
    )

    self.lead_depart_state, self.lead_depart_alert = self.update_state_machine(
      self.lead_depart_state,
      self.lead_depart_alert_enabled,
      self.allowed and self.lead_depart_armed,
      lead_depart_trigger
    )

    self.frame += 1
    return bool(self.green_light_alert or self.lead_depart_alert)

  def update(self, sm, CS, enabled: bool) -> bool:
    """selfdrived hook, call every frame: steps on each new modelV2 and returns True on the chime frame."""
    if not sm.updated['modelV2']:
      return False
    return self.step(CS, sm['modelV2'], sm['radarState'], enabled)
