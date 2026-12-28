"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
import time

import numpy as np

from opendbc.car.interfaces import ACCEL_MAX
from openpilot.cereal import custom
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.car.cruise import V_CRUISE_UNSET
from openpilot.sunnypilot.selfdrive.controls.lib.lane_turn_gain import turn_sign
from openpilot.sunnypilot.selfdrive.controls.lib.nav_desire import NAV_TURN_DECEL, NAV_TURN_JERK, NAV_TURN_MAX_DECEL, NAV_TURN_SPEED

EventNameSP = custom.OnroadEventSP.EventName

NAV_TURN_LIMIT_MAX_AGE = 0.5  # s; modeld publishes the route turn's speed limit with every model frame
NAV_TURN_ALERT_DECEL = 0.3  # m/s^2 of slowing that counts as the slowdown taking over, and of speeding up as it letting go
NAV_TURN_ALERT_MARGIN = 0.5  # m/s above turn speed
NAV_TURN_ALERT_RESET = 5.  # s the limit lets go of the car, or is off, before the next slowdown alerts again

# The turn speeds are fixed numbers (15 mph far side, 12 near side), but a corner can be tighter than they allow. On a Model X at
# street corners (Dec 28, 2026) three of four were 29-31 ft of radius, left turns too: openpilot's 3 m/s^2 cap allows about 12 mph
# there, and at 15 the car would run wide. So once the car is about down to turn speed and the turn command is out, the tightest
# point the driving model plans toward the signaled side lowers the speed further, never below NAV_TURN_SPEED (10 mph).
CORNER_LAT_ACCEL = 2.5  # m/s^2, the hardest that car cornered in those turns: 10.5 mph at 29 ft, 13.9 at 51 ft
CORNER_HORIZON = 4.  # s of the model's plan
CORNER_TAU = 0.3  # s, low-pass: the plan jumps from frame to frame
CORNER_LIMIT_MARGIN = 0.5  # m/s above turn speed; farther from the turn a bend in the road is not the corner


def planned_corner(model, sign: float) -> float:
  """The tightest curvature (1/m) the model plans toward the side of sign (+ right), 0 without a usable plan."""
  t, yaw_rate, v = (np.array(x, dtype=float) for x in (model.orientationRate.t, model.orientationRate.z, model.velocity.x))
  if sign == 0. or len(t) < 2 or not len(t) == len(yaw_rate) == len(v):
    return 0.
  k = (sign * yaw_rate / np.maximum(v, 1.))[t <= CORNER_HORIZON]
  return max(float(np.max(k)), 0.) if len(k) and np.all(np.isfinite(k)) else 0.


class NavTurnSpeedController:
  """Slows for the route's turn while openpilot controls the speed, following the speed limit modeld's NavDesireController
  publishes, so the slowdown and the turn desire share one state: which turns it slows for, and what calls them off.
  An acceleration candidate that may slow harder than the gentle cruise limit, within a jerk limit, whatever the set
  speed, and an alert when it starts slowing the car, once per approach (once the car has moved into a turn lane, when it
  starts while the car moves over)."""

  def __init__(self, CP):
    self.CP = CP
    self.v_target = V_CRUISE_UNSET
    self.a_target = 0.
    self.active = False  # a route turn limits the speed
    self.alerted = False
    self.corner = 0.  # 1/m, the planned corner, low-passed
    self.free_time = math.inf  # s the limit has let the car speed up, or been off

  @staticmethod
  def published_limit(sm) -> float:
    # a plain dict of messages, as upstream's maneuver tests pass, has no receipt times and no route: no route turn
    seen, recv_time = getattr(sm, 'seen', None), getattr(sm, 'recv_time', None)
    if (seen is None or recv_time is None or not seen.get('modelDataV2SP', False)
        or not 0. <= time.monotonic() - recv_time.get('modelDataV2SP', -math.inf) <= NAV_TURN_LIMIT_MAX_AGE):
      return 0.
    limit = float(sm['modelDataV2SP'].navTurnSpeed)
    return limit if math.isfinite(limit) and limit > 0. else 0.

  def corner_speed(self, sm, limit: float, turn_speed: float) -> float:
    """turn_speed, or less where the corner the model plans is too tight for it."""
    k = 0.
    if 0. < limit <= turn_speed + CORNER_LIMIT_MARGIN and sm.seen.get('modelV2', False):
      k = planned_corner(sm['modelV2'], turn_sign(sm['modelDataV2SP'].laneTurnDirection))
    self.corner += DT_MDL / (CORNER_TAU + DT_MDL) * (k - self.corner)
    if limit <= 0.:
      self.corner = 0.
    return min(turn_speed, max(math.sqrt(CORNER_LAT_ACCEL / max(self.corner, 1e-4)), NAV_TURN_SPEED))

  def update(self, sm, long_enabled: bool, long_override: bool, v_ego: float, a_prev: float, events_sp) -> None:
    limit = self.published_limit(sm)
    turn_speed = (float(sm['modelDataV2SP'].navTurnSpeedFinal) if limit > 0. else 0.) or NAV_TURN_SPEED
    corner_speed = self.corner_speed(sm, limit, turn_speed)
    if corner_speed < turn_speed:
      limit = min(limit, corner_speed)
      turn_speed = corner_speed
    engaged = self.CP.openpilotLongitudinalControl and long_enabled and not long_override
    self.v_target = limit if engaged and limit > 0. else V_CRUISE_UNSET
    self.active = self.v_target < V_CRUISE_UNSET
    a_desired = ACCEL_MAX  # without a limit
    if self.active:
      # follow the profile: its own deceleration plus a correction toward it. Only more braking is jerk limited, from the
      # planner's last output, so harder braking the planner had for something else never lingers here.
      profile_decel = NAV_TURN_DECEL if self.v_target > turn_speed + 1e-3 else 0.
      a_desired = float(np.clip(self.v_target - v_ego - profile_decel, -NAV_TURN_MAX_DECEL, ACCEL_MAX))
      self.a_target = max(a_desired, a_prev - NAV_TURN_JERK * DT_MDL)

    # one alert per approach: it re-arms once the limit has let go of the car for a while, as between two turns, where the
    # next turn's limit is far above the car's speed; holding turn speed through a turn keeps it. While the car moves into a
    # turn lane by itself, Moving to Turn Lane shows and selfdrived drops this one, so it waits for the move to end rather
    # than being spent unseen.
    self.free_time = self.free_time + DT_MDL if a_desired > NAV_TURN_ALERT_DECEL else 0.
    self.alerted &= self.free_time < NAV_TURN_ALERT_RESET
    moving_over = limit > 0. and bool(sm['modelDataV2SP'].navTurnLane)
    if not self.alerted and a_desired < -NAV_TURN_ALERT_DECEL and v_ego > turn_speed + NAV_TURN_ALERT_MARGIN and not moving_over:
      events_sp.add(EventNameSP.navTurnSlowing)
      self.alerted = True
