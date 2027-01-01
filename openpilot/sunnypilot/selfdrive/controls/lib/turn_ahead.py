"""
Tells the driver where the route turns: "Left Turn Ahead". It only speaks. Nothing here steers, slows down or holds a lane change back, so it works
with Smarter turns off and with the driver steering.
"""
import math

import openpilot.cereal.messaging as messaging
from openpilot.sunnypilot.selfdrive.controls.lib.route_turn import AFTER_TURN, IN_CROSSING, NAV_TIMEOUT, NONE, LEFT, RIGHT, TURN_MODIFIERS, TURN_TYPES

AHEAD_TIME = 9.  # s before the turn, enough to slow down from 45 mph and signal
AHEAD_MIN, AHEAD_MAX = 100., 350.  # m
NEXT = 40.  # m, a bigger step up in the distance is the next maneuver

# The blinker that goes off shortly before the corner: in 10 of 104 turns on our own drives, 10 to 70 m before. The car takes that for a change of
# mind, as it must, and drives on straight. So it says that
OFF_SPEED = 9.  # m/s, faster it was for a lane change
OFF_ON_FOR = 1.5  # s it had been on
OFF_NEAR, OFF_FAR = 8., 50.  # m to the street on that side
OFF_WHEEL = 0.02  # 1/m, the car turns already
OFF_SAY = 4.  # s


class BlinkerOff:
  """Words only: "Blinker Off, No Turn". Changes nothing."""
  def __init__(self):
    self.side = NONE
    self.since = 0.
    self.until = -math.inf

  @property
  def saying(self) -> bool:
    return self.until > -math.inf

  def step(self, left_blinker: bool, right_blinker: bool, v_ego: float, t: float, streets: dict, curvature: float, active: bool) -> None:
    side = NONE if left_blinker == right_blinker else LEFT if left_blinker else RIGHT
    if side != self.side:
      if side == NONE and not (left_blinker and right_blinker) and active and v_ego < OFF_SPEED and t - self.since >= OFF_ON_FOR and \
         abs(curvature) < OFF_WHEEL and any(OFF_NEAR <= d <= OFF_FAR for d in streets.get(self.side, ())):
        self.until = t + OFF_SAY
      else:
        self.until = -math.inf
      self.side, self.since = side, t
    if t > self.until or not active or abs(curvature) > OFF_WHEEL or (left_blinker and right_blinker):
      self.until = -math.inf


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
