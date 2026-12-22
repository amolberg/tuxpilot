"""The Kernel Panic `context` topic: the device-computed `quiet` flag, mood inputs and recent transitions.

Quiet rules (CONTRACT.md "context"), evaluated in this order; the first match is `quiet_reason`:

  1. no_data      deviceState never received or older than 2 s (we can't tell onroad from offroad)
  2. (offroad)    deviceState.started is false -> quiet = false, nothing else is checked
  3. startup      onroad for < 5 s, or selfdriveState not received since the onroad transition
  4. no_data      onroad and selfdriveState older than 1 s
  5. alert        selfdriveState.alertSize != none or alertStatus != normal
  6. dm_warning   driverMonitoringState.alertLevel != none (when that message is <= 2 s old)
  7. lane_change  modelV2.meta.laneChangeState is laneChangeStarting or laneChangeFinishing (modelV2 <= 1 s old)
  8. takeover     openpilot went from engaged to not engaged < 5 s ago
  otherwise quiet = false, quiet_reason = null.
"""
from __future__ import annotations

import datetime
from collections import deque
from collections.abc import Callable

from tuxpilot.bridge.protocol import RECENT_EVENTS
from tuxpilot.bridge.topics import PERSONALITIES, V_CRUISE_UNSET, _enum, _num

DEVICE_STALE_S = 2.0
SELFDRIVE_STALE_S = 1.0
DM_STALE_S = 2.0
MODEL_STALE_S = 1.0
STARTUP_S = 5.0
TAKEOVER_S = 5.0
LEAD_DEBOUNCE_S = 1.0
MAX_DT_S = 1.0
DM_ORDER = {"none": 0, "one": 1, "two": 2, "three": 3}  # distance integration step cap (a stalled loop must not add phantom km)


