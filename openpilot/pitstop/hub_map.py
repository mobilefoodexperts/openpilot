"""The route as the car's page draws it (car_hub.py): the line and the streets beside it once per route, where the car is and the next turn every time."""
import math
import zlib

from .mapd_tiles import simplify
from .nav_loops import M, meters

BESIDE = 220.  # m, streets this close to the line are drawn
MAX_STREETS = 700
MAX_POINTS = 9000  # of all streets together, about 200 kB
SIDES = ("sharp left", "left", "slight left", "straight", "slight right", "right", "sharp right", "uturn")


def spot(p) -> list[float]:
  return [round(p[0], 5), round(p[1], 5)]


def route_id(line: list) -> str:
  return f"{len(line)}-{zlib.crc32(repr([spot(p) for p in line]).encode()):08x}" if len(line) > 1 else ""


def dense(line: list, step: float) -> list:
  out = []
  for a, b in zip(line, line[1:], strict=False):
    n = max(int(meters(a, b) // step), 1)
    out += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
  return out + [tuple(line[-1])]


def picture(line: list, tiles=None) -> dict:
  """The line and its streets, the closest first when there are too many."""
  streets = []
  if tiles is not None:
    k = math.cos(math.radians(line[0][0]))
    cells: dict[tuple[int, int], list] = {}
    for p in dense(line, 60.):  # squares of BESIDE m, to look only at the line nearby
      cells.setdefault((int(p[0] * M // BESIDE), int(p[1] * M * k // BESIDE)), []).append(p)
    for road in tiles.roads_near(dense(line, 300.)):
      near = math.inf
      for q in road.points if len(road.points) > 2 else dense(road.points, 100.):
        y, x = int(q[0] * M // BESIDE), int(q[1] * M * k // BESIDE)
        near = min([near] + [meters(q, p) for i in (-1, 0, 1) for j in (-1, 0, 1) for p in cells.get((y + i, x + j), ())])
      if near < BESIDE:
        streets.append((near, road.cls, road.label, [spot(p) for p in simplify(road.points, 2.)]))
  streets.sort(key=lambda s: s[0])
  out, points, seen = [], 0, set()
  for _, cls, label, pts in streets[:MAX_STREETS]:
    key = (tuple(pts[0]), tuple(pts[-1]), len(pts))  # a street is in both tiles it touches
    if key in seen:
      continue
    seen.add(key)
    points += len(pts)
    if points > MAX_POINTS:
      break
    out.append([cls, label or "", pts])
  return {"id": route_id(line), "line": [spot(p) for p in line], "streets": out}


def now_on(line: list, position: dict | None, instruction: dict | None) -> dict | None:
  """Where the car is on it and what comes next, None without a route or a position."""
  if len(line) < 2 or position is None or instruction is None:
    return None
  side = instruction.get("maneuverModifier") or "straight"
  return {
    "id": route_id(line), "at": spot((position["latitude"], position["longitude"])), "bearing": round(position.get("bearing") or 0.),
    "distance": round(max(instruction.get("maneuverDistance") or 0., 0.)), "side": side if side in SIDES else "straight",
    "kind": str(instruction.get("maneuverType") or "")[:30], "street": str(instruction.get("maneuverPrimaryText") or "")[:80],
    "left": round(max(instruction.get("distanceRemaining") or 0., 0.)), "seconds": round(max(instruction.get("timeRemaining") or 0., 0.)),
  }
