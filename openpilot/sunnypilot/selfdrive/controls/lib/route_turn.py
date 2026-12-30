"""
Tells a turn from a lane change, from the navigation route or, without one, the offline map (road_ahead.py).

Above 20 mph the blinker starts a lane change, and with no nudge set it starts at once. A driver who signals for a corner at 25 mph then gets a
car that moves into the next lane, to the left toward oncoming traffic. Two separate answers, for as long as one blinker is on:

  hold     no lane change starts. Decided once and kept until the blinker goes off, so a map or position that drops out can't undo it:
             - the route turns to that side ahead, or
             - there is no lane going our way on that side: one lane each way on the map, the edge of the road right beside us, or
               already in the left lane. Only a turn lane is let through there: with a street 105 to 200 m ahead, or
             - a street is close on that side as the blinker comes on, below MULTI_SPEED_MAX and off the gas
  slowing  the car slows down in time for the blinker to count as a turn (LaneTurnValue). Only with a street or route turn it can reach
           comfortably. The gas pedal drops it. A wrong match has to be noticed, so it ends when the map no longer shows that street.

On a route the car already eases down to APPROACH_SPEED before the blinker: on our own drives that came only 20 to 80 m before the corner, too
late to slow down from 29 mph without braking hard. It never turns without the blinker. Driveways and parking lots are not on the map.

Which lane we are in comes from the camera (RoadSides). On our drives every real lane change to the left started with the right road edge 1.8 to
3 m away, every left turn on a road with more lanes with it 4.4 m or more away. Near a street the car only slows down for a left turn
when it clearly is in the left lane, decided before the last LANE_CHANGE_ROOM: closer, a side street looks like another lane. Otherwise it only holds.
"""
import math
from collections import deque

import openpilot.cereal.messaging as messaging
from openpilot.cereal import custom
from openpilot.common.constants import CV
from openpilot.common.params import Params

TurnDirection = custom.ModelDataV2SP.TurnDirection
NONE, LEFT, RIGHT = TurnDirection.none, TurnDirection.turnLeft, TurnDirection.turnRight

# ramps, forks and merges are left out: there the blinker really is for a lane change. Slight turns and roundabouts are not turned with it either
TURN_TYPES = ("turn", "end of road", "continue", "new name")
TURN_MODIFIERS = {"left": LEFT, "sharp left": LEFT, "right": RIGHT, "sharp right": RIGHT}

# Boki, Dec 28, 2026: nothing may change over 20 mph, on the highway or in a lane change. From here on this does nothing at all: no slowing, no
# held lane change, no message. A blinker that is still on when the car gets slower counts as new. One exception, Boki, Dec 29, 2026: a blinker
# that can only be for a turn, because there is no lane on that side to change into (`only_a_turn`). When in doubt it is a lane change
TOP_SPEED = 20 * CV.MPH_TO_MS
SURE_SPEED = 35 * CV.MPH_TO_MS  # up to here for that one
SURE_DECEL = 1.5  # m/s^2, never more. A street that can't be reached with it at 20 mph is let go: the driver brakes for it
SURE_BEFORE = 15.  # m, the wheel turns in 10 to 18 m before the middle of the crossing
TOP_SPEED_BACK = 1 * CV.MPH_TO_MS  # this much slower before it does something again, so it does not come and go around the limit

WINDOW = 140.  # m to the crossing: a blinker this close is for the turn, a sooner one for the turn lane
MULTI_WINDOW = 105.  # m, from the map with more lanes. On our drives the turns were within 101 m, the nearest lane change was at 152 m
MULTI_SPEED_MAX = 35 * CV.MPH_TO_MS
SINGLE_SPEED_MAX = 45 * CV.MPH_TO_MS  # no slowing from the map above it
TURN_LANE_MAX = 200.  # m, a blinker in the left lane this long before a street is for its turn lane
LANE_CHANGE_ROOM = 60.  # m, enough to change lanes before the turn. Closer, the lane we are in is settled
SIDES_SPEED_MAX = 45 * CV.MPH_TO_MS  # faster, a shoulder looks like a lane
EDGE_NO_LANE = 4.3  # m from the middle of the car to the road edge, closer there is no lane between
LANE_WIDTH = 3.6
FULL_LANE = 2.8  # m from the line on our right to the road edge. Less is a shoulder or a bike lane
MAP_DECEL = 2.5  # m/s^2, a street that needs more is not slowed down for

