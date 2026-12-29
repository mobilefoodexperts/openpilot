"""
The Tesla view (drive_view.py) for the owner's page on the internet, for the car's own browser: small still pictures, about three a second, with the
comma's path and readouts to draw on them. Only while that page is open and the car is on. The mailbox keeps one picture, the newest, and it is
taken off afterwards. It is a second or two old when it is seen: to look at, not to drive by.
"""
import http.client
import json
import logging
import time
from urllib.parse import urlsplit

from .car_hub import SLOWEST, CarHub
from .drive_view import DriveFeed, frame_to_clean_jpeg

logger = logging.getLogger("pitstop")

EVERY = 0.33  # s
SHARE = 0.1  # of one core at most, the rate drops when the comma is busy
STEP = 2  # half the size of the camera's picture: 672 x 380 on a comma 4, about 17 kB
QUALITY = 50
WATCHED = 10.  # s after the mailbox last said that the page is open
IDLE = 0.5
TIMEOUT = 5.


class Line:
  """One kept connection: a new one for every picture would take longer than the picture."""
  def __init__(self):
    self.connection: http.client.HTTPSConnection | None = None

  def __call__(self, url: str, key: str, method: str, data: bytes | None = None) -> dict:
    if self.connection is None:
      self.connection = http.client.HTTPSConnection(urlsplit(url).netloc, timeout=TIMEOUT)
    try:
      self.connection.request(method, "/view", body=data, headers={"Authorization": "Bearer " + key, "Content-Type": "application/octet-stream",
                                                                    "User-Agent": "openpilot-pitstop/1.0"})
      response = self.connection.getresponse()
      text = response.read(1000)
      if response.status != 200:
        raise OSError(f"answer {response.status}")
      return json.loads(text)
    except (OSError, ValueError, http.client.HTTPException) as e:
      self.connection.close()
      self.connection = None
      raise OSError(type(e).__name__) from e


def slim(text: str) -> bytes:
  """The readouts without the Details screen, and lines a small picture can still show."""
  data = json.loads(text)
  data.pop("more", None)
  draw = data.get("draw")
  if draw:
    def thin(points):
      return [[round(x, 3), round(y, 3)] for x, y in points[::2]]
    draw["path"] = [thin(side) for side in draw["path"]]
    for lines in ("lanes", "edges"):
      draw[lines] = [[p, thin(points)] for p, points in draw[lines] if p > .15]
  return json.dumps(data, separators=(",", ":")).encode()


def pack(text: str, jpg: bytes) -> bytes:
  head = slim(text)
  return len(head).to_bytes(4, "big") + head + jpg


class HubView:
  def __init__(self, server, feed=None, line=None, folder: str | None = None):
    self.server = server
    self.hub = CarHub(server) if folder is None else CarHub(server, folder=folder)
    self.feed = feed or DriveFeed(server.params, STEP, QUALITY, frame_to_clean_jpeg)
    self.line = line or Line()
    self.on = False
    self.failures = 0

  def step(self, now: float) -> float:
    """At most one picture. Returns how long to wait."""
    wanted = now - self.server.hub_watched < WATCHED and not self.server.params.get_bool("IsOffroad")
    if not wanted and not self.on:
      return IDLE
    link = self.hub.link()
    if link is None:
      return SLOWEST
    start = time.monotonic()
    try:
      if not wanted:
        self.on = False  # the page also refuses an old picture by itself
        self.line(*link, "DELETE")
        return IDLE
      self.on = True
      answer = self.line(*link, "POST", pack(*self.feed.take("road")))
      self.server.hub_watched = now if answer.get("view") else float("-inf")
      self.failures = 0
    except OSError as e:
      self.failures += 1
      if self.failures == 1:
        logger.warning(f"[HUB] no picture sent: {e}")
      return min(EVERY * 2 ** self.failures, 8.)
    return max(EVERY - (time.monotonic() - start), self.feed.cost / SHARE, 0.05)

  def run(self) -> None:
    DriveFeed.lower_priority()
    while self.server._running:
      time.sleep(self.step(time.monotonic()))
