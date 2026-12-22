"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: port of sunnypilot openpilot/sunnypilot/mads/tests/test_mads_steering_mode.py at fa0c401a (latest change
ee120a148), on the MG4 and upstream events, plus the TuxPilot rules of proposal 0001: brake disengages (v1), an
audible alert whenever speed control ends while steering continues, unified engagement.
"""
from types import SimpleNamespace

import pytest

from tuxpilot.tests import stubs

stubs.install()

from openpilot.cereal import log
from opendbc.car import structs
from opendbc.car.mg.values import MgFlags
from opendbc.safety import ALTERNATIVE_EXPERIENCE
from openpilot.selfdrive.selfdrived.events import Events, ET
from tuxpilot.sunnypilot.mads.helpers import MadsSteeringModeOnBrake
from tuxpilot.sunnypilot.mads.mads import ModularAssistiveDrivingSystem, LATERAL_MISMATCH_FRAMES, LATERAL_ONLY_REMOVED
from tuxpilot.sunnypilot.mads.transport import MadsState as State

EventName = log.OnroadEvent.EventName
SafetyModel = structs.CarParams.SafetyModel
ButtonType = structs.CarState.ButtonEvent.Type

ALT_EXP = {MadsSteeringModeOnBrake.REMAIN_ACTIVE: ALTERNATIVE_EXPERIENCE.ENABLE_MADS,
           MadsSteeringModeOnBrake.PAUSE: ALTERNATIVE_EXPERIENCE.ENABLE_MADS | ALTERNATIVE_EXPERIENCE.MADS_PAUSE_LATERAL_ON_BRAKE,
           MadsSteeringModeOnBrake.DISENGAGE: ALTERNATIVE_EXPERIENCE.ENABLE_MADS | ALTERNATIVE_EXPERIENCE.MADS_DISENGAGE_LATERAL_ON_BRAKE}


def make_car_state(brake_pressed=False, regen_braking=False, standstill=False, v_ego=0.0, gas_pressed=False, buttons=()):
  cs = structs.CarState()
  cs.brakePressed = brake_pressed
  cs.regenBraking = regen_braking
  cs.standstill = standstill
  cs.vEgo = v_ego
  cs.gasPressed = gas_pressed
  cs.cruiseState.available = True
  cs.buttonEvents = [structs.CarState.ButtonEvent(pressed=p, type=b) for b in buttons for p in (True, False)]
  return cs


def make_panda_state(controls_allowed_lateral=True):
  return SimpleNamespace(controlsAllowedRESERVED1=controls_allowed_lateral, safetyModel=SafetyModel.mgCanfd)


def make_cp(steering_mode=MadsSteeringModeOnBrake.DISENGAGE, mads=True, brand="mg", flags=MgFlags.CANFD):
  CP = structs.CarParams()
  CP.brand = brand
  CP.flags = int(flags)
  CP.alternativeExperience = ALT_EXP[steering_mode] if mads else 0
  return CP


class FakeParams:
  def __init__(self, values=None):
    self.values = values or {}

  def get_bool(self, k):
    return bool(self.values.get(k, False))

  def get(self, k, return_default=False):
    return self.values.get(k)


def make_mads(steering_mode=MadsSteeringModeOnBrake.DISENGAGE, **cp_kwargs):
  sd = SimpleNamespace()
  sd.CP = make_cp(steering_mode, **cp_kwargs)
  sd.params = FakeParams({"MadsUnifiedEngagementMode": False})  # the MG4 forces UEM on anyway
  sd.events = Events()
  sd.enabled = False
  sd.initialized = True
  sd.disengage_on_accelerator = True
  sd.CS_prev = make_car_state()
  sd.sm = {'pandaStates': [make_panda_state()]}
  sd.state_machine = SimpleNamespace(current_alert_types=[ET.PERMANENT], soft_disable_timer=0)
  return ModularAssistiveDrivingSystem(sd), sd


def run_frames(mads, sd, cs, n=1, events=()):
  for _ in range(n):
    sd.state_machine.current_alert_types = [ET.PERMANENT]
    for e in events:
      sd.events.add(e)
    mads.update(cs)
    sd.CS_prev = cs
    names = list(sd.events.names)
    sd.events.clear()
  return names


def engage(mads, sd, state=State.enabled):
  mads.state_machine.state = state
  mads.enabled = True
  mads.active = state != State.paused


# availability: the MG4 with the MADS bit only

class TestAvailability:
  def test_enabled_from_car_params(self):
    assert make_mads()[0].enabled_toggle
    assert not make_mads(mads=False)[0].enabled_toggle
    assert not make_mads(brand="hyundai")[0].enabled_toggle
    assert not make_mads(flags=0)[0].enabled_toggle  # MG without CAN FD

  def test_uem_forced_on_mg4(self):
    assert make_mads()[0].unified_engagement_mode

  @pytest.mark.parametrize("mode", list(ALT_EXP))
  def test_brake_mode_from_car_params(self, mode):
    # openpilot uses the brake mode the panda was given
    assert make_mads(mode)[0].steering_mode_on_brake == mode

  def test_off_is_a_no_op(self):
    mads, sd = make_mads(mads=False)
    for e in (EventName.pcmDisable, EventName.pedalPressed, EventName.pcmEnable, EventName.buttonCancel):
      sd.events.add(e)
    before = list(sd.events.names)
    mads.update(make_car_state(brake_pressed=True, v_ego=10.))
    assert sd.events.names == before
    assert sd.state_machine.current_alert_types == [ET.PERMANENT]
    assert not mads.enabled and not mads.active


# unified engagement

class TestUnifiedEngagement:
  @pytest.mark.parametrize("enable_event", [EventName.pcmEnable, EventName.buttonEnable])
  def test_cruise_engage_engages_steering(self, enable_event):
    mads, sd = make_mads()
    sd.enabled = True  # openpilot's state machine engaged this frame
    names = run_frames(mads, sd, make_car_state(v_ego=10.), events=(enable_event,))
    assert mads.state_machine.state == State.enabled and mads.active
    assert enable_event in names  # openpilot's engage sound stays

  def test_no_engage_with_no_entry(self):
    mads, sd = make_mads()
    sd.enabled = False
    run_frames(mads, sd, make_car_state(brake_pressed=True, v_ego=10.), events=(EventName.pcmEnable, EventName.pedalPressed))
    assert mads.state_machine.state == State.disabled

  def test_already_engaged_blocks(self):
    # openpilot engaged before this frame and MADS is off (e.g. it refused): a held enable does not engage MADS later
    mads, sd = make_mads()
    sd.enabled = True
    mads.selfdrive_enabled_prev = True
    run_frames(mads, sd, make_car_state(v_ego=10.), events=(EventName.pcmEnable,))
    assert mads.state_machine.state == State.disabled


# speed control ends, steering continues: always an audible alert (TuxPilot, proposal 0001 section 4.5)

class TestSpeedControlEnded:
  def _cancel(self, events, cs):
    mads, sd = make_mads()
    engage(mads, sd)
    mads.selfdrive_enabled_prev = True
    sd.enabled = False  # openpilot's state machine disengaged this frame
    sd.state_machine.current_alert_types = [ET.PERMANENT, ET.USER_DISABLE]
    for e in events:
      sd.events.add(e)
    mads.update(cs)
    return mads, sd

  def test_stock_acc_drop_is_warning_soft(self):
    # the stock-ACC MG4 publishes no button events: a drop by the car (or a stock cancel) plays warningSoft
    mads, sd = self._cancel((EventName.pcmDisable,), make_car_state(v_ego=20.))
    assert mads.active
    assert EventName.cruiseDroppedLateralOn in sd.events.names
    assert EventName.pcmDisable not in sd.events.names  # no stock disengage sound while steering stays on
    assert ET.WARNING in sd.state_machine.current_alert_types

  def test_cancel_button_is_prompt(self):
    # op-long: SET while engaged is a cancel button event
    mads, sd = self._cancel((EventName.buttonCancel,), make_car_state(v_ego=20., buttons=(ButtonType.cancel,)))
    assert mads.active
    assert EventName.manualLongitudinalRequired in sd.events.names
    assert EventName.buttonCancel not in sd.events.names

  def test_gas_disengage_is_prompt(self):
    mads, sd = self._cancel((EventName.pedalPressed,), make_car_state(v_ego=20., gas_pressed=True))
    assert mads.active
    assert EventName.manualLongitudinalRequired in sd.events.names

  def test_brake_ends_both_without_warning(self):
    mads, sd = self._cancel((EventName.pcmDisable, EventName.pedalPressed), make_car_state(brake_pressed=True, v_ego=20.))
    assert not mads.enabled
    names = sd.events.names
    assert EventName.lkasDisable in names
    assert EventName.cruiseDroppedLateralOn not in names and EventName.manualLongitudinalRequired not in names

  def test_once(self):
    mads, sd = self._cancel((EventName.pcmDisable,), make_car_state(v_ego=20.))
    sd.events.clear()
    names = run_frames(mads, sd, make_car_state(v_ego=20.), events=(EventName.pcmDisable,))
    assert EventName.cruiseDroppedLateralOn not in names
    assert mads.active


# lateral-only

class TestLateralOnly:
  def test_speed_events_removed(self):
    mads, sd = make_mads()
    engage(mads, sd)
    names = run_frames(mads, sd, make_car_state(v_ego=1.), events=LATERAL_ONLY_REMOVED)
    assert not set(names) & set(LATERAL_ONLY_REMOVED)
    assert mads.active

  def test_speed_events_kept_while_openpilot_engaged(self):
    mads, sd = make_mads()
    engage(mads, sd)
    sd.enabled = True
    names = run_frames(mads, sd, make_car_state(v_ego=1.), events=(EventName.belowEngageSpeed,))
    assert EventName.belowEngageSpeed in names

  def test_stock_cruise_disabled_keeps_steering(self):
    # pcmDisable is present every frame while the stock ACC is off
    mads, sd = make_mads()
    engage(mads, sd)
    run_frames(mads, sd, make_car_state(v_ego=20.), n=100, events=(EventName.pcmDisable,))
    assert mads.active

  @pytest.mark.parametrize("event,cs", [
    (EventName.doorOpen, make_car_state(standstill=True)),
    (EventName.seatbeltNotLatched, make_car_state(standstill=True)),
    (EventName.wrongGear, make_car_state(v_ego=1.)),
    (EventName.reverseGear, make_car_state(v_ego=1.)),
    (EventName.brakeHold, make_car_state(standstill=True)),
    (EventName.parkBrake, make_car_state(standstill=True)),
  ])
  def test_silent_pause_and_resume(self, event, cs):
    mads, sd = make_mads()
    engage(mads, sd)
    names = run_frames(mads, sd, cs, n=10, events=(event,))
    assert mads.state_machine.state == State.paused and mads.enabled and not mads.active
    assert event in names  # the event stays in the log, it just does not act on MADS
    assert sd.state_machine.current_alert_types == [ET.PERMANENT]  # silent
    names = run_frames(mads, sd, make_car_state(standstill=cs.standstill, v_ego=cs.vEgo))
    assert EventName.lkasEnable in names
    assert mads.state_machine.state == State.enabled

  def test_door_while_moving_disengages(self):
    # only at standstill is the door a pause; moving it is the stock soft disable
    mads, sd = make_mads()
    engage(mads, sd)
    run_frames(mads, sd, make_car_state(v_ego=10.), events=(EventName.doorOpen,))
    assert mads.state_machine.state == State.softDisabling


# pause (not used by the MG4 v1, which forces disengage; kept as in sunnypilot)

class TestPauseMode:
  def test_pauses_at_standstill_brake_already_held(self):
    mads, sd = make_mads(MadsSteeringModeOnBrake.PAUSE)
    engage(mads, sd)
    sd.CS_prev = make_car_state(brake_pressed=True, standstill=True)
    sd.sm['pandaStates'] = [make_panda_state(False)]
    cs = make_car_state(brake_pressed=True, standstill=True)

    run_frames(mads, sd, cs, n=LATERAL_MISMATCH_FRAMES)
    names = run_frames(mads, sd, cs)

    assert EventName.controlsMismatchLateral not in names
    assert mads.state_machine.state == State.paused
    assert mads.lateral_mismatch_counter == 0

  def test_stays_paused_at_standstill_brake_held(self):
    mads, sd = make_mads(MadsSteeringModeOnBrake.PAUSE)
    engage(mads, sd)

    run_frames(mads, sd, make_car_state(brake_pressed=True, v_ego=15.0), events=(EventName.pedalPressed,))
    assert mads.state_machine.state == State.paused

    sd.sm['pandaStates'] = [make_panda_state(False)]
    run_frames(mads, sd, make_car_state(brake_pressed=True, standstill=True), n=250)
    assert mads.state_machine.state == State.paused

  def test_resumes_on_brake_release_at_standstill(self):
    mads, sd = make_mads(MadsSteeringModeOnBrake.PAUSE)
    engage(mads, sd, State.paused)

    run_frames(mads, sd, make_car_state(standstill=True))
    assert mads.state_machine.state == State.enabled

  def test_full_cycle_moving_to_standstill(self):
    mads, sd = make_mads(MadsSteeringModeOnBrake.PAUSE)
    engage(mads, sd)

    run_frames(mads, sd, make_car_state(brake_pressed=True, v_ego=15.0), events=(EventName.pedalPressed,))
    assert mads.state_machine.state == State.paused

    sd.sm['pandaStates'] = [make_panda_state(False)]
    run_frames(mads, sd, make_car_state(brake_pressed=True, standstill=True), n=250)
    assert mads.state_machine.state == State.paused

    sd.sm['pandaStates'] = [make_panda_state(True)]
    run_frames(mads, sd, make_car_state(standstill=True))
    assert mads.state_machine.state == State.enabled


# disengage (the MG4 v1 brake mode)

class TestDisengageMode:
  def test_brake_while_enabled_disables(self):
    mads, sd = make_mads(MadsSteeringModeOnBrake.DISENGAGE)
    engage(mads, sd)

    names = run_frames(mads, sd, make_car_state(brake_pressed=True, v_ego=10.0), events=(EventName.pedalPressed,))
    assert mads.state_machine.state == State.disabled
    assert EventName.lkasDisable in names and EventName.pedalPressed not in names
    # the stock disengage sound plays in lateral-only too
    assert ET.USER_DISABLE in sd.state_machine.current_alert_types

  def test_brake_at_standstill_in_lateral_only_disables(self):
    mads, sd = make_mads(MadsSteeringModeOnBrake.DISENGAGE)
    engage(mads, sd)
    run_frames(mads, sd, make_car_state(brake_pressed=True, standstill=True), events=(EventName.pedalPressed,))
    assert mads.state_machine.state == State.disabled

  def test_brake_with_pause_condition_still_disables(self):
    # TuxPilot: the brake wins over a silent pause, as in the panda
    mads, sd = make_mads(MadsSteeringModeOnBrake.DISENGAGE)
    engage(mads, sd)
    run_frames(mads, sd, make_car_state(brake_pressed=True, standstill=True), events=(EventName.pedalPressed, EventName.parkBrake))
    assert mads.state_machine.state == State.disabled

  def test_gas_does_not_disengage_steering(self):
    mads, sd = make_mads(MadsSteeringModeOnBrake.DISENGAGE)
    engage(mads, sd)
    names = run_frames(mads, sd, make_car_state(gas_pressed=True, v_ego=10.0), events=(EventName.pedalPressed,))
    assert mads.active and EventName.lkasDisable not in names

  def test_pedal_pressed_kept_while_mads_off(self):
    # stock alerts while MADS is not engaged
    mads, sd = make_mads(MadsSteeringModeOnBrake.DISENGAGE)
    names = run_frames(mads, sd, make_car_state(brake_pressed=True, v_ego=10.0), events=(EventName.pedalPressed,))
    assert EventName.pedalPressed in names and EventName.lkasDisable not in names


# remain active

class TestRemainActiveMode:
  def test_brake_does_not_pause_or_disable(self):
    mads, sd = make_mads(MadsSteeringModeOnBrake.REMAIN_ACTIVE)
    engage(mads, sd)

    run_frames(mads, sd, make_car_state(brake_pressed=True, v_ego=10.0), events=(EventName.pedalPressed,))
    assert mads.state_machine.state == State.enabled


# lateral mismatch counter

class TestLateralMismatchCounter:
  def test_no_accumulation_while_paused(self):
    mads, sd = make_mads(MadsSteeringModeOnBrake.PAUSE)
    engage(mads, sd, State.paused)
    sd.sm['pandaStates'] = [make_panda_state(False)]

    run_frames(mads, sd, make_car_state(brake_pressed=True, standstill=True), n=250)
    assert mads.lateral_mismatch_counter == 0

  def test_accumulates_when_active_and_panda_disagrees(self):
    mads, sd = make_mads(MadsSteeringModeOnBrake.PAUSE)
    mads.enabled = True
    mads.active = True
    sd.sm['pandaStates'] = [make_panda_state(False)]

    for _ in range(200):
      mads.data_sample()
    assert mads.lateral_mismatch_counter == 200

  def test_mismatch_disengages_after_2s(self):
    mads, sd = make_mads()
    engage(mads, sd)
    sd.sm['pandaStates'] = [make_panda_state(False)]
    run_frames(mads, sd, make_car_state(v_ego=10.), n=LATERAL_MISMATCH_FRAMES - 1)
    assert mads.active
    names = run_frames(mads, sd, make_car_state(v_ego=10.))
    assert EventName.controlsMismatchLateral in names
    assert mads.state_machine.state == State.disabled
    assert ET.IMMEDIATE_DISABLE in sd.state_machine.current_alert_types

  def test_ignored_safety_modes(self):
    mads, sd = make_mads()
    engage(mads, sd)
    sd.sm['pandaStates'] = [make_panda_state(True), SimpleNamespace(controlsAllowedRESERVED1=False, safetyModel=SafetyModel.noOutput)]
    run_frames(mads, sd, make_car_state(v_ego=10.), n=LATERAL_MISMATCH_FRAMES + 10)
    assert mads.active
