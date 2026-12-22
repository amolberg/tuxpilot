"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: port of sunnypilot openpilot/sunnypilot/mads/tests/test_mads_state_machine.py at fa0c401a. Events are
upstream Events with a test-only event id; sunnypilot's silentLkasDisable is the state machine's `pause` input.
"""
from types import SimpleNamespace

import pytest

from tuxpilot.tests import stubs

stubs.install()

from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.selfdrived.events import ET, NormalPermanentAlert, Events
from openpilot.selfdrive.selfdrived.state import SOFT_DISABLE_TIME
from tuxpilot.sunnypilot.mads import state as state_module
from tuxpilot.sunnypilot.mads.state import StateMachine, GEARS_ALLOW_PAUSED
from tuxpilot.sunnypilot.mads.transport import MadsState as State

# The event types that maintain the current state
MAINTAIN_STATES = {State.enabled: (None,), State.disabled: (None,), State.softDisabling: (ET.SOFT_DISABLE,),
                   State.paused: (None,), State.overriding: (ET.OVERRIDE_LATERAL,)}
ALL_STATES = tuple(State)
# The event types checked in DISABLED section of state machine
ENABLE_EVENT_TYPES = (ET.ENABLE, ET.OVERRIDE_LATERAL)
TEST_EVENT = 10000  # not an EventName, added to the alert table the state machine reads


@pytest.fixture(autouse=True)
def test_event():
  yield
  state_module.EVENTS.pop(TEST_EVENT, None)


def make_event(event_types):
  state_module.EVENTS[TEST_EVENT] = {et: NormalPermanentAlert("alert") for et in event_types}
  return TEST_EVENT


class MockMADS:
  def __init__(self):
    self.selfdrive = SimpleNamespace(enabled=False, events=Events(),
                                     state_machine=SimpleNamespace(current_alert_types=[ET.PERMANENT], soft_disable_timer=0))


class TestMADSStateMachine:
  def setup_method(self):
    self.mads = MockMADS()
    self.state_machine = StateMachine(self.mads)
    self.events = self.mads.selfdrive.events
    self.mads.selfdrive.state_machine.soft_disable_timer = int(SOFT_DISABLE_TIME / DT_CTRL)

  def clear_events(self):
    self.events.clear()
    self.mads.selfdrive.state_machine.current_alert_types = [ET.PERMANENT]

  def test_immediate_disable(self):
    for state in ALL_STATES:
      for et in MAINTAIN_STATES[state]:
        self.events.add(make_event([et, ET.IMMEDIATE_DISABLE]))
        self.state_machine.state = state
        self.state_machine.update()
        assert State.disabled == self.state_machine.state
        self.clear_events()

  def test_user_disable(self):
    for state in ALL_STATES:
      for et in MAINTAIN_STATES[state]:
        self.events.add(make_event([et, ET.USER_DISABLE]))
        self.state_machine.state = state
        self.state_machine.update()
        assert State.disabled == self.state_machine.state
        self.clear_events()

  def test_pause(self):
    # sunnypilot test_user_disable_to_paused: a silent pause from any engaged state, none from disabled
    for state in ALL_STATES:
      for et in MAINTAIN_STATES[state]:
        if et is not None:
          self.events.add(make_event([et]))
        self.state_machine.state = state
        self.state_machine.update(pause=True)
        assert self.state_machine.state == (State.disabled if state == State.disabled else State.paused)
        # TuxPilot: silent, no alert type
        assert self.mads.selfdrive.state_machine.current_alert_types == [ET.PERMANENT]
        self.clear_events()

  def test_disable_wins_over_pause(self):
    # TuxPilot: with "disengage on brake" the brake always turns steering off, as in the panda
    for disable in (ET.USER_DISABLE, ET.IMMEDIATE_DISABLE):
      self.events.add(make_event([disable]))
      self.state_machine.state = State.enabled
      self.state_machine.update(pause=True)
      assert self.state_machine.state == State.disabled
      self.clear_events()

  def test_soft_disable(self):
    for state in ALL_STATES:
      for et in MAINTAIN_STATES[state]:
        self.events.add(make_event([et, ET.SOFT_DISABLE]))
        self.state_machine.state = state
        self.state_machine.update()
        assert self.state_machine.state == (State.disabled if state == State.disabled else
                                            State.paused if state == State.paused else State.softDisabling)
        self.clear_events()

  def test_soft_disable_timer(self):
    self.state_machine.state = State.enabled
    self.events.add(make_event([ET.SOFT_DISABLE]))
    self.state_machine.update()
    for _ in range(int(SOFT_DISABLE_TIME / DT_CTRL)):
      assert self.state_machine.state == State.softDisabling
      self.mads.selfdrive.state_machine.soft_disable_timer -= 1
      self.state_machine.update()

    assert self.state_machine.state == State.disabled
    self.clear_events()

  def test_no_entry(self):
    for et in ENABLE_EVENT_TYPES:
      self.events.add(make_event([ET.NO_ENTRY, et]))
      self.state_machine.update()
      assert self.state_machine.state == State.disabled
      self.clear_events()

  def test_no_entry_paused(self):
    self.state_machine.state = State.paused
    self.events.add(make_event([ET.NO_ENTRY]))
    self.state_machine.update()
    assert self.state_machine.state == State.paused
    self.clear_events()

  def test_no_entry_with_pause_condition_pauses(self):
    # sunnypilot: engaging with a gear/door/... condition goes to paused (brakeHold has no NO_ENTRY upstream)
    for e in (e for e in GEARS_ALLOW_PAUSED if ET.NO_ENTRY in state_module.EVENTS[e]):
      self.events.add(e)
      self.events.add(make_event([ET.ENABLE]))
      self.state_machine.state = State.disabled
      self.state_machine.update()
      assert self.state_machine.state == State.paused, e
      self.clear_events()

  def test_override_lateral(self):
    self.state_machine.state = State.enabled
    self.events.add(make_event([ET.OVERRIDE_LATERAL]))
    self.state_machine.update()
    assert self.state_machine.state == State.overriding
    self.clear_events()

  def test_paused_to_enabled(self):
    self.state_machine.state = State.paused
    self.events.add(make_event([ET.ENABLE]))
    self.state_machine.update()
    assert self.state_machine.state == State.enabled
    self.clear_events()

  def test_maintain_states(self):
    for state in ALL_STATES:
      for et in MAINTAIN_STATES[state]:
        self.state_machine.state = state
        self.events.add(make_event([et]))
        self.state_machine.update()
        assert self.state_machine.state == state
        self.clear_events()

  def test_silenced_events_only_block_entry(self):
    # TuxPilot: sunnypilot's silent* events keep only their NO_ENTRY
    for et in (ET.USER_DISABLE, ET.IMMEDIATE_DISABLE, ET.SOFT_DISABLE):
      e = make_event([et, ET.NO_ENTRY])
      self.events.add(e)
      self.state_machine.state = State.enabled
      self.state_machine.update(silenced=frozenset({e}))
      assert self.state_machine.state == State.enabled, et
      self.clear_events()

    e = make_event([ET.NO_ENTRY])
    self.events.add(e)
    self.events.add(self._enable_event())
    self.state_machine.state = State.paused
    self.state_machine.update(silenced=frozenset({e}))
    assert self.state_machine.state == State.paused
    self.clear_events()

  def test_silenced_enable_ignored(self):
    # a blocked unified-engagement enable event does not engage MADS
    e = make_event([ET.ENABLE])
    self.events.add(e)
    self.state_machine.update(silenced=frozenset({e}))
    assert self.state_machine.state == State.disabled

  @staticmethod
  def _enable_event():
    from openpilot.cereal import log
    return log.OnroadEvent.EventName.lkasEnable

  def test_alert_types_only_while_openpilot_disengaged(self):
    for selfdrive_enabled in (False, True):
      self.mads.selfdrive.enabled = selfdrive_enabled
      self.state_machine.state = State.disabled
      self.events.add(make_event([ET.ENABLE]))
      enabled, active = self.state_machine.update()
      assert enabled and active
      types = self.mads.selfdrive.state_machine.current_alert_types
      assert (ET.ENABLE in types and ET.WARNING in types) == (not selfdrive_enabled)
      self.clear_events()
