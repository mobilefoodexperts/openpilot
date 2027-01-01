"""
The stop signs we know are there: a list on the device, /data/pitstop/stop_signs.json, made on our own PC from the video of our own drives. Only places
where the sign itself was seen, and no traffic light. None come with the software. {"signs": [[latitude, longitude, direction of travel], ...]}, the
place is where the car stopped or was slowest.
"""
import json
import math
import os

from .constants import PITSTOP_DATA_DIR
from .mapd_tiles import meters

FILE = "stop_signs.json"
AHEAD, BESIDE, DIRECTION = 80., 10., 35.  # m, m, deg
MAX_SIGNS = 5000


class KnownSigns:
  def __init__(self, folder: str = PITSTOP_DATA_DIR):
    self.path = os.path.join(folder, FILE)
    self.changed = -1.
    self.squares: dict[tuple[int, int], list] = {}

  def load(self) -> None:
    """Again only when the file changed. A damaged file is no signs."""
    try:
      changed = os.stat(self.path).st_mtime
    except OSError:
      changed = 0.
    if changed == self.changed:
      return
    self.changed, self.squares = changed, {}
    if not changed:
      return
    try:
      with open(self.path) as f:
        signs = [tuple(float(x) for x in s) for s in json.load(f)["signs"][:MAX_SIGNS]]
      for s in signs:
        if len(s) == 3 and all(map(math.isfinite, s)):
          self.squares.setdefault(self.square(s[0], s[1]), []).append(s)
    except (OSError, ValueError, KeyError, TypeError):
      self.squares = {}

  @staticmethod
  def square(lat: float, lon: float) -> tuple[int, int]:
    return math.floor(lat * 500), math.floor(lon * 500)  # about 220 m, wider than AHEAD up to 65 degrees north

  def ahead(self, lat: float, lon: float, bearing: float) -> float:
    """m to the place of the next one for cars going this way, -1 none."""
    if not self.squares:
      return -1.
    a, b = self.square(lat, lon)
    best = math.inf
    for s in (s for i in (-1, 0, 1) for j in (-1, 0, 1) for s in self.squares.get((a + i, b + j), ())):
      if abs((s[2] - bearing + 180.) % 360. - 180.) > DIRECTION or meters((lat, lon), s[:2]) > AHEAD:
        continue
      north, east = (s[0] - lat) * 111195., (s[1] - lon) * 111195. * math.cos(math.radians(lat))
      r = math.radians(bearing)
      on, side = north * math.cos(r) + east * math.sin(r), east * math.cos(r) - north * math.sin(r)
      if on >= 0. and abs(side) < BESIDE:
        best = min(best, on)
    return best if best < math.inf else -1.
