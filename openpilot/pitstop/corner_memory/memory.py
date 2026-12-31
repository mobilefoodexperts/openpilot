"""
The car remembers corners: how the driver took them by hand, and what stands there. The next time it knows its place on that way to well under a meter.
This only learns, recognizes and writes down how far the remembered way was from the one really driven. It steers nothing and sends nothing.

One frame for a drive: x ahead at its start, y to the right, z down, m; angles in rad, positive to the right, as openpilot's curvature.
"""
import json
import math
import os
import shutil
import threading
from collections import deque
from dataclasses import dataclass
from zipfile import BadZipFile

import numpy as np

from openpilot.pitstop.corner_memory import agree, eyes, place

EVERY = 2.5  # m between pictures
SLOW = 12.  # m/s, only up to here
BACK, ON = 34., 40.  # m of a lesson before the corner and after it. agree.py needs the lane after the turn, and people come back to it late
CORNER, IN = math.radians(60.), 26.  # rad turned within these meters is a corner
BEGIN = math.radians(20.)  # from here on the turn counts as begun
BASE = (2., 7.)  # m between two pictures that give a landmark its place
NEAREST, FARTHEST = 3., 70.  # m
MOST_MARKS = 4000
BEFORE = 18.  # m before the turn begins: here the place is worked out, from what was seen until then. It takes the device 1.6 s. As sure as at 6 m
CLOSE, HEADING = 25., math.radians(35.)  # by GPS, to look at a lesson at all
VOTES, CLEAR, HALVES = 15., 1.15, 1.  # 20 times the right corner: 27 votes and more; 90 times a wrong one: 5 at most (Dec 30, 2026)
A_DEGREE = 111195.
SAME, ENOUGH = 15., 3  # m: a corner known this many times is not learned again (by hand and by the car counted apart)
MOST_LESSONS = 400  # about 250 kB each
DISK = 2e9  # bytes that stay free
LIGHT_RATIO = 2.  # day is about 4 times as bright as night, and one is no lesson for the other
MATCHES = 12  # each half of the pictures needs at least this many to have a say
FORGET = 130.  # m after knowing a place without a corner: from 18 m before it to ON meters after it
MOST_NOTES = 2_000_000  # bytes, then a new file; one old one is kept


IN_MEMORY = ("way", "begin", "side", "gps", "by_hand", "light")  # kept in memory; the landmarks are read when needed


@dataclass
class Picture:
  x: float
  y: float
  h: float
  gone: float  # m driven
  points: np.ndarray  # rays in the drive's frame
  numbers: np.ndarray
  light: float  # how bright the picture is


def landmarks(pictures: list[Picture]) -> tuple[np.ndarray, np.ndarray]:
  """Points seen from two places get their own place: where the two rays meet"""
  where, numbers = [], []
  for i, a in enumerate(pictures):
    for b in pictures[i + 1:]:
      if not BASE[0] <= b.gone - a.gone <= BASE[1]:
        continue
      ka, kb = place.pairs(a.numbers, b.numbers, .8)
      if len(ka) < 8:
        continue
      ra, rb = a.points[ka], b.points[kb]
      pa, w = np.array([a.x, a.y, 0.]), np.array([b.x - a.x, b.y - a.y, 0.])
      d, p, q = (ra * rb).sum(1), ra @ w, rb @ w
      apart = np.maximum(1 - d * d, 1e-9)
      ta, tb = (p - d * q) / apart, (d * p - q) / apart
      one, two = pa + ta[:, None] * ra, pa + w + tb[:, None] * rb
      ok = (apart > math.sin(math.radians(1.2)) ** 2) & (ta > NEAREST) & (ta < FARTHEST) & (tb > 1.) & \
           (np.linalg.norm(one - two, axis=1) < .02 * ta + .05)
      where.append(((one + two) / 2)[ok])
      numbers.append(a.numbers[ka[ok]])
  if not where:
    return np.zeros((0, 3), np.float32), np.zeros((0, 128), np.float32)
  where, numbers = np.concatenate(where), np.concatenate(numbers)
  k = np.random.default_rng(0).permutation(len(where))[:MOST_MARKS]
  return where[k].astype(np.float32), numbers[k].astype(np.float32)


