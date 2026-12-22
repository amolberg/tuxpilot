"""
Copyright (c) 2021-, rav4kumar, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

TuxPilot: adapted from openpilot/sunnypilot/selfdrive/controls/lib/relc.py (license copy in
tuxpilot/sunnypilot/LICENSE.md). The detection logic is unchanged. Changes: injectable Params, optional background
param refresh (param_thread) to keep file reads out of the selfdrived/modeld loops, update_from_model() /
blocks() replace sunnypilot's ModelDataV2SP output (TuxPilot has no custom.capnp structs), and update() resets
instead of raising on an empty model message.
"""
import threading
import time

import numpy as np

from openpilot.cereal import log
from openpilot.common.constants import CV
from openpilot.common.realtime import DT_MDL

LaneChangeDirection = log.LaneChangeDirection

NEARSIDE_PROB = 0.2
EDGE_PROB = 0.35
EDGE_REACTION_TIME = 1.0
EDGE_CLEAR_TIME = 0.3
MIN_SPEED = 20 * CV.MPH_TO_MS
VEHICLE_EDGE_MARGIN = 1.08
EDGE_CLEARANCE = 3.7

PARAMS_UPDATE_PERIOD = 3  # seconds, for param_thread


class RoadEdgeLaneChangeController:
  def __init__(self, params=None, param_thread: bool = False):
    if params is None:
      from openpilot.common.params import Params
      params = Params()
    self.params = params
    self.param_thread = param_thread
    self.enabled = self.params.get_bool("RoadEdgeLaneChangeEnabled")
    self.param_read_counter = 0
    self.left_edge_detected = False
    self.right_edge_detected = False
    self.left_edge_timer = 0.0
    self.right_edge_timer = 0.0
    self.left_clear_timer = 0.0
    self.right_clear_timer = 0.0

    if param_thread:
      threading.Thread(target=self._param_loop, daemon=True, name="relc_params").start()

  def _param_loop(self) -> None:
    while True:
      time.sleep(PARAMS_UPDATE_PERIOD)
      try:
        self.read_params()
      except Exception:
        pass  # keep the last value

  def read_params(self) -> None:
    self.enabled = self.params.get_bool("RoadEdgeLaneChangeEnabled")

  def update_params(self) -> None:
    if self.param_thread:
      return
    if self.param_read_counter % 50 == 0:
      self.read_params()
    self.param_read_counter += 1

  def reset(self) -> None:
    self.left_edge_detected = False
    self.right_edge_detected = False
    self.left_edge_timer = 0.0
    self.right_edge_timer = 0.0
    self.left_clear_timer = 0.0
    self.right_clear_timer = 0.0

  def update(self, road_edge_stds, lane_line_probs, v_ego: float, road_edges=None) -> None:
    self.update_params()

    if not self.enabled or v_ego < MIN_SPEED or len(road_edge_stds) < 2 or len(lane_line_probs) < 4:
      self.reset()
      return

    left_edge_prob = np.clip(1.0 - road_edge_stds[0], 0.0, 1.0)
    right_edge_prob = np.clip(1.0 - road_edge_stds[1], 0.0, 1.0)
    left_lane_prob = lane_line_probs[0]
    right_lane_prob = lane_line_probs[3]

    if road_edges is not None and len(road_edges) == 2 and len(road_edges[0].y) > 0 and len(road_edges[1].y) > 0:
      left_clearance = abs(road_edges[0].y[0]) - VEHICLE_EDGE_MARGIN
      right_clearance = abs(road_edges[1].y[0]) - VEHICLE_EDGE_MARGIN
    else:
      left_clearance = 0.0
      right_clearance = 0.0

    left_cond = left_edge_prob > EDGE_PROB and left_lane_prob < NEARSIDE_PROB and left_clearance < EDGE_CLEARANCE
    right_cond = right_edge_prob > EDGE_PROB and right_lane_prob < NEARSIDE_PROB and right_clearance < EDGE_CLEARANCE

    if left_cond:
      self.left_edge_timer = min(self.left_edge_timer + DT_MDL, EDGE_REACTION_TIME + EDGE_CLEAR_TIME)
      self.left_clear_timer = 0.0
      if self.left_edge_timer > EDGE_REACTION_TIME:
        self.left_edge_detected = True
    else:
      self.left_clear_timer += DT_MDL
      if self.left_clear_timer > EDGE_CLEAR_TIME:
        self.left_edge_timer = 0.0
        self.left_edge_detected = False

    if right_cond:
      self.right_edge_timer = min(self.right_edge_timer + DT_MDL, EDGE_REACTION_TIME + EDGE_CLEAR_TIME)
      self.right_clear_timer = 0.0
      if self.right_edge_timer > EDGE_REACTION_TIME:
        self.right_edge_detected = True
    else:
      self.right_clear_timer += DT_MDL
      if self.right_clear_timer > EDGE_CLEAR_TIME:
        self.right_edge_timer = 0.0
        self.right_edge_detected = False

  def update_from_model(self, model_v2, v_ego: float) -> tuple[bool, bool]:
    """Call once per modelV2 frame. Returns (left_edge_detected, right_edge_detected)."""
    self.update(model_v2.roadEdgeStds, model_v2.laneLineProbs, v_ego, model_v2.roadEdges)
    return self.left_edge_detected, self.right_edge_detected

  def blocks(self, direction) -> bool:
    return bool((self.left_edge_detected and direction == LaneChangeDirection.left) or
                (self.right_edge_detected and direction == LaneChangeDirection.right))
