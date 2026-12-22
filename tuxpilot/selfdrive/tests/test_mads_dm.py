"""TuxPilot MADS: driver monitoring in lateral-only (proposal 0001 section 6.5).

sunnypilot's parametrized run_step engagement cases (0102a1c704, 452aa67581), dmonitoringd's lateral-only check, and
a MADS-off differential: the pre-MADS policy.py (git MADS_DIFF_BASE) and this one give the same driverMonitoringState
for the same random sequence.
"""
import random

import pytest

from tuxpilot.tests import stubs

stubs.install()

import openpilot.cereal.messaging as messaging
from openpilot.cereal import log
from opendbc.car.structs import car
from openpilot.selfdrive.monitoring.dmonitoringd import mads_lateral_only
from openpilot.selfdrive.monitoring.policy import DriverMonitoring
from tuxpilot.selfdrive.tests.mads_replay import load_base_module, strip_time, temp_dir
from tuxpilot.sunnypilot.mads import transport
from tuxpilot.sunnypilot.mads.transport import MadsState, MadsStatus


@pytest.fixture(autouse=True)
def params_prefix():
  # the DM writes DriverLockoutCount on a lockout
  from openpilot.common.prefix import OpenpilotPrefix
  with OpenpilotPrefix():
    yield


def make_driver_state(face_detected=True, distracted=False):
  ds = log.DriverStateV2.new_message()
  d = ds.leftDriverData
  d.faceOrientation = [0., 0., 0.]
  d.facePosition = [0., 0.]
  d.faceProb = 1. * face_detected
  d.leftEyeProb = d.rightEyeProb = 1.
  d.leftBlinkProb = d.rightBlinkProb = 1. * distracted
  d.faceOrientationStd = [0., 0., 0.]
  d.facePositionStd = [0., 0.]
  return ds


def build_sm(selfdrive_enabled, lat_active, steering_pressed, gas_pressed, v_ego=30.0, driver_state=None):
  cs = car.CarState.new_message()
  cs.vEgo = v_ego
  cs.gearShifter = car.CarState.GearShifter.drive
  cs.steeringPressed = steering_pressed
  cs.gasPressed = gas_pressed
  ss = log.SelfdriveState.new_message()
  ss.enabled = selfdrive_enabled
  cc = car.CarControl.new_message()
  cc.latActive = lat_active
  mv2 = log.ModelDataV2.new_message()
  mv2.meta.disengagePredictions.brakeDisengageProbs = [0.0]
  lc = log.ExtrinsicsCalibration.new_message()
  lc.rpyCalib = [0.0, 0.0, 0.0]
  return {'carState': cs, 'selfdriveState': ss, 'carControl': cc, 'modelV2': mv2, 'extrinsicsCalibration': lc,
          'driverStateV2': driver_state or make_driver_state(False)}


# sunnypilot's TestRunStepEngagement, with lateral-only as dmonitoringd reports it (MADS on, latActive, openpilot off)
@pytest.mark.parametrize("selfdrive_enabled,lat_active,steering,gas,expected_op_engaged,expected_driver_engaged", [
  (False, False, False, False, False, False),  # disabled
  (True, False, False, False, True, False),    # OP enabled
  (False, True, False, False, True, False),    # MADS lat-only
  (True, True, False, False, True, False),     # both active
  (False, True, False, True, True, False),     # MADS lat-only + gas: gas is the driver's speed control
  (True, True, False, True, True, True),       # full op + gas: override
  (False, True, True, False, True, True),      # MADS lat-only + wheel touch: override
  (False, False, False, True, False, True),    # disengaged + gas: stock (TuxPilot keeps it, MADS off = stock)
])
def test_run_step_engagement(selfdrive_enabled, lat_active, steering, gas, expected_op_engaged, expected_driver_engaged):
  sm = build_sm(selfdrive_enabled, lat_active, steering, gas)
  lat_only = lat_active and not selfdrive_enabled
  dm = DriverMonitoring()
  captured = {}
  orig = dm._update_events

  def spy(driver_engaged, op_engaged, lowspeed, wrong_gear):
    captured['driver_engaged'] = driver_engaged
    captured['op_engaged'] = op_engaged
    return orig(driver_engaged, op_engaged, lowspeed, wrong_gear)

  dm._update_events = spy
  dm.run_step(sm, demo=False, lat_only=lat_only)
  assert captured['op_engaged'] == expected_op_engaged
  assert captured['driver_engaged'] == expected_driver_engaged


class TestLateralOnlyFromSubMaster:
  def setup_method(self):
    self.sm = messaging.SubMaster(['carControl', 'selfdriveState', transport.SERVICE])

  def _update(self, t, lat_active, enabled, mads: MadsStatus | None):
    cc = messaging.new_message('carControl', valid=True)
    cc.carControl.latActive = lat_active
    ss = messaging.new_message('selfdriveState', valid=True)
    ss.selfdriveState.enabled = enabled
    msgs = [cc, ss]
    if mads is not None:
      msgs.append(messaging.new_message(None, valid=True, **{transport.SERVICE: transport.encode(mads)}))
    self.sm.update_msgs(t, msgs)

  def test_mads_off_never_lateral_only(self):
    # Mads = 0: no MADS state on the bus, carControl.latActive alone never counts
    self._update(1., True, False, None)
    assert not mads_lateral_only(self.sm)

  def test_lateral_only(self):
    self._update(1., True, False, MadsStatus(True, True, True, MadsState.enabled))
    assert mads_lateral_only(self.sm)
    self._update(1.01, True, True, MadsStatus(True, True, True, MadsState.enabled))
    assert not mads_lateral_only(self.sm)  # openpilot engaged: the stock path

  def test_stale_mads_state(self):
    self._update(1., True, False, MadsStatus(True, True, True, MadsState.enabled))
    self._update(1.2, True, False, None)
    assert not mads_lateral_only(self.sm)


def test_lateral_only_escalates():
  # a distracted driver in lateral-only gets the same alerts as engaged, up to red
  dm = DriverMonitoring()
  levels = set()
  for _ in range(int(60 / 0.05)):
    sm = build_sm(False, True, False, False, driver_state=make_driver_state(True, distracted=True))
    dm.run_step(sm, demo=False, lat_only=True)
    levels.add(dm.alert_level)
  assert log.DriverMonitoringState.AlertLevel.three in levels


def test_mads_off_identical_to_base():
  # with lat_only False (always the case with Mads = 0) the policy is the pre-MADS one, for every input
  with temp_dir() as tmp:
    base_policy = load_base_module("openpilot/selfdrive/monitoring/policy.py", "dm_policy_base", tmp)
  rng = random.Random(0)
  base, new = base_policy.DriverMonitoring(), DriverMonitoring()
  for always_on in (False, True):
    base.always_on = new.always_on = always_on
    for _ in range(4000):
      ds = make_driver_state(rng.random() < 0.9, rng.random() < 0.3)
      sm = build_sm(rng.random() < 0.6, rng.random() < 0.5, rng.random() < 0.05, rng.random() < 0.1, v_ego=rng.choice((0., 5., 30.)),
                    driver_state=ds)
      base.run_step(sm, demo=False)
      new.run_step(sm, demo=False)
      a, b = base.get_state_packet(valid=True), new.get_state_packet(valid=True)
      assert strip_time(a) == strip_time(b)
