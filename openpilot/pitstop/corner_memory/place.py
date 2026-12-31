"""
Where is the car on a street it knows? Landmarks with their place from an earlier drive, and the pictures of this one. The car's own way between the
pictures is known from its wheels and gyro, so all of them vote together on one place: x, y and an angle.
"""
import math

import numpy as np

RATIO = 0.9
SPAN, ANGLE = 12., 8.  # m and deg searched around the first guess
FAR = 80.  # m, landmarks beyond do not count
BLOCK = 32  # places at once
SECOND = 3.  # m, a second place has to be this far from the first


def pairs(seen: np.ndarray, known: np.ndarray, ratio: float = RATIO) -> tuple[np.ndarray, np.ndarray]:
  """Which point is which landmark: clear winners, in both directions"""
  if not len(seen) or len(known) < 2:
    return np.zeros(0, int), np.zeros(0, int)
  same = seen @ known.T
  best, n = same.argmax(1), np.arange(len(same))
  first, back = same[n, best].copy(), same.argmax(0)
  same[n, best] = -1.
  second = same.max(1)
  ok = (np.sqrt(np.maximum(2 - 2 * first, 0.)) < ratio * np.sqrt(np.maximum(2 - 2 * second, 0.))) & (back[best] == n)
  k = np.flatnonzero(ok)
  return k, best[k]


def _votes(rays, marks, cams, angle, tx, ty, tol):
  """How well every ray fits at every place: 1 on its landmark, 0 from tol (rad) on. -> places x rays"""
  c, s = math.cos(angle), math.sin(angle)
  rx, ry = c * rays[:, 0] - s * rays[:, 1], s * rays[:, 0] + c * rays[:, 1]
  mx, my = marks[:, 0] - (c * cams[:, 0] - s * cams[:, 1]), marks[:, 1] - (s * cams[:, 0] + c * cams[:, 1])
  up, up2 = marks[:, 2] * rays[:, 2], marks[:, 2] ** 2
  least = np.float32((1 - tol * tol / 2) ** 2)
  out = np.zeros((len(tx), len(rays)), np.float32)
  for i in range(0, len(tx), BLOCK):  # small pieces stay in the processor's own memory
    dx, dy = mx - tx[i:i + BLOCK, None], my - ty[i:i + BLOCK, None]
    far = dx * dx + dy * dy + up2
    along = dx * rx + dy * ry + up
    # most places do not fit at all: only the others get the root and the division
    k = np.flatnonzero((along > 0.) & (along * along > least * far) & (far < FAR * FAR))
    if len(k):
      cos = along.ravel()[k] / np.sqrt(np.maximum(far.ravel()[k], 1e-6))
      out[i:i + BLOCK].ravel()[k] = np.maximum(1 - np.maximum(2 - 2 * cos, 0.) / (tol * tol), 0.) ** 2
  return out


def find(rays, marks, cams, span: float = SPAN, angle: float = ANGLE) -> tuple[np.ndarray, float, float]:
  """All in meters around the same point, rays of length 1. -> (angle, x, y) of the car's way in the known street, votes, how clear against a second place"""
  rays, marks, cams = (np.asarray(q, np.float32) for q in (rays, marks, cams))
  g = np.arange(-span, span + .1, 1.)
  tx, ty = (q.ravel().astype(np.float32) for q in np.meshgrid(g, g, indexing="ij"))
  angles = np.radians(np.arange(-angle, angle + .1, 1.))
  score = np.array([_votes(rays, marks, cams, a, tx, ty, .03).sum(1) for a in angles])
  i, j = np.unravel_index(score.argmax(), score.shape)
  far = (tx - tx[j]) ** 2 + (ty - ty[j]) ** 2 > SECOND ** 2
  clear = float(score[i, j] / max(score[:, far].max(), 1e-6))
  at = np.array([angles[i], tx[j], ty[j]])
  for da, dd, tol in ((.0087, .5, .015), (.0044, .25, .01), (.002, .1, .006), (.001, .04, .006)):
    for _ in range(3):
      gx, gy = (q.ravel() for q in np.meshgrid(at[1] + dd * np.arange(-2, 3), at[2] + dd * np.arange(-2, 3), indexing="ij"))
      score = np.array([_votes(rays, marks, cams, at[0] + da * q, gx, gy, tol).sum(1) for q in (-1, 0, 1)])
      i, j = np.unravel_index(score.argmax(), score.shape)
      new = np.array([at[0] + da * (i - 1), gx[j], gy[j]])
      if np.allclose(new, at):
        break
      at = new
  return at, float(_votes(rays, marks, cams, at[0], at[1:2], at[2:3], .006).sum()), clear
