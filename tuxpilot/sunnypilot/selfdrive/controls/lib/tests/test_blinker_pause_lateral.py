"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: based on sunnypilot's test_blinker_pause_lateral.py, extended for the controlsd hook (apply()).
"""
import itertools
import random
from pathlib import Path

from opendbc.car.structs import car

from openpilot.common.constants import CV
from openpilot.common.realtime import DT_CTRL
from tuxpilot.sunnypilot.selfdrive.controls.lib.blinker_pause_lateral import BlinkerPauseLateral
from tuxpilot.tests.fake_params import FakeParams

CONTROLSD = Path(__file__).resolve().parents[6] / "openpilot" / "selfdrive" / "controls" / "controlsd.py"


def make_cs(v_ego=0.0, left=False, right=False):
  CS = car.CarState.new_message()
  CS.vEgo = v_ego
  CS.leftBlinker = left
  CS.rightBlinker = right
  return CS


def make_bpl(**values):
  return BlinkerPauseLateral(FakeParams(values))


ALL_BLINKERS = list(itertools.product((False, True), repeat=2))


class TestDefaults:
  def test_off_by_default(self):
    bpl = make_bpl()
    assert not bpl.enabled
    assert bpl.min_speed == 20 and bpl.reengage_delay == 0
    for v_ego in (0.0, 2.0, 30.0):
      for left, right in ALL_BLINKERS:
        assert not bpl.update(make_cs(v_ego, left, right))
        assert bpl.apply(make_cs(v_ego, left, right), True)
        assert not bpl.apply(make_cs(v_ego, left, right), False)


class TestPause:
  def setup_method(self):
    self.bpl = make_bpl(BlinkerPauseLateralControl=1)

  def _check(self, v_ego, expected):
    for (left, right), exp in zip(ALL_BLINKERS, expected, strict=True):
      assert self.bpl.update(make_cs(v_ego, left, right)) == exp, (v_ego, left, right)

  def test_below_min_speed_one_blinker_pauses(self):
    # (none, right only, left only, hazards)
    self._check(4.5, (False, True, True, False))

  def test_above_min_speed_no_pause(self):
    self._check(13.4, (False, False, False, False))

  def test_threshold_mph(self):
    self._check(20 * CV.MPH_TO_MS - 0.01, (False, True, True, False))
    self._check(20 * CV.MPH_TO_MS + 0.01, (False, False, False, False))  # vEgo is float32

  def test_threshold_metric(self):
    self.bpl = make_bpl(BlinkerPauseLateralControl=1, IsMetric=True, BlinkerMinLateralControlSpeed=30)
    self._check(30 * CV.KPH_TO_MS - 0.01, (False, True, True, False))
    self._check(30 * CV.KPH_TO_MS + 0.01, (False, False, False, False))

  def test_hazards_never_pause(self):
    for v_ego in (0.0, 1.0, 5.0):
      assert not self.bpl.update(make_cs(v_ego, True, True))
      assert self.bpl.apply(make_cs(v_ego, True, True), True)


class TestReengageDelay:
  def test_no_delay_resumes_next_frame(self):
    bpl = make_bpl(BlinkerPauseLateralControl=1)
    assert not bpl.apply(make_cs(3.0, left=True), True)
    assert bpl.apply(make_cs(3.0), True)

  def test_delay(self):
    bpl = make_bpl(BlinkerPauseLateralControl=1, BlinkerLateralReengageDelay=2)
    assert not bpl.apply(make_cs(3.0, left=True), True)
    frames = 0
    while not bpl.apply(make_cs(3.0), True):
      frames += 1
      assert frames < 1000
    assert abs(frames * DT_CTRL - 2.0) <= 2 * DT_CTRL

  def test_delay_also_after_speeding_up(self):
    bpl = make_bpl(BlinkerPauseLateralControl=1, BlinkerLateralReengageDelay=1)
    assert not bpl.apply(make_cs(3.0, right=True), True)
    # blinker still on but above the speed: still paused until the delay ran out
    assert not bpl.apply(make_cs(15.0, right=True), True)
    for _ in range(int(1 / DT_CTRL) + 1):
      bpl.apply(make_cs(15.0, right=True), True)
    assert bpl.apply(make_cs(15.0, right=True), True)

  def test_disabling_clears_pending_delay(self):
    p = FakeParams({"BlinkerPauseLateralControl": 1, "BlinkerLateralReengageDelay": 5})
    bpl = BlinkerPauseLateral(p)
    assert not bpl.apply(make_cs(3.0, left=True), True)
    p.put("BlinkerPauseLateralControl", 0)
    bpl.get_params()
    assert bpl.apply(make_cs(3.0), True)
    p.put("BlinkerPauseLateralControl", 1)
    bpl.get_params()
    assert bpl.apply(make_cs(3.0), True)


class TestNeverForcesLateralOn:
  def test_random_sequences(self):
    rng = random.Random(0)
    for delay in (0, 1, 3):
      bpl = make_bpl(BlinkerPauseLateralControl=1, BlinkerLateralReengageDelay=delay)
      for _ in range(5000):
        CS = make_cs(rng.uniform(0, 20), rng.random() < 0.4, rng.random() < 0.4)
        lat_active = rng.random() < 0.7
        out = bpl.apply(CS, lat_active)
        assert isinstance(out, bool)
        assert out <= lat_active  # False in -> False out


class TestParams:
  def test_registered(self):
    keys = FakeParams().keys
    assert keys["BlinkerPauseLateralControl"] == ("PERSISTENT", "INT", "0")
    assert keys["BlinkerMinLateralControlSpeed"] == ("PERSISTENT", "INT", "20")
    assert keys["BlinkerLateralReengageDelay"] == ("PERSISTENT", "INT", "0")

  def test_live_param_reload(self):
    p = FakeParams()
    bpl = BlinkerPauseLateral(p)
    assert bpl.apply(make_cs(3.0, left=True), True)
    p.put("BlinkerPauseLateralControl", 1)
    bpl.get_params()
    assert not bpl.apply(make_cs(3.0, left=True), True)

  def test_param_thread_does_not_read_in_apply(self):
    p = FakeParams({"BlinkerPauseLateralControl": 1})
    bpl = BlinkerPauseLateral(p)
    reads = p.reads
    for _ in range(100):
      bpl.apply(make_cs(3.0, left=True), True)
    assert p.reads == reads


def test_controlsd_hook():
  """The hook sits right after the stock latActive and can only AND it."""
  src = CONTROLSD.read_text().splitlines()
  # the stock expression, with MADS' lateral-only in its base (TuxPilot MADS)
  base = next(i for i, line in enumerate(src) if line.strip().startswith("self.lat_active_base = self.sm"))
  assert src[base].strip() == "self.lat_active_base = self.sm['selfdriveState'].active or mads_transport.read(self.sm).active"
  stock = next(i for i, line in enumerate(src) if line.strip().startswith("CC.latActive = self.lat_active_base and"))
  assert stock == base + 1
  hook = next(i for i, line in enumerate(src) if "self.blinker_pause_lateral.apply(CS, CC.latActive)" in line)
  assert hook == stock + 2
  assert src[hook].strip().startswith("CC.latActive = self.blinker_pause_lateral.apply(CS, CC.latActive)")
  assert sum("CC.latActive =" in line for line in src) == 2
