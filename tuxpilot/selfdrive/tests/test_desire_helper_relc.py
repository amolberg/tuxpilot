"""TuxPilot M7 #8: the RELC block in the upstream DesireHelper behaves like the blindspot block."""
from opendbc.car.structs import car

from openpilot.cereal import log
from openpilot.common.constants import CV
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper

LaneChangeState = log.LaneChangeState
LaneChangeDirection = log.LaneChangeDirection

V = 25 * CV.MPH_TO_MS


def cs(left=False, right=False, torque=0.0, v_ego=V):
  c = car.CarState.new_message()
  c.vEgo = v_ego
  c.leftBlinker = left
  c.rightBlinker = right
  c.steeringPressed = torque != 0.0
  c.steeringTorque = torque
  return c


def run(dh, frames, carstate, **edges):
  for _ in range(frames):
    dh.update(carstate, True, 0.0, **edges)


def start_left(dh, **edges):
  dh.update(cs(), True, 0.0, **edges)               # blinker off first (rising edge needed)
  dh.update(cs(left=True), True, 0.0, **edges)
  assert dh.lane_change_state == LaneChangeState.preLaneChange
  assert dh.lane_change_direction == LaneChangeDirection.left
  run(dh, 5, cs(left=True, torque=1.0), **edges)  # driver nudges left (positive torque = left)


def start_right(dh, **edges):
  dh.update(cs(), True, 0.0, **edges)
  dh.update(cs(right=True), True, 0.0, **edges)
  run(dh, 5, cs(right=True, torque=-1.0), **edges)


def test_default_is_stock():
  dh = DesireHelper()
  start_left(dh)
  assert dh.lane_change_state == LaneChangeState.laneChangeStarting
  assert dh.desire == log.Desire.laneChangeLeft


def test_edge_toward_lane_change_side_blocks():
  dh = DesireHelper()
  start_left(dh, left_edge_detected=True)
  assert dh.lane_change_state == LaneChangeState.preLaneChange
  assert dh.desire == log.Desire.none
  dh = DesireHelper()
  start_right(dh, right_edge_detected=True)
  assert dh.lane_change_state == LaneChangeState.preLaneChange


def test_edge_on_other_side_does_not_block():
  dh = DesireHelper()
  start_left(dh, right_edge_detected=True)
  assert dh.lane_change_state == LaneChangeState.laneChangeStarting
  dh = DesireHelper()
  start_right(dh, left_edge_detected=True)
  assert dh.lane_change_state == LaneChangeState.laneChangeStarting


def test_stays_in_pre_lane_change_while_blocked_then_proceeds():
  dh = DesireHelper()
  start_left(dh, left_edge_detected=True)
  run(dh, 40, cs(left=True, torque=1.0), left_edge_detected=True)
  assert dh.lane_change_state == LaneChangeState.preLaneChange
  # the edge clears (the model now sees a lane) while the driver keeps nudging: the change starts, as for BSM
  run(dh, 1, cs(left=True, torque=1.0), left_edge_detected=False)
  assert dh.lane_change_state == LaneChangeState.laneChangeStarting


def test_blinker_off_cancels():
  dh = DesireHelper()
  start_left(dh, left_edge_detected=True)
  dh.update(cs(), True, 0.0, left_edge_detected=True)
  assert dh.lane_change_state == LaneChangeState.off


def test_modeld_hook():
  from pathlib import Path
  src = (Path(__file__).resolve().parents[3] / "openpilot/selfdrive/modeld/modeld.py").read_text().splitlines()
  i = next(i for i, line in enumerate(src) if "RELC.update_from_model(modelv2_send.modelV2, v_ego)" in line)
  assert src[i + 1].strip() == "DH.update(sm['carState'], sm['carControl'].latActive, lane_change_prob, left_edge, right_edge)"
  assert any("RELC = RoadEdgeLaneChangeController(param_thread=True)" in line for line in src)
