"""
Manhole covers and metal plates: the radar sees something standing there, the driving model sees nothing, and the car waits in front of it until the
driver presses the gas. This remembers such a place when the radar saw it until the car was almost on it, and the car then drove on over it without
braking. After two times it says so.

NOT CONNECTED TO THE CAR, and not to be: a person who stands on a known cover and whom the model misses looks the same to the radar (Codex, Dec 30,
2026). It is for counting and for words on the screen. It never looks at anything the model sees, and it only knows places, never "all things like this".
"""
import json
import math
import os
from dataclasses import dataclass

A_DEGREE = 111195.
MODEL_SEES = .2  # probability from which it is the model's business
STANDS = .5  # m/s over the ground
STOPPED = .3  # m/s
OVER = 3.  # m ahead of the bumper: the radar's last look before the car is on it
BESIDE = .9  # m to the side at that moment, more is next to the car
FROM = 8.  # m, it was there during the way up to it, it did not walk in later
SAME, HEADING = 3., 25.  # m and deg: the same place, the same way
GOOD = 4.  # m, GPS at least this good
ENOUGH = 2  # times
LOST = 1.  # s without the thing
PASSED = 4.  # m on behind the thing: axle to axle and more
PASS_TIME = 15.  # s for that
MOST = 500


def turn(a: float, b: float) -> float:
  return abs((a - b + 180.) % 360. - 180.)


@dataclass
class Thing:
  track: int
  first: float  # m ahead when it was seen first
  seen: float  # s
  waited: bool = False  # the car stood before it
  gas: bool = False  # and the driver sent it on
  over: bool = False


@dataclass
class Passing:
  place: tuple[float, float, float]  # lat, lon, bearing
  left: float  # m still to drive
  until: float  # s


class FlatSpots:
  def __init__(self, path: str | None = None):
    self.path, self.spots, self.thing = path, [], None
    self.passing: Passing | None = None
    self.t: float | None = None
    # spots: [lat, lon, bearing, times]
    if path and os.path.exists(path):
      try:
        with open(path) as f:
          self.spots = [[float(a), float(b), float(c), int(n)] for a, b, c, n in json.load(f)]
      except (OSError, ValueError, TypeError):
        self.spots = []

  @staticmethod
  def place(lat: float, lon: float, bearing: float, ahead: float, left: float) -> tuple[float, float]:
    b = math.radians(bearing)
    north, east = ahead * math.cos(b) + left * math.sin(b), ahead * math.sin(b) - left * math.cos(b)
    return lat + north / A_DEGREE, lon + east / (A_DEGREE * math.cos(math.radians(lat)))

  def _find(self, lat: float, lon: float, bearing: float) -> list | None:
    for s in self.spots:
      if turn(s[2], bearing) < HEADING and \
         math.hypot((s[0] - lat) * A_DEGREE, (s[1] - lon) * A_DEGREE * math.cos(math.radians(lat))) < SAME:
        return s
    return None

  def update(self, t: float, v: float, gas: bool, brake: bool, lead: tuple | None, gps: tuple | None) -> bool:
    """lead: (track, m ahead, m to the left, its speed, model probability) of a radar point. gps: (lat, lon, bearing, accuracy m) now, a bearing from
    driving, not from standing. -> True: known to lie flat"""
    dt = t - self.t if self.t is not None else 0.
    self.t = t
    self._pass(t, v, brake, dt)
    if self.thing and t - self.thing.seen > LOST:
      self.thing = None  # also when the radar gives the same number to something else later
    if lead is None or not all(map(math.isfinite, lead)):
      return False
    track, ahead, left, speed, prob = lead
    if prob >= MODEL_SEES or abs(speed) > STANDS:
      if self.thing and self.thing.track == track:
        self.thing = None  # it moves, or the model sees it: nothing flat
      return False
    if self.thing is None or self.thing.track != track:
      if self.thing and t - self.thing.seen < LOST and self.thing.waited:
        return False  # another point for a moment
      self.thing = Thing(track, ahead, t)
    q = self.thing
    q.seen = t
    q.waited |= v < STOPPED
    q.gas |= q.waited and gas and not brake
    if brake:
      q.gas = False
    if gps is None or not all(map(math.isfinite, gps)) or not 0. < gps[3] <= GOOD:
      return False
    lat, lon = self.place(gps[0], gps[1], gps[2], ahead, left)
    known = self._find(lat, lon, gps[2])
    if q.gas and not q.over and q.first >= FROM and v > STOPPED and 0. < ahead < OVER and abs(left) < BESIDE:
      q.over = True
      self.passing = Passing((lat, lon, gps[2] % 360.), ahead + PASSED, t + PASS_TIME)
    return bool(known and known[3] >= ENOUGH and q.first >= FROM and abs(left) < BESIDE + .3)

  def _pass(self, t: float, v: float, brake: bool, dt: float) -> None:
    """Did the car really go on over it?"""
    q = self.passing
    if q is None:
      return
    if brake or t > q.until or not 0. <= dt < LOST:
      self.passing = None
      return
    q.left -= max(v, 0.) * dt
    if q.left > 0.:
      return
    self.passing = None
    known = self._find(*q.place)
    if known:
      known[3] += 1
    elif len(self.spots) < MOST:
      self.spots.append([*q.place, 1])
    self._save()

  def _save(self) -> None:
    if not self.path:
      return
    with open(self.path + ".part", "w") as f:
      json.dump(self.spots, f)
    os.replace(self.path + ".part", self.path)