class ContextTracker:
  def __init__(self, date_fn: Callable[[], datetime.date] = datetime.date.today):
    self.date_fn = date_fn
    self.day = date_fn()
    self.disengagements = 0
    self.km_engaged = 0.0
    self.events: deque[dict] = deque(maxlen=RECENT_EVENTS)

    self.onroad: bool | None = None
    self.onroad_since: float | None = None
    self.enabled: bool | None = None
    self.last_disengage: float | None = None
    self.lc_state = "off"
    self.lc_dir = "none"
    self.lc_blocked = False
    self.alert_type = ""
    self.dm_level = "none"
    self.blindspot = {"left": False, "right": False}
    self.lead_present = False
    self.lead_candidate: tuple[bool, float] | None = None
    self.last_t: float | None = None

    self.quiet = True
    self.quiet_reason: str | None = "no_data"
    self.data: dict | None = None

  # -------------------------------------------------------------- helpers

  def _event(self, now: float, kind: str, **extra) -> None:
    self.events.appendleft({"mono_ms": int(now * 1000), "kind": kind, **extra})

  @staticmethod
  def _fresh(sm, service: str, now: float, max_age: float) -> bool:
    return bool(sm.seen.get(service)) and now - sm.recv_time[service] <= max_age

  # -------------------------------------------------------------- update

  def update(self, sm, now: float) -> bool:
    """Recompute from the latest messages. Returns True if `quiet` changed."""
    today = self.date_fn()
    if today != self.day:
      self.day, self.disengagements, self.km_engaged = today, 0, 0.0

    seen, recv = sm.seen, sm.recv_time
    dev_fresh = self._fresh(sm, "deviceState", now, DEVICE_STALE_S)
    ss_fresh = self._fresh(sm, "selfdriveState", now, SELFDRIVE_STALE_S)
    dm_fresh = self._fresh(sm, "driverMonitoringState", now, DM_STALE_S)
    model_fresh = self._fresh(sm, "modelV2", now, MODEL_STALE_S)
    cs_fresh = self._fresh(sm, "carState", now, SELFDRIVE_STALE_S)

    ds, ss, cs, rs, md, dm = (sm["deviceState"], sm["selfdriveState"], sm["carState"], sm["radarState"],
                              sm["modelV2"], sm["driverMonitoringState"])

    # onroad / offroad transitions
    onroad = bool(ds.started) if dev_fresh else self.onroad
    if dev_fresh and onroad != self.onroad:
      if onroad:
        self.onroad_since = now
      if self.onroad is not None:
        self._event(now, "onroad" if onroad else "offroad")
      self.onroad = onroad
      if not onroad:
        self.enabled = None
        self.lc_state, self.lc_dir, self.lc_blocked = "off", "none", False

    onroad = bool(self.onroad)
    v_ego = max(0.0, float(cs.vEgo)) if (onroad and cs_fresh) else 0.0

    # engagement
    if onroad and ss_fresh:
      enabled = bool(ss.enabled)
      if self.enabled is not None and enabled != self.enabled:
        self._event(now, "engaged" if enabled else "disengaged")
        if not enabled:
          self.disengagements += 1
          self.last_disengage = now
      self.enabled = enabled
    engaged = bool(self.enabled) and onroad and ss_fresh

    if self.last_t is not None and engaged:
      self.km_engaged += v_ego * min(max(now - self.last_t, 0.0), MAX_DT_S) / 1000.0
    self.last_t = now

    # alerts
    alert_size = _enum(ss.alertSize, ("none", "small", "mid", "full")) if (onroad and ss_fresh) else "none"
    alert_status = _enum(ss.alertStatus, ("normal", "userPrompt", "critical")) if (onroad and ss_fresh) else "normal"
    alert_type = str(ss.alertType) if alert_size not in ("none", "unknown") else ""
    if alert_type != self.alert_type:
      if alert_type:
        self._event(now, "alert", text=str(ss.alertText1))
      self.alert_type = alert_type

    # driver monitoring
    dm_level = _enum(dm.alertLevel, ("none", "one", "two", "three")) if (onroad and dm_fresh) else "none"
    if dm_level != self.dm_level:
      if DM_ORDER.get(dm_level, 0) > DM_ORDER.get(self.dm_level, 0):
        self._event(now, "dm_warning", text=dm_level)
      self.dm_level = dm_level

    # blind spots
    bs = {"left": bool(cs.leftBlindspot), "right": bool(cs.rightBlindspot)} if (onroad and cs_fresh) else \
      {"left": False, "right": False}
    for d in ("left", "right"):
      if bs[d] and not self.blindspot[d]:
        self._event(now, "blindspot", dir=d)
    self.blindspot = bs

    # lane change
    lc_state = _enum(md.meta.laneChangeState, ("off", "preLaneChange", "laneChangeStarting", "laneChangeFinishing")) \
      if (onroad and model_fresh) else "off"
    lc_dir = _enum(md.meta.laneChangeDirection, ("none", "left", "right"))
    in_progress = lc_state in ("laneChangeStarting", "laneChangeFinishing")
    was_in_progress = self.lc_state in ("laneChangeStarting", "laneChangeFinishing")
    if in_progress and not was_in_progress:
      self.lc_dir = lc_dir
      self._event(now, "lane_change_start", **({"dir": lc_dir} if lc_dir in ("left", "right") else {}))
    elif was_in_progress and not in_progress:
      d = self.lc_dir
      self._event(now, "lane_change_done", **({"dir": d} if d in ("left", "right") else {}))
    blocked = lc_state == "preLaneChange" and lc_dir in ("left", "right") and bs[lc_dir]
    if blocked and not self.lc_blocked:
      self._event(now, "lane_change_blocked", dir=lc_dir)
    self.lc_blocked = blocked
    self.lc_state = lc_state

    # lead (debounced: flickering tracks don't flood recent_events)
    lead_present = bool(rs.leadOne.present) if (onroad and seen.get("radarState")) else False
    if lead_present != self.lead_present:
      if self.lead_candidate is None or self.lead_candidate[0] != lead_present:
        self.lead_candidate = (lead_present, now)
      elif now - self.lead_candidate[1] >= LEAD_DEBOUNCE_S:
        self.lead_present = lead_present
        self.lead_candidate = None
        self._event(now, "lead_appeared" if lead_present else "lead_lost")
    else:
      self.lead_candidate = None

    # quiet
    reason: str | None
    if not dev_fresh:
      reason = "no_data"
    elif not onroad:
      reason = None
    elif (self.onroad_since is None or now - self.onroad_since < STARTUP_S or not seen.get("selfdriveState")
          or recv["selfdriveState"] < self.onroad_since):
      reason = "startup"
    elif not ss_fresh:
      reason = "no_data"
    elif alert_size != "none" or alert_status != "normal":
      reason = "alert"
    elif dm_level != "none":
      reason = "dm_warning"
    elif in_progress:
      reason = "lane_change"
    elif self.last_disengage is not None and now - self.last_disengage < TAKEOVER_S:
      reason = "takeover"
    else:
      reason = None

    quiet = reason is not None
    changed = quiet != self.quiet
    self.quiet, self.quiet_reason = quiet, reason

    # mood inputs
    set_speed = float(cs.vCruiseCluster) if (onroad and cs_fresh) else 0.0
    lead_d = float(rs.leadOne.dRel)
    if lc_state == "preLaneChange":
      mood_lc = "blocked_blindspot" if blocked else "pre"
    else:
      mood_lc = "in_progress" if in_progress else "none"
    self.data = {
      "quiet": quiet,
      "quiet_reason": reason,
      "mood_inputs": {
        "onroad": onroad,
        "engaged": engaged,
        "speed_kph": _num(v_ego * 3.6, 1),
        "set_speed_kph": _num(set_speed, 1, None) if 0 < set_speed < V_CRUISE_UNSET else None,
        "personality": _enum(ss.personality, PERSONALITIES) if (onroad and ss_fresh) else "unknown",
        "lead": {
          "present": lead_present,
          "gap_s": _num(lead_d / v_ego, 2, None) if (lead_present and v_ego >= 1.0) else None,
        },
        "blindspot": bs,
        "lane_change": mood_lc,
        "disengagements_today": self.disengagements,
        "km_engaged_today": _num(self.km_engaged, 2),
        "drive_minutes": _num((now - self.onroad_since) / 60.0, 1) if (onroad and self.onroad_since) else 0.0,
      },
      "recent_events": list(self.events),
    }
    return changed
