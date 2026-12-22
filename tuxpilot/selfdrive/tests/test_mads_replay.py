"""TuxPilot MADS, openpilot side (proposal 0001 section 8.2): a route through selfdrived -> controlsd.

- MADS off: selfdrived and controlsd from before MADS (git MADS_DIFF_BASE) and from this tree get the same route, with
  CarParams as card makes them with Mads = 0. Every selfdriveState, onroadEvents, carControl and controlsState must be
  identical (logMonoTime aside), and no MADS state is published.
- MADS on (Mads = 1, the MG4 v1 bits): the same route through this tree runs without errors, lateral-only follows the
  speed-control cancels with steering still on (carControl.latActive), and every cancel that leaves steering on shows
  the "steering still on" alert.

Needs a route: MADS_DIFF_ROUTE = a directory of rlogs (or rlog paths separated by ':'), e.g. the public MG4 route
73d49d6e14131585/00000122--524c127afa (op-long). Skipped otherwise. Runs offline without a SCons build (stubs for msgq
and modeld); needs libparams_c.
"""
import os
from collections import Counter

import pytest

from tuxpilot.tests import stubs

stubs.install()

from tuxpilot.selfdrive.tests.mads_replay import FakePubMaster, load_base_module, read_rlogs, route_files, strip_time, stub_modeld, temp_dir

stub_modeld()

import openpilot.cereal.messaging as messaging
from openpilot.cereal import log
from openpilot.cereal.visionipc import VisionStreamType
from opendbc.safety import ALTERNATIVE_EXPERIENCE
from openpilot.selfdrive.selfdrived.events import EVENT_NAME
from tuxpilot.sunnypilot.mads import transport

ROUTE = os.environ.get("MADS_DIFF_ROUTE")
pytestmark = pytest.mark.skipif(not ROUTE, reason="set MADS_DIFF_ROUTE to a directory of rlogs (or rlog paths separated by ':')")

EventName = log.OnroadEvent.EventName
MG4_V1_MADS = ALTERNATIVE_EXPERIENCE.ENABLE_MADS | ALTERNATIVE_EXPERIENCE.MADS_DISENGAGE_LATERAL_ON_BRAKE
MADS_EVENTS = ('lkasEnable', 'lkasDisable', 'manualLongitudinalRequired', 'cruiseDroppedLateralOn', 'controlsMismatchLateral')
SPEED_ENDED_ALERTS = ('manualLongitudinalRequired', 'cruiseDroppedLateralOn')


class FakeVisionIpcClient:
  @staticmethod
  def available_streams(*args, **kwargs):
    return {VisionStreamType.VISION_STREAM_WIDE_ROAD, VisionStreamType.VISION_STREAM_NARROW_ROAD}


class Chain:
  """one selfdrived -> controlsd pair, stepped once per carState of the log. Keeps only this step's outputs"""

  def __init__(self, sd_module, cd_module, CP):
    sd_module.VisionIpcClient = FakeVisionIpcClient
    self.sd = sd_module.SelfdriveD(CP=CP)
    self.sd.pm = FakePubMaster(['selfdriveState', 'onroadEvents', transport.SERVICE])
    self.cd = cd_module.Controls()
    self.cd.pm = FakePubMaster(['carControl', 'controlsState'])

  def step(self, t, cs_evt, batch) -> dict:
    for pm in (self.sd.pm, self.cd.pm):
      pm.clear()

    # selfdrived: carState from its socket, the rest from its SubMaster (conflated: the last message per service)
    sd_in = {m.which(): m for m in batch if m.which() in self.sd.sm.services}
    self.sd.sm.update = lambda timeout=0: self.sd.sm.update_msgs(t, list(sd_in.values()))
    recv_one = messaging.recv_one
    messaging.recv_one = lambda sock: cs_evt
    try:
      self.sd.step()
    finally:
      messaging.recv_one = recv_one

    # controlsd: this chain's selfdriveState and MADS state, the logged rest
    cd_in = {m.which(): m for m in batch if m.which() in self.cd.sm.services and m.which() != 'selfdriveState'}
    cd_in['carState'] = cs_evt
    cd_in['selfdriveState'] = self.sd.pm.sent['selfdriveState'][-1]
    if self.sd.pm.sent[transport.SERVICE]:
      cd_in[transport.SERVICE] = self.sd.pm.sent[transport.SERVICE][-1]
    self.cd.sm.update = lambda timeout=0: self.cd.sm.update_msgs(t, list(cd_in.values()))
    self.cd.update()
    CC, lac_log = self.cd.state_control()
    self.cd.publish(CC, lac_log)

    return {**self.sd.pm.sent, **self.cd.pm.sent}


def car_params(alternative_experience):
  logged = next(e.carParams for e in read_rlogs([str(route_files(ROUTE)[0])]) if e.which() == 'carParams')
  CP = logged.as_builder()
  CP.alternativeExperience = alternative_experience  # as card makes it: 0 with Mads = 0
  return CP.as_reader()


def drive(step, patch=None):
  """step(t, carState, batch of the other events since the last carState) for every carState of the route"""
  batch = []
  for e in read_rlogs([str(f) for f in route_files(ROUTE)]):
    if patch is not None:
      e = patch(e)
    if e.which() == 'carState':
      step(e.logMonoTime / 1e9, e, batch)
      batch = []
    else:
      batch.append(e)


