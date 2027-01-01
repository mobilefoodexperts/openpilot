"""
Steers a corner the way it was driven before. NOT CONNECTED TO THE CAR: nothing outside the tests and the simulator uses it (Dec 30, 2026).
free.py tells it about parked cars the radar sees. That is no promise that the way is free, above all not of people.

It takes over from the driving model only for a corner with the blinker on, on a place that is known for sure, and only when the car already is on that
way. It lets go, until the next blinker, when the driver's hand is on the wheel, the car is off the way, the model steers against it, or the model never
wanted this turn at all.

Meters and radians in the lesson's frame, positive to the right, as curvature in controlsd.
"""
import math
from collections import deque

import numpy as np

STEP = .1  # m between the points of the way
SMOOTH = 3.5  # m
LAG = .2  # s until the wheel has done what was asked
LOOK, LOOK_TIME = 7., .8  # m and s: how softly it comes back to the way
BLEND = 1.  # s from the model to the memory and back
BEFORE = 12.  # m before the bend it takes over
BEND = math.radians(8.)
START_OFF, START_HEADING = 1., math.radians(12.)
MOST_OFF, MOST_HEADING = 1.5, math.radians(20.)  # farther off the way: let go
SPEED = 8.  # m/s
MOST, SIDEWAYS = .17, 3.  # 1/m, m/s^2, comma's own limit
CALM = 2.2  # m/s^2 sideways, for the speed it asks for
AGAINST, LATE_AGAINST, AGAINST_TIME = .01, .025, .3  # 1/m the other way by the model, the second from WELL_IN on, and s
PLANS = .01  # 1/m, a turn in the model's planned path, some meters ahead
EARLY = math.radians(4.)  # until here the model must have planned or asked for the turn: before the wheel really turns, not in the middle of it
JUDGED, MEANT = math.radians(20.), math.radians(3.)  # this far around, it must have asked for this much itself, or still plan it
WELL_IN = math.radians(45.)  # until here the blinker must stay on
HAND, HAND_TIME = 1., .15  # Nm, s
AFTER = 5.  # m on after the bend


def wrap(a):
  return (a + math.pi) % (2 * math.pi) - math.pi


def soften(v: np.ndarray, sigma: float) -> np.ndarray:
  n = int(4 * sigma + .5)
  k = np.exp(-.5 * (np.arange(-n, n + 1) / sigma) ** 2)
  return np.convolve(np.pad(v, n, mode="edge"), k / k.sum(), mode="valid")


class Way:
  def __init__(self, x: np.ndarray, y: np.ndarray):
    far = np.r_[0., np.cumsum(np.hypot(np.diff(x), np.diff(y)))]
    new = np.r_[True, np.diff(far) > 1e-4]
    at = np.arange(0., far[-1], STEP)
    self.x = soften(np.interp(at, far[new], x[new]), SMOOTH / STEP / 2)
    self.y = soften(np.interp(at, far[new], y[new]), SMOOTH / STEP / 2)
    self.h = np.unwrap(np.arctan2(np.gradient(self.y), np.gradient(self.x)))
    self.k = soften(np.gradient(self.h) / STEP, SMOOTH / STEP)

  def nearest(self, x: float, y: float, h: float, around: int | None = None) -> tuple[int, float, float]:
    """-> point of the way, m beside it (right is positive), rad off its direction"""
    a, b = (0, len(self.x)) if around is None else (max(around - 10, 0), min(around + 40, len(self.x)))
    d = np.hypot(self.x[a:b] - x, self.y[a:b] - y)
    if around is None:  # the way may cross itself
      d = d + 3. * np.abs(wrap(self.h[a:b] - h))
    n = a + int(d.argmin())
    c, s = math.cos(self.h[n]), math.sin(self.h[n])
    return n, -(x - self.x[n]) * s + (y - self.y[n]) * c, wrap(h - self.h[n])


