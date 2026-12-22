"""TuxPilot MADS: the lateral-only UI status and soundd's selfdrived-timeout alarm (proposal 0001 sections 4.5, 6.1)."""
from pathlib import Path

import pytest

from tuxpilot.tests import stubs

stubs.install()

import openpilot.cereal.messaging as messaging
from openpilot.selfdrive.ui import soundd
from tuxpilot.sunnypilot.mads import transport
from tuxpilot.sunnypilot.mads.transport import MADS_OFF, MadsState, MadsStatus
from tuxpilot.sunnypilot.selfdrive.ui.mads_status import LAT_ONLY, OVERRIDE, mads_ui_status

ROOT = Path(__file__).resolve().parents[5]
MICI = ROOT / "openpilot/selfdrive/ui/mici/onroad"


@pytest.mark.parametrize("selfdrive_enabled,mads,expected", [
  (False, MADS_OFF, None),                                                  # MADS off: stock
  (True, MADS_OFF, None),
  (True, MadsStatus(True, True, True, MadsState.enabled), None),            # openpilot engaged: stock
  (False, MadsStatus(True, False, False, MadsState.disabled), None),        # MADS on, not engaged: stock
  (False, MadsStatus(True, True, True, MadsState.enabled), LAT_ONLY),       # lateral-only
  (False, MadsStatus(True, True, True, MadsState.softDisabling), LAT_ONLY),
  (False, MadsStatus(True, True, False, MadsState.paused), OVERRIDE),       # silent pause: shown like override
  (False, MadsStatus(True, True, True, MadsState.overriding), OVERRIDE),
])
def test_mads_ui_status(selfdrive_enabled, mads, expected):
  assert mads_ui_status(selfdrive_enabled, mads) == expected


def test_ui_state_hooks():
  src = (ROOT / "openpilot/selfdrive/ui/ui_state.py").read_text()
  assert 'LAT_ONLY = "lat_only"' in src and LAT_ONLY == "lat_only" and OVERRIDE == "override"
  assert "mads_transport.SERVICE" in src
  assert "if (mads_status := mads_ui_status(ss.enabled, mads_transport.read(self.sm))) is not None:" in src


def test_mici_lateral_only():
  # steering visuals show lateral-only like engaged, with its own confidence-ball color; speed visuals like disengaged
  assert "colors = {UIStatus.LAT_ONLY: colors[UIStatus.ENGAGED], **colors}" in (MICI / "status.py").read_text()
  assert "self._status.weight(UIStatus.ENGAGED) + self._status.weight(UIStatus.LAT_ONLY)" in (MICI / "torque_bar.py").read_text()
  hud = (MICI / "hud_renderer.py").read_text()
  assert "self._status.weight(UIStatus.ENGAGED) + self._status.weight(UIStatus.LAT_ONLY)" in hud
  assert "1 - self._status.weight(UIStatus.DISENGAGED) - self._status.weight(UIStatus.LAT_ONLY)" in hud
  assert "self._status.weight(UIStatus.DISENGAGED) + self._status.weight(UIStatus.LAT_ONLY)" in (MICI / "long_indicator.py").read_text()
  ball = (MICI / "confidence_ball.py").read_text()
  assert "UIStatus.LAT_ONLY: lat" in ball and "LAT_ONLY_DOT = (rl.Color(0x00, 0xC8, 0xC8, 0xFF)" in ball


class TestSounddTimeout:
  def setup_method(self):
    self.sm = messaging.SubMaster(['selfdriveState', transport.SERVICE])

  def _send(self, t, enabled, mads):
    ss = messaging.new_message('selfdriveState', valid=True)
    ss.selfdriveState.enabled = enabled
    msgs = [ss]
    if mads is not None:
      msgs.append(messaging.new_message(None, valid=True, **{transport.SERVICE: transport.encode(mads)}))
    self.sm.update_msgs(t, msgs)

  @pytest.mark.parametrize("enabled,mads,alarm", [
    (False, None, False),                                               # stock, disengaged
    (True, None, True),                                                 # stock, engaged
    (False, MadsStatus(True, True, True, MadsState.enabled), True),     # lateral-only
    (False, MadsStatus(True, True, False, MadsState.paused), True),     # paused still counts as enabled
    (False, MadsStatus(True, False, False, MadsState.disabled), False),
  ])
  def test_selfdrived_timeout(self, mocker, enabled, mads, alarm):
    t = mocker.patch.object(soundd.time, "monotonic", return_value=100.)
    self._send(100., enabled, mads)
    assert not soundd.check_selfdrive_timeout_alert(self.sm)
    # selfdrived stops: the last states count, for 10 s after the timeout
    t.return_value = 100. + soundd.SELFDRIVE_STATE_TIMEOUT + 1.
    assert soundd.check_selfdrive_timeout_alert(self.sm) == alarm
    t.return_value = 100. + soundd.SELFDRIVE_STATE_TIMEOUT + 11.
    assert not soundd.check_selfdrive_timeout_alert(self.sm)
