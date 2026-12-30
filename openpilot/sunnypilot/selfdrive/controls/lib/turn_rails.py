"""
Guard rails for a turn at a crossing. The driving model knows "left" or "right", not which street and how far. The offline map knows that, to a few
meters, and 82 corners driven on our own roads say how far around a car is on its way to the crossing. The model steers. Its request is only changed,
as little as possible, when a second from now the car would point
  farther around than 9 of 10 of those corners were at that place (it turns in too early; first half of the turn),
  farther than the new street and a bit (it does not stop turning), or
  less far around than the middle one of them was 2 m sooner (it turns too late or too little).

Driven by the real model in a simulator on our own recorded video, 14 turns: 7 good against 5 without. Those 5 stayed good, one bad right turn got
wider (Dec 29, 2026).
Those 14 were also used to build it. Not known: the lane. The map is off by a few meters, so this only stops the big misses.

Nothing happens without a clear street on the map. The driver's hand on the wheel ends it until the next blinker. A blinker that goes off before the turn
is well on its way ends it too. It never adds steering against a model that steers away, and less of it the nearer the right edge of the road is.
It finishes a turn, it does not start one: until the model itself has asked for a good part of it, it adds only while the model asks for the turn too. A
plan alone, a few car lengths ahead, is enough for the first degrees. A model that drives straight on may have a reason, and the blinker may be for the
next street.

Curvature: 1/m, positive to the right, as in controlsd.
"""
import math

import numpy as np

from openpilot.sunnypilot.selfdrive.controls.lib.late_turn import circle, curb_room

# deg turned (of 90) at -20, -19, ... 20 m to the middle of the crossing along the old street
WAY = tuple(range(-20, 21))
LEFT_FIRST = (99, 98.7, 98.4, 98, 97.8, 97.7, 97.4, 96.7, 95.8, 94.4, 92.6, 90.6, 88.8, 86.5, 83.8, 81.5, 79, 75.9, 72.9, 69.9, 66.3, 62.2, 58.2, 53.7, 49.1,
  44.5, 40.1, 35.8, 32, 28.3, 24.9, 21.8, 18.9, 16.4, 14.1, 12.1, 10.3, 8.8, 7.4, 6.4, 5.8)
LEFT_MIDDLE = (91.7, 91.3, 90.7, 90.1, 89.5, 88.9, 88.2, 87.4, 86.2, 85, 83.4, 81.8, 80.2, 78.2, 75.7, 72.7, 69.2, 65.1, 61, 56.7, 52.7, 48.5, 44.6, 40.6,
  36.7, 32.6, 28.6, 24.7, 20.8, 17.3, 14.2, 11.5, 9.1, 7.3, 5.7, 4.5, 3.5, 2.7, 2, 1.5, 1.3)
RIGHT_FIRST = (100, 100, 100, 100, 100, 100, 100, 100, 99.5, 98.1, 96.8, 95.7, 95, 94.2, 93.2, 91.6, 89.8, 87.7, 85.4, 82.7, 80, 76.9, 73.1, 69.1, 64.8, 60.4,
  55.6, 50.5, 45.2, 39.8, 34.5, 29.4, 24.5, 20.2, 16.7, 13.9, 11.8, 10.3, 8.9, 7.7, 6.8)
RIGHT_MIDDLE = (92.6, 92.5, 92.4, 92.3, 92, 91.7, 91.4, 91.1, 90.6, 90.3, 89.8, 89.3, 88.5, 87.3, 85.4, 83.1, 80, 76.1, 71.6, 66.4, 60.1, 53.2, 46.2, 39, 32.1,
  26.2, 21.1, 17, 13.7, 11.2, 8.8, 6.9, 5.1, 3.7, 2.4, 1.6, 1.1, 0.7, 0.4, 0.3, 0.2)

# Left turns only. All it gained in the simulator was in left turns; of 4 right turns none got better and 2 got wider (Dec 30, 2026)
RIGHT_TURNS = False

