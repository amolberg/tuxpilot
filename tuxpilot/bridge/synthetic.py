"""Synthetic cereal messages for the mock: scripted scenarios that reach every bridge state without any log.

The generator builds real capnp messages (openpilot's cereal schema) and feeds them to a FeedSM, so the exact same
extractors and context rules run as on the device.

Scenarios: tour (default, loops through everything), drive, lead, lane_change, alert, blindspot, disengage, dm,
offroad. Interactive commands (mock --interactive) override knobs until `resume`; see COMMANDS.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

KPH = 1 / 3.6
X_IDXS = [192.0 * (i / 32) ** 2 for i in range(33)]
T_IDXS = [10.0 * (i / 32) ** 2 for i in range(33)]
LANE_W = 3.6

DEFAULT_KNOBS = {
  "onroad": True, "engaged": False, "target_kph": 0.0, "set_kph": None, "lead_m": None, "lc": "off",
  "lc_dir": "left", "blindspot": "none", "alert": None, "dm": 0, "personality": "standard", "paused": False,
  "auto_alerts": True,
}

# (text1, text2, status, size, type, sound) - texts as in openpilot's events.py
ALERTS = {
  "startup": ("Be ready to take over at any time", "Always keep hands on wheel and eyes on road", "normal", "mid",
              "startup/permanent", "none"),
  "pre_left": ("Steer Left to Start Lane Change Once Safe", "", "normal", "small", "preLaneChangeLeft/warning", "none"),
  "pre_right": ("Steer Right to Start Lane Change Once Safe", "", "normal", "small", "preLaneChangeRight/warning",
                "none"),
  "blocked": ("Car Detected in Blindspot", "", "userPrompt", "small", "laneChangeBlocked/warning", "prompt"),
  "lane_change": ("Changing Lanes", "", "normal", "small", "laneChange/warning", "none"),
  "dm1": ("Pay Attention", "", "normal", "small", "driverDistracted1/permanent", "preAlert"),
  "dm2": ("Pay Attention", "Driver Distracted", "userPrompt", "mid", "driverDistracted2/permanent", "promptDistracted"),
  "dm3": ("DISENGAGE IMMEDIATELY", "Driver Distracted", "critical", "full", "driverDistracted3/permanent",
          "warningImmediateUser"),
  "critical": ("TAKE CONTROL IMMEDIATELY", "Steering Temporarily Unavailable", "critical", "full",
               "steerTempUnavailable/softDisable", "warningSoft"),
  "prompt": ("Steering Temporarily Unavailable", "", "userPrompt", "small", "steerTempUnavailable/warning", "prompt"),
}

ALERT_EVENTS = {"startup": "startup", "pre_left": "preLaneChangeLeft", "pre_right": "preLaneChangeRight",
                "blocked": "laneChangeBlocked", "lane_change": "laneChange", "dm1": "driverDistracted1",
                "dm2": "driverDistracted2", "dm3": "driverDistracted3", "critical": "steerTempUnavailable",
                "prompt": "steerTempUnavailable"}


def S(duration: float, **knobs) -> tuple[float, dict]:
  return duration, knobs


CRUISE = {"engaged": True, "target_kph": 100.0, "set_kph": 100.0}

SCENARIOS: dict[str, list[tuple[float, dict]]] = {
  "tour": [
    S(8, onroad=False),
    S(6, alert="startup"),
    S(6, target_kph=50.0),
    S(10, **CRUISE),
    S(10, **CRUISE, lead_m=60.0),
    S(3, **CRUISE, lc="pre", lc_dir="left"),
    S(4, **CRUISE, lc="pre", lc_dir="left", blindspot="left"),
    S(1, **CRUISE, lc="pre", lc_dir="left"),
    S(2.5, **CRUISE, lc="starting", lc_dir="left"),
    S(2.5, **CRUISE, lc="finishing", lc_dir="left"),
    S(6, **CRUISE),
    S(3, **CRUISE, dm=1),
    S(3, **CRUISE, dm=2),
    S(4, **CRUISE),
    S(3, **CRUISE, alert="critical"),
    S(8, target_kph=80.0, set_kph=100.0),
    S(6, **CRUISE, personality="relaxed"),
    S(12, target_kph=0.0),
  ],
  "drive": [S(60, **CRUISE)],
  "lead": [S(20, **CRUISE, lead_m=40.0), S(10, **CRUISE, lead_m=80.0)],
  "lane_change": [
    S(4, **CRUISE), S(2, **CRUISE, lc="pre", lc_dir="left"), S(2.5, **CRUISE, lc="starting", lc_dir="left"),
    S(2.5, **CRUISE, lc="finishing", lc_dir="left"), S(4, **CRUISE), S(2, **CRUISE, lc="pre", lc_dir="right"),
    S(2.5, **CRUISE, lc="starting", lc_dir="right"), S(2.5, **CRUISE, lc="finishing", lc_dir="right"),
  ],
  "alert": [S(6, **CRUISE), S(4, **CRUISE, alert="prompt"), S(6, **CRUISE), S(4, **CRUISE, alert="critical")],
  "blindspot": [
    S(4, **CRUISE), S(3, **CRUISE, blindspot="right"), S(4, **CRUISE, blindspot="right", lc="pre", lc_dir="right"),
    S(3, **CRUISE, lc="pre", lc_dir="right"), S(4, **CRUISE, blindspot="left"),
  ],
  "disengage": [S(8, **CRUISE), S(8, target_kph=90.0, set_kph=100.0)],
  "dm": [S(4, **CRUISE), S(3, **CRUISE, dm=1), S(3, **CRUISE, dm=2), S(3, **CRUISE, dm=3), S(4, **CRUISE)],
  "offroad": [S(60, onroad=False)],
}

COMMANDS = """commands (they override the scenario until `resume`):
  offroad | onroad | engage | disengage | speed <kph> | set <kph>|off | lead <m>|off
  lc pre|starting|finishing|off [left|right] | blindspot left|right|off | alert startup|prompt|critical|off
  dm 0-3 | personality aggressive|standard|relaxed | pause (stop all messages: stale data, quiet no_data)
  autoalerts on|off (off: lane changes / DM warnings without their alert, to see quiet lane_change / dm_warning)
  resume | help"""


def parse_command(line: str) -> dict | None:
  """'lead 40' -> {'lead_m': 40.0}; 'resume' -> {}; invalid -> None."""
  w = line.strip().split()
  if not w:
    return None
  c, a = w[0].lower(), w[1:]
  try:
    if c == "resume":
      return {}
    if c == "pause":
      return {"paused": True}
    if c == "autoalerts" and a[0] in ("on", "off"):
      return {"auto_alerts": a[0] == "on"}
    if c in ("offroad", "onroad"):
      return {"onroad": c == "onroad"}
    if c in ("engage", "disengage"):
      return {"engaged": c == "engage"}
    if c == "speed":
      return {"target_kph": float(a[0])}
    if c == "set":
      return {"set_kph": None if a[0] == "off" else float(a[0])}
    if c == "lead":
      return {"lead_m": None if a[0] == "off" else float(a[0])}
    if c == "lc" and a[0] in ("pre", "starting", "finishing", "off"):
      out = {"lc": a[0]}
      if len(a) > 1 and a[1] in ("left", "right"):
        out["lc_dir"] = a[1]
      return out
    if c == "blindspot" and a[0] in ("left", "right", "off"):
      return {"blindspot": "none" if a[0] == "off" else a[0]}
    if c == "alert" and a[0] in ("startup", "prompt", "critical", "off"):
      return {"alert": None if a[0] == "off" else a[0]}
    if c == "dm" and a[0] in "0123":
      return {"dm": int(a[0])}
    if c == "personality" and a[0] in ("aggressive", "standard", "relaxed"):
      return {"personality": a[0]}
  except (IndexError, ValueError):
    return None
  return None


@dataclass
class World:
  scenario: str = "tour"
  overrides: dict = field(default_factory=dict)
  v: float = 0.0
  lead_d: float = 80.0
  lat_offset: float = 0.0      # m, during a lane change (left positive)
  heading: float = 0.0
  lat: float = 52.5200
  lon: float = 13.4050
  t_last: float | None = None
  t_dev: float = -1e9
  t_gps: float = -1e9
  last_events: tuple = ()
  t_events: float = -1e9

  def __post_init__(self):
    if self.scenario not in SCENARIOS:
      raise ValueError(f"unknown scenario {self.scenario!r}, choose from {', '.join(SCENARIOS)}")
    self.steps = SCENARIOS[self.scenario]
    self.cycle = sum(d for d, _ in self.steps)

  def knobs(self, t: float) -> dict:
    k = dict(DEFAULT_KNOBS)
    tt = t % self.cycle
    for dur, kn in self.steps:
      if tt < dur:
        k.update(kn)
        break
      tt -= dur
    k.update(self.overrides)
    return k

  def command(self, line: str) -> str:
    upd = parse_command(line)
    if upd is None:
      return COMMANDS
    if not upd:
      self.overrides.clear()
      return "resumed scenario"
    self.overrides.update(upd)
    return f"override {upd}"

  # ---------------------------------------------------------------- messages

  def step(self, sm, t: float, now: float) -> None:
    """Advance the world to scenario time t (s) and feed one set of messages to sm (recv time = now)."""
    from openpilot.cereal import log

    k = self.knobs(t)
    if k["paused"]:
      return
    dt = 0.05 if self.t_last is None else max(0.0, min(1.0, t - self.t_last))
    self.t_last = t
    onroad = k["onroad"]
    target = k["target_kph"] * KPH if onroad else 0.0
    accel = max(-3.0, min(1.5, (target - self.v) / 2.0))
    self.v = max(0.0, self.v + accel * dt)
    engaged = onroad and k["engaged"]
    soft_disabling = engaged and k["alert"] == "critical"
    lc, lc_dir = (k["lc"], k["lc_dir"]) if onroad else ("off", "left")
    bs_left, bs_right = onroad and k["blindspot"] == "left", onroad and k["blindspot"] == "right"
    blocked = lc == "pre" and ((lc_dir == "left" and bs_left) or (lc_dir == "right" and bs_right))
    sgn = 1.0 if lc_dir == "left" else -1.0
    if lc in ("starting", "finishing"):
      self.lat_offset = min(LANE_W, self.lat_offset + LANE_W / 5.0 * dt)
    else:
      self.lat_offset = 0.0
    if k["lead_m"] is not None:
      self.lead_d += (k["lead_m"] - self.lead_d) * min(1.0, dt / 3.0)

    alert_key = k["alert"]
    if alert_key is None and onroad and k["auto_alerts"]:
      if k["dm"]:
        alert_key = f"dm{k['dm']}"
      elif blocked:
        alert_key = "blocked"
      elif lc == "pre":
        alert_key = f"pre_{lc_dir}"
      elif lc in ("starting", "finishing"):
        alert_key = "lane_change"
    alert = ALERTS.get(alert_key) if alert_key else None
    set_kph = k["set_kph"] if onroad else None

    def new(service):
      evt = log.Event.new_message()
      evt.logMonoTime = int(now * 1e9)
      evt.valid = True
      return evt, evt.init(service)

    if onroad:
      evt, cs = new("carState")
      cs.vEgo = cs.vEgoCluster = cs.vEgoRaw = self.v
      cs.aEgo = accel
      cs.vCruise = cs.vCruiseCluster = float(set_kph) if set_kph else 255.0
      cs.cruiseState.available = True
      cs.cruiseState.enabled = engaged
      cs.cruiseState.speed = (set_kph or 0) * KPH
      cs.gearShifter = "drive" if self.v > 0.1 or k["target_kph"] > 0 else "park"
      cs.leftBlinker = lc != "off" and lc_dir == "left"
      cs.rightBlinker = lc != "off" and lc_dir == "right"
      cs.leftBlindspot, cs.rightBlindspot = bs_left, bs_right
      cs.steeringAngleDeg = 2.0 * math.sin(t / 3.0) + (sgn * 4.0 if lc in ("starting", "finishing") else 0.0)
      cs.steeringPressed = lc == "pre" and not blocked and int(t * 2) % 3 == 0
      cs.gasPressed = not engaged and accel > 0.2
      cs.brakePressed = not engaged and accel < -0.5
      cs.standstill = self.v < 0.1
      cs.fuelGauge = 0.72
      cs.parkingBrake = cs.gearShifter == "park"
      sm.feed("carState", evt.as_reader().carState, now)

      evt, ss = new("selfdriveState")
      ss.state = "softDisabling" if soft_disabling else ("enabled" if engaged else "disabled")
      ss.enabled = engaged
      ss.active = engaged
      ss.engageable = self.v > 0
      ss.personality = k["personality"]
      if alert:
        ss.alertText1, ss.alertText2, ss.alertStatus, ss.alertSize, ss.alertType, ss.alertSound = alert
      sm.feed("selfdriveState", evt.as_reader().selfdriveState, now)

      evt, cc = new("carControl")
      cc.enabled = engaged
      cc.latActive = engaged and not soft_disabling
      cc.longActive = engaged
      sm.feed("carControl", evt.as_reader().carControl, now)

      evt, rs = new("radarState")
      present = k["lead_m"] is not None
      if present:
        rs.leadOne.present = True
        rs.leadOne.dRel = self.lead_d
        rs.leadOne.yRel = 0.2 * math.sin(t)
        rs.leadOne.vLead = max(0.0, self.v - 1.0)
        rs.leadOne.vRel = rs.leadOne.vLead - self.v
        rs.leadOne.aLeadK = 0.0
        rs.leadOne.radar = True
        rs.leadOne.modelProb = 0.97
      sm.feed("radarState", evt.as_reader().radarState, now)

      evt, lp = new("longitudinalPlan")
      lp.hasLead = present
      lp.aTarget = accel if engaged else 0.0
      lp.shouldStop = engaged and target < 0.1 and self.v < 1.0
      sm.feed("longitudinalPlan", evt.as_reader().longitudinalPlan, now)

      evt, md = new("modelV2")
      curv = 0.0004 * math.sin(t / 10.0)
      shift = sgn * self.lat_offset  # car moves left -> lines move right (model y is right positive)
      lines = md.init("laneLines", 4)
      for i, off in enumerate((-1.5, -0.5, 0.5, 1.5)):
        ll = lines[i]
        ll.x = X_IDXS
        ll.y = [off * LANE_W + shift + curv * x * x for x in X_IDXS]
        ll.z = [0.0] * 33
        ll.t = T_IDXS
      md.laneLineProbs = [0.4, 0.95, 0.95, 0.4]
      edges = md.init("roadEdges", 2)
      for i, off in enumerate((-2.0, 2.0)):
        edges[i].x = X_IDXS
        edges[i].y = [off * LANE_W + shift + curv * x * x for x in X_IDXS]
        edges[i].z = [0.0] * 33
        edges[i].t = T_IDXS
      md.roadEdgeStds = [0.3, 0.3]
      md.position.x = [self.v * tt for tt in T_IDXS]
      md.position.y = [(shift * max(0.0, 1 - tt / 3.0) if lc in ("starting", "finishing") else 0.0) +
                       curv * (self.v * tt) ** 2 for tt in T_IDXS]
      md.position.z = [0.0] * 33
      md.position.t = T_IDXS
      md.meta.laneChangeState = {"off": "off", "pre": "preLaneChange", "starting": "laneChangeStarting",
                                 "finishing": "laneChangeFinishing"}[lc]
      md.meta.laneChangeDirection = "none" if lc == "off" else lc_dir
      md.confidence = "green"
      sm.feed("modelV2", evt.as_reader().modelV2, now)

      evt, dm = new("driverMonitoringState")
      dm.activePolicy = "vision"
      dm.alertLevel = ("none", "one", "two", "three")[k["dm"]]
      vps = dm.visionPolicyState
      vps.awarenessPercent = (100, 60, 30, 0)[k["dm"]]
      vps.isDistracted = k["dm"] > 0
      vps.distractedTypes.pose = k["dm"] > 0
      vps.faceDetected = True
      sm.feed("driverMonitoringState", evt.as_reader().driverMonitoringState, now)

      names = (ALERT_EVENTS[alert_key],) if alert_key else ()
      if names != self.last_events or now - self.t_events >= 1.0:
        evt = log.Event.new_message()
        evt.logMonoTime = int(now * 1e9)
        oe = evt.init("onroadEvents", len(names))
        for i, n in enumerate(names):
          oe[i].name = n
          oe[i].warning = True
        sm.feed("onroadEvents", evt.as_reader().onroadEvents, now)
        self.last_events, self.t_events = names, now

    if now - self.t_dev >= 0.5:
      self.t_dev = now
      evt, ds = new("deviceState")
      ds.started = onroad
      ds.thermalStatus = "ok"
      ds.maxTempC = 58.0 + 3 * math.sin(t / 30)
      ds.cpuTempC = [55.0, 56.5, 54.0, 57.2]
      ds.freeSpacePercent = 63.4
      ds.memoryUsagePercent = 41
      ds.cpuUsagePercent = [22, 35, 18, 40, 12, 9, 30, 25] if onroad else [5] * 8
      ds.networkType = "cell4G"
      ds.networkStrength = "good"
      ds.networkMetered = True
      sm.feed("deviceState", evt.as_reader().deviceState, now)

      evt, ps = new("peripheralState")
      ps.fanSpeedRpm = 2400 if onroad else 0
      ps.voltage = 12650
      sm.feed("peripheralState", evt.as_reader().peripheralState, now)

      evt, ms = new("managerState")
      procs = ms.init("processes", 3)
      for i, n in enumerate(("selfdrived", "controlsd", "modeld")):
        procs[i].name, procs[i].running, procs[i].shouldBeRunning = n, onroad, onroad
      sm.feed("managerState", evt.as_reader().managerState, now)

    if onroad and now - self.t_gps >= 0.2:
      self.t_gps = now
      dist = self.v * 0.2
      self.heading = (self.heading + 0.3) % 360
      self.lat += dist * math.cos(math.radians(self.heading)) / 111_320
      self.lon += dist * math.sin(math.radians(self.heading)) / (111_320 * math.cos(math.radians(self.lat)))
      evt, g = new("gpsLocationExternal")
      g.latitude, g.longitude, g.altitude = self.lat, self.lon, 34.0
      g.speed, g.bearingDeg, g.horizontalAccuracy = self.v, self.heading, 3.5
      g.hasFix = True
      g.unixTimestampMillis = 1_766_000_000_000 + int(t * 1000)
      sm.feed("gpsLocationExternal", evt.as_reader().gpsLocationExternal, now)