# Not slower. The model judges from the video when to turn in: driven at 13 to 16 mph it starts 42 to 70 ft before the middle of the corner,
# told at any distance. In 0.1.58 and 0.1.59 the car was slowed to 10 mph before the corner, and on that video the same model starts up to 102 ft
# before it (Dec 28, 2026). It slows down in the corner by itself
TURN_SPEED = 15 * CV.MPH_TO_MS
TURN_SPEED_MARGIN = 3 * CV.MPH_TO_MS  # below LaneTurnValue, so the blinker counts as a turn before the corner
DECEL, DECEL_MAX = 1.2, 2.0  # m/s^2, the most is for a late blinker
APPROACH_SPEED = 22 * CV.MPH_TO_MS
APPROACH_DECEL, APPROACH_DECEL_MAX = 0.9, 1.2  # m/s^2
BEFORE_TURN = 28.  # m, be slow this long before the middle of the crossing: the position can be a second old
IN_CROSSING = 25.  # m, from here on the slow speed stays until AFTER_TURN, whatever the blinker and the route do
AFTER_TURN = 15.  # m past the middle

# The model starts to steer 2 to 4 s after it is told, wherever the corner is. In 12 left turns on Dec 28, 2026 the ones it made cleanly turned
# in 44 to 62 ft before the middle of the corner. Told as soon as the blinker was on, with the car slowed to 10 mph, it was 85 and 95 ft: toward
# the curb. Told 56 to 76 ft before, it was 31 to 35 ft: too late, and then as much as 335 deg of wheel
TELL_AT = 19.  # m to the middle of the crossing where the wheel should start to turn, the car cuts the corner by some of it. And
TELL_AHEAD = 2.4  # s that the model needs until then

# While it brakes the car covers less ground than that, and the model answers sooner. Told at 15 to 16 mph without braking, it asked for 45 deg of
# wheel after 3.2 s, 11 to 18 m before the middle (14 turns). Told at 17 to 20 mph while braking (Dec 29, 2026, and one before), after 2.2 s or
# less and 23 m before: it turned in toward the wrong side of the street. Told 27 to 32 m before while braking, at 13 mph, turns were good.
BRAKING_AT = 15.  # m to the middle where 45 deg of wheel is right
BRAKING_AHEAD = 2.3  # s
BRAKING = (0.4, 0.8)  # m/s^2, counts from the first on, fully at the second
BRAKING_MAX = 2.5
BRAKING_OVER, BRAKING_NOW = 0.8, 0.3  # s, it has to brake over both: once the braking ends, the usual distance counts again
TELL_CLOSEST = 26.  # m, braking never makes it wait longer (below 6.5 mph the usual distance is shorter). Told 17 to 23 m before was too late


def tell_distance(v_ego: float, braking: float) -> float:
  """m to the middle of the crossing where the model is told about the turn. braking: m/s^2, positive when it gets slower"""
  usual = TELL_AT + TELL_AHEAD * v_ego
  shorter = BRAKING_AT + BRAKING_AHEAD * v_ego - min(max(braking, 0.), BRAKING_MAX) * BRAKING_AHEAD ** 2 / 2
  share = min(max((braking - BRAKING[0]) / (BRAKING[1] - BRAKING[0]), 0.), 1.)
  return usual - share * max(usual - max(shorter, TELL_CLOSEST), 0.)

NAV_TIMEOUT = 12.  # s, navd is silent while it asks for a new route. The distance goes on with the car
MAP_TIMEOUT = 2.5  # s
MAP_STEADY = 1.  # s, the same kind of road this long, and
MAP_STEADY_FIXES = 3  # this often, before the car slows down for it
STREET_GONE = 1.  # s without the street on the map
JUMP = 40.  # m, a bigger step in the distance is another maneuver, not noise
STREET_JUMP = 20.