LOOK = 1.  # s ahead
DELAY = 0.22  # s until the wheel follows
LATE = 2.  # m later than the middle corner, before the crossing. From 2 m behind it on: none, or the end of the turn gets wide
PAST = math.radians(8.)  # farther than the new street
DONE = math.radians(8.)  # this close to its direction nothing is added any more
MOST = 0.13  # 1/m
SIDEWAYS = 2.5  # m/s^2, what it asks for at most
RATE, RELEASE = 0.35, 1.5  # 1/m per s, the second for letting go of added steering
SPEED = (0.8, 9.)  # m/s
ANGLES = (math.radians(65.), math.radians(115.))  # of the new street
NEAR = 30.  # m to the crossing where it starts
STRAIGHT = math.radians(12.)  # turned less than this the map's distance counts, after that the way driven
JUMP, JUMPS = 6., 3  # m, and this many positions in a row: another street
TWO_STREETS = 40.  # m, a second one on that side this close: nobody knows which one is meant, so no steering is added
FRESH = 2.  # s without the map before the turn
FIXES = 3  # positions that agree, before it adds steering
LASTS, BEHIND = 15., 25.  # s without the map in the turn, and m past the crossing: then it is over
WELL_IN = math.radians(45.)
AFTER_ADD, AFTER_HOLD = 12., 30.  # m after the blinker went off
HAND, HAND_TIME = 1., 0.15  # Nm, s
GOES = (0.01, 0.03)  # 1/m toward the turn that the model asks for or plans: below the first nothing is added, from the second on all of it
PLAN_AHEAD = (8., 12.)  # m, where its planned path is read
PLAN_ALONE = math.radians(12.)  # this far the plan is enough; then the model has to ask for the turn itself
PLAN_FRESH = 0.3  # s without a new picture from the model: no plan
MEANT = math.radians(25.)  # the model itself asked for this much of the turn: a fact now, and when it lets go halfway it gets the help


