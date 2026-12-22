"""Topic mapping against real MG4 messages (the cached public route), schema validity of every frame, and the
`quiet` flag against the alerts recorded in the log. Skipped if the route isn't cached
(set TUXPILOT_BRIDGE_ROUTE_DIR, or download with `python -m tuxpilot.tools.canlog 73d49d6e14131585/00000122--524c127afa/9,23`).
"""
import os
import re

import pytest

from tuxpilot.bridge.tests.helpers import CACHE_ROUTE, validate_server
from tuxpilot.bridge.hub import Hub
from tuxpilot.bridge.replay import _reader, load_segment
from tuxpilot.bridge.source import FeedSM, _Default
from tuxpilot.bridge.topics import PATH_IDXS, TOPICS, build_alert, build_dm, build_drive, build_lead, build_path

SEGMENTS = (9, 23)  # 9: DM warnings + alerts + leads, 23: lane changes + alerts + leads


def _seg_path(seg):
  return os.path.join(CACHE_ROUTE, str(seg), "rlog.zst")


needs_route = pytest.mark.skipif(not all(os.path.exists(_seg_path(s)) for s in SEGMENTS),
                                 reason=f"MG4 route not cached in {CACHE_ROUTE}")


@pytest.fixture(scope="module")
def segments():
  return {s: load_segment(_seg_path(s)) for s in SEGMENTS}


def test_every_plain_source_field_exists_in_cereal():
  """A cereal rename breaks this test, not the app."""
  checked = 0
  for topic in TOPICS.values():
    stack = list(topic.fields)
    while stack:
      f = stack.pop()
      stack += list(f.fields) + ([f.items] if f.items is not None else [])
      m = re.fullmatch(r"(\w+)\.([\w.]+)", f.source)
      if not m or m[1] not in ("carState", "selfdriveState", "carControl", "radarState", "longitudinalPlan", "modelV2",
                               "driverMonitoringState", "deviceState", "peripheralState", "gpsLocationExternal"):
        continue
      obj = _Default.get(m[1])
      for part in m[2].split("."):
        obj = getattr(obj, part)  # AttributeError if renamed
      checked += 1
  assert checked > 60


def replay(events, on_tick=None):
  """Feed a segment through FeedSM + Hub at a simulated 20 Hz loop; returns the hub."""
  clock = [0.0]
  sm = FeedSM(clock=lambda: clock[0])
  hub = Hub(sm, {"op_version": "t", "branch": "t"}, clock=lambda: clock[0])
  m0, nxt = events[0][0], 0.0
  for mono, which, dat in events:
    t = (mono - m0) / 1e9
    while nxt <= t:
      clock[0] = nxt
      changed = hub.update(set(TOPICS))
      if on_tick:
        on_tick(nxt, sm, hub, changed)
      nxt += 0.05
    clock[0] = t
    evt = _reader(dat)
    sm.feed(which, getattr(evt, which), t)
  return hub


@needs_route
@pytest.mark.parametrize("seg", SEGMENTS)
def test_every_frame_is_schema_valid(segments, seg):
  n = {"frames": 0}
  last_seq = {}

  def tick(t, sm, hub, changed):
    for name in TOPICS:
      snap = hub.snapshot(name)
      if snap is None or last_seq.get(name) == snap.seq:
        continue
      last_seq[name] = snap.seq
      validate_server({"t": "state", "v": 1, "topic": name, "seq": snap.seq, "mono_ms": int(snap.src_mono * 1000),
                       "age_ms": max(0, int((t - snap.src_mono) * 1000)), "stale": False, "data": snap.data})
      n["frames"] += 1
  hub = replay(segments[seg], tick)
  assert n["frames"] > 5000
  assert set(hub.snaps) == set(TOPICS)  # every topic produced data from this real segment