@pytest.fixture
def params_prefix():
  from openpilot.common.prefix import OpenpilotPrefix
  with OpenpilotPrefix():
    yield


def _put_car_params(CP):
  from openpilot.common.params import Params
  Params().put("CarParams", CP.as_builder().to_bytes())


def test_mads_off_identical(params_prefix):
  from openpilot.common.params import Params
  from openpilot.selfdrive.selfdrived import selfdrived as sd_new
  from openpilot.selfdrive.controls import controlsd as cd_new
  from tuxpilot.sunnypilot.mads.helpers import set_alternative_experience

  # card with Mads = 0 (the default) gives no MADS bit
  CP = car_params(0)
  builder = CP.as_builder()
  set_alternative_experience(builder, Params())
  assert builder.alternativeExperience == 0
  _put_car_params(CP)

  with temp_dir() as tmp:
    sd_base = load_base_module("openpilot/selfdrive/selfdrived/selfdrived.py", "selfdrived_base", tmp)
    cd_base = load_base_module("openpilot/selfdrive/controls/controlsd.py", "controlsd_base", tmp)
    base, new = Chain(sd_base, cd_base, CP), Chain(sd_new, cd_new, CP)

  counts = Counter()

  def step(t, cs, batch):
    out_base, out_new = base.step(t, cs, batch), new.step(t, cs, batch)
    for s in ('selfdriveState', 'onroadEvents', 'carControl', 'controlsState'):
      assert [strip_time(m) for m in out_base[s]] == [strip_time(m) for m in out_new[s]], (s, t)
      counts[s] += len(out_new[s])
    assert not out_new[transport.SERVICE]
    counts['enabled'] += out_new['selfdriveState'][-1].selfdriveState.enabled
    counts['latActive'] += out_new['carControl'][-1].carControl.latActive

  drive(step)
  print(f"\nMADS off, identical messages: {dict(counts)}")
  # the route must engage and steer, or the comparison proves little
  assert counts['enabled'] > 1000 and counts['latActive'] > 1000


def test_mads_on_smoke(params_prefix):
  from openpilot.selfdrive.selfdrived import selfdrived as sd_new
  from openpilot.selfdrive.controls import controlsd as cd_new

  CP = car_params(MG4_V1_MADS)
  _put_car_params(CP)
  chain = Chain(sd_new, cd_new, CP)
  assert chain.sd.mads.enabled_toggle

  # the logged panda knew nothing of MADS: a small model of it reports lateral in PandaState.controlsAllowedRESERVED1.
  # Granted on a controls_allowed rising edge, removed on a brake rising edge and after 3 s without engaged_mads
  panda = {'lateral': False, 'controls_allowed_prev': False, 'brake_prev': False, 'mads_off_since': None}

  def patch(e):
    if e.which() == 'pandaStates':
      b = e.as_builder()
      for ps in b.pandaStates:
        if ps.controlsAllowed and not panda['controls_allowed_prev']:
          panda['lateral'] = True
        panda['controls_allowed_prev'] = ps.controlsAllowed
        ps.controlsAllowedRESERVED1 = panda['lateral'] or ps.controlsAllowed
        ps.alternativeExperience = MG4_V1_MADS  # the panda reports what pandad gave it
      return b.as_reader()
    return e

  stats = Counter()
  events = Counter()
  prev = {'enabled': False}

  def step(t, cs, batch):
    if cs.carState.brakePressed and not panda['brake_prev']:
      panda['lateral'] = False
    panda['brake_prev'] = cs.carState.brakePressed

    out = chain.step(t, cs, batch)
    ss = out['selfdriveState'][-1].selfdriveState
    mads = transport.decode(bytes(getattr(out[transport.SERVICE][-1], transport.SERVICE)))
    cc = out['carControl'][-1].carControl
    for m in out['onroadEvents']:
      events.update(EVENT_NAME[ev.name.raw] for ev in m.onroadEvents)

    if prev['enabled'] and not ss.enabled:
      stats['speed control ended'] += 1
      alert = ss.alertType.split("/")[0]
      if mads.enabled:
        # steering continues: the "steering still on" alert
        assert alert in SPEED_ENDED_ALERTS, (t, alert)
        stats['steering stayed on'] += 1
      else:
        # both ended (brake): the stock disengage sound
        assert ss.alertSound != log.SelfdriveState.AudibleAlert.none, (t, alert)
    prev['enabled'] = ss.enabled

    if mads.active and not ss.enabled:
      stats['lateral-only frames'] += 1
      stats['lateral-only with latActive'] += cc.latActive
    # speed control is never active in lateral-only
    assert not (cc.longActive and not ss.enabled)

    if chain.sd.mads.enabled:
      panda['mads_off_since'] = None
    elif panda['mads_off_since'] is None:
      panda['mads_off_since'] = t
    if panda['mads_off_since'] is not None and t - panda['mads_off_since'] > 3.:
      panda['lateral'] = False

  drive(step, patch)
  print(f"\nMADS on: {dict(stats)}, MADS events {({k: v for k, v in events.items() if k in MADS_EVENTS})}")
  assert stats['speed control ended'] > 0 and stats['steering stayed on'] > 0
  assert stats['lateral-only with latActive'] > 0
  assert events['controlsMismatchLateral'] == 0
