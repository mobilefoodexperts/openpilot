"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
from collections import deque

from openpilot.cereal import custom

from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL

TurnDirection = custom.ModelDataV2SP.TurnDirection

LANE_CHANGE_SPEED_MIN = 20 * CV.MPH_TO_MS
# The setting is the speed the car may hold and still turn: cruise set to 20 mph drives a little above and below 20
TURN_SPEED_MARGIN = 1 * CV.MPH_TO_MS

# The model is told once that a turn comes, and then every 5 s. In a slow corner it gives up before that: played over two right turns that
# stalled on Dec 28, 2026 (Model X, 2 to 5 mph), it asked for 40 to 85 deg of wheel, and for 120 to 165 when told again every second.
# In a normal turn that weakens it, and a car that starts off does not need it, so only while the car crawls and is not speeding up. And only
# in the corner: a car that rolls up to it with the blinker on may be waiting for a gap, and must not be told to go. Not on the way out either,
# there the model takes it for another turn.
REMIND_FRAMES = 20  # 1 s
REMIND_SPEED = (0.5, 8 * CV.MPH_TO_MS)
REMIND_GAIN = 0.5  # m/s more than a second ago is speeding up
IN_CORNER = math.radians(6.)  # turned toward the signalled side over about the last...
IN_CORNER_OVER = 8.  # m
WAY_OUT = math.radians(60.)  # turned since the turn began


class LaneTurnController:
  def __init__(self, desire_helper):
    self.DH = desire_helper
    self.turn_direction = TurnDirection.none
    self.params = Params()
    self.lane_turn_value = 0.
    self.param_read_counter = 0
    self.enabled = self.stronger = False
    self.read_params()
    self.speeds: deque[float] = deque(maxlen=REMIND_FRAMES + 1)
    self.lately = 0.  # rad turned toward the signalled side over about the last IN_CORNER_OVER
    self.turned = 0.  # and since the turn command came on
    self.side = TurnDirection.none

  def read_params(self):
    self.stronger = self.params.get_bool("TurnPlanFollow")
    self.enabled = self.params.get_bool("LaneTurnDesire")
    value = float(self.params.get("LaneTurnValue", return_default=True)) * CV.MPH_TO_MS
    self.lane_turn_value = min(float(LANE_CHANGE_SPEED_MIN), value) + TURN_SPEED_MARGIN

  def update_params(self) -> None:
    if self.param_read_counter % 50 == 0:
      self.read_params()
    self.param_read_counter += 1

  def update_lane_turn(self, blindspot_left: bool, blindspot_right: bool, left_blinker: bool, right_blinker: bool, v_ego: float) -> None:
    if left_blinker and not right_blinker and v_ego < self.lane_turn_value and not blindspot_left:
      self.turn_direction = TurnDirection.turnLeft
    elif right_blinker and not left_blinker and v_ego < self.lane_turn_value and not blindspot_right:
      self.turn_direction = TurnDirection.turnRight
    else:
      self.turn_direction = TurnDirection.none

  def remind(self, v_ego: float, frames: int, curvature: float | None) -> bool:
    """Whether to tell the model about the turn again, `frames` after the last time. Call it every frame.
    curvature: what the car drives now, positive to the right, None if not known."""
    self.speeds.append(v_ego)
    side = self.get_turn_direction()
    if side != self.side:
      self.side, self.lately, self.turned = side, 0., 0.
    if side == TurnDirection.none or curvature is None:
      return False
    gone = max(v_ego, 0.) * DT_MDL
    step = gone * (curvature if side == TurnDirection.turnRight else -curvature)
    self.lately += step - self.lately * min(gone / IN_CORNER_OVER, 1.)
    self.turned += step
    in_corner = self.lately > IN_CORNER and self.turned < WAY_OUT
    crawling = REMIND_SPEED[0] < v_ego < REMIND_SPEED[1] and v_ego - self.speeds[0] < REMIND_GAIN
    return self.stronger and in_corner and crawling and frames >= REMIND_FRAMES

  def get_turn_direction(self):
    if not self.enabled:
      return TurnDirection.none
    return self.turn_direction

  @property
  def lane_change_speed_min(self) -> float:
    """At a speed where the blinker asks for a turn, it never starts a lane change."""
    return max(LANE_CHANGE_SPEED_MIN, self.lane_turn_value) if self.enabled else LANE_CHANGE_SPEED_MIN
