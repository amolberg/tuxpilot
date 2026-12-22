"""
Copyright (c) 2021-, rav4kumar, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: sunnypilot's test_relc.py on FakeParams, plus default-off, model-message and blocks() tests.
"""
import pytest

from openpilot.cereal import log
from openpilot.common.realtime import DT_MDL
from tuxpilot.sunnypilot.selfdrive.controls.lib.relc import (
  RoadEdgeLaneChangeController, EDGE_REACTION_TIME, EDGE_CLEAR_TIME, MIN_SPEED,
  VEHICLE_EDGE_MARGIN, EDGE_CLEARANCE,
)
from tuxpilot.tests.fake_params import FakeParams

LaneChangeDirection = log.LaneChangeDirection

V_HIGH = MIN_SPEED + 2.0
V_LOW = MIN_SPEED - 1.0


class MockEdge:
  def __init__(self, y_val):
    self.y = [y_val] * 33


def edges(left_y, right_y):
  return [MockEdge(left_y), MockEdge(right_y)]


CLOSE_EDGES = edges(-2.0, 1.5)
FAR_EDGES = edges(-10.0, 10.0)
LEFT_EDGE = ([0.0, 0.9], [0.0, 0.8, 0.8, 0.8])
CLEAR = ([0.9, 0.9], [0.8, 0.8, 0.8, 0.8])


@pytest.fixture
def relc():
  return RoadEdgeLaneChangeController(FakeParams({"RoadEdgeLaneChangeEnabled": True}))


def drive(controller, road_edge_stds, lane_line_probs, seconds, v_ego=V_HIGH, road_edges=CLOSE_EDGES):
  for _ in range(int(seconds / DT_MDL) + 1):
    controller.update(road_edge_stds, lane_line_probs, v_ego, road_edges)


def model_msg(road_edge_stds, lane_line_probs, left_y, right_y):
  m = log.ModelDataV2.new_message()
  m.roadEdgeStds = road_edge_stds
  m.laneLineProbs = lane_line_probs
  re = m.init("roadEdges", 2)
  for e, y in zip(re, (left_y, right_y), strict=True):
    e.y = [y] * 33
  return m


class TestDefaultOff:
  def test_registered_default_off(self):
    assert FakeParams().keys["RoadEdgeLaneChangeEnabled"] == ("PERSISTENT", "BOOL", "0")

  def test_default_never_detects(self):
    r = RoadEdgeLaneChangeController(FakeParams())
    drive(r, [0.0, 0.0], [0.0, 0.8, 0.8, 0.0], 5.0)
    assert not r.left_edge_detected and not r.right_edge_detected
    assert not r.blocks(LaneChangeDirection.left) and not r.blocks(LaneChangeDirection.right)


