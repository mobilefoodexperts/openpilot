"""
Saved loops: the same round trip again and again, to compare test drives. A route to a place can't do that, it ends where it starts.

A loop is a closed line of [lat, lon] points, kept only on the device (nav_loops.json: [{"name": ..., "points": [...]}]). Started from anywhere: the
route begins where the car drives onto the line, in its direction, and goes once around. Shortly before the end the next lap is given to navd, the
way the Tesla's own route is (NavRouteOverride).
"""
import json
import logging
import math
import os
import time

from aiohttp import web

from .constants import PITSTOP_DATA_DIR
from .tile_route import build_route

logger = logging.getLogger("pitstop")

LOOPS_FILE = "nav_loops.json"
ON_LINE = 25.  # m
SAME_WAY = 50.  # degrees
GAP = 40.  # m left open, so the end is not the start
NEXT_LAP = 90.  # m before the end
M = 111195.


def meters(a, b) -> float:
  return math.hypot((b[0] - a[0]) * M, (b[1] - a[1]) * M * math.cos(math.radians(a[0])))


def heading(a, b) -> float:
  return math.degrees(math.atan2((b[1] - a[1]) * math.cos(math.radians(a[0])), b[0] - a[0])) % 360


def evenly(points: list, step: float = 10.) -> list:
  """The closed line as points about every step m, without the last one twice."""
  out = []
  for a, b in zip(points, points[1:] + points[:1], strict=True):
    n = max(int(meters(a, b) // step), 1) if meters(a, b) > .5 else 0
    out += [[a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n] for i in range(n)]
  return out


def lap_from(points: list, position: tuple, bearing: float | None) -> list | None:
  """Once around from where the car is, None while it is not on the line or drives it the other way."""
  if bearing is None:
    return None
  line = evenly(points)
  best = None
  for i, p in enumerate(line):
    far = meters(p, position)
    if far < ON_LINE and abs((heading(p, line[(i + 1) % len(line)]) - bearing + 180) % 360 - 180) < SAME_WAY and (best is None or far < best[0]):
      best = (far, i)
  if best is None:
    return None
  lap = line[best[1]:] + line[:best[1]]
  while len(lap) > 2 and meters(lap[-1], lap[0]) < GAP:
    lap.pop()
  return lap


class NavLoopsMixin:
  _loop: dict | None = None  # {"name", "points", "laps", "end"}

  def _nav_loops(self) -> list:
    try:
      with open(os.path.join(PITSTOP_DATA_DIR, LOOPS_FILE)) as f:
        return [x for x in json.load(f) if x.get("name") and len(x.get("points") or []) > 3]
    except (OSError, ValueError, AttributeError, TypeError):
      return []

  async def handle_nav_loop(self, request):
    try:
      name = self._nav_loops()[int(request.match_info["number"])]["name"]
    except (ValueError, IndexError):
      raise web.HTTPNotFound(text="Unknown loop") from None
    self.start_loop(name)
    return web.json_response({"success": 1, "name": name})

  def start_loop(self, name: str) -> bool:
    loop = next((x for x in self._nav_loops() if x["name"] == name), None)
    if loop is None:
      return False
    self._nav_clear_destination("a loop")
    self._loop = {"name": name, "points": loop["points"], "laps": 0, "end": None}
    return True

  def loop_step(self, position: dict | None, remaining: float | None) -> bool:
    """Once a second. True when navd got a new lap."""
    loop = self._loop
    if loop is None or position is None:
      return False
    if loop["end"] is not None:
      destination = self.params.get("NavDestination")
      if not destination or abs(destination["latitude"] - loop["end"][0]) > 1e-6 or abs(destination["longitude"] - loop["end"][1]) > 1e-6:
        self._loop = None  # stopped, or somewhere else now
        return False
      if remaining is None or remaining > NEXT_LAP:
        return False
    lap = lap_from(loop["points"], (position["latitude"], position["longitude"]), position.get("bearing"))
    if lap is None:
      return False
    result = build_route(lap, self._tiles)
    if not result.get("routes"):
      return False
    end = {"latitude": lap[-1][0], "longitude": lap[-1][1]}
    # the route first: navd takes a destination without one to the internet
    self.params.put("NavRouteOverride", {"version": int(time.time() * 1000), "source": "loop", "destination": end, **result})
    self.params.put("NavDestination", end)
    loop["end"], loop["laps"] = (end["latitude"], end["longitude"]), loop["laps"] + 1
    logger.info(f"[NAV] loop, lap {loop['laps']}")
    return True

  def loop_status(self) -> dict:
    loop = self._loop
    return {"names": [x["name"] for x in self._nav_loops()], "active": loop["name"] if loop else None, "lap": loop["laps"] if loop else 0}
