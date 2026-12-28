"""
The road the car is on, from the offline map: how many lanes go its way, and where the next streets on the left and right are.

It tells a blinker for a turn from one for a lane change when no destination is set (route_turn.py).
"""
import math
import time
from dataclasses import dataclass, field

import openpilot.cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper
from openpilot.common.swaglog import cloudlog

from .mapd_tiles import LINKS, Road, TileStore, bearing, meters
from .stop_points import LIGHT, STOP, SWITCH, StopStore, stops_ahead

LOOK_AHEAD = 200.  # m
SNAP_M = 20.  # the car must be this close to a road
STAY_M = 10.
SNAP_HEADING = 35.  # deg, and drive along it
STRAIGHT = 40.  # deg, a smaller bend is the same road going on
TURN_MAX = 140.  # deg, more is a turn back
ARM_M = 15.  # a street's direction is taken this far from the crossing
SAME_CROSSING_M = 25.  # a divided street crosses in two halves: the turn is at the first the car may enter
NEAR_DEG = 0.004  # about 300 to 440 m
RELOAD_M = 150.
MAX_NODES = 60
SMALL_ROADS = (11, 12, 13)  # unclassified, residential, living street: one lane each way unless the map says more


@dataclass(frozen=True)
class RoadAhead:
  name: str = ""
  lanes: int = 0  # the car's way, 0 unknown
  no_lane_left: bool = False  # nothing on that side going our way: oncoming traffic, or the edge of the road
  no_lane_right: bool = False
  one_way: bool = False
  left: list[float] = field(default_factory=list)  # m to the next streets on that side, nearest first
  right: list[float] = field(default_factory=list)


def angle(a: float, b: float) -> float:
  """b seen from a, -180 to 180, right is positive."""
  return (b - a + 180.) % 360. - 180.


