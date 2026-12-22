"""TuxPilot MADS: card sets the alternative-experience bits only for the MG4 with Mads = 1 (proposal 0001 section 5.3)."""
from pathlib import Path

import pytest

from tuxpilot.tests import stubs

stubs.install()

from opendbc.car import structs
from opendbc.car.mg.values import MgFlags
from opendbc.safety import ALTERNATIVE_EXPERIENCE
from tuxpilot.sunnypilot.mads.helpers import (MadsSteeringModeOnBrake, mads_enabled_in_car_params, read_steering_mode_param,
                                              read_unified_engagement_mode, set_alternative_experience, steering_mode_from_car_params)
from tuxpilot.tests.fake_params import FakeParams

ROOT = Path(__file__).resolve().parents[4]
MG4_V1 = ALTERNATIVE_EXPERIENCE.ENABLE_MADS | ALTERNATIVE_EXPERIENCE.MADS_DISENGAGE_LATERAL_ON_BRAKE


def make_cp(brand="mg", flags=MgFlags.CANFD, passive=False, alt_exp=0):
  CP = structs.CarParams()
  CP.brand = brand
  CP.flags = int(flags)
  CP.passive = passive
  CP.alternativeExperience = alt_exp
  return CP


def test_params_registered_off():
  keys = FakeParams().keys
  assert keys["Mads"] == ("PERSISTENT", "BOOL", "0")
  assert keys["MadsSteeringMode"] == ("PERSISTENT", "INT", "2")
  assert keys["MadsUnifiedEngagementMode"] == ("PERSISTENT", "BOOL", "1")
  assert "MadsMainCruiseAllowed" not in keys  # no main-switch engagement in v1


@pytest.mark.parametrize("cp_kwargs,mads,expected", [
  ({}, True, MG4_V1),                                   # the MG4 with Mads = 1: enable + disengage on brake
  ({}, False, 0),                                       # Mads = 0 (the default): stock
  ({"passive": True}, True, 0),                         # dashcam / passive: never
  ({"flags": 0}, True, 0),                              # MG without CAN FD
  ({"brand": "hyundai", "flags": 0}, True, 0),          # any other brand
  ({"brand": "rivian", "flags": 0}, True, 0),
])
def test_set_alternative_experience(cp_kwargs, mads, expected):
  CP = make_cp(**cp_kwargs)
  # the MG4 forces disengage on brake whatever MadsSteeringMode says
  set_alternative_experience(CP, FakeParams({"Mads": mads, "MadsSteeringMode": MadsSteeringModeOnBrake.REMAIN_ACTIVE}))
  assert CP.alternativeExperience == expected


def test_other_bits_kept():
  CP = make_cp(alt_exp=ALTERNATIVE_EXPERIENCE.ALLOW_AEB)
  set_alternative_experience(CP, FakeParams({"Mads": True}))
  assert CP.alternativeExperience == ALTERNATIVE_EXPERIENCE.ALLOW_AEB | MG4_V1


def test_mg4_forced_modes():
  params = FakeParams({"MadsSteeringMode": MadsSteeringModeOnBrake.PAUSE, "MadsUnifiedEngagementMode": False})
  assert read_steering_mode_param(make_cp(), params) == MadsSteeringModeOnBrake.DISENGAGE
  assert read_unified_engagement_mode(make_cp(), params)


def test_selfdrived_view_matches_panda():
  assert mads_enabled_in_car_params(make_cp(alt_exp=MG4_V1))
  assert not mads_enabled_in_car_params(make_cp())
  assert not mads_enabled_in_car_params(make_cp(passive=True, alt_exp=MG4_V1))
  assert steering_mode_from_car_params(make_cp(alt_exp=MG4_V1)) == MadsSteeringModeOnBrake.DISENGAGE
  assert steering_mode_from_car_params(make_cp(alt_exp=ALTERNATIVE_EXPERIENCE.ENABLE_MADS)) == MadsSteeringModeOnBrake.REMAIN_ACTIVE


def test_card_hook_after_passive():
  src = (ROOT / "openpilot/selfdrive/car/card.py").read_text()
  reset = src.index("self.CP.alternativeExperience = 0")
  passive = src.index("self.CP.passive = not controller_available or self.CP.dashcamOnly")
  hook = src.index("set_mads_alternative_experience(self.CP, self.params)")
  write = src.index('self.params.put("CarParams", cp_bytes, block=True)')
  assert reset < passive < hook < write