def turned(h1: float, h0: float) -> float:
  return (h1 - h0 + math.pi) % (2 * math.pi) - math.pi


class CornerMemory:
  def __init__(self, folder: str, rays_of, note=None):
    """rays_of(points in the small picture) -> rays (ahead, right, down) in the car's frame"""
    self.folder, self.rays_of, self.note = folder, rays_of, note or (lambda entry: None)
    self.lessons: list[dict] = []
    self.lock = threading.Lock()  # the way comes in while a picture is worked on
    self.load()
    self.reset()

  def reset(self) -> None:
    """A new drive"""
    with self.lock:
      self.x = self.y = self.h = self.gone = 0.
      self.way: deque = deque(maxlen=6000)  # (gone, x, y, h, driver steers)
      self.moments: deque = deque(maxlen=200)  # (time, x, y, h, gone), for the moment a picture was taken
      self.pictures: deque[Picture] = deque(maxlen=40)
      self.gps: deque = deque(maxlen=60)  # (gone, lat, lon, bearing, h, x, y)
      self.last_corner = -math.inf
      self.settled = 0.  # m, corners up to here are done
      self.tried: dict[str, float] = {}
      self.waiting: list[dict] = []  # recognized, the real way still to come

  def load(self) -> None:
    os.makedirs(self.folder, exist_ok=True)
    for name in sorted(os.listdir(self.folder)):
      if name.endswith(".npz"):
        try:
          with np.load(os.path.join(self.folder, name)) as z:
            self.lessons.append({"name": name[:-4], **{k: z[k] for k in IN_MEMORY}})
        except (OSError, ValueError, KeyError, EOFError, BadZipFile):
          continue

  # what the car does
  def drive(self, v: float, curvature: float, dt: float, by_hand: bool, t: float = 0.) -> None:
    """t: s, the time of this position"""
    with self.lock:
      step = max(v, 0.) * dt
      self.h += step * curvature
      self.x += step * math.cos(self.h)
      self.y += step * math.sin(self.h)
      self.gone += step
      self.moments.append((t, self.x, self.y, self.h, self.gone))
      if not self.way or self.gone - self.way[-1][0] > .1:
        self.way.append((self.gone, self.x, self.y, self.h, by_hand))

  def position(self, lat: float, lon: float, bearing_deg: float) -> None:
    with self.lock:
      self.gps.append((self.gone, lat, lon, math.radians(bearing_deg), self.h, self.x, self.y))

  def here(self) -> tuple[float, float, float, float]:
    """(x, y, h, m driven) now"""
    with self.lock:
      return self.x, self.y, self.h, self.gone

  def where(self, t: float) -> tuple[float, float, float, float] | None:
    """The same at the time a picture was taken. Half a meter off is enough to lose most landmarks"""
    with self.lock:
      m = list(self.moments)
    i = next((k for k in range(len(m) - 1, 0, -1) if m[k - 1][0] <= t <= m[k][0]), None)
    if i is None:
      return None
    a, b = m[i - 1], m[i]
    f = (t - a[0]) / max(b[0] - a[0], 1e-6)
    x, y, h, gone = (p + f * (q - p) for p, q in zip(a[1:], b[1:], strict=True))
    return x, y, h, gone

  def wants_picture(self, v: float) -> bool:
    return 1. < v < SLOW and (not self.pictures or self.gone - self.pictures[-1].gone >= EVERY)

  def picture(self, grey: np.ndarray, at: tuple[float, float, float, float] | None = None) -> None:
    """at: where() it was taken"""
    x, y, h, gone = at or self.here()
    points, numbers = eyes.look(grey)
    if not len(points):
      return
    r = self.rays_of(points)
    c, s = math.cos(h), math.sin(h)
    r = np.c_[c * r[:, 0] - s * r[:, 1], s * r[:, 0] + c * r[:, 1], r[:, 2]]
    self.pictures.append(Picture(x, y, h, gone, r, numbers, float(grey.mean())))
    self._recognize()

  # learning
  def _here(self, gone: float):
    """(lat, lon, bearing of the frame's x axis) of a place driven, from the nearest GPS position"""
    with self.lock:
      known = list(self.gps)
    if not known:
      return None
    g = min(known, key=lambda q: abs(q[0] - gone))
    return g if abs(g[0] - gone) < 15. else None

  def settle(self) -> None:
    """Look for corners finished since the last call"""
    with self.lock:
      gone = self.gone
      if gone - self.settled < .5:
        return
      w = np.array(self.way)
    for at in np.arange(self.settled + .5, gone + 1e-6, .5):
      self._corner(w[:np.searchsorted(w[:, 0], at, side="right")], float(at))
      self.settled = float(at)

  def _corner(self, w: np.ndarray, gone: float) -> None:
    """Was there a corner that ended ON meters before gone?"""
    if len(w) < 50:
      return
    end = np.searchsorted(w[:, 0], gone - ON)
    start = np.searchsorted(w[:, 0], gone - ON - IN)
    if end >= len(w) or end - start < 20 or w[start, 0] < self.last_corner:
      return
    h = w[start:end + 1, 3] - w[start, 3]
    if abs(h[-1]) < CORNER:
      return
    self.last_corner = w[end, 0]
    side = math.copysign(1., h[-1])
    begin = start + int(np.flatnonzero(h * side > BEGIN)[0])
    self._compare(w, begin, side)
    by_hand = bool(w[begin:end + 1, 4].mean() > .98)  # only these show how it should be driven; the others still help to know the place
    first = np.searchsorted(w[:, 0], w[begin, 0] - BACK)
    seen = [p for p in self.pictures if w[first, 0] <= p.gone <= w[begin, 0] + 6.]
    gps = self._here(w[begin, 0])
    if len(seen) < 6 or gps is None or len(self.lessons) >= MOST_LESSONS or shutil.disk_usage(self.folder).free < DISK:
      return
    light = float(np.median([p.light for p in seen]))
    if self._known(w[begin], by_hand, light) >= ENOUGH:
      return
    marks, numbers = landmarks(seen)
    if len(marks) < 100:
      return
    at = w[begin]
    lesson = {"marks": marks, "numbers": numbers.astype(np.float16), "way": w[first:, :4].astype(np.float32), "begin": np.array(at[:4], np.float64),
              "side": np.array(side), "by_hand": np.array(by_hand), "light": np.array(light),
              "gps": np.array([gps[1], gps[2], gps[3] - gps[4], gps[5], gps[6]], np.float64)}
    name = f"{max((int(q['name']) for q in self.lessons if q['name'].isdigit()), default=-1) + 1:05d}"
    path = os.path.join(self.folder, name)
    while os.path.exists(path + ".npz"):  # one that could not be read stays as it is
      name = f"{int(name) + 1:05d}"
      path = os.path.join(self.folder, name)
    # the car may lose power at any time: only a whole file gets the name
    with open(path + ".part", "wb") as f:
      np.savez(f, **lesson)
      f.flush()
      os.fsync(f.fileno())
    os.replace(path + ".part", path + ".npz")
    self.lessons.append({"name": name, **{k: lesson[k] for k in IN_MEMORY}})
    self.note({"kind": "learned", "lesson": name, "side": side, "marks": len(marks), "by_hand": by_hand})

  def _known(self, begin: np.ndarray, by_hand: bool, light: float) -> int:
    """How many lessons start at this corner, the same way"""
    n = 0
    for lesson in self.lessons:
      if lesson["way"][-1, 0] - lesson["begin"][0] < ON:  # from before Dec 30, 2026: too short to learn the way from
        continue
      a, b = sorted((light + 1., float(lesson["light"]) + 1.))
      if bool(lesson["by_hand"]) != by_hand or b > LIGHT_RATIO * a:
        continue
      g = self._guess(lesson)
      if g is None:
        continue
      a, t = g
      c, s = math.cos(a), math.sin(a)
      x, y = c * begin[1] - s * begin[2] + t[0], s * begin[1] + c * begin[2] + t[1]
      n += math.hypot(x - lesson["begin"][1], y - lesson["begin"][2]) < SAME and abs(turned(begin[3] + a, lesson["begin"][3])) < HEADING
    return n

  # recognizing
  def _guess(self, lesson: dict):
    """The turn and shift from this drive's frame into the lesson's, by GPS alone"""
    with self.lock:
      if not self.gps:
        return None
      _, lat, lon, bearing, h, x, y = self.gps[-1]
    lat0, lon0, north0, gx, gy = lesson["gps"]
    a = (bearing - h) - north0  # both frames against north
    a = (a + math.pi) % (2 * math.pi) - math.pi
    north, east = (lat - lat0) * A_DEGREE, (lon - lon0) * A_DEGREE * math.cos(math.radians(lat0))
    c, s = math.cos(-north0), math.sin(-north0)
    px, py = gx + c * north - s * east, gy + s * north + c * east
    c, s = math.cos(a), math.sin(a)
    return a, np.array([px - (c * x - s * y), py - (s * x + c * y)])

  def _recognize(self) -> None:
    now = self.pictures[-1]
    self.waiting = [q for q in self.waiting if now.gone - q["gone"] < FORGET]
    for lesson in self.lessons:
      name = lesson["name"]
      if now.gone - self.tried.get(name, -math.inf) < 60.:
        continue
      g = self._guess(lesson)
      if g is None:
        return
      a, t = g
      c, s = math.cos(a), math.sin(a)
      x, y = c * now.x - s * now.y + t[0], s * now.x + c * now.y + t[1]
      begin = lesson["begin"]
      dx, dy = begin[1] - x, begin[2] - y
      w = lesson["way"]
      before = np.searchsorted(w[:, 0], begin[0] - 8.)
      if math.hypot(dx, dy) > CLOSE or abs(turned(now.h + a, float(w[before, 3]))) > HEADING:
        continue
      ahead = dx * math.cos(now.h + a) + dy * math.sin(now.h + a)
      if ahead > BEFORE + EVERY:
        continue
      self.tried[name] = now.gone
      found = self.locate(lesson, a, t)
      if found is not None:
        self.waiting.append({"lesson": lesson, "at": found, "gone": now.gone})

  def known_way(self, side: int, by_hand: bool = True) -> tuple[np.ndarray, int] | None:
    """The way through the corner just recognized, in this drive's frame, and how many of the earlier drives agree on it. Nothing in the car uses it"""
    ways = []
    for q in self.waiting:
      lesson = q["lesson"]
      if float(lesson["side"]) != side or (by_hand and not bool(lesson["by_hand"])):
        continue
      (a, t), w = q["at"], lesson["way"]
      c, s = math.cos(a), math.sin(a)
      x, y = w[:, 1] - t[0], w[:, 2] - t[1]
      ways.append(np.c_[c * x + s * y, -s * x + c * y])
    return agree.combine(ways, side)

  def locate(self, lesson: dict, a: float, t: np.ndarray):
    """(turn, shift) into the lesson's frame, or None when it is not sure"""
    pivot = np.array([lesson["begin"][1], lesson["begin"][2], 0.])
    c, s = math.cos(a), math.sin(a)
    rays, marks, cams, which = [], [], [], []
    now = self.pictures[-1]
    try:
      with np.load(os.path.join(self.folder, lesson["name"] + ".npz")) as z:
        known, places = z["numbers"].astype(np.float32), z["marks"]
    except (OSError, ValueError, KeyError, EOFError, BadZipFile):
      return None
    for i, p in enumerate(q for q in self.pictures if now.gone - q.gone < BACK):
      k, m = place.pairs(p.numbers, known)
      if len(k) < 2:
        continue
      r = p.points[k]
      rays.append(np.c_[c * r[:, 0] - s * r[:, 1], s * r[:, 0] + c * r[:, 1], r[:, 2]])
      marks.append(places[m] - pivot)
      cams.append(np.repeat([[c * p.x - s * p.y + t[0] - pivot[0], s * p.x + c * p.y + t[1] - pivot[1], 0.]], len(k), 0))
      which.append(np.full(len(k), i % 2))
    entry = {"kind": "looked", "lesson": lesson["name"], "sure": False}
    if len(rays) < 4:
      self.note(entry)
      return None
    rays, marks, cams, which = (np.concatenate(q) for q in (rays, marks, cams, which))

    def whole(f):
      """the car's place now in the lesson's frame"""
      cc, ss = math.cos(f[0]), math.sin(f[0])
      x, y = c * now.x - s * now.y + t[0] - pivot[0], s * now.x + c * now.y + t[1] - pivot[1]
      return np.array([cc * x - ss * y + f[1], ss * x + cc * y + f[2]])
    f, votes, clear = place.find(rays, marks, cams)
    # how far that is from where GPS put it: a check from outside, nothing depends on it
    from_gps = float(np.hypot(*(whole(f) - whole(np.zeros(3)))))
    entry |= {"votes": round(votes, 1), "clear": round(clear, 2), "from_gps": round(from_gps, 1)}
    if votes < VOTES or clear < CLEAR:
      self.note(entry)
      return None
    # sure only when every other picture says the same as the rest
    apart = math.inf
    if min((which == 0).sum(), (which == 1).sum()) >= MATCHES:
      halves = [whole(place.find(rays[which == q], marks[which == q], cams[which == q])[0]) for q in (0, 1)]
      apart = float(np.hypot(*(halves[0] - halves[1])))
    entry |= {"apart": round(min(apart, 999.), 2), "sure": apart <= HALVES}
    self.note(entry)
    if apart > HALVES:
      return None
    cc, ss = math.cos(f[0]), math.sin(f[0])
    q = np.array([t[0] - pivot[0], t[1] - pivot[1]])
    return a + f[0], np.array([cc * q[0] - ss * q[1] + f[1] + pivot[0], ss * q[0] + cc * q[1] + f[2] + pivot[1]])

  def _compare(self, w: np.ndarray, begin: int, side: float) -> None:
    """The way really driven against the remembered one"""
    for q in self.waiting:
      if not -25. < w[begin, 0] - q["gone"] < 40.:
        continue
      if float(q["lesson"]["side"]) != side:  # it knew the place, but this time the way went elsewhere
        self.note({"kind": "other way", "lesson": q["lesson"]["name"]})
        continue
      (a, t), old = q["at"], q["lesson"]["way"]
      c, s = math.cos(a), math.sin(a)
      real = w[begin:]
      x, y = c * real[:, 1] - s * real[:, 2] + t[0], s * real[:, 1] + c * real[:, 2] + t[1]
      n = np.hypot(x[:, None] - old[None, :, 1], y[:, None] - old[None, :, 2]).argmin(1)
      off = -(x - old[n, 1]) * np.sin(old[n, 3]) + (y - old[n, 2]) * np.cos(old[n, 3])
      self.note({"kind": "compared", "lesson": q["lesson"]["name"], "most": round(float(off[np.abs(off).argmax()]), 2), "end": round(float(off[-1]), 2),
                 "by_hand": round(float(real[:, 4].mean()), 2)})
    self.waiting = []


def note_to(path: str):
  """Lines of json, for the owner's own device"""
  def note(entry: dict) -> None:
    if os.path.exists(path) and os.path.getsize(path) > MOST_NOTES:
      os.replace(path, path + ".old")
    with open(path, "a") as f:
      f.write(json.dumps(entry) + "\n")
  return note
