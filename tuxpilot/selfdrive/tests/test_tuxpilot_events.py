"""TuxPilot upstream-event additions (M7, MADS): enum ordinals, alert definitions and the selfdrived hooks."""
import importlib
from pathlib import Path

from tuxpilot.tests import stubs

stubs.install()

from openpilot.cereal import log
from openpilot.selfdrive.selfdrived import events
from openpilot.selfdrive.selfdrived.events import EVENTS, ET, Alert, Priority, AudibleAlert

EventName = log.OnroadEvent.EventName
ROOT = Path(__file__).resolve().parents[3]

# TuxPilot EventName values, in order. They must stay at the end of the enum.
TUXPILOT_EVENTS = ["laneChangeRoadEdge", "e2eChime", "lkasEnable", "lkasDisable", "manualLongitudinalRequired", "cruiseDroppedLateralOn",
                   "controlsMismatchLateral"]


def test_tuxpilot_enum_values_at_end():
  enumerants = EventName.schema.enumerants
  upstream_max = max(v for k, v in enumerants.items() if k not in TUXPILOT_EVENTS)
  for i, name in enumerate(TUXPILOT_EVENTS):
    assert enumerants[name] == upstream_max + 1 + i
  assert sorted(enumerants.values()) == list(range(len(enumerants)))


def test_capnp_text_marks_tuxpilot_values():
  text = (ROOT / "openpilot/cereal/log.capnp").read_text()
  for name in TUXPILOT_EVENTS:
    line = next(line for line in text.splitlines() if line.strip().startswith(f"{name} @"))
    assert "# TuxPilot" in line


def test_lane_change_road_edge_alert():
  alert = EVENTS[EventName.laneChangeRoadEdge][ET.WARNING]
  assert isinstance(alert, Alert)
  assert alert.priority == Priority.LOW
  assert alert.audible_alert == AudibleAlert.prompt
  assert alert.alert_text_1


def test_e2e_chime_alert():
  from opendbc.car.structs import car
  cb = EVENTS[EventName.e2eChime][ET.PERMANENT]
  assert set(EVENTS[EventName.e2eChime]) == {ET.PERMANENT}

  class SM:
    def __init__(self, lead):
      self.radar = log.RadarState.new_message()
      self.radar.leadOne.present = lead

    def __getitem__(self, key):
      return self.radar

  for lead, text in ((False, "Green Light"), (True, "Lead Car Moving")):
    alert = cb(car.CarParams.new_message(), car.CarState.new_message(), SM(lead), True, 0, log.LongitudinalPersonality.standard)
    assert isinstance(alert, Alert)
    assert alert.alert_text_1 == text and alert.alert_text_2 == ""
    assert alert.priority == Priority.LOW
    # an existing non-urgent sound that quiet mode does not mute
    assert alert.audible_alert == AudibleAlert.prompt
    assert alert.duration > 0


def test_mici_overrides(mocker):
  mocker.patch.object(events.HARDWARE, "get_device_type", return_value="mici")
  try:
    mici = importlib.reload(events)
    alert = mici.EVENTS[EventName.laneChangeRoadEdge][ET.WARNING]
    assert alert.priority == Priority.LOW and alert.alert_text_1
  finally:
    mocker.stopall()
    importlib.reload(events)


def test_selfdrived_relc_hook():
  src = (ROOT / "openpilot/selfdrive/selfdrived/selfdrived.py").read_text()
  blindspot = src.index("self.events.add(EventName.laneChangeBlocked)")
  edge = src.index("elif self.relc.blocks(direction):")
  pre_left = src.index("self.events.add(EventName.preLaneChangeLeft)")
  # blindspot wins over road edge; road edge replaces the "steer to start" prompt
  assert blindspot < edge < pre_left
  assert "self.relc.update_from_model(self.sm['modelV2']" in src
  assert "RoadEdgeLaneChangeController(param_thread=True)" in src


def test_selfdrived_e2e_chime_hook():
  src = (ROOT / "openpilot/selfdrive/selfdrived/selfdrived.py").read_text()
  assert "self.e2e_alerts = E2EAlertsHelper(param_thread=True)" in src
  hook = src.index("if self.e2e_alerts.update(self.sm, CS, self.enabled):")
  assert src.index("self.events.add(EventName.e2eChime)", hook) - hook < 100


def test_mads_alerts():
  from tuxpilot.sunnypilot.selfdrive.ui.quiet_mode import QUIET_MODE_MUTED
  # resume after a silent pause: an ENABLE for the MADS state machine, without sound
  assert set(EVENTS[EventName.lkasEnable]) == {ET.ENABLE}
  assert EVENTS[EventName.lkasEnable][ET.ENABLE].audible_alert == AudibleAlert.none
  # brake: the stock disengage
  assert set(EVENTS[EventName.lkasDisable]) == {ET.USER_DISABLE}
  assert EVENTS[EventName.lkasDisable][ET.USER_DISABLE].audible_alert == EVENTS[EventName.pcmDisable][ET.USER_DISABLE].audible_alert
  # speed control ended while steering continues: always audible, never muted by quiet mode
  for name, sound in ((EventName.manualLongitudinalRequired, AudibleAlert.prompt), (EventName.cruiseDroppedLateralOn, AudibleAlert.warningSoft)):
    assert set(EVENTS[name]) == {ET.WARNING}
    alert = EVENTS[name][ET.WARNING]
    assert alert.audible_alert == sound and sound not in QUIET_MODE_MUTED
    assert alert.alert_text_1 == "Steering still on" and alert.alert_text_2 == "Control your speed"
    # above the LOW warnings, so another warning cannot hide it
    assert alert.priority == Priority.MID and alert.duration > 0
  mismatch = EVENTS[EventName.controlsMismatchLateral]
  assert set(mismatch) == {ET.IMMEDIATE_DISABLE, ET.NO_ENTRY}
  assert mismatch[ET.IMMEDIATE_DISABLE].audible_alert == AudibleAlert.warningImmediateSystem
