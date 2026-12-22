"""The Kernel Panic `quiet` rules and mood inputs (context.py), table-driven on hand-built cereal messages."""
import datetime

import pytest

from tuxpilot.bridge.tests import helpers  # noqa: F401  (env + stubs)
from openpilot.cereal import log
from tuxpilot.bridge.context import ContextTracker
from tuxpilot.bridge.source import FeedSM

ALL = ("deviceState", "selfdriveState", "carState", "driverMonitoringState", "modelV2", "radarState")


def feed(sm, t, services=ALL, started=True, enabled=False, alert_size="none", alert_status="normal", alert_type="",
         text1="", dm="none", lc="off", lc_dir="none", bs=(False, False), v=20.0, lead=None, set_kph=0.0):
  def new(s):
    evt = log.Event.new_message()
    return evt, evt.init(s)
  for s in services:
    evt, m = new(s)
    if s == "deviceState":
      m.started = started
    elif s == "selfdriveState":
      m.enabled = enabled
      m.state = "enabled" if enabled else "disabled"
      m.alertSize, m.alertStatus, m.alertType, m.alertText1 = alert_size, alert_status, alert_type, text1
      m.personality = "standard"
    elif s == "carState":
      m.vEgo = v
      m.leftBlindspot, m.rightBlindspot = bs
      m.vCruiseCluster = set_kph
    elif s == "driverMonitoringState":
      m.alertLevel = dm
    elif s == "modelV2":
      m.meta.laneChangeState, m.meta.laneChangeDirection = lc, lc_dir
    elif s == "radarState" and lead is not None:
      m.leadOne.present, m.leadOne.dRel = True, lead
    sm.feed(s, getattr(evt.as_reader(), s), t)


class Sim:
  def __init__(self):
    self.t = 100.0
    self.sm = FeedSM(clock=lambda: self.t)
    self.day = datetime.date(2026, 12, 22)
    self.ctx = ContextTracker(date_fn=lambda: self.day)

  def step(self, dt=0.05, **kw):
    self.t += dt
    if kw.pop("feed", True):
      feed(self.sm, self.t, **kw)
    return self.ctx.update(self.sm, self.t)

  def run(self, seconds, **kw):
    for _ in range(int(round(seconds / 0.05))):
      self.step(**kw)

  @property
  def q(self):
    return self.ctx.quiet, self.ctx.quiet_reason


def onroad_sim(**kw):
  s = Sim()
  s.run(1.0, started=False)
  s.run(6.0, **kw)  # past the startup window
  return s


def test_no_data_without_device_state():
  s = Sim()
  s.step(feed=False)
  assert s.q == (True, "no_data")
  s.run(1.0, services=("selfdriveState", "carState"))
  assert s.q == (True, "no_data")


def test_offroad_is_not_quiet_and_stale_device_state_is():
  s = Sim()
  s.run(1.0, started=False)
  assert s.q == (False, None)
  s.run(2.5, feed=False)
  assert s.q == (True, "no_data")


def test_startup_window_and_selfdrive_not_seen():
  s = Sim()
  s.run(1.0, started=False)
  s.step(started=True, services=("deviceState",))
  assert s.q == (True, "startup")
  s.run(4.0, services=("deviceState",))   # selfdriveState never arrives after the transition
  s.run(2.0, services=("deviceState",))
  assert s.q == (True, "startup")
  s.run(0.2)
  assert s.q == (False, None)


def test_selfdrive_stale_while_onroad():
  s = onroad_sim()
  s.run(1.5, services=("deviceState",))
  assert s.q == (True, "no_data")


@pytest.mark.parametrize("kw,reason", [
  ({"alert_size": "small", "alert_type": "x/warning"}, "alert"),
  ({"alert_size": "full", "alert_status": "critical"}, "alert"),
  ({"alert_status": "userPrompt"}, "alert"),             # status alone counts
  ({"dm": "one"}, "dm_warning"),
  ({"dm": "three", "alert_size": "full"}, "alert"),      # first matching rule wins
  ({"lc": "laneChangeStarting", "lc_dir": "left"}, "lane_change"),
  ({"lc": "laneChangeFinishing", "lc_dir": "right"}, "lane_change"),
  ({"lc": "preLaneChange", "lc_dir": "left"}, None),     # waiting for torque: not by itself
  ({}, None),
])
def test_quiet_rules(kw, reason):
  s = onroad_sim(enabled=True)
  s.run(0.5, enabled=True, **kw)
  assert s.q == (reason is not None, reason)