class RoadSides:
  """The right side of the road as the camera sees it, over about half a second."""
  def __init__(self):
    self.edge = None  # m from the middle of the car to the right road edge
    self.line = 0.  # how sure the model is of the line to our right
    self.outer = 0.  # and of the one after it
    self.line_at = LANE_WIDTH / 2  # m to that line
    self.missed = 0  # frames without a picture of the road

  def update(self, model) -> None:
    if len(model.roadEdges) != 2 or not len(model.roadEdges[1].y) or len(model.laneLineProbs) != 4:
      self.missed += 1
      if self.missed > 10:  # half a second: not known any more
        self.edge = None
      return
    self.missed = 0
    edge = float(model.roadEdges[1].y[0])
    k = 1. if self.edge is None else 0.1
    self.edge = edge if self.edge is None else self.edge + k * (edge - self.edge)
    if len(model.laneLines) == 4 and len(model.laneLines[2].y):
      self.line_at += k * (float(model.laneLines[2].y[0]) - self.line_at)
    self.line += k * (float(model.laneLineProbs[2]) - self.line)
    self.outer += k * (float(model.laneLineProbs[3]) - self.outer)

  @property
  def nothing_right(self) -> bool:
    return self.edge is not None and self.edge < EDGE_NO_LANE and self.outer < 0.25

  @property
  def lane_right(self) -> bool:
    """Maybe one more lane there: a doubt is enough."""
    if self.edge is None or self.line <= 0.3:
      return False
    return self.edge > EDGE_NO_LANE + LANE_WIDTH / 4 or self.edge - self.line_at > FULL_LANE * .75

  def surely_left_lane(self, lanes: int) -> bool:
    """With all the other lanes, whole ones, between us and the edge: a shoulder does not count for one."""
    return self.in_left_lane(lanes) and self.edge - self.line_at > FULL_LANE + LANE_WIDTH * (lanes - 2)

  def in_left_lane(self, lanes: int) -> bool:
    """Of a road with this many lanes our way."""
    return self.edge is not None and lanes >= 2 and self.edge > EDGE_NO_LANE + LANE_WIDTH * (lanes - 2) and self.line > 0.5


