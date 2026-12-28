"""
Uses the navigation route to tell a turn from a lane change.

Above 20 mph the blinker starts a lane change, and with no nudge set it starts at once. A driver who signals for a corner at 25 mph then gets a
car that moves into the next lane, to the left toward oncoming traffic. When the route turns to the side of the blinker just ahead,
  - the lane change does not start (modeld), and
  - the car slows down for the blinker to count as a turn, below LaneTurnValue (plannerd).
On our own drives the blinker came only 20 to 80 m before the corner, too late to slow down from 29 mph without braking hard. So the car already
eases down to APPROACH_SPEED before a turn on the route. It never turns without the blinker, and the gas pedal drops the slowing for that turn.
"""
import math

import openpilot.cereal.messaging as messaging
from openpilot.cereal import custom
from openpilot.common.constants import CV
from openpilot.common.params import Params

TurnDirection = custom.ModelDataV2SP.TurnDirection

# ramps, forks and merges are left out: there the blinker really is for a lane change. Slight turns and roundabouts are not turned with it either
TURN_TYPES = ("turn", "end of road", "continue", "new name")
TURN_MODIFIERS = {"left": TurnDirection.turnLeft, "sharp left": TurnDirection.turnLeft,
                  "right": TurnDirection.turnRight, "sharp right": TurnDirection.turnRight}

WINDOW_MIN = 120.  # m, a blinker this close to the turn is for the turn, a sooner one for the turn lane
WINDOW_TIME = 8.  # s, the same at higher speeds
TURN_SPEED = 15 * CV.MPH_TO_MS
TURN_SPEED_MARGIN = 3 * CV.MPH_TO_MS  # below LaneTurnValue, so the blinker counts as a turn before the corner
DECEL = 1.2  # m/s^2
DECEL_MAX = 2.0  # m/s^2, for a late blinker
APPROACH_SPEED = 22 * CV.MPH_TO_MS  # before the blinker is on
APPROACH_DECEL = 0.9  # m/s^2
APPROACH_DECEL_MAX = 1.2  # m/s^2
BEFORE_TURN = 28.  # m, be slow this long before the middle of the crossing: the position can be a second old
IN_CROSSING = 25.  # m
AFTER_TURN = 25.  # m past it, by then the car is through
NAV_TIMEOUT = 3.  # s
JUMP = 40.  # m, a bigger step in the distance is another maneuver, not noise


class RouteTurn:
  def __init__(self, sm=None):
    self.params = Params()
    self.sm = sm
    self.enabled = False
    self.frame = 0
    self.last_t = None
    self.nav_t = -math.inf
    self.nav_direction = TurnDirection.none
    self.nav_distance = math.inf
    self.direction = TurnDirection.none  # the turn the blinker is on for
    self.distance = math.inf
    self.turn_speed = TURN_SPEED
    self.declined = False  # the driver pressed the gas before this turn

  def read_params(self) -> None:
    # never both: NavTurnDesire (nav_desire.py) makes the same turns its own way
    self.enabled = self.params.get_bool("RouteTurns") and not self.params.get_bool("NavTurnDesire")
    value = float(self.params.get("LaneTurnValue", return_default=True)) * CV.MPH_TO_MS
    self.turn_speed = max(min(TURN_SPEED, value - TURN_SPEED_MARGIN), 5 * CV.MPH_TO_MS)

  def update(self, left_blinker: bool, right_blinker: bool, v_ego: float, t: float, gas: bool = False) -> None:
    if self.frame % 20 == 0:
      self.read_params()
    self.frame += 1
    if not self.enabled:
      self.last_t = None
      self.nav_t = -math.inf
      self.nav_direction = TurnDirection.none
      self._release()
      return
    if self.sm is None:
      self.sm = messaging.SubMaster(["navInstruction"])
    self.sm.update(0)
    nav = self.sm["navInstruction"] if self.sm.updated["navInstruction"] else None
    self.step(left_blinker, right_blinker, v_ego, t, nav, self.sm.valid["navInstruction"], gas)

  def step(self, left_blinker: bool, right_blinker: bool, v_ego: float, t: float, nav=None, nav_valid: bool = True,
           gas: bool = False) -> None:
    traveled = v_ego * min(max(t - self.last_t, 0.), 0.5) if self.last_t is not None else 0.
    self.last_t = t
    self.nav_distance -= traveled
    self.distance -= traveled

    if nav is not None:
      self.nav_t = t if nav_valid else -math.inf
      turn = nav.maneuverType in TURN_TYPES
      direction = TURN_MODIFIERS.get(nav.maneuverModifier, TurnDirection.none) if turn else TurnDirection.none
      if direction != self.nav_direction or abs(nav.maneuverDistance - self.nav_distance) > JUMP:
        self.declined = False
      self.nav_direction = direction
      self.nav_distance = nav.maneuverDistance
    fresh = t - self.nav_t < NAV_TIMEOUT
    if not fresh:
      self.nav_direction = TurnDirection.none

    blinker = TurnDirection.none
    if left_blinker != right_blinker:
      blinker = TurnDirection.turnLeft if left_blinker else TurnDirection.turnRight

    if self.direction != TurnDirection.none:
      same = fresh and self.nav_direction == self.direction and abs(self.nav_distance - self.distance) < JUMP
      if same:
        self.distance = self.nav_distance
      # in the crossing the route already shows the next maneuver, or is being made again: finish on the distance driven
      gone = not same and self.distance > IN_CROSSING
      if blinker != self.direction or self.distance < -AFTER_TURN or gone:
        self._release()

    if self.direction == TurnDirection.none and fresh and blinker != TurnDirection.none and blinker == self.nav_direction and \
       -AFTER_TURN < self.nav_distance < max(WINDOW_MIN, WINDOW_TIME * v_ego):
      self.direction = self.nav_direction
      self.distance = self.nav_distance

    if gas and not self.active and self.approach_speed() < v_ego + 2.:
      self.declined = True

  def _release(self) -> None:
    self.direction = TurnDirection.none
    self.distance = math.inf

  @property
  def active(self) -> bool:
    return self.direction != TurnDirection.none

  @property
  def in_window(self) -> bool:
    return self.nav_distance < WINDOW_MIN

  def approach_speed(self) -> float:
    """The speed before the blinker is on, inf when there is no turn ahead."""
    if self.nav_direction == TurnDirection.none or self.declined or self.nav_distance < 0.:
      return math.inf
    return math.sqrt(APPROACH_SPEED ** 2 + 2 * APPROACH_DECEL * max(self.nav_distance - BEFORE_TURN, 0.))

  def decel_max(self) -> float:
    return DECEL_MAX if self.active else APPROACH_DECEL_MAX

  def speed(self, v_ego: float) -> float:
    """The speed to drive now to be slow enough at the turn, inf when there is none."""
    if not self.active:
      return self.approach_speed()
    # the cruise law follows about a second behind
    room = max(self.distance - BEFORE_TURN - v_ego, 0.)
    return math.sqrt(self.turn_speed ** 2 + 2 * DECEL * room)
