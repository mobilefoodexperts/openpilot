"""
Helps a turn that starts too late. On dark streets the driving model sometimes turns in late and too little: on Dec 28 and 29, 2026 (Model X, 7 to 12 mph)
the car was on its way to the far curb, or into the driveway across the street, until the driver steered.

Late is what the map says: from here to the crossing the turn would have to be tighter than TIGHT, which no normal turn needs. Then the steering goes
toward the model's own planned path a few car lengths ahead, which often shows the turn before the steering does. Never more than that path, than
MOST, or than MORE on top of what the model asks. A turn in time is left alone: on 24 good corners it changed next to nothing. Driven again on paper,
the two worst turns ended within 0.2 m of where the driver had put the car by hand.

Reading the path 1.3 s ahead comes from StarPilot's Turn Assist (https://github.com/StarPilotHQ/StarPilot, MIT, firestar5683 and contributors). It helps
in every turn. Our good turns would have started too early with that, so here the map decides when.

In a right turn the near curb is close. The nearer the camera sees the right edge of the road, the less help, down to CURB_LEAST. This idea and its
distances come from nixpilot (https://github.com/Princemachiavelli/nixpilot, MIT).

Curvature: 1/m, positive to the right, as in controlsd.
"""
import math

import numpy as np

TIGHT, FULL = 0.10, 0.13  # 1/m: from here on it is late, and from here on the help is full
MIDDLE = math.radians(45.)  # what is left of the turn is counted to its middle...
MIDDLE_BEFORE = 1.5  # m, which lies this much before the middle of the crossing
MOST, MORE = 0.12, 0.05  # 1/m
PATH_SHARE = 0.9
AHEAD_TIME, AHEAD_MIN, AHEAD_MAX, AHEAD_SECOND = 1.3, 4., 14., 3.  # s, m: the path is read at two places, the straighter one counts
SPEED, FADES = (1.5, 6.7), 0.7  # m/s (15 mph), and the help fades out over the last bit of it
UP, DOWN = 0.15, 0.45  # 1/m per s
AGAINST, AGAINST_TIME = 1., 0.15  # Nm out of the turn for this long is the driver
KNOWN, KNOWN_IN_TURN = 1.5, 6.  # s without the map, the longer one once the car is at the crossing: slower than 5 mph there is no good position
JUMP, JUMPS = 4., 3  # m, and this many of them in a row: we are somewhere else
TWO_STREETS = 40.  # m, a second one this close: nobody knows which one is meant
STANDS = 0.3  # m/s
CURB, CURB_LEAST = (3.2, 4.5), 0.15  # m from the middle of the car to the right edge of the road: least help and full help


def circle(x, y, distance: float) -> float:
  """Curvature of the circle from the car through its planned path this far ahead. 0 if the path is shorter."""
  for a, b in zip(x, y, strict=False):
    r = a * a + b * b
    if r >= distance * distance:
      k = 2 * b / r
      return k if math.isfinite(k) else 0.
  return 0.


def right_edge(edges) -> tuple[float, float] | None:
  """modelV2.roadEdges (left, right) -> m to the right one, 5 and 9 m ahead"""
  if len(edges) < 2:
    return None
  x, y = np.array(edges[1].x), np.array(edges[1].y)
  if not len(x) or len(x) != len(y) or not (x[0] <= 5. and x[-1] >= 9. and np.all(np.diff(x) > 0.)):
    return None
  near, far = np.interp((5., 9.), x, y)
  return float(near), float(far)


def curb_room(near: float, far: float) -> float:
  """near, far: m to the right edge of the road, 5 and 9 m ahead. How much of the help is left in a right turn"""
  edge = min(near, far)  # an opening farther on must not hide a curb right beside the car
  return min(max((edge - CURB[0]) / (CURB[1] - CURB[0]), CURB_LEAST), 1.) if math.isfinite(near) and math.isfinite(far) else CURB_LEAST


class LateTurn:
  def __init__(self):
    self.side = 0
    self.reset()

  def reset(self) -> None:
    self.turned = 0.  # rad toward the signalled side since the blinker came on
    self.crossing = math.inf  # m
    self.seen = -math.inf
    self.jumps = 0
    self.two = False
    self.lift = 0.
    self.path = 0.
    self.room = CURB_LEAST
    self.pushed = 0.
    self.let_go = False

  def road_ahead(self, road, t: float) -> None:
    streets = road.right if self.side > 0 else road.left
    if not self.side or not len(streets):
      return
    # the one we are at, not the next one: close to it the map drops it
    near = min(streets, key=lambda d: abs(d - self.crossing)) if self.crossing < math.inf else streets[0]
    if self.crossing < math.inf and abs(near - self.crossing) >= JUMP:
      self.jumps += 1
      if self.jumps >= JUMPS:
        self.crossing, self.seen = math.inf, -math.inf
      return
    self.crossing, self.seen, self.jumps = near, t, 0
    self.two |= any(1. < abs(d - near) < TWO_STREETS for d in streets)

  def model(self, x, y, v_ego: float, right_edge: tuple[float, float] | None) -> None:
    """A new plan of the driving model, and where it sees the right edge of the road (5 and 9 m ahead). Not seen: the least help to the right"""
    self.room = curb_room(*right_edge) if right_edge else CURB_LEAST
    d = min(max(AHEAD_TIME * v_ego, AHEAD_MIN), AHEAD_MAX)
    near, far = circle(x, y, d), circle(x, y, min(d + AHEAD_SECOND, AHEAD_MAX))
    self.path = PATH_SHARE * min(near, far, key=abs) if near * far > 0. else 0.

  def update(self, asked: float, car: float, v_ego: float, left_blinker: bool, right_blinker: bool, t: float, dt: float, active: bool,
             torque: float = 0.) -> float:
    """asked: what the model asks for, car: what the car drives. torque: the driver's, positive to the left."""
    side = int(right_blinker) - int(left_blinker)
    if side != self.side:
      self.side = side
      self.reset()
    if not side:
      return asked
    self.turned += side * car * max(v_ego, 0.) * dt
    self.crossing -= max(v_ego, 0.) * dt
    self.pushed = self.pushed + dt if torque * side > AGAINST else 0.
    self.let_go |= self.pushed > AGAINST_TIME
    want = 0.
    if v_ego < STANDS:  # it waits: what comes next needs a new position
      self.crossing, self.seen = math.inf, -math.inf
    if t - self.seen > (KNOWN_IN_TURN if self.crossing < 12. else KNOWN):  # too old: only a new position counts again
      self.crossing, self.seen = math.inf, -math.inf
    # and a model that steers away from something gets no push against it, not one
    sure = active and not self.let_go and not self.two and self.crossing < math.inf and side * asked >= 0.
    left = MIDDLE - self.turned
    if sure and SPEED[0] < v_ego < SPEED[1] and left > 0.05 and -3. < self.crossing < 22.:
      needed = left / max(self.crossing - MIDDLE_BEFORE, 1.)
      share = min(max((needed - TIGHT) / (FULL - TIGHT), 0.), 1.)
      share *= min((SPEED[1] - v_ego) / FADES, 1.) * (self.room if side > 0 else 1.)
      want = share * max(min(side * self.path, MOST, side * asked + MORE) - side * asked, 0.)
    self.lift += min(max(want - self.lift, -DOWN * dt), UP * dt)
    # the limits hold at every step, not only for what it aims at. In doubt it is gone at once. At its normal end it lets go within 0.1 s, not in a jerk
    self.lift = min(self.lift, max(min(side * self.path, MOST) - side * asked, 0.)) if sure else 0.
    return asked + side * self.lift
