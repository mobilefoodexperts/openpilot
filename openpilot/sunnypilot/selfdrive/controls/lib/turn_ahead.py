"""
Tells the driver where the route turns: "Left Turn Ahead". It only speaks. Nothing here steers, slows down or holds a lane change back, so it works
with Smarter turns off and with the driver steering.
"""
import math

import openpilot.cereal.messaging as messaging
from openpilot.sunnypilot.selfdrive.controls.lib.route_turn import AFTER_TURN, IN_CROSSING, NAV_TIMEOUT, NONE, LEFT, TURN_MODIFIERS, TURN_TYPES

AHEAD_TIME = 9.  # s before the turn, enough to slow down from 45 mph and signal
AHEAD_MIN, AHEAD_MAX = 100., 350.  # m
NEXT = 40.  # m, a bigger step up in the distance is the next maneuver


class TurnAhead:
  def __init__(self, sm=None):
    self.sm = sm
    self.last_t: float | None = None
    self.nav_t = -math.inf
    self.side = NONE
    self.distance = math.inf
    self.heard = math.inf  # the last distance navd gave
    self.saying = NONE
    self.done = False  # went through this turn

  def update(self, left_blinker: bool, right_blinker: bool, v_ego: float, t: float) -> None:
    if self.sm is None:
      self.sm = messaging.SubMaster(["navInstruction"])
    self.sm.update(0)
    self.step(left_blinker, right_blinker, v_ego, t, self.sm["navInstruction"] if self.sm.updated["navInstruction"] else None,
              self.sm.valid["navInstruction"])

  def step(self, left_blinker: bool, right_blinker: bool, v_ego: float, t: float, nav=None, valid: bool = True) -> None:
    traveled = v_ego * min(max(t - self.last_t, 0.), 0.5) if self.last_t is not None else 0.
    self.last_t = t
    self.distance -= traveled
    if nav is not None:
      side = TURN_MODIFIERS.get(nav.maneuverModifier, NONE) if valid and nav.maneuverType in TURN_TYPES else NONE
      if side != self.side or nav.maneuverDistance > self.distance + NEXT:
        self.done, self.saying, self.heard = False, NONE, math.inf
      if v_ego < 3. or abs(nav.maneuverDistance - self.heard) >= .5:  # navd repeats its last distance without a new position
        self.distance = self.heard = nav.maneuverDistance
      self.side, self.nav_t = side, t
    if t - self.nav_t > NAV_TIMEOUT:
      self.side = NONE
    self.done |= self.distance < IN_CROSSING
    ahead = min(max(AHEAD_TIME * v_ego, AHEAD_MIN), AHEAD_MAX)
    signaled = left_blinker != right_blinker and left_blinker == (self.side == LEFT)
    if self.side == NONE or self.done or signaled or self.distance < -AFTER_TURN:
      self.saying = NONE
    elif self.distance < ahead:
      self.saying = self.side  # and it stays, also when the car slows down and the window gets shorter
