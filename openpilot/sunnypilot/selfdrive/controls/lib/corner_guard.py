"""
After a corner the model sometimes starts another turn to the same side by itself. On Dec 28, 2026 it did so three times on dark streets without lines,
about 2 s after a right turn, toward the curb, while the street went straight or to the left. The offline map knows where the street goes (road_ahead.py,
within 1 to 2 m there). So for a few seconds after a corner the steering to that same side is held to what the street's shape needs, and a little more.

It only ever takes steering away, only to the side of the corner just made, only below 20 mph. A new blinker, a side street right there with the blinker
still on, a street that is not clear on the map or an old position end it.
"""
import math
from collections import deque

from openpilot.common.constants import CV

SPEED_MAX = 20 * CV.MPH_TO_MS
CORNER = math.radians(45.)  # turned within LOOK_BACK...
LOOK_BACK = 7.  # s
SHARP = 0.06  # 1/m, ...and this sharp: a corner, not a bend
AFTER = 8.  # s since it was last that sharp
OUT, OUT_TIME = 0.018, 0.3  # 1/m, s: the wheel came back this far, so the corner is over. Before that a driver's own corners look the same
OFF_MAX = 5.  # m from the middle of the street
FRESH = 1.5  # s
SIDE_STREET = 30.  # m
HERE = 8.  # m over which the car comes in line with the street
ROOM = 0.008  # 1/m on top, 125 m radius: to stay in the lane
FADE = 0.05  # 1/m per second, how fast the limit comes in and goes


class CornerGuard:
  def __init__(self):
    self.turned: deque[tuple[float, float]] = deque()
    self.side = 0.
    self.corner_t = self.road_t = -math.inf
    self.out = 0.  # s with the wheel back
    self.road = None  # (points in rad, side streets left and right)
    self.since = 0.  # rad turned since that position
    self.blinker = 0.
    self.new_blinker = False
    self.cut = 0.  # 1/m taken away now

  def road_ahead(self, msg, t: float) -> None:
    """A new roadAheadSP. Only valid ones count, in between there is no new position."""
    points = list(msg.streetPoints)
    self.road_t, self.since = t, 0.
    self.road = ([math.radians(p) for p in points], list(msg.left), list(msg.right)) if len(points) == 3 and 0. <= msg.streetOff < OFF_MAX else None

  def allowed(self) -> float:
    """1/m toward the side of the corner that the street itself needs."""
    here, near, far = (self.side * p - self.side * self.since for p in self.road[0])
    return max(here / HERE, near / 12., far / 25., 0.) + ROOM

  def update(self, curvature: float, car_curvature: float, v: float, left: bool, right: bool, t: float, dt: float, on: bool) -> float:
    """curvature: what is asked for, right is positive, as car_curvature. Returns it, or less of it."""
    step = car_curvature * v * dt
    self.since += step
    self.turned.append((t, step))
    while self.turned and t - self.turned[0][0] > LOOK_BACK:
      self.turned.popleft()
    if abs(car_curvature) > SHARP and v > .5:
      angle = sum(s for _, s in self.turned)
      if abs(angle) > CORNER and angle * car_curvature > 0.:
        self.side, self.corner_t, self.new_blinker = math.copysign(1., car_curvature), t, False
        self.out = 0.
    if self.out < OUT_TIME:  # once over it stays over, also when the wheel goes in again
      self.out = self.out + dt if self.side * car_curvature < OUT else 0.
    blinker = 0. if left == right else 1. if right else -1.
    if blinker != self.blinker and blinker != 0.:
      self.new_blinker = True  # the driver wants another turn
    self.blinker = blinker

    target = 0.
    if on and self.road is not None and t - self.road_t < FRESH and t - self.corner_t < AFTER and self.out >= OUT_TIME and v < SPEED_MAX and not self.new_blinker:
      streets = self.road[2] if self.side > 0. else self.road[1]
      wanted = blinker == self.side and any(d - v * (t - self.road_t) < SIDE_STREET for d in streets[:1])
      if not wanted:
        target = max(self.side * curvature - self.allowed(), 0.)
    self.cut += min(max(target - self.cut, -FADE * dt), FADE * dt)
    asked = self.side * curvature
    return self.side * max(asked - self.cut, min(asked, 0.)) if self.cut > 0. else curvature