class RouteTurn:
  def __init__(self, sm=None):
    self.params = Params()
    self.sm = sm
    self.frame = 0
    self.turn_speed = TURN_SPEED
    self.turn_speed_max = TURN_SPEED
    self.sides = RoadSides()
    self.reset()

  def reset(self) -> None:
    self.enabled = False
    self.last_t: float | None = None
    self.fast = False
    self.signal = NONE  # the blinker, at any speed
    self.sure = False  # and it can only be for a turn
    # the route
    self.nav_t = -math.inf
    self.nav_direction = NONE
    self.nav_uturn = False
    self.nav_distance = math.inf
    self.nav_last = math.inf
    self.declined = False  # the driver pressed the gas before this turn
    self.passed = False  # that maneuver was counted already
    self.passing = -math.inf  # m to the middle of a crossing the car eased down for without a blinker
    # the map
    self.road = None
    self.lanes = 0
    self.road_t = -math.inf
    self.road_since = -math.inf
    self.road_fixes = 0
    self.streets = {LEFT: [], RIGHT: []}
    # this blinker
    self.blinker = NONE
    self.hold = False
    self.map_turn = False
    self.lane_ok = False  # in the lane that turns to that side
    self.may_slow = False
    self.for_next = False  # it came on in the crossing of the turn before
    self.turn_at = math.inf  # m to the turn it is for, also when the car no longer slows down for it. inf: not known
    self.told = False  # close enough once: that stays
    self.speeds: deque[tuple[float, float]] = deque()  # s, m/s
    # slowing for it
    self.direction = NONE
    self.distance = math.inf
    self.from_map = False
    self.street_t = -math.inf

  def read_params(self) -> None:
    self.enabled = self.params.get_bool("RouteTurns")
    value = float(self.params.get("LaneTurnValue", return_default=True)) * CV.MPH_TO_MS
    self.turn_speed_max = max(value - TURN_SPEED_MARGIN, 5 * CV.MPH_TO_MS)

  def update(self, left_blinker: bool, right_blinker: bool, v_ego: float, t: float, gas: bool = False) -> None:
    if self.frame % 20 == 0:
      self.read_params()
    self.frame += 1
    if not self.enabled:
      self.reset()
      return
    if self.sm is None:
      self.sm = messaging.SubMaster(["navInstruction", "roadAheadSP"])
    self.sm.update(0)
    if self.sm.updated["roadAheadSP"] and self.sm.valid["roadAheadSP"]:
      self.set_road(self.sm["roadAheadSP"], t)
    nav = self.sm["navInstruction"] if self.sm.updated["navInstruction"] else None
    self.step(left_blinker, right_blinker, v_ego, t, nav, self.sm.valid["navInstruction"], gas)

  def set_road(self, road, t: float) -> None:
    kind = (road.noLaneLeft, road.noLaneRight, road.oneWay)
    if kind != self.road or t - self.road_t > MAP_TIMEOUT:
      self.road_since = t
      self.road_fixes = 0
    self.road_fixes += 1
    self.road, self.road_t, self.lanes = kind, t, road.lanes
    self.streets = {LEFT: list(road.left), RIGHT: list(road.right)}

  def set_nav(self, nav, valid: bool, v_ego: float, t: float) -> None:
    if not valid:  # no route any more
      self.nav_t, self.nav_direction, self.nav_uturn = -math.inf, NONE, False
      return
    if v_ego > 3. and abs(nav.maneuverDistance - self.nav_last) < 0.5:
      return  # navd repeats its last position when it has no new one: go on with the distance driven
    turn = nav.maneuverType in TURN_TYPES
    direction = TURN_MODIFIERS.get(nav.maneuverModifier, NONE) if turn else NONE
    if direction != self.nav_direction or abs(nav.maneuverDistance - self.nav_distance) > JUMP:
      self.declined = self.passed = False
    self.nav_t, self.nav_direction, self.nav_uturn = t, direction, nav.maneuverModifier == "uturn"
    self.nav_distance = self.nav_last = nav.maneuverDistance

  def step(self, left_blinker: bool, right_blinker: bool, v_ego: float, t: float, nav=None, nav_valid: bool = True,
           gas: bool = False) -> None:
    traveled = v_ego * min(max(t - self.last_t, 0.), 0.5) if self.last_t is not None else 0.
    self.last_t = t
    self.nav_distance -= traveled
    self.distance -= traveled
    self.passing -= traveled
    self.turn_at -= traveled
    self.streets = {side: [d - traveled for d in streets if d > traveled] for side, streets in self.streets.items()}
    if nav is not None:
      self.set_nav(nav, nav_valid, v_ego, t)
    on_route = t - self.nav_t < NAV_TIMEOUT
    if not on_route:
      self.nav_direction, self.nav_uturn = NONE, False

    signal = NONE if left_blinker == right_blinker else LEFT if left_blinker else RIGHT
    if signal != self.signal:  # decided once: after that a lane change may have begun
      self.signal = signal
      self.sure = not gas and v_ego >= TOP_SPEED and self.only_a_turn(signal, v_ego, t)
    if v_ego > SURE_SPEED + 1.:
      self.sure = False
    self.fast = not self.sure and v_ego >= TOP_SPEED - (TOP_SPEED_BACK if self.fast else 0.)
    blinker = NONE
    if left_blinker != right_blinker and not self.fast:
      blinker = LEFT if left_blinker else RIGHT
    if self.fast:
      self._stop_slowing()
      self.passing = -math.inf
    came_on = blinker != self.blinker
    if came_on:
      self.blinker = blinker
      self.hold = self.map_turn = False
      self.may_slow = blinker != NONE
      self.turn_at, self.told = math.inf, False
      self.for_next = blinker != NONE and self.direction != NONE and self.distance < AFTER_TURN

    # a tap to get going in the corner is not a no, going faster on the way out of it is
    if gas and v_ego > max(self.turn_speed, TURN_SPEED) + 1.5 and not 0. < self.distance < IN_CROSSING:
      self.may_slow = False
      self._stop_slowing()
      if self.approach_speed() < v_ego + 2.:
        self.declined = True
        self.passing = -math.inf

    # holding a lane change back needs no second look, braking does
    known = self.road is not None and t - self.road_t < MAP_TIMEOUT
    road_ok = known and t - self.road_since >= MAP_STEADY and self.road_fixes >= MAP_STEADY_FIXES
    lanes = self.lanes if known else 0
    sides_ok = v_ego < SIDES_SPEED_MAX
    no_lane = known and (self.road[0] and lanes == 1 if blinker == LEFT else self.road[1])
    nothing_right = sides_ok and blinker == RIGHT and self.sides.nothing_right
    # in the left lane, or on a road of unknown width, there is only a turn lane to go to
    left_only_turn_lane = blinker == LEFT and known and (self.road[0] or (sides_ok and not self.road[2] and self.sides.in_left_lane(lanes)))
    nav_turn = blinker != NONE and blinker == self.nav_direction and -AFTER_TURN < self.nav_distance < WINDOW
    if blinker != NONE:
      streets = self.streets[blinker]
      if came_on or (self.nav_distance if nav_turn else streets[0] if streets else math.inf) > LANE_CHANGE_ROOM:
        in_left = sides_ok and self.sides.in_left_lane(lanes)
        self.lane_ok = lanes < 2 or (in_left if blinker == LEFT else not in_left)
      if came_on and known and not no_lane and not on_route and not gas and v_ego < MULTI_SPEED_MAX and \
         streets and streets[0] < MULTI_WINDOW:
        self.hold = self.map_turn = True
      if came_on and left_only_turn_lane and not (lanes >= 2 and streets and MULTI_WINDOW <= streets[0] < TURN_LANE_MAX):
        self.hold = True
      if no_lane or nothing_right:
        self.hold = self.map_turn = True
      if nav_turn or (self.nav_uturn and blinker == LEFT and self.nav_distance < WINDOW):
        self.hold = True

    if self.direction == NONE:  # settled where the slowing starts, the street changes in the crossing
      self.turn_speed = min(TURN_SPEED, self.turn_speed_max)
    self._update_slowing(blinker, v_ego, t, road_ok, on_route)
    if self.direction == NONE and self.may_slow and self.lane_ok and blinker != NONE:
      reach = not (self.sure and v_ego > TOP_SPEED) or self.nav_distance > self.sure_room(v_ego)
      if nav_turn and reach and not (self.for_next and self.nav_distance < IN_CROSSING):  # navd can still be at the turn before
        self.direction, self.distance, self.from_map, self.for_next = blinker, self.nav_distance, False, False
      elif self.map_turn and road_ok and v_ego < (SINGLE_SPEED_MAX if no_lane else MULTI_SPEED_MAX):
        # a late blinker still slows down as far as it gets, so only what makes it a turn at all has to be in reach
        needed = max(v_ego ** 2 - max(self.turn_speed, TURN_SPEED) ** 2, 0.) / (2 * MAP_DECEL)
        if self.sure and v_ego > TOP_SPEED:
          needed = self.sure_room(v_ego)
        street = next((d for d in self.streets[blinker] if d > needed), math.inf)
        if street < (WINDOW if no_lane else MULTI_WINDOW):
          self.direction, self.distance, self.from_map, self.street_t, self.for_next = blinker, street, True, t, False

    if self.direction != NONE and self.direction == blinker:
      self.turn_at = self.distance
    braking = self.braking(v_ego, t)
    if blinker != NONE and self.turn_at < tell_distance(v_ego, braking):
      self.told = True

    # through the crossing without a blinker, or with the route already at the next maneuver
    if self.nav_direction != NONE and 0. <= self.nav_distance < IN_CROSSING and not self.declined and not self.passed:
      self.passing, self.passed = self.nav_distance, True

  def braking(self, v_ego: float, t: float) -> float:
    """How fast it gets slower, m/s^2: the least of the last BRAKING_OVER and BRAKING_NOW. 0 if not known. Call it every step"""
    if self.speeds and not 0. <= t - self.speeds[-1][0] < 0.3:
      self.speeds.clear()
    self.speeds.append((t, v_ego))
    while t - self.speeds[0][0] > BRAKING_OVER + 0.01:
      self.speeds.popleft()
    if t - self.speeds[0][0] < BRAKING_OVER / 2:
      return 0.
    now = next(s for s in reversed(self.speeds) if t - s[0] >= BRAKING_NOW - 0.01)
    return min((v - v_ego) / (t - since) for since, v in (self.speeds[0], now))

  def only_a_turn(self, side, v_ego: float, t: float) -> bool:
    """No lane on that side to change into, and a street there that the car can slow down for gently. When in doubt, no."""
    if side == NONE or v_ego >= SURE_SPEED or self.road is None or self.sides.edge is None:
      return False
    if t - self.road_t > MAP_TIMEOUT or t - self.road_since < MAP_STEADY or self.road_fixes < MAP_STEADY_FIXES:
      return False
    no_left, no_right, one_way = self.road
    if side == LEFT:
      no_lane = (no_left and self.lanes == 1) or (not one_way and self.sides.surely_left_lane(self.lanes))
    else:
      no_lane = (no_right or self.sides.nothing_right) and not self.sides.lane_right
    return no_lane and any(self.sure_room(v_ego) < d < WINDOW for d in self.streets[side])

  @staticmethod
  def sure_room(v_ego: float) -> float:
    return SURE_BEFORE + v_ego / 2 + max(v_ego ** 2 - TOP_SPEED ** 2, 0.) / (2 * SURE_DECEL)

  def _update_slowing(self, blinker, v_ego: float, t: float, road_ok: bool, on_route: bool) -> None:
    if self.direction == NONE:
      return
    if self.distance < -AFTER_TURN:
      self.may_slow = self.for_next  # not the next street too: that takes a new blinker
      self._stop_slowing()
      return
    if self.from_map:
      near = min(self.streets[self.direction], key=lambda d: abs(d - self.distance), default=math.inf)
      if road_ok and self.distance > IN_CROSSING and abs(near - self.distance) < STREET_JUMP:
        self.distance, self.street_t = near, t
      if not road_ok:
        self.street_t = t  # no position to go by, like standing at the light: on the distance driven
      gone = t - self.street_t > STREET_GONE
    elif self.distance > IN_CROSSING:  # from there the distance driven: on the new road navd still measures along the old one
      same = on_route and self.nav_direction == self.direction and abs(self.nav_distance - self.distance) < JUMP
      if same:
        self.distance = self.nav_distance
      gone = not same
    else:
      gone = False
    if self.distance > IN_CROSSING and (blinker != self.direction or gone):
      if gone:
        self.turn_at, self.told = math.inf, False  # a wrong match: as without a map, and the next one counts anew
      self._stop_slowing()

  def lane_change_moves(self) -> None:
    """The model process saw it differently: then this blinker is not for a turn."""
    if self.sure:
      self.sure = self.may_slow = self.hold = self.map_turn = False
      self._stop_slowing()

  def _stop_slowing(self) -> None:
    self.direction, self.distance = NONE, math.inf

  @property
  def too_early(self) -> bool:
    """The blinker is on for a corner that is still too far away to tell the model about it."""
    return self.blinker != NONE and not self.told and self.turn_at < math.inf

  @property
  def active(self) -> bool:
    return self.direction != NONE

  @property
  def in_window(self) -> bool:
    """Time to say that a turn comes. Not in the crossing any more: just after the turn navd can still be a few meters before it."""
    return not self.fast and self.nav_direction != NONE and IN_CROSSING < self.nav_distance < WINDOW and not self.passed

  def approach_speed(self) -> float:
    """The speed before the blinker is on, inf when there is no turn ahead."""
    if self.fast:
      return math.inf
    if self.passing > -AFTER_TURN:
      return APPROACH_SPEED
    if self.nav_direction == NONE or self.declined or self.nav_distance < 0.:
      return math.inf
    return math.sqrt(APPROACH_SPEED ** 2 + 2 * APPROACH_DECEL * max(self.nav_distance - BEFORE_TURN, 0.))

  def decel_max(self) -> float:
    return SURE_DECEL if self.active and self.sure else DECEL_MAX if self.active else APPROACH_DECEL_MAX

  def speed(self, v_ego: float) -> float:
    """The speed to drive now to be slow enough at the turn, inf when there is none."""
    if not self.active:
      return self.approach_speed()
    # the cruise law follows about a second behind
    room = max(self.distance - BEFORE_TURN - v_ego, 0.)
    return min(math.sqrt(self.turn_speed ** 2 + 2 * DECEL * room), self.approach_speed())
