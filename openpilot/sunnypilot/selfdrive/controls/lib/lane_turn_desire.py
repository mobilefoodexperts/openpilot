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
STOPPED = 0.3  # m/s
WAY_OUT = math.radians(60.)  # turned since the turn began
# From here on the usual 5 s repeat stops too. The model reads a late one as another turn: on Dec 28, 2026 it came 109 deg into a left turn, and
# 5 s later, blinker off, the car steered 100 deg of wheel to the left again until the driver pulled it back
WELL_IN = math.radians(30.)
# And not while the car is turning in. In three right turns on Dec 28, 2026 the repeat came 18 to 20 deg into the corner, and the model still had
# it 2 s after the corner: it steered on toward the right curb. Played over the same video without that repeat, it does not. Counted over the last
# few meters (IN_CORNER), so that creeping along a bend to the light does not use it up, and a car that stopped in the corner is told again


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
    self.lately = 0.  # rad turned toward the signalled side over about the last IN_CORNER_OVER
    self.turned = 0.  # and since the turn command came on
    self.side = TurnDirection.none
    self.blinker = TurnDirection.none
    self.comes_back = False  # the command, in the middle of the turn
    self.told = False  # the model was told with this blinker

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
    self.blinker = TurnDirection.none if left_blinker == right_blinker else TurnDirection.turnLeft if left_blinker else TurnDirection.turnRight
    if left_blinker and not right_blinker and v_ego < self.lane_turn_value and not blindspot_left:
      self.turn_direction = TurnDirection.turnLeft
    elif right_blinker and not left_blinker and v_ego < self.lane_turn_value and not blindspot_right:
      self.turn_direction = TurnDirection.turnRight
    else:
      self.turn_direction = TurnDirection.none

  @property
  def well_in_the_turn(self) -> bool:
    """Also without Stronger turns: this one is a fault, not a matter of taste."""
    return self.turned > WELL_IN or self.lately > IN_CORNER

  def remind(self, v_ego: float, frames: int, curvature: float | None) -> bool:
    """Whether to tell the model about the turn again, `frames` after the last time. Call it every frame.
    curvature: what the car drives now, positive to the right, None if not known."""
    self.speeds.append(v_ego)
    side = self.get_turn_direction()
    # the command also drops out for a car in the blind spot or over 20 mph. As long as the same blinker is on it is the same turn
    if self.blinker != self.side:
      self.side, self.lately, self.turned = self.blinker, 0., 0.
      self.told = False
    if v_ego < STOPPED:
      self.lately = 0.  # it waits: it has to turn again first
    self.comes_back = self.told and side != TurnDirection.none and self.well_in_the_turn
    self.told |= side != TurnDirection.none
    if self.side == TurnDirection.none or curvature is None:
      return False
    gone = max(v_ego, 0.) * DT_MDL
    step = gone * (curvature if self.side == TurnDirection.turnRight else -curvature)
    self.lately += step - self.lately * min(gone / IN_CORNER_OVER, 1.)
    self.turned += step
    in_corner = self.lately > IN_CORNER and self.turned < WAY_OUT
    crawling = REMIND_SPEED[0] < v_ego < REMIND_SPEED[1] and v_ego - self.speeds[0] < REMIND_GAIN
    return self.stronger and side != TurnDirection.none and in_corner and crawling and frames >= REMIND_FRAMES

  def get_turn_direction(self):
    if not self.enabled:
      return TurnDirection.none
    return self.turn_direction
