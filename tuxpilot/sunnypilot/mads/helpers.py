"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: hand-adapted from sunnypilot openpilot/sunnypilot/mads/helpers.py at fa0c401a (proposal 0001 section 6.1).
No CarParamsSP and no param writes: MADS is offered for the MG4 (MG CAN FD) only, and the MG4 is a "limited brand"
like sunnypilot's Rivian (no main switch, no LKAS button), so unified engagement and "disengage on brake" are forced
by reading, not by rewriting the params.
"""
from opendbc.car import structs
from opendbc.car.mg.values import MgFlags
from opendbc.safety import ALTERNATIVE_EXPERIENCE


class MadsSteeringModeOnBrake:
  REMAIN_ACTIVE = 0
  PAUSE = 1
  DISENGAGE = 2


def mads_supported(CP: structs.CarParams) -> bool:
  # TuxPilot v1: the MG4 only, and never a passive (dashcam) config
  return CP.brand == "mg" and bool(CP.flags & MgFlags.CANFD) and not CP.passive


def get_mads_limited_brands(CP: structs.CarParams) -> bool:
  # sunnypilot: brands without consistent main/LKAS states only support UEM + disengage on brake (Rivian, most Tesla).
  # TuxPilot v1: the MG4 is one of them (proposal 0001 section 4)
  return CP.brand == "mg"


def read_steering_mode_param(CP: structs.CarParams, params) -> int:
  if get_mads_limited_brands(CP):
    return MadsSteeringModeOnBrake.DISENGAGE

  return params.get("MadsSteeringMode", return_default=True)


def read_unified_engagement_mode(CP: structs.CarParams, params) -> bool:
  if get_mads_limited_brands(CP):
    return True

  return params.get_bool("MadsUnifiedEngagementMode")


def set_alternative_experience(CP: structs.CarParams, params) -> None:
  # called by card after fingerprinting, after CP.passive is known
  if not (mads_supported(CP) and params.get_bool("Mads")):
    return

  CP.alternativeExperience |= ALTERNATIVE_EXPERIENCE.ENABLE_MADS

  steering_mode = read_steering_mode_param(CP, params)
  if steering_mode == MadsSteeringModeOnBrake.DISENGAGE:
    CP.alternativeExperience |= ALTERNATIVE_EXPERIENCE.MADS_DISENGAGE_LATERAL_ON_BRAKE
  elif steering_mode == MadsSteeringModeOnBrake.PAUSE:
    CP.alternativeExperience |= ALTERNATIVE_EXPERIENCE.MADS_PAUSE_LATERAL_ON_BRAKE


def mads_enabled_in_car_params(CP) -> bool:
  """selfdrived's view: MADS is on for this drive exactly when card gave the panda the MADS bit"""
  return mads_supported(CP) and bool(CP.alternativeExperience & ALTERNATIVE_EXPERIENCE.ENABLE_MADS)


def steering_mode_from_car_params(CP) -> int:
  """the brake mode the panda was given, so openpilot and the panda always agree"""
  if CP.alternativeExperience & ALTERNATIVE_EXPERIENCE.MADS_DISENGAGE_LATERAL_ON_BRAKE:
    return MadsSteeringModeOnBrake.DISENGAGE
  if CP.alternativeExperience & ALTERNATIVE_EXPERIENCE.MADS_PAUSE_LATERAL_ON_BRAKE:
    return MadsSteeringModeOnBrake.PAUSE
  return MadsSteeringModeOnBrake.REMAIN_ACTIVE
