"""
One clean way out of several drives through the same corner. NOT CONNECTED TO THE CAR, like follow.py.

One drive alone may have gone around a parked car or cut the corner. Two that agree before and after the turn say where the lane is. In the turn itself
people drive differently by meters; there it is the roundest line that goes with all of them.

Meters, all ways in the same frame.
"""
import math

import numpy as np

STEP = .25  # m
BACK, ON = 35., 35.  # m kept before and after the middle of the turn: people come back to their lane late
BEFORE, AFTER = (30., 20.), (14., 22.)  # m from the middle: where they have to agree, on the straight parts
HALF_A_LANE = 1.75  # m
DIRECTION = math.radians(15.)
ENOUGH = 2
ROUND, FREE = 400., .03  # how much roundness counts, and the drives in the turn
IN_TURN = (.06, .9)  # share of the turn
END = 3.  # m left off at both ends


def even(way: np.ndarray) -> np.ndarray:
  """a point every STEP"""
  far = np.r_[0., np.cumsum(np.hypot(*np.diff(way, axis=0).T))]
  new = np.r_[True, np.diff(far) > 1e-3]
  at = np.arange(0., far[-1], STEP)
  return np.c_[np.interp(at, far[new], way[new, 0]), np.interp(at, far[new], way[new, 1])]


def headings(way: np.ndarray) -> np.ndarray:
  d = np.gradient(way, axis=0)
  return np.unwrap(np.arctan2(d[:, 1], d[:, 0]))


def cut(way: np.ndarray, side: int) -> np.ndarray | None:
  """The part around the first turn to that side, its middle always at the same place. None without a whole turn"""
  way = even(np.asarray(way, float))
  back, on = int(BACK / STEP), int(ON / STEP)
  if len(way) < on + int(BEFORE[0] / STEP):
    return None
  h = headings(way) * side
  reach = int(26. / STEP)
  turned = h[reach:] - h[:-reach]
  far = np.flatnonzero(turned > math.radians(60.))
  if not len(far):
    return None
  a = int(far[0]) + int(turned[far[0]:far[0] + reach].argmax())
  middle = a + int(np.flatnonzero(h[a:a + reach + 1] - h[a] >= turned[a] / 2)[0])
  if middle < int(BEFORE[0] / STEP) or middle + int(AFTER[1] / STEP) >= len(way):
    return None
  # shorter at its ends: goes on straight there, those points say nothing
  out = np.full((back + on + 1, 2), np.nan)
  lo, hi = max(middle - back, 0), min(middle + on + 1, len(way))
  out[lo - middle + back:hi - middle + back] = way[lo:hi]
  return out


def _beside(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
  """m that a lies beside b in the middle, and rad between them"""
  a, b = a[~np.isnan(a[:, 0])], b[~np.isnan(b[:, 0])]
  h = headings(b)
  n = np.hypot(a[:, None, 0] - b[None, :, 0], a[:, None, 1] - b[None, :, 1]).argmin(1)
  side = -(a[:, 0] - b[n, 0]) * np.sin(h[n]) + (a[:, 1] - b[n, 1]) * np.cos(h[n])
  turn = (headings(a) - h[n] + math.pi) % (2 * math.pi) - math.pi
  return float(np.median(side)), float(np.median(turn))


def same(a: np.ndarray, b: np.ndarray) -> bool:
  middle = int(BACK / STEP)
  for p, q in ((-BEFORE[0], -BEFORE[1]), AFTER):
    part = slice(middle + int(p / STEP), middle + int(q / STEP))
    if np.isnan(a[part]).any() or np.isnan(b[part]).any():
      return False
    one, two = _beside(a[part], b), _beside(b[part], a)
    side, turn = (one[0] - two[0]) / 2, (one[1] - two[1]) / 2  # the same answer for a and b as for b and a
    if abs(side) > HALF_A_LANE or abs(turn) > DIRECTION:
      return False
  return True


def combine(ways: list[np.ndarray], side: int) -> tuple[np.ndarray, int] | None:
  """-> (the way, how many drives are in it), or None when fewer than ENOUGH of them agree"""
  parts = [p for p in (cut(w, side) for w in ways) if p is not None]
  if len(parts) < ENOUGH:
    return None
  friends = [[q for q in parts if q is p or same(q, p)] for p in parts]
  best = max(friends, key=len)
  if len(best) < ENOUGH:
    return None
  # start from the most complete one, then every point goes to the middle of what all of them drove there
  p = max(best, key=lambda q: np.count_nonzero(~np.isnan(q[:, 0]))).copy()
  p = p[~np.isnan(p[:, 0])]
  n = len(p)
  h = headings(p) * side
  share = np.clip((h - h[:int(8. / STEP)].mean()) / max(h[-int(6. / STEP):].mean() - h[:int(8. / STEP)].mean(), .5), 0., 1.)
  weight = np.where((share > IN_TURN[0]) & (share < IN_TURN[1]), FREE, 1.)
  third = np.zeros((n - 3, n))
  for i in range(n - 3):
    third[i, i:i + 4] = -1., 3., -3., 1.
  bend = ROUND * third.T @ third
  others = [q[~np.isnan(q[:, 0])] for q in best]
  for _ in range(8):
    to, count = np.zeros_like(p), np.zeros(n)
    for q in others:
      d = np.hypot(p[:, None, 0] - q[None, :, 0], p[:, None, 1] - q[None, :, 1])
      k = d.argmin(1)
      ok = (d[np.arange(n), k] < 6.) & (k > 0) & (k < len(q) - 1)
      to[ok] += q[k[ok]]
      count += ok
    known = count > 0
    to[known] /= count[known][:, None]
    w = np.where(known, weight, 0.) + 1e-6
    p = np.linalg.solve(bend + np.diag(w), w[:, None] * np.where(known[:, None], to, p))
    far = np.r_[0., np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    at = np.linspace(0., far[-1], n)
    p = np.c_[np.interp(at, far, p[:, 0]), np.interp(at, far, p[:, 1])]
  # nothing holds the line at its very ends
  held = np.flatnonzero(known)
  edge = int(END / STEP)
  return p[held[0] + edge:held[-1] + 1 - edge], len(best)
