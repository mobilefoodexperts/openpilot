"""
Go to from a page on the internet, for the Tesla's own browser: the car opens it over its LTE and joins no Wi-Fi. The page leaves the place in a
mailbox, the comma fetches it over the phone's hotspot and answers what it does with it. Only this device has the key (car_hub.json, readable by
its user only, never in Params: backups would hand it out). Without that file nothing runs.

With a route the answer also has the map for that page: the line, where the car is on it and the next turn (hub_map.py). Only while there is a
route, only the last one, and it is taken off when the route ends.
"""
import json
import logging
import os
import time
import urllib.error
import urllib.request

from openpilot.common.hardware.hw import Paths
from openpilot.common.local_network import wifi_address

from .constants import PITSTOP_DATA_DIR
from .hub_map import now_on, picture, route_id

logger = logging.getLogger("pitstop")

HUB_FILE = "car_hub.json"  # {"url": "https://...", "key": "..."}
SEEN_FILE = "car_hub_seen"  # the last order done, so a restart does not do it again
TIMEOUT = 8.
EVERY = 3.  # s, driving
EVERY_ROUTE = 1.5  # with a map to draw
EVERY_PARKED = 10.
SLOWEST = 60.  # after failures, like no internet
TELL_AGAIN = 20.  # s, the page takes a comma it has not heard for 45 s as offline
MARK_OLD = 120.  # s
OLD = 6 * 3600.  # s, not what somebody picked yesterday


def ask(url: str, key: str, body: dict | None = None) -> dict:
  request = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), method="GET" if body is None else "POST",
                                   headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "openpilot-pitstop/1.0"})
  with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
    return json.loads(response.read(20000).decode() or "{}")


class CarHub:
  """server: PitStop, for its destination, loops and state."""
  def __init__(self, server, ask=ask, folder: str = PITSTOP_DATA_DIR):
    self.server, self.ask, self.folder = server, ask, folder
    self.message = ""
    self.told: dict | None = None
    self.told_at = -TELL_AGAIN
    self.failures = 0
    self.marked = None
    self.drawn: str | None = None  # the route the page has, "" none. None: not known, after a start
    self.seen = self._read(SEEN_FILE).strip()
    server.hub_watched = float("-inf")  # when the page was last open for pictures (hub_view.py)
    server.hub_want = None  # the drive whose video the page wants (hub_logs.py)

  def _read(self, name: str) -> str:
    try:
      with open(os.path.join(self.folder, name)) as f:
        return f.read()
    except OSError:
      return ""

  def link(self) -> tuple[str, str] | None:
    try:
      data = json.loads(self._read(HUB_FILE))
      url, key = str(data["url"]).rstrip("/"), str(data["key"])
    except (ValueError, KeyError, TypeError):
      return None
    return (url, key) if url.startswith("https://") and len(key) >= 32 else None

  def mark(self, answer: dict) -> None:
    """The driver tapped "that was bad": into the drive's report, and the recording of that moment is kept."""
    at = answer.get("mark")
    if not at or at == self.marked:
      return
    self.marked = at
    ago = (answer.get("now", 0) - at) / 1000.
    if not 0. <= ago < MARK_OLD or self.server.params.get_bool("IsOffroad"):
      return
    self.server._drive_report.mark(ago)
    try:
      logs = Paths.log_root()
      pieces = sorted((os.path.join(logs, d) for d in os.listdir(logs) if d.count("--") == 2), key=lambda p: os.stat(p).st_mtime)
      for piece in pieces[-2:]:  # as the comma's own bookmark does, the deleter leaves the newest of these
        os.setxattr(piece, "user.preserve", b"1")
    except (OSError, AttributeError):
      logger.warning("[HUB] could not keep the recording of a bad moment")

  def do(self, order: dict) -> None:
    self.message = ""
    if order.get("stop"):
      self.server._nav_clear_destination("the car hub")
    elif order.get("loop"):
      if not self.server.start_loop(order["loop"]):
        self.message = "The comma does not know that loop"
    else:
      from .navigation import clean_place
      self.server._nav_apply_destination(clean_place(order), source="hub")

  def here(self) -> list | None:
    """Where the car is, for the map without a route. Only for an owner's own mailbox: one that takes the drive logs, or asks for it with "here"."""
    position = self.server._nav_position
    try:
      data = json.loads(self._read(HUB_FILE))
      wanted = data.get("here", data.get("logs", True)) is not False
    except (ValueError, AttributeError):
      return None
    if not wanted or not position:
      return None
    return [round(position["latitude"], 5), round(position["longitude"], 5), round(position.get("bearing") or 0.)]

  def status(self) -> dict:
    loop, destination = self.server.loop_status(), self.server._nav_current_destination()
    return {"order": self.seen, "going": loop["active"] or (destination or {}).get("name"), "message": self.message, "lap": loop["lap"],
            "loops": loop["names"], "driving": not self.server.params.get_bool("IsOffroad"), "route": self.server._nav_instruction is not None,
            "here": self.here(),
            "address": wifi_address(),  # for the live view, from a phone on the same Wi-Fi or hotspot
            "map": now_on(self.server._nav_route, self.server._nav_position, self.server._nav_instruction)}

  def step(self, now: float) -> float:
    """One look. Returns how long to wait for the next."""
    link = self.link()
    if link is None:
      return SLOWEST
    url, key = link
    try:
      answer = self.ask(url + "/order", key)
      if answer.get("view"):
        self.server.hub_watched = now
      self.mark(answer)
      self.server.hub_want = answer.get("want")
      order = answer.get("order")
      if isinstance(order, dict) and order.get("id") and order["id"] != self.seen:
        fresh = answer.get("now", 0) - order.get("at", 0) < OLD * 1000
        self.seen = str(order["id"])
        with open(os.path.join(self.folder, SEEN_FILE), "w") as f:  # before it is done: an order that breaks something is not tried forever
          f.write(self.seen)
        if fresh:
          try:
            self.do(order)
            logger.info("[HUB] did what the car's page asked")
          except Exception:  # this one order, the next can be fine
            logger.exception("[HUB] could not use an order")
            self.message = "The comma could not use that place"
      status = self.status()
      drawn = status["map"]["id"] if status["map"] else ""
      if drawn != self.drawn:
        line = self.server._nav_route
        if not drawn or route_id(line) == drawn:  # it can change in between, then the next look has it
          self.ask(url + "/route", key, picture(line, getattr(self.server, "_tiles", None)) if drawn else {})
          self.drawn = drawn
      if status != self.told or now - self.told_at >= TELL_AGAIN:
        self.ask(url + "/status", key, status)
        self.told, self.told_at = status, now
      self.failures = 0
    except (OSError, ValueError) as e:  # no internet, or not an answer
      self.failures += 1
      if self.failures == 1:
        logger.warning(f"[HUB] no answer: {type(e).__name__}")
      return min(EVERY * 2 ** self.failures, SLOWEST)
    return (EVERY_ROUTE if status["map"] else EVERY) if status["driving"] else EVERY_PARKED

  def run(self) -> None:
    while self.server._running:
      time.sleep(self.step(time.monotonic()))
