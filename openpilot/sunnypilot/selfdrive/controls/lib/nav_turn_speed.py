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
from openpilot.sunnypilot.selfdrive.controls.lib.lane_turn_gain import TurnDirection, turn_sign
from openpilot.sunnypilot.selfdrive.controls.lib.nav_desire import LATE_JERK, LATE_MAX_DECEL, NAV_TURN_DECEL, NAV_TURN_JERK, NAV_TURN_MAX_DECEL, NAV_TURN_SPEED

EventNameSP = custom.OnroadEventSP.EventName

NAV_TURN_LIMIT_MAX_AGE = 0.5  # s; modeld publishes the route turn's speed limit with every model frame
NAV_TURN_ALERT_DECEL = 0.3  # m/s^2 of slowing that counts as the slowdown taking over, and of speeding up as it letting go
NAV_TURN_ALERT_MARGIN = 0.5  # m/s above turn speed
NAV_TURN_ALERT_RESET = 5.  # s the limit lets go of the car, or is off, before the next slowdown alerts again

# The turn speeds are fixed numbers (15 mph far side, 12 near side), but a corner can be tighter than they allow. On a Model X at
# street corners (Dec 28, 2026) three of four were 29-31 ft of radius, left turns too: openpilot's 3 m/s^2 cap allows about 12 mph
# there, and at 15 the car would run wide. So once the turn command is out, which is close to the turn, the tightest point the
# driving model plans toward the signaled side lowers the speed further, never below NAV_TURN_SPEED (10 mph).
CORNER_LAT_ACCEL = 2.5  # m/s^2, the hardest that car cornered in those turns: 10.5 mph at 29 ft, 13.9 at 51 ft
CORNER_HORIZON = 4.  # s of the model's plan
CORNER_TAU = 0.3  # s, low-pass: the plan jumps from frame to frame
# A signal close to a tight corner leaves less room than the gentle slowdown needs: from 20 mph and 66 ft it would reach a 29 ft
# corner at 15 mph. So it brakes as hard as the distance to the planned corner asks for, up to this.
CORNER_OVER = 0.02  # 1/m (50 m of radius)
CORNER_START = 0.7  # the corner starts where the plan bends this much of its tightest
CORNER_RESPONSE = 0.4  # s the car takes to follow
CORNER_MIN_ROOM = 3.  # m; in the corner itself a fraction of a mph too much must not brake hard

# A driver who signals late for a route turn: this far above the slowdown's profile it brakes harder than NAV_TURN_MAX_DECEL, up to
# LATE_MAX_DECEL, or the car would still be too fast for the turn command and drive on straight.
LATE_EXCESS_BP = [2.5, 4.5]  # m/s


def planned_corner(model, sign: float) -> tuple[float, float]:
  """(The tightest curvature (1/m) the model plans toward the side of sign (+ right), m to where that corner starts), 0 without."""
  t, yaw_rate, v = (np.array(x, dtype=float) for x in (model.orientationRate.t, model.orientationRate.z, model.velocity.x))
  if sign == 0. or len(t) < 2 or not len(t) == len(yaw_rate) == len(v) or not np.all(np.isfinite([t, yaw_rate, v])):
    return 0., 0.
  k = (sign * yaw_rate / np.maximum(v, 1.))[t <= CORNER_HORIZON]
  if not len(k) or np.max(k) <= 0.:
    return 0., 0.
  start = int(np.argmax(k >= CORNER_START * np.max(k)))
  return float(np.max(k)), float(np.sum((v[1:start + 1] + v[:start]) / 2. * np.diff(t[:start + 1])))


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
    self.corner_side = 0.  # its side (+ right), kept until the limit ends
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

  def update_corner(self, sm, limit: float, turn_speed: float, v_ego: float) -> tuple[float, float, float]:
    """(turn_speed, or less where the corner the model plans is too tight for it, m/s the car may still have here to slow gently to
    that, m/s^2 of braking it takes to be that slow there)."""
    k = distance = 0.
    if limit <= 0.:
      self.corner = self.corner_side = 0.
    elif sm.seen.get('modelV2', False):
      # The turn command also pauses with the turn still ahead (something beside the car) and ends at a route turn's maneuver point,
      # in the middle of the corner. The corner stays the same one, so its side is kept: its plan opens up by itself after it.
      model_sp = sm['modelDataV2SP']
      self.corner_side = turn_sign(model_sp.laneTurnDirection) or turn_sign(model_sp.turnHeld) or self.corner_side
      k, distance = planned_corner(sm['modelV2'], self.corner_side)
      if model_sp.laneTurnDirection == TurnDirection.none and model_sp.turnHeld == TurnDirection.none and k < CORNER_OVER:
        self.corner_side = 0.  # it is over: a later bend is not this turn, even while the next turn's limit is already there
    if limit > 0.:
      self.corner += DT_MDL / (CORNER_TAU + DT_MDL) * (k - self.corner)
    speed = min(turn_speed, max(math.sqrt(CORNER_LAT_ACCEL / max(self.corner, 1e-4)), NAV_TURN_SPEED))
    room = max(distance - v_ego * CORNER_RESPONSE, 0.)
    allowed = math.sqrt(speed ** 2 + 2. * NAV_TURN_DECEL * distance)
    if k <= 0. or v_ego <= speed or speed > turn_speed - 1e-3:  # no corner tighter than the turn speed: the gentle profile does it
      return speed, allowed, 0.
    return speed, allowed, min((v_ego ** 2 - speed ** 2) / (2. * max(room, CORNER_MIN_ROOM)), LATE_MAX_DECEL)

  def update(self, sm, long_enabled: bool, long_override: bool, v_ego: float, a_prev: float, events_sp) -> None:
    limit = self.published_limit(sm)
    turn_speed = (float(sm['modelDataV2SP'].navTurnSpeedFinal) if limit > 0. else 0.) or NAV_TURN_SPEED
    corner_speed, corner_allowed, corner_decel = self.update_corner(sm, limit, turn_speed, v_ego)
    slowing = limit > turn_speed + 1e-3 or corner_speed + 1e-3 < corner_allowed < limit  # the limit is still coming down
    if corner_speed < turn_speed:
      limit = min(limit, corner_allowed)
      turn_speed = corner_speed
    engaged = self.CP.openpilotLongitudinalControl and long_enabled and not long_override
    self.v_target = limit if engaged and limit > 0. else V_CRUISE_UNSET
    self.active = self.v_target < V_CRUISE_UNSET
    a_desired = ACCEL_MAX  # without a limit
    if self.active:
      # follow the profile: its own deceleration plus a correction toward it. Only more braking is jerk limited, from the
      # planner's last output, so harder braking the planner had for something else never lingers here.
      profile_decel = NAV_TURN_DECEL if slowing else 0.
      max_decel = float(np.interp(v_ego - self.v_target, LATE_EXCESS_BP, [NAV_TURN_MAX_DECEL, LATE_MAX_DECEL]))
      a_desired = float(np.clip(self.v_target - v_ego - profile_decel, -max_decel, ACCEL_MAX))
      jerk = NAV_TURN_JERK if max_decel <= NAV_TURN_MAX_DECEL else LATE_JERK
      if corner_decel > max(-a_desired, NAV_TURN_DECEL):
        a_desired, jerk = -corner_decel, LATE_JERK
      self.a_target = max(a_desired, a_prev - jerk * DT_MDL)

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