class TurnRails:
  def __init__(self):
    self.side = 0
    self.reset()

  def reset(self) -> None:
    self.turned = 0.  # rad toward the signalled side since the blinker came on
    self.way = math.inf  # m to the middle of the crossing along the old street, minus: past it
    self.angle = 0.  # rad, the new street
    self.seen = -math.inf
    self.jumps = 0
    self.fixes = 0
    self.two = False
    self.after = 0.  # m since the blinker went off
    self.pushed = 0.
    self.let_go = False
    self.add = 0.  # 1/m toward the turn, minus: taken away
    self.room = 0.
    self.plan = 0.  # 1/m, the turn in the model's planned path
    self.plan_age = math.inf  # s
    self.alone = 0.  # rad turned with help that only the plan earned
    self.meant = 0.  # rad the model itself asked for, near the crossing
    self.holds = False  # it watches this turn now

  def road_ahead(self, road, t: float) -> None:
    """A new valid roadAheadSP"""
    if not self.side or self.after or self.turned > STRAIGHT:
      return
    streets, angles = (road.right, road.rightAngles) if self.side > 0 else (road.left, road.leftAngles)
    streets, angles = list(streets), list(angles)
    if not streets or len(streets) != len(angles):
      return
    i = min(range(len(streets)), key=lambda n: abs(streets[n] - self.way)) if self.way < math.inf else 0
    if self.way < math.inf and abs(streets[i] - self.way) >= JUMP:
      self.jumps, self.fixes = self.jumps + 1, 0
      if self.jumps < JUMPS:
        return
    self.fixes += 1
    self.way, self.angle, self.seen, self.jumps = streets[i], math.radians(abs(angles[i])), t, 0
    self.two = any(1. < abs(d - streets[i]) < TWO_STREETS for d in streets)

  def model(self, right_edge: tuple[float, float] | None, x=(), y=()) -> None:
    """Where the model sees the right edge of the road, 5 and 9 m ahead, and its planned path"""
    self.plan_age = 0.
    self.plan = max((self.side * circle(x, y, d) for d in PLAN_AHEAD), default=0.)
    self.room = curb_room(*right_edge) if right_edge else curb_room(0., 0.)

  def _goes(self, asked: float) -> float:
    """How much the model is in this turn itself, 0 to 1"""
    if self.meant > MEANT:
      return 1.
    plan = self.plan if self.plan_age < PLAN_FRESH and self.alone < PLAN_ALONE else 0.
    return float(np.interp(max(asked, plan), GOES, (0., 1.)))

  def _wanted(self, asked: float, car: float, v: float, more: bool) -> float:
    """The nearest curvature to `asked` that keeps the rails, both toward the turn"""
    first, middle = (RIGHT_FIRST, RIGHT_MIDDLE) if self.side > 0 else (LEFT_FIRST, LEFT_MIDDLE)
    share, steers = self.angle / (math.pi / 2), v * (LOOK - DELAY)
    start = self.turned + v * car * DELAY

    def ahead(k: float) -> tuple[float, float]:
      h = start + steers * k
      return h, self.way - v * LOOK * math.cos((self.turned + h) / 2)

    def most(way: float) -> float:
      end = self.angle + PAST
      return min(math.radians(float(np.interp(way, WAY, first))) * share, end) if self.turned < self.angle / 2 else end

    def least(way: float) -> float:
      late = LATE * min(max((way + 2.) / 4., 0.), 1.)
      return min(math.radians(float(np.interp(way + late, WAY, middle))) * share, self.angle)

    k = asked
    for _ in range(12):  # the way depends on the curvature: closer every time
      h, way = ahead(k)
      if h <= most(way):
        break
      k -= (h - most(way)) / steers
    if k < asked:
      return max(k, min(asked, 0.))  # it holds back, it never steers the other way
    if not more or asked < 0. or self.turned > self.angle - DONE:
      return asked
    for _ in range(12):
      h, way = ahead(k)
      if h >= least(way):
        break
      k += (least(way) - h) / steers
    k = min(k, MOST, SIDEWAYS / v ** 2)
    return asked + max(k - asked, 0.) * self._goes(asked) * (self.room if self.side > 0 else 1.)

  def update(self, asked: float, car: float, v_ego: float, left_blinker: bool, right_blinker: bool, t: float, dt: float, active: bool,
             torque: float = 0.) -> float:
    """asked: what the model asks for, car: what the car drives. torque: the driver's"""
    side = int(right_blinker) - int(left_blinker)
    if side and (side != self.side or self.after > 0.):  # a new blinker
      self.side = side
      self.reset()
    self.holds = False
    if not self.side or (self.side > 0 and not RIGHT_TURNS):
      return asked
    v = max(v_ego, 0.)
    self.turned += self.side * car * v * dt
    self.plan_age += dt
    if self.way < NEAR:
      ask = self.side * asked if math.isfinite(asked) else 0.
      self.meant = max(self.meant + ask * v * dt, 0.)  # steering back takes it away again
      if self.add > 0.:  # as far as the request itself does not earn the help
        self.alone += max(self.side * car, 0.) * v * dt * (1. - float(np.interp(ask, GOES, (0., 1.))))
    self.way -= v * math.cos(self.turned) * dt
    if not side:
      self.after += max(v * dt, 1e-6)
    self.pushed = self.pushed + dt if abs(torque) > HAND else 0.
    self.let_go |= self.pushed > HAND_TIME or not active
    self.let_go |= bool(self.after) and self.turned < WELL_IN  # not this turn
    self.let_go |= self.way < math.inf and (t - self.seen > LASTS or self.way < -BEHIND)
    self.let_go |= self.turned < STRAIGHT and self.way < 0. and t - self.seen > FRESH
    if self.after > AFTER_HOLD or self.let_go or not math.isfinite(asked):
      self.add = 0.
      if self.after > AFTER_HOLD:
        self.side = 0
      return asked
    known = self.way < NEAR and ANGLES[0] < self.angle < ANGLES[1] and (self.turned > STRAIGHT or t - self.seen < FRESH)
    self.holds = known and SPEED[0] < v < SPEED[1]
    a = self.side * asked
    if not self.holds:  # nothing it knows: nothing left of it either
      self.add = 0.
      return asked
    want = self._wanted(a, self.side * car, v, not self.two and self.fixes >= FIXES and self.after < AFTER_ADD) - a
    if self.add > 0. and want < self.add:
      self.add = max(want, self.add - RELEASE * dt, 0.) if want >= 0. else max(self.add - RELEASE * dt, 0.)
    else:
      self.add += min(max(want - self.add, -RATE * dt), RATE * dt)
    # a model that catches up does not get the old help on top: together never over the limit
    self.add = min(self.add, max(min(MOST, SIDEWAYS / v ** 2) - a, 0.))
    # not one step against a model that steers away, and never to the other side
    self.add = min(self.add, 0.) if a < 0. else max(self.add, -a)
    return asked + self.side * self.add
