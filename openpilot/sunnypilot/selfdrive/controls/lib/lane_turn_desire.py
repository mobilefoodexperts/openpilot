"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from collections import deque

from openpilot.cereal import custom

from openpilot.common.constants import CV
from openpilot.common.params import Params

TurnDirection = custom.ModelDataV2SP.TurnDirection

LANE_CHANGE_SPEED_MIN = 20 * CV.MPH_TO_MS

# The model is told once that a turn comes, and then every 5 s. In a slow corner it gives up before that: played over two right turns that
# stalled on Dec 28, 2026 (Model X, 2 to 5 mph), it asked for 40 to 85 deg of wheel, and for 120 to 165 when told again every second.
# In a normal turn that weakens it, and a car that starts off does not need it, so only while the car crawls and is not speeding up.
REMIND_FRAMES = 20  # 1 s
REMIND_SPEED = (0.5, 8 * CV.MPH_TO_MS)
REMIND_GAIN = 0.5  # m/s more than a second ago is speeding up


class LaneTurnController:
  def __init__(self, desire_helper):
    self.DH = desire_helper
    self.turn_direction = TurnDirection.none
    self.params = Params()
    self.lane_turn_value = float(self.params.get("LaneTurnValue", return_default=True)) * CV.MPH_TO_MS
    self.param_read_counter = 0
    self.enabled = self.params.get_bool("LaneTurnDesire")
    self.stronger = self.params.get_bool("TurnPlanFollow")
    self.speeds: deque[float] = deque(maxlen=REMIND_FRAMES + 1)

  def read_params(self):
    self.stronger = self.params.get_bool("TurnPlanFollow")
    self.enabled = self.params.get_bool("LaneTurnDesire")
    value = float(self.params.get("LaneTurnValue", return_default=True)) * CV.MPH_TO_MS
    self.lane_turn_value = min(float(LANE_CHANGE_SPEED_MIN), value)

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

  def remind(self, v_ego: float, frames: int) -> bool:
    """Whether to tell the model about the turn again, `frames` after the last time. Call it every frame."""
    self.speeds.append(v_ego)
    crawling = REMIND_SPEED[0] < v_ego < REMIND_SPEED[1] and v_ego - self.speeds[0] < REMIND_GAIN
    return self.stronger and crawling and frames >= REMIND_FRAMES

  def get_turn_direction(self):
    if not self.enabled:
      return TurnDirection.none
    return self.turn_direction
