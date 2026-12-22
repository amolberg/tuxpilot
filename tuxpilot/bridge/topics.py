"""The single source of truth for bridge topics: which cereal services feed them, their rates, and every field.

Each topic has a field spec (name, type, unit, nullability, source cereal field, description) and an extractor that
turns the latest cereal messages into a plain JSON dict. The JSON Schema (schema.py -> docs/tuxpilot/bridge/schema/
v1.json) and the topic tables in CONTRACT.md are generated from / checked against these specs, so a cereal rename
breaks a unit test here, not the app.

Extractors take `sm`, anything with `sm[service] -> capnp reader` (openpilot's SubMaster, or source.FeedSM in mock
and tests). They never touch anything but those readers. `context` is derived (context.py) and has only a spec here.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

from tuxpilot.bridge.protocol import RECENT_EVENTS


# ---------------------------------------------------------------- field specs

@dataclass(frozen=True)
class Field:
  name: str
  type: str                       # bool | number | integer | string | enum | object | array | point
  desc: str = ""
  unit: str = ""
  source: str = ""                # cereal field(s), "derived", or another source
  nullable: bool = False
  optional: bool = False          # key may be absent (only inside recent_events entries)
  enum: tuple[str, ...] = ()
  fields: tuple[Field, ...] = ()  # object members
  items: Field | None = None      # array item
  minimum: float | None = None
  maximum: float | None = None
  range: str = ""                 # informative range for the docs when not enforced by the schema


def B(name, source, desc="", **kw):
  return Field(name, "bool", desc, source=source, **kw)


def N(name, unit, source, desc="", **kw):
  return Field(name, "number", desc, unit=unit, source=source, **kw)


def I(name, unit, source, desc="", **kw):  # noqa: E743
  return Field(name, "integer", desc, unit=unit, source=source, **kw)


def S(name, source, desc="", **kw):
  return Field(name, "string", desc, source=source, **kw)


def E(name, values, source, desc="", **kw):
  return Field(name, "enum", desc, source=source, enum=tuple(values), **kw)


def O(name, fields, source="", desc="", **kw):  # noqa: E743
  return Field(name, "object", desc, source=source, fields=tuple(fields), **kw)


def A(name, items, source, desc="", **kw):
  return Field(name, "array", desc, source=source, items=items, **kw)


POINT = Field("point", "point", "[x, y] in metres: x forward from the device, y left positive")


@dataclass(frozen=True)
class Topic:
  name: str
  services: tuple[str, ...]       # cereal services read (the first one is the primary: no frames before it's seen)
  default_hz: float               # rate used when `sub` gives null for this topic (0 = on change)
  max_hz: float
  on_change: bool                 # default mode is "on change" (default_hz 0)
  stale_ms: int                   # frame is `stale` when the primary service is older than this
  desc: str
  fields: tuple[Field, ...]
  build: Callable | None = field(default=None, compare=False)  # (sm) -> dict; None for derived topics

  @property
  def primary(self) -> str | None:
    return self.services[0] if self.services else None


# ---------------------------------------------------------------- helpers

def _num(x, nd: int = 3, default: float | None = 0.0):
  """Float rounded to nd decimals; non-finite -> default (JSON has no NaN)."""
  try:
    f = float(x)
  except (TypeError, ValueError):
    return default
  if not math.isfinite(f):
    return default
  r = round(f, nd)
  return 0.0 if r == 0 else r  # no "-0.0"


def _enum(value, allowed: tuple[str, ...], default: str = "unknown") -> str:
  try:
    s = str(value)
  except Exception:
    return default
  return s if s in allowed else default


# Decimation of the 33-point model polylines (quadratic spacing out to ~190 m) to 12 points.
PATH_IDXS = (0, 1, 2, 4, 6, 8, 11, 14, 18, 22, 27, 32)


def _polyline(xyzt) -> list[list[float]]:
  xs, ys = list(xyzt.x), list(xyzt.y)
  n = min(len(xs), len(ys))
  # openpilot's model frame is y right positive; the bridge uses y left positive (like radarState.yRel)
  return [[_num(xs[i], 1), _num(-ys[i], 1)] for i in PATH_IDXS if i < n]


# ---------------------------------------------------------------- enums

OP_STATES = ("disabled", "preEnabled", "enabled", "softDisabling", "overriding", "unknown")
PERSONALITIES = ("aggressive", "standard", "relaxed", "unknown")
GEARS = ("unknown", "park", "drive", "neutral", "reverse", "sport", "low", "brake", "eco", "manumatic")
ALERT_STATUS = ("normal", "userPrompt", "critical", "unknown")
ALERT_SIZE = ("none", "small", "mid", "full", "unknown")
ALERT_SOUNDS = ("none", "engage", "disengage", "refuse", "warningSoft", "warningImmediateSystem",
                "warningImmediateUser", "prompt", "promptRepeat", "promptDistracted", "preAlert", "complete", "unknown")
LANE_CHANGE_STATES = ("off", "preLaneChange", "laneChangeStarting", "laneChangeFinishing", "unknown")
LANE_CHANGE_DIRS = ("none", "left", "right", "unknown")
CONFIDENCE = ("red", "yellow", "green", "unknown")
DM_POLICIES = ("wheeltouch", "vision", "unknown")
DM_ALERT_LEVELS = ("none", "one", "two", "three", "unknown")
THERMAL_STATUS = ("ok", "overheated", "critical", "unknown")
NETWORK_TYPES = ("none", "wifi", "cell2G", "cell3G", "cell4G", "cell5G", "ethernet", "unknown")
NETWORK_STRENGTHS = ("unknown", "poor", "moderate", "good", "great")
MOOD_LANE_CHANGE = ("none", "pre", "in_progress", "blocked_blindspot")
EVENT_KINDS = ("onroad", "offroad", "engaged", "disengaged", "lane_change_start", "lane_change_done",
               "lane_change_blocked", "alert", "dm_warning", "lead_appeared", "lead_lost", "blindspot")
DIRS = ("left", "right")
QUIET_REASONS = ("no_data", "startup", "alert", "dm_warning", "lane_change", "takeover")

V_CRUISE_UNSET = 255  # openpilot.selfdrive.car.cruise.V_CRUISE_UNSET (not imported: keep the bridge's imports minimal)


# ---------------------------------------------------------------- drive

DRIVE_FIELDS = (
  N("v_ego", "m/s", "carState.vEgo", "Best estimate of speed", range="0..70"),
  N("v_ego_cluster", "m/s", "carState.vEgoCluster", ("Speed as shown on the instrument cluster; 0 if the car doesn't " +
    "report it (then show v_ego, like openpilot's UI)"), range="0..70"),
  N("a_ego", "m/s²", "carState.aEgo", "Acceleration", range="-10..10"),
  N("set_speed_kph", "km/h", "carState.vCruiseCluster", ("Cruise set speed as shown on the cluster; null when " +
    "cruise isn't set (<= 0 or >= 255 in cereal)"), nullable=True, range="1..254"),
  B("cruise_available", "carState.cruiseState.available", "Car's cruise main switch on"),
  B("cruise_enabled", "carState.cruiseState.enabled", "Car's cruise engaged"),
  E("state", OP_STATES, "selfdriveState.state", "openpilot state machine"),
  B("enabled", "selfdriveState.enabled", "openpilot engaged (incl. overriding/softDisabling). This is `engaged`"),
  B("active", "selfdriveState.active", "openpilot actively controlling (not overriding)"),
  B("engageable", "selfdriveState.engageable", "openpilot could engage now"),
  B("lat_active", "carControl.latActive", "Lateral (steering) control active"),
  B("long_active", "carControl.longActive", "Longitudinal (gas/brake) control active"),
  E("personality", PERSONALITIES, "selfdriveState.personality", "Longitudinal personality"),
  E("gear", GEARS, "carState.gearShifter", "Gear"),
  B("blinker_left", "carState.leftBlinker", "Left turn signal on"),
  B("blinker_right", "carState.rightBlinker", "Right turn signal on"),
  B("blindspot_left", "carState.leftBlindspot", "Vehicle in the left blind spot"),
  B("blindspot_right", "carState.rightBlindspot", "Vehicle in the right blind spot"),
  N("steering_angle_deg", "deg", "carState.steeringAngleDeg", "Steering wheel angle, left positive", range="-720..720"),
  B("steering_pressed", "carState.steeringPressed", "Driver is applying steering torque"),
  B("gas_pressed", "carState.gasPressed", "Driver is pressing the accelerator"),
  B("brake_pressed", "carState.brakePressed", "Driver is pressing the brake"),
  B("standstill", "carState.standstill", "Vehicle stopped"),
)


def build_drive(sm) -> dict:
  cs, ss, cc = sm["carState"], sm["selfdriveState"], sm["carControl"]
  set_speed = float(cs.vCruiseCluster)
  return {
    "v_ego": _num(cs.vEgo),
    "v_ego_cluster": _num(cs.vEgoCluster),
    "a_ego": _num(cs.aEgo),
    "set_speed_kph": _num(set_speed, 1, None) if 0 < set_speed < V_CRUISE_UNSET else None,
    "cruise_available": bool(cs.cruiseState.available),
    "cruise_enabled": bool(cs.cruiseState.enabled),
    "state": _enum(ss.state, OP_STATES),
    "enabled": bool(ss.enabled),
    "active": bool(ss.active),
    "engageable": bool(ss.engageable),
    "lat_active": bool(cc.latActive),
    "long_active": bool(cc.longActive),
    "personality": _enum(ss.personality, PERSONALITIES),
    "gear": _enum(cs.gearShifter, GEARS),
    "blinker_left": bool(cs.leftBlinker),
    "blinker_right": bool(cs.rightBlinker),
    "blindspot_left": bool(cs.leftBlindspot),
    "blindspot_right": bool(cs.rightBlindspot),
    "steering_angle_deg": _num(cs.steeringAngleDeg, 1),
    "steering_pressed": bool(cs.steeringPressed),
    "gas_pressed": bool(cs.gasPressed),
    "brake_pressed": bool(cs.brakePressed),
    "standstill": bool(cs.standstill),
  }


# ---------------------------------------------------------------- alert

ALERT_FIELDS = (
  B("active", "selfdriveState.alertSize", "An alert is shown (size != none)"),
  S("text1", "selfdriveState.alertText1", "First line (may be empty)"),
  S("text2", "selfdriveState.alertText2", "Second line (may be empty)"),
  E("status", ALERT_STATUS, "selfdriveState.alertStatus", "normal / userPrompt (orange) / critical (red)"),
  E("size", ALERT_SIZE, "selfdriveState.alertSize", "Alert size on the comma screen"),
  S("type", "selfdriveState.alertType", "Alert id `<event>/<eventType>`, e.g. `laneChange/warning`; empty if none"),
  E("sound", ALERT_SOUNDS, "selfdriveState.alertSound", "Sound openpilot plays for this alert"),
  A("events", Field("event", "string"), "onroadEvents[].name", "Names of the current onroad events, sorted"),
)


def build_alert(sm) -> dict:
  ss = sm["selfdriveState"]
  size = _enum(ss.alertSize, ALERT_SIZE)
  events = sorted({str(e.name) for e in sm["onroadEvents"]}) if _seen(sm, "onroadEvents") else []
  return {
    "active": size not in ("none", "unknown"),
    "text1": str(ss.alertText1),
    "text2": str(ss.alertText2),
    "status": _enum(ss.alertStatus, ALERT_STATUS),
    "size": size,
    "type": str(ss.alertType),
    "sound": _enum(ss.alertSound, ALERT_SOUNDS),
    "events": events,
  }


def _seen(sm, service: str) -> bool:
  seen = getattr(sm, "seen", None)
  return True if seen is None else bool(seen.get(service, False))


# ---------------------------------------------------------------- lead

LEAD_FIELDS = (
  B("present", "radarState.leadOne.present", "A lead vehicle is tracked"),
  N("d_rel", "m", "radarState.leadOne.dRel", "Distance from the front bumper; null without a lead", nullable=True,
    range="0..250"),
  N("y_rel", "m", "radarState.leadOne.yRel", "Lateral offset, left positive; null without a lead", nullable=True),
  N("v_rel", "m/s", "radarState.leadOne.vRel", "Relative speed (negative = closing in); null without a lead",
    nullable=True),
  N("v_lead", "m/s", "radarState.leadOne.vLead", "Absolute lead speed; null without a lead", nullable=True),
  N("a_lead", "m/s²", "radarState.leadOne.aLeadK", "Filtered lead acceleration; null without a lead", nullable=True),
  B("radar", "radarState.leadOne.radar", "Lead confirmed by radar (vs vision only); false without a lead"),
  N("model_prob", "", "radarState.leadOne.modelProb", "Vision model lead probability; null without a lead",
    nullable=True, range="0..1"),
  B("lead2_present", "radarState.leadTwo.present", "A second lead is tracked"),
  N("lead2_d_rel", "m", "radarState.leadTwo.dRel", "Distance to the second lead; null without one", nullable=True),
  B("plan_has_lead", "longitudinalPlan.hasLead", "The planner is following a lead"),
  N("plan_accel", "m/s²", "longitudinalPlan.aTarget", "Planned acceleration", range="-4..2"),
  B("plan_should_stop", "longitudinalPlan.shouldStop", "Planner wants to stop"),
  B("fcw", "longitudinalPlan.fcw", "Forward collision warning"),
)


def build_lead(sm) -> dict:
  rs, lp = sm["radarState"], sm["longitudinalPlan"]
  l1, l2 = rs.leadOne, rs.leadTwo
  p1 = bool(l1.present)

  def lv(x, nd=2):
    return _num(x, nd, None) if p1 else None

  return {
    "present": p1,
    "d_rel": lv(l1.dRel),
    "y_rel": lv(l1.yRel),
    "v_rel": lv(l1.vRel),
    "v_lead": lv(l1.vLead),
    "a_lead": lv(l1.aLeadK),
    "radar": bool(l1.radar) if p1 else False,
    "model_prob": lv(l1.modelProb, 3),
    "lead2_present": bool(l2.present),
    "lead2_d_rel": _num(l2.dRel, 2, None) if l2.present else None,
    "plan_has_lead": bool(lp.hasLead),
    "plan_accel": _num(lp.aTarget),
    "plan_should_stop": bool(lp.shouldStop),
    "fcw": bool(lp.fcw),
  }


# ---------------------------------------------------------------- path

PATH_FIELDS = (
  A("lane_lines", A("line", POINT, ""), "modelV2.laneLines[0..3].x/y",
    "4 lane lines (far left, left, right, far right), each up to 12 points, 0.1 m resolution"),
  A("lane_line_probs", Field("prob", "number"), "modelV2.laneLineProbs", "Probability per lane line (4, 0..1)"),
  A("road_edges", A("edge", POINT, ""), "modelV2.roadEdges[0..1].x/y", "2 road edges (left, right), up to 12 points each"),
  A("road_edge_stds", Field("std", "number"), "modelV2.roadEdgeStds", "Std dev of each road edge (m)"),
  A("path", POINT, "modelV2.position.x/y", "Planned path, up to 12 points"),
  E("lane_change_state", LANE_CHANGE_STATES, "modelV2.meta.laneChangeState", "Lane change state machine"),
  E("lane_change_direction", LANE_CHANGE_DIRS, "modelV2.meta.laneChangeDirection", "Lane change direction"),
  E("confidence", CONFIDENCE, "modelV2.confidence", "Model confidence class"),
)


def build_path(sm) -> dict:
  m = sm["modelV2"]
  return {
    "lane_lines": [_polyline(ll) for ll in m.laneLines],
    "lane_line_probs": [_num(p) for p in m.laneLineProbs],
    "road_edges": [_polyline(e) for e in m.roadEdges],
    "road_edge_stds": [_num(s) for s in m.roadEdgeStds],
    "path": _polyline(m.position),
    "lane_change_state": _enum(m.meta.laneChangeState, LANE_CHANGE_STATES),
    "lane_change_direction": _enum(m.meta.laneChangeDirection, LANE_CHANGE_DIRS),
    "confidence": _enum(m.confidence, CONFIDENCE),
  }


# ---------------------------------------------------------------- dm

DM_FIELDS = (
  E("policy", DM_POLICIES, "driverMonitoringState.activePolicy", "vision = camera monitoring, wheeltouch = fallback"),
  I("awareness_percent", "%", "driverMonitoringState.visionPolicyState/wheeltouchPolicyState.awarenessPercent",
    "Awareness of the active policy", minimum=0, maximum=100),
  E("alert_level", DM_ALERT_LEVELS, "driverMonitoringState.alertLevel", "DM warning level (none = no warning)"),
  B("distracted", "driverMonitoringState.visionPolicyState.isDistracted", "Driver judged distracted"),
  O("distracted_types", (
    B("pose", "...distractedTypes.pose"), B("eye", "...distractedTypes.eye"),
    B("phone", "...distractedTypes.phone"), B("sleep", "...distractedTypes.sleep"),
  ), "driverMonitoringState.visionPolicyState.distractedTypes", "Why the driver is distracted"),
  B("face_detected", "driverMonitoringState.visionPolicyState.faceDetected", "Face visible"),
  B("always_on", "driverMonitoringState.alwaysOn", "Always-on DM enabled"),
  B("lockout", "driverMonitoringState.lockout", "DM lockout active"),
  B("is_rhd", "driverMonitoringState.isRHD", "Right-hand drive detected"),
)


def build_dm(sm) -> dict:
  dm = sm["driverMonitoringState"]
  vps = dm.visionPolicyState
  policy = _enum(dm.activePolicy, DM_POLICIES)
  awareness = dm.wheeltouchPolicyState.awarenessPercent if policy == "wheeltouch" else vps.awarenessPercent
  dt = vps.distractedTypes
  return {
    "policy": policy,
    "awareness_percent": max(0, min(100, int(awareness))),
    "alert_level": _enum(dm.alertLevel, DM_ALERT_LEVELS),
    "distracted": bool(vps.isDistracted),
    "distracted_types": {"pose": bool(dt.pose), "eye": bool(dt.eye), "phone": bool(dt.phone), "sleep": bool(dt.sleep)},
    "face_detected": bool(vps.faceDetected),
    "always_on": bool(dm.alwaysOn),
    "lockout": bool(dm.lockout),
    "is_rhd": bool(dm.isRHD),
  }


# ---------------------------------------------------------------- car

CAR_FIELDS = (
  B("door_open", "carState.doorOpen", "Any door open (as far as the port reports)"),
  B("seatbelt_unlatched", "carState.seatbeltUnlatched", "Driver seatbelt unlatched"),
  B("parking_brake", "carState.parkingBrake", "Parking brake set"),
  B("brake_hold_active", "carState.brakeHoldActive", "Auto hold active"),
  B("charging", "carState.charging", "Car is charging"),
  N("battery_level", "", "carState.fuelGauge", "Traction battery level 0..1; null when the port doesn't fill it (0)",
    nullable=True, range="0..1"),
  B("esp_disabled", "carState.espDisabled", "ESP switched off"),
)


def build_car(sm) -> dict:
  cs = sm["carState"]
  fuel = _num(cs.fuelGauge, 3, None)
  return {
    "door_open": bool(cs.doorOpen),
    "seatbelt_unlatched": bool(cs.seatbeltUnlatched),
    "parking_brake": bool(cs.parkingBrake),
    "brake_hold_active": bool(cs.brakeHoldActive),
    "charging": bool(cs.charging),
    "battery_level": fuel if fuel else None,
    "esp_disabled": bool(cs.espDisabled),
  }


# ---------------------------------------------------------------- device

DEVICE_FIELDS = (
  B("started", "deviceState.started", "Onroad (car on and openpilot started)"),
  E("thermal_status", THERMAL_STATUS, "deviceState.thermalStatus", "Thermal state"),
  N("max_temp_c", "°C", "deviceState.maxTempC", "Hottest sensor", range="0..110"),
  N("cpu_temp_c", "°C", "max(deviceState.cpuTempC)", "Hottest CPU core; null if not reported", nullable=True),
  N("free_space_percent", "%", "deviceState.freeSpacePercent", "Free storage", range="0..100"),
  I("memory_usage_percent", "%", "deviceState.memoryUsagePercent", "RAM used", minimum=0, maximum=100),
  I("cpu_usage_percent", "%", "mean(deviceState.cpuUsagePercent)", "Mean CPU usage over cores; null if not reported",
    nullable=True, minimum=0, maximum=100),
  E("network_type", NETWORK_TYPES, "deviceState.networkType", "Uplink type"),
  E("network_strength", NETWORK_STRENGTHS, "deviceState.networkStrength", "Uplink signal strength"),
  B("network_metered", "deviceState.networkMetered", "Uplink is metered"),
  I("fan_speed_rpm", "rpm", "peripheralState.fanSpeedRpm", "Fan speed", minimum=0),
  N("voltage_v", "V", "peripheralState.voltage / 1000", "Car 12 V supply as seen by the panda", range="0..16"),
  A("processes_not_running", Field("name", "string"), "managerState.processes[]",
    "Processes that should be running but aren't (name), sorted; empty when all good"),
  S("op_version", "Params Version (read once at start)", "openpilot version"),
  S("branch", "Params GitBranch (read once at start)", "Git branch"),
)


def build_device(sm, info: dict | None = None) -> dict:
  ds, ps, ms = sm["deviceState"], sm["peripheralState"], sm["managerState"]
  info = info or {}
  cpu_t = [float(t) for t in ds.cpuTempC if math.isfinite(t)]
  cpu_u = list(ds.cpuUsagePercent)
  not_running = sorted({str(p.name) for p in ms.processes if p.shouldBeRunning and not p.running}) \
    if _seen(sm, "managerState") else []
  return {
    "started": bool(ds.started),
    "thermal_status": _enum(ds.thermalStatus, THERMAL_STATUS),
    "max_temp_c": _num(ds.maxTempC, 1),
    "cpu_temp_c": _num(max(cpu_t), 1, None) if cpu_t else None,
    "free_space_percent": _num(ds.freeSpacePercent, 1),
    "memory_usage_percent": max(0, min(100, int(ds.memoryUsagePercent))),
    "cpu_usage_percent": max(0, min(100, round(sum(cpu_u) / len(cpu_u)))) if cpu_u else None,
    "network_type": _enum(ds.networkType, NETWORK_TYPES),
    "network_strength": _enum(ds.networkStrength, NETWORK_STRENGTHS),
    "network_metered": bool(ds.networkMetered),
    "fan_speed_rpm": max(0, int(ps.fanSpeedRpm)),
    "voltage_v": _num(ps.voltage / 1000.0, 2),
    "processes_not_running": not_running,
    "op_version": str(info.get("op_version", "")),
    "branch": str(info.get("branch", "")),
  }


# ---------------------------------------------------------------- gps

GPS_FIELDS = (
  N("latitude", "deg", "gpsLocationExternal.latitude", "WGS84", range="-90..90"),
  N("longitude", "deg", "gpsLocationExternal.longitude", "WGS84", range="-180..180"),
  N("altitude", "m", "gpsLocationExternal.altitude", "Above the ellipsoid"),
  N("speed", "m/s", "gpsLocationExternal.speed", "GPS speed"),
  N("bearing_deg", "deg", "gpsLocationExternal.bearingDeg", "Course over ground", range="0..360"),
  N("horizontal_accuracy_m", "m", "gpsLocationExternal.horizontalAccuracy", "1-sigma horizontal accuracy"),
  B("has_fix", "gpsLocationExternal.hasFix", "Valid fix"),
  I("unix_ms", "ms", "gpsLocationExternal.unixTimestampMillis", "GPS time"),
)


def build_gps(sm) -> dict:
  g = sm["gpsLocationExternal"]
  return {
    "latitude": _num(g.latitude, 7),
    "longitude": _num(g.longitude, 7),
    "altitude": _num(g.altitude, 1),
    "speed": _num(g.speed, 2),
    "bearing_deg": _num(g.bearingDeg, 1),
    "horizontal_accuracy_m": _num(g.horizontalAccuracy, 1),
    "has_fix": bool(g.hasFix),
    "unix_ms": int(g.unixTimestampMillis),
  }


# ---------------------------------------------------------------- context (derived, see context.py)

CONTEXT_FIELDS = (
  B("quiet", "derived", "true = the app must stop talking immediately and not start (rules: CONTRACT.md 7.1)"),
  E("quiet_reason", QUIET_REASONS, "derived", "Why quiet is true (first matching rule); null when quiet is false",
    nullable=True),
  O("mood_inputs", (
    B("onroad", "deviceState.started", "Onroad"),
    B("engaged", "selfdriveState.enabled", "openpilot engaged"),
    N("speed_kph", "km/h", "carState.vEgo * 3.6", "Speed (0 offroad)"),
    N("set_speed_kph", "km/h", "carState.vCruiseCluster", "Cruise set speed, null when not set", nullable=True),
    E("personality", PERSONALITIES, "selfdriveState.personality", "Longitudinal personality"),
    O("lead", (
      B("present", "radarState.leadOne.present", "Lead tracked"),
      N("gap_s", "s", "radarState.leadOne.dRel / carState.vEgo", "Time gap; null without a lead or below 1 m/s",
        nullable=True),
    ), "radarState, carState", "Lead summary"),
    O("blindspot", (B("left", "carState.leftBlindspot"), B("right", "carState.rightBlindspot")),
      "carState", "Blind spot occupancy"),
    E("lane_change", MOOD_LANE_CHANGE, "modelV2.meta + carState blindspots",
      ("none; pre (blinker on, waiting for torque); in_progress (starting/finishing); " +
      "blocked_blindspot (pre with a vehicle in the blind spot on that side)")),
    I("disengagements_today", "", "derived", ("Engaged -> not engaged transitions today (since bridge start, " +
      "resets at local midnight)"), minimum=0),
    N("km_engaged_today", "km", "derived", "Distance driven while engaged today", range=">= 0"),
    N("drive_minutes", "min", "derived", "Minutes since the last offroad -> onroad transition; 0 offroad",
      range=">= 0"),
  ), "derived", "Inputs for the app's personality; informative only"),
  A("recent_events", O("event", (
    I("mono_ms", "ms", "derived", "Server monotonic time of the transition (same clock as frame mono_ms)"),
    E("kind", EVENT_KINDS, "derived", "Transition kind"),
    E("dir", DIRS, "derived", "Direction (lane_change_*, blindspot)", optional=True),
    S("text", "selfdriveState.alertText1", "Alert text (alert) or DM level (dm_warning)", optional=True),
  )), "derived", f"Last {RECENT_EVENTS} notable transitions, newest first"),
)


TOPICS: dict[str, Topic] = {t.name: t for t in (
  Topic("drive", ("carState", "selfdriveState", "carControl"), 10, 20, False, 500,
        "Core driving state: speed, set speed, engagement, gear, blinkers, blind spots, pedals", DRIVE_FIELDS,
        build_drive),
  Topic("alert", ("selfdriveState", "onroadEvents"), 0, 10, True, 500,
        "The current openpilot alert (what the comma screen shows) and onroad event names", ALERT_FIELDS, build_alert),
  Topic("lead", ("radarState", "longitudinalPlan"), 10, 20, False, 500,
        "Lead vehicle and longitudinal plan summary", LEAD_FIELDS, build_lead),
  Topic("path", ("modelV2",), 10, 20, False, 500,
        "Lane lines, road edges and planned path from the driving model, decimated", PATH_FIELDS, build_path),
  Topic("dm", ("driverMonitoringState",), 2, 5, False, 1000,
        "Driver monitoring", DM_FIELDS, build_dm),
  Topic("car", ("carState",), 1, 2, False, 500,
        "Car body state (more fields once tuxCarState exists, see SIGNALS.md)", CAR_FIELDS, build_car),
  Topic("device", ("deviceState", "peripheralState", "managerState"), 0.5, 1, False, 3000,
        "comma device health, onroad/offroad, version", DEVICE_FIELDS, build_device),
  Topic("gps", ("gpsLocationExternal",), 1, 1, False, 2000,
        ("GPS position. Privacy: the device doesn't even read GPS until a client subscribes to `gps`; the app MUST " +
        "only subscribe after the user opted in"), GPS_FIELDS,
        build_gps),
  Topic("context", (), 1, 2, False, 0,
        ("Kernel Panic context feed: device-computed `quiet` flag + mood inputs (an extra frame on every quiet " +
        "change)"), CONTEXT_FIELDS, None),
)}

# every cereal service the bridge reads (gps is subscribed lazily, only while a client wants it)
SERVICES: tuple[str, ...] = tuple(dict.fromkeys(s for t in TOPICS.values() for s in t.services))
CORE_SERVICES: tuple[str, ...] = tuple(s for s in SERVICES if s != "gpsLocationExternal")


def field_names(fields) -> list[str]:
  return [f.name for f in fields]