class TestRELC:
  @pytest.mark.parametrize("road_edge_stds, lane_line_probs, attr", [
    ([0.0, 0.9], [0.0, 0.8, 0.8, 0.8], "left_edge_detected"),
    ([0.9, 0.0], [0.8, 0.8, 0.8, 0.0], "right_edge_detected"),
  ])
  def test_edge_detection(self, relc, road_edge_stds, lane_line_probs, attr):
    drive(relc, road_edge_stds, lane_line_probs, EDGE_REACTION_TIME + 0.1)
    assert getattr(relc, attr)

  def test_edge_detection_requires_time(self, relc):
    drive(relc, *LEFT_EDGE, EDGE_REACTION_TIME - 0.05)
    assert not relc.left_edge_detected

  def test_both_edges_detected(self, relc):
    drive(relc, [0.0, 0.0], [0.0, 0.8, 0.8, 0.0], EDGE_REACTION_TIME + 0.1)
    assert relc.left_edge_detected
    assert relc.right_edge_detected

  def test_noise_doesnt_clear(self, relc):
    drive(relc, *LEFT_EDGE, EDGE_REACTION_TIME + 0.1)
    assert relc.left_edge_detected
    relc.update(*CLEAR, V_HIGH, CLOSE_EDGES)
    relc.update(*LEFT_EDGE, V_HIGH, CLOSE_EDGES)
    assert relc.left_edge_detected

  def test_clears_after_window(self, relc):
    drive(relc, *LEFT_EDGE, EDGE_REACTION_TIME + 0.1)
    assert relc.left_edge_detected
    drive(relc, *CLEAR, EDGE_CLEAR_TIME + 0.05)
    assert not relc.left_edge_detected
    assert relc.left_edge_timer == 0.0

  def test_low_speed_skips(self, relc):
    drive(relc, *LEFT_EDGE, EDGE_REACTION_TIME + 0.1, v_ego=V_LOW)
    assert not relc.left_edge_detected
    assert relc.left_edge_timer == 0.0

  def test_speed_drop_resets(self, relc):
    drive(relc, *LEFT_EDGE, EDGE_REACTION_TIME + 0.1)
    assert relc.left_edge_detected
    relc.update(*LEFT_EDGE, V_LOW, CLOSE_EDGES)
    assert not relc.left_edge_detected

  def test_param_off_resets(self, relc):
    drive(relc, *LEFT_EDGE, EDGE_REACTION_TIME + 0.1)
    assert relc.left_edge_detected
    relc.params.put_bool("RoadEdgeLaneChangeEnabled", False)
    relc.read_params()
    relc.update(*LEFT_EDGE, V_HIGH, CLOSE_EDGES)
    assert not relc.left_edge_detected
    assert not relc.right_edge_detected

  def test_lane_line_prevents_detection(self, relc):
    # the model sees a lane line on the far side: there is a lane, don't block
    drive(relc, [0.0, 0.9], [0.8, 0.8, 0.8, 0.8], EDGE_REACTION_TIME + 0.1)
    assert not relc.left_edge_detected

  def test_one_side_blocks_other_allows(self, relc):
    drive(relc, [0.9, 0.0], [0.8, 0.8, 0.8, 0.0], EDGE_REACTION_TIME + 0.1)
    assert relc.right_edge_detected
    assert not relc.left_edge_detected
    assert relc.blocks(LaneChangeDirection.right)
    assert not relc.blocks(LaneChangeDirection.left)
    assert not relc.blocks(LaneChangeDirection.none)

  def test_far_edge_no_block(self, relc):
    drive(relc, [0.0, 0.9], [0.05, 0.5, 0.5, 0.08], EDGE_REACTION_TIME + 0.1, road_edges=FAR_EDGES)
    assert not relc.left_edge_detected

  def test_close_edge_blocks(self, relc):
    drive(relc, [0.9, 0.0], [0.05, 0.8, 0.8, 0.05], EDGE_REACTION_TIME + 0.1, road_edges=edges(-8.0, 1.5))
    assert relc.right_edge_detected
    assert not relc.left_edge_detected

  def test_wide_road_no_lines_no_block(self, relc):
    drive(relc, [0.0, 0.0], [0.05, 0.4, 0.4, 0.05], EDGE_REACTION_TIME + 0.1, road_edges=edges(-8.0, 8.0))
    assert not relc.left_edge_detected
    assert not relc.right_edge_detected

  def test_narrow_road_both_block(self, relc):
    drive(relc, [0.0, 0.0], [0.02, 0.4, 0.4, 0.02], EDGE_REACTION_TIME + 0.1, road_edges=edges(-2.5, 2.5))
    assert relc.left_edge_detected
    assert relc.right_edge_detected

  def test_clearance_boundary(self, relc):
    boundary = VEHICLE_EDGE_MARGIN + EDGE_CLEARANCE  # 4.78m
    drive(relc, [0.0, 0.9], [0.05, 0.5, 0.5, 0.08], EDGE_REACTION_TIME + 0.1, road_edges=edges(-(boundary - 0.1), 10.0))
    assert relc.left_edge_detected
    relc.reset()
    drive(relc, [0.0, 0.9], [0.05, 0.5, 0.5, 0.08], EDGE_REACTION_TIME + 0.1, road_edges=edges(-(boundary + 0.1), 10.0))
    assert not relc.left_edge_detected


class TestModelMessage:
  def test_update_from_model(self, relc):
    msg = model_msg([0.0, 0.9], [0.0, 0.8, 0.8, 0.8], -2.0, 1.5)
    out = (False, False)
    for _ in range(int((EDGE_REACTION_TIME + 0.1) / DT_MDL) + 1):
      out = relc.update_from_model(msg, V_HIGH)
    assert out == (True, False)

  def test_empty_model_message_is_safe(self, relc):
    assert relc.update_from_model(log.ModelDataV2.new_message(), V_HIGH) == (False, False)

  def test_inline_param_reads_without_thread(self):
    p = FakeParams()
    r = RoadEdgeLaneChangeController(p)
    p.put_bool("RoadEdgeLaneChangeEnabled", True)
    drive(r, *LEFT_EDGE, EDGE_REACTION_TIME + 0.1)
    assert r.enabled and r.left_edge_detected
