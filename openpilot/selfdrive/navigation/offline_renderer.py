"""The same map picture from the road maps already on the device (the Maps page), for when the hosted one does not answer: it needs a comma prime
subscription and internet on the road. Roads only, without bridges."""
import math
from functools import lru_cache
from types import SimpleNamespace

import numpy as np

from openpilot.selfdrive.navigation.renderer import MAJOR, MEDIUM, MINOR, STREET, ZOOM, MapRenderer, mercator

# the class numbers of the tiles (pitstop/mapd_tiles.py CLASSES)
STYLES = {1: MAJOR, 3: MAJOR, 5: MAJOR, 7: MEDIUM, 9: MEDIUM, 8: MINOR, 10: MINOR}


class OfflineRenderer(MapRenderer):
  def __init__(self, store=None):
    if store is None:
      from openpilot.pitstop.mapd_tiles import TileStore
      store = TileStore()
    self.store = store
    self.archive = SimpleNamespace(close=lambda: None)
    self.zoom = ZOOM
    self.roads = lru_cache(maxsize=128)(self._load_roads)

  def covers(self, route: np.ndarray) -> bool:
    return len(route) > 0 and self.store.covered(float(route[0][1]), float(route[0][0]))

  def prefetch(self, route: np.ndarray):
    pass  # read when they are drawn, they are on the device

  def _load_roads(self, x: int, y: int):
    count = 1 << self.zoom
    low, high = np.array([x, y]) / count, np.array([x + 1, y + 1]) / count

    def lat_lon(px, py):
      return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * py)))), px * 360. - 180.
    corners = [lat_lon(px, py) for px in (low[0], high[0]) for py in (low[1], high[1])]
    if not any(self.store.covered(*c) for c in corners):
      return None
    south, north = min(c[0] for c in corners), max(c[0] for c in corners)
    west, east = min(c[1] for c in corners), max(c[1] for c in corners)
    starts, ends, styles, caps = [np.empty((0, 2))], [np.empty((0, 2))], [np.empty(0, int)], [np.empty((0, 2), bool)]
    for road in self.store.roads_near(corners, margin=0.):
      points = road.points
      if len(points) < 2 or max(p[0] for p in points) < south or min(p[0] for p in points) > north or \
         max(p[1] for p in points) < west or min(p[1] for p in points) > east:
        continue
      line = mercator(np.array([(lon, lat) for lat, lon in points], dtype=np.float64))
      a, b = line[:-1], line[1:]
      keep = ((np.maximum(a, b) >= low) & (np.minimum(a, b) <= high)).all(axis=1)
      n = int(keep.sum())
      starts.append(a[keep])
      ends.append(b[keep])
      styles.append(np.full(n, STYLES.get(road.cls, STREET)))
      caps.append(np.zeros((n, 2), dtype=bool))
    s = np.concatenate(starts)
    return s, np.concatenate(ends), np.concatenate(styles), np.zeros(len(s), dtype=int), np.concatenate(caps)