@needs_route
def test_mapping_matches_cereal(segments):
  seen = {"lc": set(), "dm": set(), "alert_text": 0, "lead": 0}
  checks = {"n": 0}

  def tick(t, sm, hub, changed):
    if not all(sm.seen[s] for s in ("carState", "selfdriveState", "modelV2", "radarState", "driverMonitoringState")):
      return
    cs, ss, md, rs, dm = (sm["carState"], sm["selfdriveState"], sm["modelV2"], sm["radarState"],
                          sm["driverMonitoringState"])
    d = build_drive(sm)
    assert d["v_ego"] == pytest.approx(cs.vEgo, abs=1e-3)
    assert d["enabled"] == ss.enabled and d["state"] == str(ss.state)
    assert (d["blinker_left"], d["blinker_right"]) == (cs.leftBlinker, cs.rightBlinker)
    assert (d["blindspot_left"], d["blindspot_right"]) == (cs.leftBlindspot, cs.rightBlindspot)
    assert d["personality"] == str(ss.personality) and d["gear"] == str(cs.gearShifter)
    vc = cs.vCruiseCluster
    assert d["set_speed_kph"] == (pytest.approx(vc, abs=0.05) if 0 < vc < 255 else None)
    a = build_alert(sm)
    assert (a["text1"], a["text2"], a["size"], a["status"]) == (ss.alertText1, ss.alertText2, str(ss.alertSize),
                                                               str(ss.alertStatus))
    assert a["active"] == (str(ss.alertSize) != "none")
    seen["alert_text"] += bool(a["text1"])
    p = build_path(sm)
    for i, line in enumerate(p["lane_lines"]):
      for k, (x, y) in enumerate(line):
        assert x == pytest.approx(md.laneLines[i].x[PATH_IDXS[k]], abs=0.051)
        assert y == pytest.approx(-md.laneLines[i].y[PATH_IDXS[k]], abs=0.051)  # left positive
    assert p["lane_line_probs"] == [pytest.approx(x, abs=1e-3) for x in md.laneLineProbs]
    seen["lc"].add(p["lane_change_state"])
    lead = build_lead(sm)
    assert lead["present"] == rs.leadOne.present
    if lead["present"]:
      seen["lead"] += 1
      assert lead["d_rel"] == pytest.approx(rs.leadOne.dRel, abs=0.006)
      assert lead["v_rel"] == pytest.approx(rs.leadOne.vRel, abs=0.006)
    else:
      assert lead["d_rel"] is None and lead["v_rel"] is None
    dd = build_dm(sm)
    assert dd["alert_level"] == str(dm.alertLevel)
    seen["dm"].add(dd["alert_level"])
    checks["n"] += 1

  for seg in SEGMENTS:
    replay(segments[seg], tick)
  assert checks["n"] > 2000
  assert {"preLaneChange", "laneChangeStarting"} <= seen["lc"]  # seg 23
  assert seen["dm"] - {"none"}                                          # seg 9
  assert seen["alert_text"] > 0 and seen["lead"] > 0


@needs_route
def test_quiet_follows_logged_alerts(segments):
  stats = {"alert_ticks": 0, "quiet_alert": 0, "transitions": 0, "lc_ticks": 0, "dm_ticks": 0}

  def tick(t, sm, hub, changed):
    stats["transitions"] += changed
    ctx = hub.context
    if t < 6.0 or not sm.seen["selfdriveState"] or t - sm.recv_time["selfdriveState"] > 0.5:
      return
    ss = sm["selfdriveState"]
    if str(ss.alertSize) != "none" or str(ss.alertStatus) != "normal":
      stats["alert_ticks"] += 1
      assert ctx.quiet and ctx.quiet_reason == "alert", (t, ss.alertText1)
    lc = str(sm["modelV2"].meta.laneChangeState)
    if lc in ("laneChangeStarting", "laneChangeFinishing") and t - sm.recv_time["modelV2"] <= 1.0:
      stats["lc_ticks"] += 1
      assert ctx.quiet and ctx.quiet_reason in ("alert", "lane_change")
    if str(sm["driverMonitoringState"].alertLevel) != "none":
      stats["dm_ticks"] += 1
      assert ctx.quiet
    data = hub.snapshot("context").data
    assert data["quiet"] == ctx.quiet

  for seg in SEGMENTS:
    replay(segments[seg], tick)
  assert stats["alert_ticks"] > 50 and stats["lc_ticks"] > 10 and stats["dm_ticks"] > 0
  assert stats["transitions"] >= 4
