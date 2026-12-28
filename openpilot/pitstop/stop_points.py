"""
Stop signs and traffic lights from OpenStreetMap, for a warning before them (stop_warning.py).

Only where they are, never what a light shows. Many stop signs are missing on the map, so no warning means nothing. The offline maps don't have
them, so PitStop asks OpenStreetMap (Overpass) for each downloaded map square, while the car is parked and online, once every REFRESH_DAYS.
"""
import json
import logging
import math
import os
import time
import urllib.parse
import urllib.request
from bisect import bisect_left
from contextlib import suppress
from itertools import pairwise

from openpilot.common.utils import atomic_write

from .base import PitStopBase
from .constants import PITSTOP_DATA_DIR
from .mapd_tiles import TILE_DEG, meters, tile_id, tile_key

logger = logging.getLogger("pitstop")

SWITCH = "StopSignWarning"
STOPS_DIR = os.path.join(PITSTOP_DATA_DIR, "stops")
OVERPASS = "https://overpass-api.de/api/interpreter"
USER_AGENT = "openpilot-pitstop/1.0"
MAX_BYTES = 20_000_000
MAX_SQUARES = 60  # a whole state would be hundreds of requests to a free service: the squares nearest to the car
REFRESH_DAYS = 90.
RETRY_S = 1800.
PAUSE_S = 10.  # between two squares

STOP, LIGHT = "stop", "light"
KINDS = {"stop": STOP, "traffic_signals": LIGHT}
ON_ROAD_M = 8.  # a sign this close to the road ahead stands on it
AT_CROSSING_M = 6.  # a node on the crossing itself is for every road there
BEFORE_CROSSING_M = 45.  # one before a crossing is for the cars driving toward that crossing
SAME_M = 40.  # the lights of one crossing are one


def query(key) -> str:
  lat, lon = key
  box = f"{lat:.2f},{lon:.2f},{lat + TILE_DEG:.2f},{lon + TILE_DEG:.2f}"
  return f'[out:json][timeout:60];(node["highway"="stop"]({box});node["highway"="traffic_signals"]({box}););out body;'


def parse(data: dict) -> list[list]:
  """[latitude, longitude, kind, whether all roads stop there]"""
  if data.get("remark"):  # Overpass ran out of time or memory, and gives what it had
    raise ValueError("incomplete answer")
  out = []
  for e in data["elements"]:
    tags = e.get("tags") or {}
    kind = KINDS.get(tags.get("highway"))
    if kind is not None:
      out.append([round(float(e["lat"]), 6), round(float(e["lon"]), 6), kind, tags.get("stop") == "all" or kind == LIGHT])
  return sorted(out)


class StopStore:
  def __init__(self, folder: str = STOPS_DIR):
    self.folder = folder
    self.cache: dict = {}

  def path(self, key) -> str:
    return os.path.join(self.folder, tile_id(key) + ".json")

  def age_days(self, key) -> float:
    try:
      return (time.time() - os.stat(self.path(key)).st_mtime) / 86400.
    except OSError:
      return math.inf

  def save(self, key, stops: list) -> None:
    os.makedirs(self.folder, exist_ok=True)
    with atomic_write(self.path(key), overwrite=True) as f:
      json.dump(stops, f)
    self.cache.pop(key, None)

  def square(self, key) -> list:
    if key not in self.cache:
      stops: list = []
      with suppress(OSError, ValueError):
        with open(self.path(key)) as f:
          stops = json.load(f)
      if len(self.cache) > 8:
        self.cache.clear()
      self.cache[key] = stops
    return self.cache[key]

  def near(self, here, margin: float = 0.004) -> list:
    """Around a place, also over the edge of its square."""
    keys = {tile_key(here[0] + a, here[1] + b) for a in (-margin, margin) for b in (-margin, margin)}
    out = []
    for key in keys:
      stops = self.square(key)
      i = bisect_left(stops, [here[0] - margin])
      while i < len(stops) and stops[i][0] < here[0] + margin:
        if abs(stops[i][1] - here[1]) < 1.6 * margin:
          out.append(stops[i])
        i += 1
    return out


