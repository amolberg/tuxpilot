"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: hand-adapted from sunnypilot openpilot/sunnypilot/mads/mads.py at fa0c401a (latest MADS change ee120a148),
proposal 0001 sections 4 and 6. Differences:
- No CP_SP, no EventsSP, no custom.capnp: MADS is on exactly when card gave the panda the MADS bit
  (CP.alternativeExperience), and the brake mode is the one the panda got. MADS events are upstream EventName values;
  selfdrived calls update() after its own state machine ran, so they never reach openpilot's state machine.
- No main switch, no LKAS button, no wrongCarMode handling (v1: unified engagement only, the MG4 has none of them).
- Silent pauses (door/seatbelt at standstill, gear, brake hold, park brake, brake in pause mode) are read from the
  events this frame instead of swapping in sunnypilot's silent* events. Resuming adds lkasEnable (no sound).
- pcmDisable, buttonCancel and pedalPressed are only removed while MADS is enabled, so the stock alerts play otherwise.
  Re-engaging speed control from lateral-only keeps the stock engage sound (pcmEnable/buttonEnable are not removed, the
  MADS state machine just ignores them).
- TuxPilot rule: whenever speed control ends while steering continues, an audible alert plays:
  manualLongitudinalRequired (prompt) after a cancel button or a gas disengage, else cruiseDroppedLateralOn
  (warningSoft). sunnypilot only alerts on a cancel button event, which the MG4 has only in op-long.