class Follow:
  def __init__(self, x: np.ndarray, y: np.ndarray, side: int):
    """The way of a lesson, side: 1 right, -1 left"""
    self.way, self.side = Way(np.asarray(x, float), np.asarray(y, float)), side
    self.asked: deque = deque(maxlen=100)  # (time, curvature)
    self.reset()

  def reset(self) -> None:
    self.n: int | None = None
    self.first = self.last = 0  # points of the way where the bend begins and ends
    self.share = 0.  # 0: the model steers, 1: the memory
    self.on = self.over = False
    self.why = ""
    self.h0 = self.meant = self.pushed = self.against = 0.
    self.wanted = False
    self.was = 0.

  def speed(self, v: float, braking: float = 1.) -> float:
    """m/s to have now, so that softly braking is enough for the tightest place of the bend"""
    if not self.on or self.n is None:
      return math.inf
    k = np.abs(self.way.k[self.n:self.last + 1])
    if not len(k):
      return math.inf
    there = CALM / np.maximum(k, 1e-4)
    return float(np.sqrt((there + 2. * braking * STEP * np.arange(len(k))).min()))

  def ahead(self, meters: float = 30.) -> np.ndarray:
    """The way from the car on, for free.py"""
    n = self.n or 0
    q = slice(n, n + int(meters / STEP), 5)
    return np.c_[self.way.x[q], self.way.y[q]]

  def _end(self, why: str) -> None:
    self.on, self.over, self.why = False, True, why

  def _begin(self, x: float, y: float, h: float) -> None:
    n, off, turn = self.way.nearest(x, y, h)
    if abs((x - self.way.x[n]) * math.cos(self.way.h[n]) + (y - self.way.y[n]) * math.sin(self.way.h[n])) > STEP:  # before its first or behind its last point
      return
    if self.first == 0:
      bent = np.flatnonzero((self.way.h[n:] - self.way.h[n]) * self.side > BEND)
      if not len(bent):
        return
      self.first = n + int(bent[0])
      rest = np.flatnonzero(np.abs(self.way.h[self.first:] - self.way.h[-1]) > BEND)
      self.last = self.first + (int(rest[-1]) if len(rest) else 0)
    if n < self.first - BEFORE / STEP:
      return
    if n > self.first:
      self._end("late")
    elif abs(off) > START_OFF or abs(turn) > START_HEADING:
      self._end("not on the way")
    else:
      self.on, self.n, self.h0 = True, n, h

  def update(self, x: float, y: float, h: float, model: float, v: float, blinker: int, t: float, dt: float, active: bool, torque: float = 0.,
             blocked: bool = False, plan: float = 0.) -> float:
    """The car's place on the way, what the model asks for, blinker 1 right -1 left, blocked: free.py sees something, plan: the
    curvature of the model's path a few meters ahead. -> the curvature to ask for"""
    if not all(map(math.isfinite, (x, y, h, v, model))):
      self._end("no place")
      self.share = 0.
      return model if math.isfinite(model) else self.asked[-1][1] if self.asked else 0.
    if blinker and not self.was and self.over:
      self.reset()
    self.was = blinker
    self.pushed = self.pushed + dt if abs(torque) > HAND else 0.
    if self.pushed > HAND_TIME or not active:
      self._end("driver" if active else "off")
      self.share = 0.  # at once
    if blocked and (self.on or not self.over):
      self._end("blocked")
    if blocked:
      self.share = 0.  # at once, no slow handing back toward the thing in the way
    if not self.on and not self.over and blinker == self.side and v < SPEED:
      self._begin(x, y, h)
    want = model
    if self.on:
      want = self._steer(x, y, h, model, v, blinker, t, dt, plan)
    self.share = min(self.share + dt / BLEND, 1.) if self.on else max(self.share - dt / BLEND, 0.)
    if not self.on and self.share > 0. and self.asked:
      want = self.asked[-1][1]  # gives it back slowly
    most = min(MOST, SIDEWAYS / max(v, 1.) ** 2)
    k = (1. - self.share) * model + self.share * min(max(want, -most), most)  # its own part is never over the limit
    self.asked.append((t, k))
    return k

  def _steer(self, x: float, y: float, h: float, model: float, v: float, blinker: int, t: float, dt: float, plan: float) -> float:
    way, turned = self.way, wrap(h - self.h0) * self.side
    self.meant += max(model * self.side, 0.) * v * dt
    plans = max(plan, model) * self.side > PLANS if self.side > 0 else min(plan, model) < -PLANS
    self.wanted |= plans
    # late in the turn a model that straightens out is normal, a strong pull the other way is not
    self.against = self.against + dt if model * self.side < -(AGAINST if turned < WELL_IN else LATE_AGAINST) else 0.
    self.n, off, turn = way.nearest(x, y, h, self.n)
    if math.hypot(x - way.x[self.n], y - way.y[self.n]) > MOST_OFF or abs(turn) > MOST_HEADING:
      self._end("off the way")
    elif v > SPEED + 1.:
      self._end("fast")
    elif blinker != self.side and turned < WELL_IN:
      self._end("blinker")
    elif self.against > AGAINST_TIME:
      self._end("model against it")
    elif turned > EARLY and not self.wanted:
      self._end("model does not plan it")
    elif turned > JUDGED and self.meant < MEANT and not plans:
      self._end("model never wanted it")
    elif self.n > self.last + AFTER / STEP or self.n >= len(way.x) - 15:
      self._end("done")
    # where the car is when the wheel has done what was asked already
    last, k = t - LAG, model
    for s, q in [p for p in self.asked if p[0] >= t - LAG]:
      h += v * k * (s - last)
      x += v * math.cos(h) * (s - last)
      y += v * math.sin(h) * (s - last)
      last, k = s, q
    h += v * k * (t - last)
    x += v * math.cos(h) * (t - last)
    y += v * math.sin(h) * (t - last)
    n, off, turn = way.nearest(x, y, h, self.n)
    look = max(LOOK, LOOK_TIME * v)
    return float(way.k[n] - turn / look - off / look ** 2)