def lanes_our_way(road: Road) -> int:
  if road.oneway:
    # one lane is an on-ramp about to merge, or a street with nobody coming: not a reason to hold a lane change back
    return road.lanes if road.lanes > 1 else 0
  if road.lanes:
    return max(road.lanes // 2, 1)  # an odd one is the turn lane in the middle
  return 1 if road.cls in SMALL_ROADS else 0


def _key(p) -> tuple[int, int]:
  return round(p[0] * 1e6), round(p[1] * 1e6)


class RoadAheadFinder:
  def __init__(self, tiles: TileStore):
    self.tiles = tiles
    self.center = None
    self.on: Road | None = None
    self.roads: list[Road] = []
    self.nodes: dict[tuple, list] = {}
    self.path: list = []  # [(place, m from the car)] of the road ahead
    self.crossings: list[float] = []  # m to the crossings on it
    self.minor: dict[float, bool] = {}  # at which of them our road is the smaller one

  def _load(self, here) -> None:
    if self.center is not None and meters(here, self.center) < RELOAD_M:
      return
    lat, lon = here
    self.roads = [r for r in self.tiles.roads_near([here], NEAR_DEG) if r.cls and r.box[0] < lat + NEAR_DEG and
                  r.box[2] > lat - NEAR_DEG and r.box[1] < lon + 1.5 * NEAR_DEG and r.box[3] > lon - 1.5 * NEAR_DEG]
    self.nodes = {}
    for r in self.roads:
      for i, p in enumerate(r.points):
        self.nodes.setdefault(_key(p), []).append((r, i))
    self.center = here

  def _snap(self, here, heading: float):
    """(road, index of the point ahead, direction, meters to that point) of the road the car drives along."""
    kx = math.cos(math.radians(here[0]))
    best, best_cost = None, math.inf
    for r in self.roads:
      if not (r.box[0] - 3e-4 < here[0] < r.box[2] + 3e-4 and r.box[1] - 4e-4 < here[1] < r.box[3] + 4e-4):
        continue
      for i in range(1, len(r.points)):
        a, b = r.points[i - 1], r.points[i]
        off = angle(heading, bearing(a, b))
        way = 1
        if abs(off) > 90. and not r.oneway:
          off, way = angle(off, 180.), -1
        if abs(off) > SNAP_HEADING:
          continue
        dx, dy = (b[1] - a[1]) * kx, b[0] - a[0]
        px, py = (here[1] - a[1]) * kx, here[0] - a[0]
        length = dx * dx + dy * dy
        f = min(max((px * dx + py * dy) / length, 0.), 1.) if length else 0.
        on = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
        dist = meters(here, on)
        cost = dist + abs(off) / 5.
        # past its end the car is on another road, whatever is still close
        past = (f >= 1. and i == len(r.points) - 1) if way > 0 else (f <= 0. and i == 1)
        if past:
          cost += STAY_M
        elif self.on is not None and (r is self.on or (r.label and r.label == self.on.label)):
          cost -= STAY_M  # not over to a road beside it and back
        if dist < SNAP_M and cost < best_cost:
          ahead = i if way > 0 else i - 1
          best, best_cost = (r, ahead, way, meters(on, r.points[ahead])), cost
    return best

  @staticmethod
  def _arm(road: Road, i: int, way: int) -> float | None:
    """The direction of the road leaving its point i, None where it ends or is one way against us."""
    if way < 0 and road.oneway:
      return None
    start, j, gone = road.points[i], i, 0.
    while 0 <= j + way < len(road.points) and gone < ARM_M:
      gone += meters(road.points[j], road.points[j + way])
      j += way
    return bearing(start, road.points[j]) if j != i else None

  def look(self, lat: float, lon: float, heading: float) -> RoadAhead | None:
    """None without a road here."""
    here = (lat, lon)
    self._load(here)
    snap = self._snap(here, heading)
    self.on = snap[0] if snap else None
    self.path, self.crossings, self.minor = [], [], {}
    if snap is None:
      return None
    road, i, way, gone = snap
    lanes, name = lanes_our_way(road), road.label
    left: list[float] = []
    right: list[float] = []
    came = bearing(road.points[i - way], road.points[i]) if 0 <= i - way < len(road.points) else heading
    self.path.append((here, 0.))
    for _ in range(MAX_NODES):
      self.path.append((road.points[i], gone))
      if gone > LOOK_AHEAD:
        break
      arms = []
      for r, k in self.nodes.get(_key(road.points[i]), ()):
        for w in (1, -1):
          if r is road and k == i and w == -way:
            continue  # where we come from
          out = self._arm(r, k, w)
          if out is not None:
            arms.append((abs(angle(came, out)), angle(came, out), r, k, w))
      onward = [a for a in arms if a[0] <= STRAIGHT]
      if not onward and len(arms) < 2:
        break  # a sharp bend with nothing else there is the road itself, not a crossing
      others = [r for size, _, r, _, _ in arms if size > STRAIGHT and r.cls not in LINKS and r is not road]
      if others:
        self.crossings.append(gone)
        self.minor[gone] = road.cls > min(r.cls for r in others)
      for size, off, r, _k, _w in arms:
        side = left if off < 0 else right
        if STRAIGHT < size < TURN_MAX and r.cls not in LINKS and (not side or gone - side[-1] > SAME_CROSSING_M):
          side.append(gone)
      if not onward:
        break
      _, _, r, k, w = min(onward, key=lambda a: a[0] - (15. if a[2] is road or (a[2].label and a[2].label == name) else 0.))
      step = meters(r.points[k], r.points[k + w])
      came = bearing(r.points[k], r.points[k + w])
      road, i, way = r, k + w, w
      gone += step
    # left on a two way road of unknown width may be the oncoming side
    return RoadAhead(name, lanes, not snap[0].oneway and lanes <= 1, not snap[0].oneway and lanes == 1, snap[0].oneway, left, right)


def main():
  rk = Ratekeeper(5.0, print_delay_threshold=None)
  sm = messaging.SubMaster(["gpsLocation", "gpsLocationExternal"])
  pm = messaging.PubMaster(["roadAheadSP"])
  finder, stops = RoadAheadFinder(TileStore(cache_tiles=4)), StopStore()
  warn, frame = False, 0
  params, retry_at = Params(), 0.
  while True:
    sm.update(0)
    msg = messaging.new_message("roadAheadSP", valid=False)
    if frame % 50 == 0:
      warn = params.get_bool(SWITCH)
    frame += 1
    # only a new fix: an old one sent again would hold the distances still while the car drives on
    source = next((s for s in ("gpsLocationExternal", "gpsLocation") if sm.updated[s] and sm.valid[s] and sm[s].hasFix), None)
    gps = sm[source] if source else None
    # the direction is noise when the car stands or the position is poor. A receiver that doesn't say how good it is counts as poor
    accuracy = (gps.horizontalAccuracy or gps.verticalAccuracy) if gps is not None else 0.  # one receiver only gives the second
    if gps is not None and gps.speed > 2. and 0. < accuracy < 10. and time.monotonic() > retry_at:
      try:
        road = finder.look(gps.latitude, gps.longitude, gps.bearingDeg)
      except Exception:  # a damaged map square
        cloudlog.exception("road_ahead.look_failed")
        road, retry_at = None, time.monotonic() + 60.
      if road is not None:
        msg.valid = True
        msg.roadAheadSP.lanes = min(road.lanes, 255)
        msg.roadAheadSP.noLaneLeft = road.no_lane_left
        msg.roadAheadSP.noLaneRight = road.no_lane_right
        msg.roadAheadSP.oneWay = road.one_way
        msg.roadAheadSP.left = road.left[:3]
        msg.roadAheadSP.right = road.right[:3]
        if warn:
          ahead = stops_ahead(finder.path, finder.crossings, stops.near((gps.latitude, gps.longitude)), finder.minor)
          msg.roadAheadSP.stopSign, msg.roadAheadSP.trafficLight = ahead.get(STOP, 0.), ahead.get(LIGHT, 0.)
    pm.send("roadAheadSP", msg)
    rk.keep_time()


if __name__ == "__main__":
  main()