- The lateral mismatch reads the panda's lateral bit from PandaState.controlsAllowedRESERVED1.
"""
from openpilot.cereal import log
from opendbc.car import structs
from openpilot.selfdrive.selfdrived.events import ET
from tuxpilot.sunnypilot.mads.helpers import (MadsSteeringModeOnBrake, mads_enabled_in_car_params, read_unified_engagement_mode,
                                              steering_mode_from_car_params)
from tuxpilot.sunnypilot.mads.state import StateMachine
from tuxpilot.sunnypilot.mads.transport import MadsState as State, MadsStatus

ButtonType = structs.CarState.ButtonEvent.Type
EventName = log.OnroadEvent.EventName
GearShifter = structs.CarState.GearShifter
SafetyModel = structs.CarParams.SafetyModel

IGNORED_SAFETY_MODES = (SafetyModel.silent, SafetyModel.noOutput)
LATERAL_MISMATCH_FRAMES = 200  # 2 s at 100 Hz, like selfdrived's controlsMismatch

# speed-control events that neither end nor alert in lateral-only (sunnypilot removes the same ones)
LATERAL_ONLY_REMOVED = (EventName.preEnableStandstill, EventName.belowEngageSpeed, EventName.speedTooLow,
                        EventName.cruiseDisabled, EventName.manualRestart, EventName.espActive)
ENABLE_EVENTS = (EventName.pcmEnable, EventName.buttonEnable)


def _has(events, name: int) -> bool:
  return name in events.names


def _remove(events, name: int) -> None:
  # upstream Events has no remove()
  events.events = [e for e in events.events if e != name]


class ModularAssistiveDrivingSystem:
  def __init__(self, selfdrive):
    self.CP = selfdrive.CP
    self.params = selfdrive.params
    self.selfdrive = selfdrive

    self.enabled = False
    self.active = False
    self.lateral_mismatch_counter = 0
    self.selfdrive_enabled_prev = False
    self.gas_disengage = False
    self.state_machine = StateMachine(self)
    self.events = self.selfdrive.events

    # read once per drive: they must match what card gave the panda
    self.enabled_toggle = mads_enabled_in_car_params(self.CP)
    self.steering_mode_on_brake = steering_mode_from_car_params(self.CP)
    self.unified_engagement_mode = read_unified_engagement_mode(self.CP, self.params)

  @property
  def status(self) -> MadsStatus:
    return MadsStatus(self.enabled_toggle, self.enabled, self.active, State(self.state_machine.state))

  def pedal_pressed_non_gas_pressed(self, CS: structs.CarState) -> bool:
    # ignore `pedalPressed` events caused by gas presses
    if _has(self.events, EventName.pedalPressed) and \
       not (CS.gasPressed and not self.selfdrive.CS_prev.gasPressed and self.selfdrive.disengage_on_accelerator):
      return True

    return False

  def braking_pause(self, CS: structs.CarState) -> bool:
    return self.steering_mode_on_brake == MadsSteeringModeOnBrake.PAUSE and \
           (CS.brakePressed or CS.regenBraking or self.pedal_pressed_non_gas_pressed(CS))

  def silent_pause_events(self, CS: structs.CarState) -> list[int]:
    """the events that pause steering silently in lateral-only (sunnypilot's silent* replacements)"""
    paused = []
    if CS.standstill:
      paused += [e for e in (EventName.doorOpen, EventName.seatbeltNotLatched) if _has(self.events, e)]
    if _has(self.events, EventName.wrongGear) and (CS.vEgo < 2.5 or CS.gearShifter == GearShifter.reverse):
      paused.append(EventName.wrongGear)
    paused += [e for e in (EventName.reverseGear, EventName.brakeHold, EventName.parkBrake) if _has(self.events, e)]
    return paused

  def block_unified_engagement_mode(self) -> bool:
    # UEM disabled
    if not self.unified_engagement_mode:
      return True

    if self.enabled:
      return True

    if self.selfdrive.enabled and self.selfdrive_enabled_prev:
      return True

    return False

  def data_sample(self):
    # When the safety and selfdrived do not agree on controls_allowed_lateral
    # we want to disengage. However the status from the panda goes through
    # another socket other than the CAN messages and one can arrive earlier than the other.
    # Therefore we allow a mismatch for two samples, then we trigger the disengagement.
    if not self.active or self.selfdrive.enabled:
      self.lateral_mismatch_counter = 0
    elif any(not ps.controlsAllowedRESERVED1 for ps in self.selfdrive.sm['pandaStates']
             if ps.safetyModel not in IGNORED_SAFETY_MODES):
      self.lateral_mismatch_counter += 1

  def update_events(self, CS: structs.CarState) -> tuple[bool, frozenset[int]]:
    """adjusts this frame's events for MADS, returns (pause, silenced events) for the state machine"""
    lateral_only = not self.selfdrive.enabled and self.enabled
    silenced: list[int] = []
    pause = False

    if lateral_only:
      silenced = self.silent_pause_events(CS)
      pause = bool(silenced) or self.braking_pause(CS)
      for e in LATERAL_ONLY_REMOVED:
        _remove(self.events, e)

    self.gas_disengage = _has(self.events, EventName.pedalPressed) and not self.pedal_pressed_non_gas_pressed(CS)

    if self.enabled:
      # steering stays on through a cancel: no stock disengage for it (the alert comes after the state machine)
      _remove(self.events, EventName.pcmDisable)
      _remove(self.events, EventName.buttonCancel)

      # brake: MADS decides, per the brake mode the panda was given
      if self.pedal_pressed_non_gas_pressed(CS) and self.steering_mode_on_brake == MadsSteeringModeOnBrake.DISENGAGE:
        self.events.add(EventName.lkasDisable)
      _remove(self.events, EventName.pedalPressed)

    # resume after a silent pause (sunnypilot silentLkasEnable)
    if self.state_machine.state == State.paused and not silenced and not self.braking_pause(CS):
      self.events.add(EventName.lkasEnable)

    if self.lateral_mismatch_counter >= LATERAL_MISMATCH_FRAMES:
      self.events.add(EventName.controlsMismatchLateral)

    return pause, frozenset(silenced)

  def blocked_enable_events(self) -> frozenset[int]:
    # unified engagement: a new cruise engagement also engages steering, unless it is blocked. Blocked enable events stay
    # in the list (openpilot's own engagement keeps its stock sound), the MADS state machine just does not act on them
    if self.block_unified_engagement_mode():
      return frozenset(e for e in ENABLE_EVENTS if _has(self.events, e))
    return frozenset()

  def speed_control_ended_alert(self, CS: structs.CarState) -> None:
    # TuxPilot rule: speed control ended this frame and steering continues -> always audible
    if not (self.selfdrive_enabled_prev and not self.selfdrive.enabled and self.enabled):
      return

    by_driver = self.gas_disengage or any(be.type == ButtonType.cancel for be in CS.buttonEvents)
    self.events.add(EventName.manualLongitudinalRequired if by_driver else EventName.cruiseDroppedLateralOn)
    # also while paused, when the state machine adds no warning type
    if ET.WARNING not in self.selfdrive.state_machine.current_alert_types:
      self.selfdrive.state_machine.current_alert_types.append(ET.WARNING)

  def mute_can_bus_missing_in_park(self, CS: structs.CarState) -> None:
    # sunnypilot selfdrived hunk: canBusMissing may false-alarm in P while MADS is paused. Called from update_events
    if self.enabled and CS.gearShifter == GearShifter.park:
      _remove(self.events, EventName.canBusMissing)

  def update(self, CS: structs.CarState):
    if not self.enabled_toggle:
      return

    self.data_sample()

    pause, silenced = self.update_events(CS)

    if not self.CP.passive and self.selfdrive.initialized:
      self.enabled, self.active = self.state_machine.update(pause, silenced | self.blocked_enable_events())

    self.speed_control_ended_alert(CS)

    # Copy of previous SelfdriveD states for MADS events handling
    self.selfdrive_enabled_prev = self.selfdrive.enabled
