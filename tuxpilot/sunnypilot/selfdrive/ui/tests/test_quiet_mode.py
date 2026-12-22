"""TuxPilot M7 #22 Quiet mode: only engage/disengage/refuse may be muted; everything else plays as stock."""
import numpy as np
import pytest

from tuxpilot.tests import stubs
from tuxpilot.tests.fake_params import FakeParams
from tuxpilot.sunnypilot.selfdrive.ui.quiet_mode import QuietMode, QUIET_MODE_MUTED, PARAM_REFRESH_S

stubs.install()

from openpilot.cereal import log
from openpilot.selfdrive.ui import soundd

AudibleAlert = log.SelfdriveState.AudibleAlert
ALL_ALERTS = dict(AudibleAlert.schema.enumerants)  # name -> value, includes values added upstream later
ONLY_MUTABLE = {"engage", "disengage", "refuse"}


def test_mute_list_is_exactly_engage_disengage_refuse():
  assert {AudibleAlert.engage, AudibleAlert.disengage, AudibleAlert.refuse} == set(QUIET_MODE_MUTED)


def test_registered_default_off():
  assert FakeParams().keys["QuietMode"] == ("PERSISTENT", "BOOL", "0")
  assert not QuietMode(FakeParams()).enabled


@pytest.mark.parametrize("name", sorted(ALL_ALERTS))
def test_default_plays_everything(name):
  qm = QuietMode(FakeParams())
  value = ALL_ALERTS[name]
  assert qm.filter_alert(value) == value
  assert qm.should_play_sound(value) == (name != "none")


@pytest.mark.parametrize("name", sorted(ALL_ALERTS))
def test_quiet_mode_table(name):
  qm = QuietMode(FakeParams({"QuietMode": True}))
  value = ALL_ALERTS[name]
  if name in ONLY_MUTABLE:
    assert qm.filter_alert(value) == AudibleAlert.none
    assert not qm.should_play_sound(value)
  else:
    # default = plays: a new upstream alert is never silently muted
    assert qm.filter_alert(value) == value
    assert qm.should_play_sound(value) == (name != "none")


def test_soundd_internal_sounds_never_muted():
  qm = QuietMode(FakeParams({"QuietMode": True}))
  for key in soundd.sound_list:
    if key not in QUIET_MODE_MUTED:
      assert qm.filter_alert(key) == key
  for alert, max_sound in soundd.critical_max_sounds.items():
    assert qm.filter_alert(alert) == alert
    assert qm.filter_alert(max_sound) == max_sound


def test_param_refresh(mocker):
  t = mocker.patch("tuxpilot.sunnypilot.selfdrive.ui.quiet_mode.time.monotonic", return_value=100.0)
  p = FakeParams()
  qm = QuietMode(p)
  p.put_bool("QuietMode", True)
  assert qm.filter_alert(AudibleAlert.engage) == AudibleAlert.engage  # not re-read yet
  t.return_value = 100.0 + PARAM_REFRESH_S
  assert qm.filter_alert(AudibleAlert.engage) == AudibleAlert.none


class FakeSM:
  def __init__(self):
    self.updated = {"selfdriveState": False}
    self.msg = log.SelfdriveState.new_message()

  def send(self, alert):
    self.msg.alertSound = alert
    self.updated["selfdriveState"] = True

  def __getitem__(self, key):
    assert key == "selfdriveState"
    return self.msg


@pytest.fixture
def make_soundd(mocker):
  def _make(quiet: bool):
    def fake_load(self):
      # the real sounds are git-lfs files; use a constant tone per sound
      self.loaded_sounds = {k: np.full(1000, 0.5, dtype=np.float32) for k in soundd.sound_list}
    mocker.patch.object(soundd.Soundd, "load_sounds", fake_load)
    mocker.patch.object(soundd, "QuietMode", lambda: QuietMode(FakeParams({"QuietMode": quiet})))
    return soundd.Soundd()
  return _make


@pytest.mark.parametrize("quiet", [False, True])
@pytest.mark.parametrize("name", sorted(n for n in ALL_ALERTS if n != "none"))
def test_soundd_end_to_end(make_soundd, quiet, name):
  s = make_soundd(quiet)
  sm = FakeSM()
  value = ALL_ALERTS[name]
  if value not in soundd.sound_list:
    pytest.skip(f"{name} has no sound in stock soundd")
  sm.send(value)
  s.get_audible_alert(sm)
  audio = s.get_sound_data(100)
  if quiet and name in ONLY_MUTABLE:
    assert s.current_alert == AudibleAlert.none
    assert not audio.any()
  else:
    assert s.current_alert == value
    assert audio.any()
    if value in soundd.critical_max_sounds:
      assert s.ramp_start_time > 0  # the critical ramp to the max sound starts as stock