def test_dm_ignored_when_stale():
  s = onroad_sim()
  s.run(0.2, dm="two")
  assert s.q == (True, "dm_warning")
  s.run(2.5, services=("deviceState", "selfdriveState", "carState", "modelV2", "radarState"))
  assert s.q == (False, None)


def test_takeover_after_disengagement_and_change_flags():
  s = onroad_sim(enabled=True)
  assert s.q == (False, None)
  assert s.step(enabled=False) is True     # quiet changed
  assert s.q == (True, "takeover")
  assert s.step(enabled=False) is False    # unchanged
  s.run(4.8, enabled=False)
  assert s.q == (True, "takeover")
  s.run(0.3, enabled=False)
  assert s.q == (False, None)
  d = s.ctx.data
  assert d["mood_inputs"]["disengagements_today"] == 1
  assert [e["kind"] for e in d["recent_events"]] == ["disengaged", "onroad"]  # first state seen is no event


def test_mood_lane_change_and_blindspot_events():
  s = onroad_sim(enabled=True)
  s.run(0.5, enabled=True, lc="preLaneChange", lc_dir="left")
  assert s.ctx.data["mood_inputs"]["lane_change"] == "pre"
  s.run(0.5, enabled=True, lc="preLaneChange", lc_dir="left", bs=(True, False))
  mi = s.ctx.data["mood_inputs"]
  assert mi["lane_change"] == "blocked_blindspot" and mi["blindspot"] == {"left": True, "right": False}
  s.run(0.5, enabled=True, lc="laneChangeStarting", lc_dir="left")
  assert s.ctx.data["mood_inputs"]["lane_change"] == "in_progress"
  s.run(0.5, enabled=True, lc="laneChangeFinishing", lc_dir="left")
  s.run(0.5, enabled=True)
  kinds = [(e["kind"], e.get("dir")) for e in s.ctx.data["recent_events"]]
  assert kinds[:4] == [("lane_change_done", "left"), ("lane_change_start", "left"),
                       ("lane_change_blocked", "left"), ("blindspot", "left")]


def test_km_engaged_and_day_rollover():
  s = onroad_sim(enabled=True, v=25.0)
  km = s.ctx.data["mood_inputs"]["km_engaged_today"]
  s.run(10.0, enabled=True, v=25.0)
  assert s.ctx.data["mood_inputs"]["km_engaged_today"] == pytest.approx(km + 0.25, abs=0.01)
  s.run(10.0, enabled=False, v=25.0)  # not engaged: no distance
  assert s.ctx.data["mood_inputs"]["km_engaged_today"] == pytest.approx(km + 0.25, abs=0.01)
  s.run(1.0, enabled=True, v=25.0)
  s.step(enabled=False, v=25.0)
  assert s.ctx.data["mood_inputs"]["disengagements_today"] == 2
  s.day += datetime.timedelta(days=1)
  s.step(enabled=False, v=25.0)
  assert s.ctx.data["mood_inputs"]["disengagements_today"] == 0
  assert s.ctx.data["mood_inputs"]["km_engaged_today"] == 0


def test_lead_gap_and_debounce():
  s = onroad_sim(v=20.0)
  s.run(0.5, v=20.0, lead=30.0)            # < 1 s: no event yet
  assert s.ctx.data["mood_inputs"]["lead"] == {"present": True, "gap_s": 1.5}
  assert all(e["kind"] != "lead_appeared" for e in s.ctx.data["recent_events"])
  s.run(0.6, v=20.0, lead=30.0)
  assert s.ctx.data["recent_events"][0]["kind"] == "lead_appeared"
  s.run(0.3, v=20.0)                        # flicker
  s.run(0.3, v=20.0, lead=30.0)
  assert s.ctx.data["recent_events"][0]["kind"] == "lead_appeared"
  s.run(0.5, v=0.5, lead=3.0)
  assert s.ctx.data["mood_inputs"]["lead"]["gap_s"] is None  # below 1 m/s


def test_recent_events_bounded_newest_first():
  s = onroad_sim()
  for i in range(15):
    s.step(enabled=i % 2 == 0)
  ev = s.ctx.data["recent_events"]
  assert len(ev) == 10
  assert ev == sorted(ev, key=lambda e: -e["mono_ms"])


def test_offroad_transition_events_and_drive_minutes():
  s = Sim()
  s.run(1.0, started=False)
  s.run(90.0)
  assert s.ctx.data["mood_inputs"]["drive_minutes"] == pytest.approx(1.5, abs=0.05)
  s.run(1.0, started=False)
  assert s.ctx.data["mood_inputs"]["drive_minutes"] == 0
  assert [e["kind"] for e in s.ctx.data["recent_events"][:2]] == ["offroad", "onroad"]
