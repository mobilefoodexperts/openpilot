"""
Is something standing in the remembered way? From the car's radar: it gives distance and side of parked cars, poles and fences directly.
NOT CONNECTED TO THE CAR, like follow.py. "Not blocked" is no promise: the radar can miss things, above all people, and what comes from the side.

Meters and radians, x ahead at the start, y to the right.
"""
import math

import numpy as np

RADAR_AHEAD = 1.5  # m from the camera to the radar in the nose
STANDS = .7  # m/s over the ground
FARTHEST = 40.  # m
CLEAR = 1.4  # m from the middle of the way: half a car with mirrors and a hand's width
SURE = .3  # s in the way before it counts; a ghost is shorter
FORGET = .5  # s not seen
AHEAD = 25.  # m along the way


class FreeWay:
  def __init__(self):
    self.points: dict[int, list[float]] = {}  # track -> x, y, last seen, s in the way (minus: not in it)

  def update(self, tracks, x: float, y: float, h: float, v: float, way: np.ndarray, t: float) -> float | None:
    """tracks: (id, m ahead, m to the left, m/s away from the car). way: n x 2, from the car on. -> m along the way to the first standing thing in it"""
    if len(way) < 2:
      return None
    along = np.r_[0., np.cumsum(np.hypot(*np.diff(way, axis=0).T))]
    c, s = math.cos(h), math.sin(h)
    for name, ahead, left, away in tracks:
      if not (abs(away + v) < STANDS and 0. < ahead < FARTHEST and math.isfinite(left)):
        continue
      d = ahead + RADAR_AHEAD
      px, py = x + d * c + left * s, y + d * s - left * c
      off = np.hypot(way[:, 0] - px, way[:, 1] - py)
      n = int(off.argmin())
      old = self.points.get(name)
      gap = t - old[2] if old else math.inf
      inside = 0 < n < len(way) - 1 and off[n] < CLEAR and along[n] < AHEAD
      since = -1. if not inside else old[3] + gap if old and gap < FORGET and old[3] >= 0. else 0.
      self.points[name] = [px, py, t, since]
    self.points = {k: p for k, p in self.points.items() if t - p[2] < FORGET}
    # also what is not in this very picture: the radar drops things for a moment
    first = None
    for px, py, _, since in self.points.values():
      if since < SURE - 1e-6:
        continue
      off = np.hypot(way[:, 0] - px, way[:, 1] - py)
      n = int(off.argmin())
      if off[n] < CLEAR and along[n] < AHEAD and (first is None or along[n] < first):
        first = float(along[n])
    return first
