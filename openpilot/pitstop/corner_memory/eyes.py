"""
Fixed points in a small picture and 128 numbers for each, to find the same house corner or pole again on another day. Plain numpy: the device
has neither OpenCV nor scipy. It only works upright and from about the same way, which is all a car on its own street needs.
"""
import numpy as np

HEIGHT, WIDTH = 330, 526  # the size of the small video
KEEP = 0.8  # of the height: below is the hood
POINTS = 700
BORDER = 12
WEAKEST = 2e-3
AROUND = np.array([(y, x) for y in (-7.5, -2.5, 2.5, 7.5) for x in (-7.5, -2.5, 2.5, 7.5)])


def shrink(big: np.ndarray) -> np.ndarray:
  """The camera's grey picture in the size of the small video, every pixel an average of those around it"""
  g = big.astype(np.float32)
  for axis, size in ((0, HEIGHT), (1, WIDTH)):
    n = g.shape[axis]
    scale = n / size
    if scale <= 1.:
      raise ValueError("the picture is too small")
    middle = (np.arange(size) + .5) * scale - .5
    first = np.floor(middle - scale).astype(int) + 1
    at = first[:, None] + np.arange(int(np.ceil(2 * scale)))
    w = np.maximum(1 - np.abs(at - middle[:, None]) / scale, 0.).astype(np.float32)
    w /= w.sum(1, keepdims=True)
    at = np.clip(at, 0, n - 1)
    g = sum(g[at[:, i]] * w[:, i, None] if axis == 0 else g[:, at[:, i]] * w[:, i] for i in range(at.shape[1]))
  return g


def mean_over(g: np.ndarray, size: int) -> np.ndarray:
  """The average of the size x size field around every pixel, mirrored at the edge"""
  if size < 10:  # adding a few shifted pictures is faster
    half = size // 2
    for axis in (0, 1):
      wide = np.pad(g, [(half, half) if a == axis else (0, 0) for a in (0, 1)], mode="symmetric")
      n = g.shape[axis]
      total = (wide[:n] if axis == 0 else wide[:, :n]).copy()
      for i in range(1, size):
        total += wide[i:i + n] if axis == 0 else wide[:, i:i + n]
      g = total / np.float32(size)
    return g
  for axis in (0, 1):
    half = size // 2
    wide = np.pad(g, [(half + 1, half) if a == axis else (0, 0) for a in (0, 1)], mode="symmetric")
    # one more in front than needed: the running sum starts there
    total = np.cumsum(wide, axis=axis, dtype=np.float64)
    ahead, behind = [slice(None)] * 2, [slice(None)] * 2
    ahead[axis], behind[axis] = slice(size, None), slice(0, -size)
    g = ((total[tuple(ahead)] - total[tuple(behind)]) / size).astype(np.float32)
  return g


def soften(g: np.ndarray, sigma: float) -> np.ndarray:
  n = int(4 * sigma + .5)
  k = np.exp(-.5 * (np.arange(-n, n + 1) / sigma) ** 2)
  k = (k / k.sum()).astype(np.float32)
  for axis in (0, 1):
    wide = np.pad(g, [(n, n) if a == axis else (0, 0) for a in (0, 1)], mode="symmetric")
    size = g.shape[axis]
    g = sum(f * (wide[i:i + size] if axis == 0 else wide[:, i:i + size]) for i, f in enumerate(k))
  return g


def highest_over(g: np.ndarray, size: int) -> np.ndarray:
  half = size // 2
  for axis in (0, 1):
    wide = np.pad(g, [(half, half) if a == axis else (0, 0) for a in (0, 1)], mode="symmetric")
    n = g.shape[axis]
    g = np.maximum.reduce([wide[i:i + n] if axis == 0 else wide[:, i:i + n] for i in range(size)])
  return g


def look(picture: np.ndarray, points: int = POINTS) -> tuple[np.ndarray, np.ndarray]:
  """A grey picture of HEIGHT x WIDTH -> (n x 2 places x, y) and (n x 128 numbers)"""
  g = picture[:int(picture.shape[0] * KEEP)].astype(np.float32)
  mean = mean_over(g, 41)
  spread = np.sqrt(np.maximum(mean_over(g * g, 41) - mean * mean, 0.)) + 6.
  g = soften((g - mean) / spread, .8)
  gx, gy = np.zeros_like(g), np.zeros_like(g)
  gx[:, 1:-1] = g[:, 2:] - g[:, :-2]
  gy[1:-1] = g[2:] - g[:-2]
  a, b, c = mean_over(gx * gx, 5), mean_over(gx * gy, 5), mean_over(gy * gy, 5)
  corner = (a + c) / 2 - np.sqrt(((a - c) / 2) ** 2 + b * b)
  peak = (corner == highest_over(corner, 7)) & (corner > WEAKEST)
  peak[:BORDER] = peak[-BORDER:] = False
  peak[:, :BORDER] = peak[:, -BORDER:] = False
  y, x = np.nonzero(peak)
  best = np.argsort(-corner[y, x])
  # spread over the picture: the best of each of 8 x 4 fields first
  part = (y[best] * 4 // g.shape[0]) * 8 + x[best] * 8 // g.shape[1]
  rank = np.zeros(len(best), int)
  for q in range(32):
    here = np.flatnonzero(part == q)
    rank[here] = np.arange(len(here))
  best = best[np.argsort(rank, kind="stable")[:points]]
  y, x = y[best], x[best]
  if not len(y):
    return np.zeros((0, 2), np.float32), np.zeros((0, 128), np.float32)

  def at(i, j):
    return corner[y + i, x + j]
  dx = (at(0, 1) - at(0, -1)) / np.maximum(2 * (2 * at(0, 0) - at(0, 1) - at(0, -1)), 1e-6)
  dy = (at(1, 0) - at(-1, 0)) / np.maximum(2 * (2 * at(0, 0) - at(1, 0) - at(-1, 0)), 1e-6)
  fx, fy = x + np.clip(dx, -.5, .5), y + np.clip(dy, -.5, .5)

  # how much of the picture's change goes in each of 8 directions, in 4 x 4 fields around the point
  turn, strength = (np.arctan2(gy, gx) * 8 / (2 * np.pi)) % 8, np.hypot(gx, gy)
  low, share = turn.astype(int) % 8, turn - np.floor(turn)
  maps = np.zeros((8, *g.shape), np.float32)
  rows, cols = np.arange(g.shape[0])[:, None], np.arange(g.shape[1])[None]
  maps[low, rows, cols] = strength * (1 - share)
  maps[(low + 1) % 8, rows, cols] += strength * share
  for q in range(8):
    maps[q] = mean_over(maps[q], 5)
  py = np.clip(np.rint(fy[:, None] + AROUND[:, 0]).astype(int), 0, g.shape[0] - 1)
  px = np.clip(np.rint(fx[:, None] + AROUND[:, 1]).astype(int), 0, g.shape[1] - 1)
  numbers = maps[:, py, px].transpose(1, 2, 0).reshape(len(y), -1)
  numbers /= np.linalg.norm(numbers, axis=1, keepdims=True) + 1e-6
  numbers = np.minimum(numbers, .2)
  numbers /= np.linalg.norm(numbers, axis=1, keepdims=True) + 1e-6
  return np.c_[fx, fy].astype(np.float32), numbers.astype(np.float32)
