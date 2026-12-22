"""TuxPilot M7 #12: green light / lead departure chime (sunnypilot e2e_alerts_helper) on FakeParams."""
from opendbc.car.structs import car

from openpilot.cereal import log
from openpilot.common.realtime import DT_MDL
from tuxpilot.sunnypilot.selfdrive.controls.lib.e2e_alerts_helper import E2EAlertsHelper
from tuxpilot.tests.fake_params import FakeParams


class Scene:
  """One model frame of input."""
  def __init__(self):
    self.v_ego = 0.0
    self.gas = False
    self.model_x = 5.0
    self.lead_d = None  # None = no lead
    self.enabled = False

  def cs(self):
    c = car.CarState.new_message()
    c.vEgo = self.v_ego
    c.standstill = self.v_ego < 0.01
    c.gasPressed = self.gas
    return c

  def model(self):
    m = log.ModelDataV2.new_message()
    m.position.x = [self.model_x * i / 32 for i in range(33)]
    return m

  def radar(self):
    r = log.RadarState.new_message()
    r.leadOne.present = self.lead_d is not None
    r.leadOne.dRel = self.lead_d if self.lead_d is not None else 0.0
    return r


class FakeSM:
  def __init__(self, scene):
    self.scene = scene
    self.updated = {'modelV2': True}

  def __getitem__(self, key):
    return {'modelV2': self.scene.model, 'radarState': self.scene.radar}[key]()


def run(helper, scene, seconds):
  """Steps for `seconds`, returns the number of chime frames."""
  sm = FakeSM(scene)
  return sum(helper.update(sm, scene.cs(), scene.enabled) for _ in range(round(seconds / DT_MDL)))


def stop_after_driving(helper, scene, stopped_s=3.0):
  scene.v_ego = 10.0
  assert run(helper, scene, 1.0) == 0
  scene.v_ego = 0.0
  return run(helper, scene, stopped_s)


def helper(**params):
  return E2EAlertsHelper(FakeParams(params))


class TestDefaults:
  def test_registered_default_off(self):
    keys = FakeParams().keys
    assert keys["GreenLightAlert"] == ("PERSISTENT", "BOOL", "0")
    assert keys["LeadDepartAlert"] == ("PERSISTENT", "BOOL", "0")

  def test_default_off_never_fires(self):
    h, s = helper(), Scene()
    assert stop_after_driving(h, s) == 0
    s.model_x = 60.0
    assert run(h, s, 3.0) == 0
    s.model_x, s.lead_d = 5.0, 5.0
    assert stop_after_driving(h, s) == 0
    s.lead_d = 9.0
    assert run(h, s, 3.0) == 0


class TestGreenLight:
  def test_fires_once_per_stop(self):
    h, s = helper(GreenLightAlert=True), Scene()
    assert stop_after_driving(h, s) == 0
    s.model_x = 60.0
    assert run(h, s, 0.25) == 0  # needs > 0.3 s of a long plan
    assert run(h, s, 5.0) == 1   # then exactly one chime, no repeat
    # a new stop re-arms
    s.model_x = 5.0
    assert stop_after_driving(h, s) == 0
    s.model_x = 60.0
    assert run(h, s, 5.0) == 1

  def test_not_while_moving(self):
    h, s = helper(GreenLightAlert=True, LeadDepartAlert=True), Scene()
    s.v_ego = 5.0
    s.model_x = 60.0
    assert run(h, s, 10.0) == 0
    s.lead_d = 5.0
    assert run(h, s, 2.0) == 0
    s.lead_d = 20.0
    assert run(h, s, 2.0) == 0

  def test_not_right_after_stopping(self):
    h, s = helper(GreenLightAlert=True), Scene()
    assert stop_after_driving(h, s, stopped_s=0.5) == 0
    s.model_x = 60.0
    assert run(h, s, 1.0) == 0  # still within 2 s of moving

  def test_not_when_engaged(self):
    h, s = helper(GreenLightAlert=True, LeadDepartAlert=True), Scene()
    s.enabled = True
    assert stop_after_driving(h, s) == 0
    s.model_x = 60.0
    assert run(h, s, 5.0) == 0
    s.model_x, s.lead_d = 5.0, 5.0
    assert run(h, s, 3.0) == 0
    s.lead_d = 10.0
    assert run(h, s, 3.0) == 0

  def test_not_with_gas(self):
    h, s = helper(GreenLightAlert=True), Scene()
    assert stop_after_driving(h, s) == 0
    s.gas = True
    s.model_x = 60.0
    assert run(h, s, 5.0) == 0

  def test_not_with_lead(self):
    h, s = helper(GreenLightAlert=True), Scene()
    s.lead_d = 30.0
    assert stop_after_driving(h, s) == 0
    s.model_x = 60.0
    assert run(h, s, 5.0) == 0


class TestLeadDepart:
  def test_fires_once_when_lead_drives_off(self):
    h, s = helper(LeadDepartAlert=True), Scene()
    s.lead_d = 5.0
    assert stop_after_driving(h, s) == 0
    s.lead_d = 5.5  # within the 1 m threshold
    assert run(h, s, 2.0) == 0
    s.lead_d = 7.0
    assert run(h, s, 5.0) == 1

  def test_far_lead_does_not_arm(self):
    h, s = helper(LeadDepartAlert=True), Scene()
    s.lead_d = 12.0
    assert stop_after_driving(h, s) == 0
    s.lead_d = 20.0
    assert run(h, s, 5.0) == 0


class TestHook:
  def test_only_steps_on_new_model(self):
    h, s = helper(GreenLightAlert=True), Scene()
    sm = FakeSM(s)
    sm.updated['modelV2'] = False
    frame = h.frame
    assert not h.update(sm, s.cs(), False)
    assert h.frame == frame

  def test_empty_messages_are_safe(self):
    h = helper(GreenLightAlert=True, LeadDepartAlert=True)
    assert not h.step(car.CarState.new_message(), log.ModelDataV2.new_message(), log.RadarState.new_message(), False)

  def test_param_reads_inline_every_3s_without_thread(self):
    p = FakeParams()
    h = E2EAlertsHelper(p)
    p.put_bool("GreenLightAlert", True)
    s = Scene()
    run(h, s, 3.1)
    assert h.green_light_alert_enabled