def along(path, p) -> tuple[float, float]:
  """(m along the path, m beside it) of a place. path: [(place, m along)]."""
  kx = math.cos(math.radians(p[0]))
  best = (math.inf, math.inf)
  for (a, da), (b, db) in pairwise(path):
    dx, dy = (b[1] - a[1]) * kx, b[0] - a[0]
    px, py = (p[1] - a[1]) * kx, p[0] - a[0]
    length = dx * dx + dy * dy
    f = min(max((px * dx + py * dy) / length, 0.), 1.) if length else 0.
    off = meters(p, (a[0] + dy * f, a[1] + (b[1] - a[1]) * f))
    if off < best[1]:
      best = (da + (db - da) * f, off)
  return best


def stops_ahead(path, crossings: list[float], stops: list, minor: dict[float, bool]) -> dict[str, float]:
  """m to the next stop sign and traffic light for the car. crossings: m along the path. minor: at which of them the car's road is the smaller one.

  A sign stands a little before the crossing it is for, so the same road has one for each way: the car's is the one with its crossing close
  ahead, the other's has it close behind."""
  out: dict[str, float] = {}
  if len(path) < 2:
    return out
  for lat, lon, kind, everyone in stops:
    d, off = along(path, (lat, lon))
    if off > ON_ROAD_M or d <= 0.:
      continue
    here = next((c for c in crossings if abs(c - d) <= AT_CROSSING_M), None)
    if here is not None:
      if not everyone and not minor.get(here, False):
        continue  # on the crossing, and the map doesn't say for whom
    else:
      ahead = min((c - d for c in crossings if c > d), default=math.inf)
      behind = min((d - c for c in crossings if c < d), default=math.inf)
      if ahead > BEFORE_CROSSING_M or behind < ahead:
        continue
    out[kind] = min(out.get(kind, math.inf), d)
  if LIGHT in out and STOP in out and abs(out[LIGHT] - out[STOP]) < SAME_M:
    del out[STOP]  # where there is a light, the light counts
  return out


class StopsMixin(PitStopBase):
  """PitStop's part: gets the squares while parked."""
  _stops: StopStore

  def stops_setup(self, store: StopStore | None = None, pause=time.sleep) -> None:
    self._stops = store or StopStore()
    self._stops_retry = 0.
    self._stops_pause = pause

  def _stops_fetch(self, key) -> list:
    body = urllib.parse.urlencode({"data": query(key)}).encode()
    request = urllib.request.Request(OVERPASS, body, {"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=90) as r:
      data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
      raise ValueError("answer too big")
    return parse(json.loads(data))

  def stops_wanted(self) -> list:
    """The squares with offline maps that are missing or old, nearest to the car first."""
    keys = list(self._tiles.coverage())
    here = getattr(self, "_nav_position", None)
    if here:
      keys.sort(key=lambda k: meters((k[0] + TILE_DEG / 2, k[1] + TILE_DEG / 2), (here["latitude"], here["longitude"])))
    else:
      keys.sort()
    return [k for k in keys[:MAX_SQUARES] if self._stops.age_days(k) > REFRESH_DAYS]

  def stops_step(self) -> bool:
    """One square. False when there is nothing to do now."""
    if not self.params.get_bool(SWITCH) or not self.params.get_bool("IsOffroad") or self._tesla_metered() or time.monotonic() < self._stops_retry:
      return False
    wanted = self.stops_wanted()
    if not wanted:
      return False
    try:
      stops = self._stops_fetch(wanted[0])
    except (OSError, ValueError, KeyError, TypeError) as e:
      logger.info(f"[STOPS] not now: {type(e).__name__}")
      self._stops_retry = time.monotonic() + RETRY_S
      return False
    self._stops.save(wanted[0], stops)
    logger.info(f"[STOPS] {len(stops)} signs and lights, {len(wanted) - 1} squares to go")
    return True

  def _stops_loop(self) -> None:
    while True:
      try:
        more = self.stops_step()
      except Exception:
        logger.exception("[STOPS] failed")
        more = False
      self._stops_pause(PAUSE_S if more else 60.)
