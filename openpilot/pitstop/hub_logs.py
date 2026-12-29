"""
While the car is off, to the owner's own mailbox (car_hub.py): the reports of the last drives, their small logs (qlog, about 0.5 MB a minute, no
video), and the small video (about 2 MB a minute) of a drive its page asks for. For a look at a drive when the comma is only on a phone's hotspot.
Nothing is sent without car_hub.json, and nothing on the comma is changed.
"""
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request

from openpilot.common.hardware.hw import Paths

from .car_hub import HUB_FILE, CarHub, ask

logger = logging.getLogger("pitstop")

SENT_FILE = "car_hub_logs.json"  # names sent, the newest last
SEGMENT = re.compile(r"^[0-9a-f]{8}--[0-9a-f]{10}--\d{1,4}$")
ROUTE = re.compile(r"^[0-9a-f]{8}--[0-9a-f]{10}$")
RECENT = 12 * 3600.  # s
MAX_BYTES = 1_900_000  # what the mailbox takes at once
A_DAY = 60_000_000  # bytes over a phone's plan
EVERY, FULL = 30., 600.  # s
MAX_VIDEO = 6_000_000  # bytes of one minute of the small video, about 2 MB
VIDEO_A_DAY = 500_000_000
TIMEOUT = 60.


def send(url: str, key: str, name: str, data: bytes, kind: str = "log") -> None:
  headers = {"Authorization": "Bearer " + key, "Content-Type": "application/octet-stream", "User-Agent": "openpilot-pitstop/1.0"}
  request = urllib.request.Request(f"{url}/{kind}?name={name}", data=data, method="POST", headers=headers)
  with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
    response.read(1000)


class HubLogs:
  def __init__(self, server, send=send, folder: str | None = None, logs: str | None = None, tell=ask):
    self.server, self.send, self.logs, self.tell = server, send, logs or Paths.log_root(), tell
    self.hub = CarHub(server) if folder is None else CarHub(server, folder=folder)
    try:
      sent = json.loads(self.hub._read(SENT_FILE))
      self.sent = [str(n) for n in sent] if isinstance(sent, list) else []
    except ValueError:
      self.sent = []
    self.spent: list[tuple[float, int]] = []  # when, bytes
    self.video_spent: list[tuple[float, int]] = []
    self.video_sent: set[str] = set()
    self.video_asked = None

  def waiting(self, now: float) -> list[str]:
    """Finished pieces not sent yet, the newest drive first and each drive from its start."""
    found = []
    try:
      names = os.listdir(self.logs)
    except OSError:
      return []
    for name in names:
      if not SEGMENT.match(name) or name in self.sent:
        continue
      folder = os.path.join(self.logs, name)
      try:
        stat = os.stat(os.path.join(folder, "qlog.zst"))
        if not 0 < stat.st_size <= MAX_BYTES or not 0 <= now - stat.st_mtime < RECENT or any(f.endswith(".lock") for f in os.listdir(folder)):
          continue
      except OSError:
        continue
      drive, _, piece = name.rpartition("--")
      found.append((drive, int(piece), name))
    order = sorted({drive for drive, _, _ in found}, reverse=True)
    return [name for drive in order for d, _, name in sorted(found) if d == drive]

  def step(self, now: float) -> float:
    """At most one log. Returns how long to wait."""
    link = self.hub.link()
    if link is None or not self.server.params.get_bool("IsOffroad"):
      return EVERY
    if (report := self.report()) is not None:
      try:
        self.tell(link[0] + "/report", link[1], report)
      except (OSError, ValueError) as e:
        logger.warning(f"[HUB] a drive report did not go out: {type(e).__name__}")
        return EVERY * 2
      self.remember(self.report_name(report))
      return 0.5
    if (piece := self.video()) is not None:
      return self.send_video(link, piece, now)
    names = self.waiting(now) if self.wants_logs() else []
    if not names:
      return EVERY
    self.spent = [(t, n) for t, n in self.spent if now - t < 24 * 3600]
    try:
      with open(os.path.join(self.logs, names[0], "qlog.zst"), "rb") as f:
        data = f.read()
      if sum(n for _, n in self.spent) + len(data) > A_DAY:
        return FULL
      self.spent.append((now, len(data)))  # a try costs data too
      self.send(*link, names[0], data)
    except urllib.error.HTTPError as e:
      logger.warning(f"[HUB] the mailbox did not take a log: {e.code}")
      return FULL
    except (OSError, ValueError) as e:
      logger.warning(f"[HUB] a log did not go out: {type(e).__name__}")
      return EVERY * 2
    self.remember(names[0])
    return 0.5

  def video(self) -> str | None:
    """The next minute of the drive the page asked for. Only asked ones: this is most of what goes over a phone's plan."""
    want = self.server.hub_want
    if not isinstance(want, dict) or not ROUTE.match(str(want.get("route"))):
      return None
    if want != self.video_asked:  # asked again: whatever is there already is skipped by the mailbox's answer
      self.video_asked, self.video_sent = want, set()
    try:
      pieces = sorted((n for n in os.listdir(self.logs) if n.startswith(want["route"] + "--") and SEGMENT.match(n)), key=lambda n: int(n.rpartition("--")[2]))
    except OSError:
      return None
    return next((n for n in pieces if n not in self.video_sent and os.path.isfile(os.path.join(self.logs, n, "qcamera.ts"))), None)

  def send_video(self, link: tuple[str, str], name: str, now: float) -> float:
    self.video_spent = [(t, n) for t, n in self.video_spent if now - t < 24 * 3600]
    try:
      if not self.tell(f"{link[0]}/video?name={name}", link[1], None).get("have"):
        with open(os.path.join(self.logs, name, "qcamera.ts"), "rb") as f:
          data = f.read(MAX_VIDEO + 1)
        if len(data) <= MAX_VIDEO and data:
          if sum(n for _, n in self.video_spent) + len(data) > VIDEO_A_DAY:
            return FULL
          self.video_spent.append((now, len(data)))
          self.send(*link, name, data, "video")
    except (OSError, ValueError) as e:
      logger.warning(f"[HUB] a video did not go out: {type(e).__name__}")
      return EVERY
    self.video_sent.add(name)
    return 0.2

  def wants_logs(self) -> bool:
    """A mailbox that takes only the reports says "logs": false in the link file, so nothing is sent for nothing."""
    try:
      return json.loads(self.hub._read(HUB_FILE)).get("logs", True) is not False
    except (ValueError, AttributeError):
      return False

  @staticmethod
  def report_name(report: dict) -> str:
    return f"report {report['name']} {report.get('minutes')}"

  def report(self) -> dict | None:
    """The oldest of the last drives' reports that is not sent yet. No places in them."""
    return next((r for r in reversed(self.server._drive_report.load(5)) if r.get("name") and self.report_name(r) not in self.sent), None)

  def remember(self, name: str) -> None:
    self.sent = (self.sent + [name])[-3000:]
    path = os.path.join(self.hub.folder, SENT_FILE)
    with open(path + ".tmp", "w") as f:
      json.dump(self.sent, f)
    os.replace(path + ".tmp", path)

  def run(self) -> None:
    while self.server._running:
      try:
        wait = self.step(time.time())
      except Exception:  # a full disk or something else on the comma: the rest of PitStop goes on
        logger.exception("[HUB] logs")
        wait = FULL
      time.sleep(wait)
