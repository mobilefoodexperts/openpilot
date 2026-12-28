"""How each drive went: how long it drove itself, what ended it, and why it would not start. Shown on /report.

Fed by the diagnostics loop (5 Hz) from messages that are already there. One small JSON file per drive, never a recording: the newest
MAX_FILES are kept. Written once a minute and when the car turns off, so a power cut loses a minute at most.
"""
import json
import os
import re
import time
from contextlib import suppress

from openpilot.common.swaglog import cloudlog
from openpilot.common.utils import atomic_write

from .turn_score import TurnScore

MAX_FILES = 300       # a few KB each
MAX_EVENTS = 100      # per drive
SAVE_EVERY = 60.      # s
MIN_MOVING = 30.      # s, shorter is not a drive
MOVING = 1.           # m/s
WINDOW = 1.           # s, a pedal this shortly before counts as the cause, and cruise and steering ending together are one event
CLOCK_VALID = 1735689600  # 2025: before the comma has the time, its clock starts in the past

DISABLING = ("immediateDisable", "softDisable", "userDisable")


def cause_text(seen: dict[str, float], t: float, gear: str | None, alert: tuple[str, str], kind: str) -> str:
  """What ended it, the most telling thing first."""
  _, _, how = alert[0].partition("/")
  recent = {k for k, at in seen.items() if t - at <= WINDOW}
  if gear not in (None, "drive", "unknown"):
    return "Shifted out of Drive"
  if how in ("immediateDisable", "softDisable") and alert[1]:
    return alert[1]
  if "brake" in recent:
    return "Brake"
  if kind == "steering":
    return "Firm wheel turn" if "wheel" in recent else "Steering turned off"
  if "door" in recent:
    return "Door opened"
  if "belt" in recent:
    return "Seat belt off"
  return "Stalk pushed away or cruise turned off"


class DriveReport:
  def __init__(self, folder: str, version: str, route=lambda: None, wall=time.time):
    self.folder, self.version, self.route, self.wall = folder, version, route, wall
    self.data: dict | None = None
    self._reset()

  def _reset(self) -> None:
    self.last_t = self.first_t = self.saved_t = 0.
    self.prev = (False, False)
    self.seen: dict[str, float] = {}
    self.last_alert = ""
    self.turns = TurnScore()

  def start(self, t: float) -> None:
    self._reset()
    self.first_t = self.last_t = self.saved_t = t
    self.data = {"name": None, "version": self.version, "started": None, "minutes": 0., "meters": 0.,
                 "moving": 0., "both": 0., "cruise": 0., "steering": 0., "top_speed": 0., "ended": [], "refused": [], "takeovers": [], "turns": []}

  def add(self, t: float, v: float, cruise: bool, steering: bool, gear: str | None = None, pressed: tuple[str, ...] = (),
          alert: tuple[str, str, str] = ("", "", ""), turn: dict | None = None) -> None:
    """pressed: any of brake, wheel, door, belt. alert: (type like 'doorOpen/noEntry', text, status). turn: TurnScore.add's arguments."""
    d = self.data
    if d is None:
      return
    dt = min(max(t - self.last_t, 0.), 1.)  # a stalled loop must not add time
    self.last_t = t
    d["minutes"] = round((t - self.first_t) / 60, 2)
    if v > MOVING:
      d["moving"] += dt
      d["meters"] += v * dt
      d["top_speed"] = max(d["top_speed"], v)
      if cruise or steering:
        d["both" if cruise and steering else "cruise" if cruise else "steering"] += dt
    for k in pressed:
      self.seen[k] = t

    if turn is not None and (done := self.turns.add(t, v, steering, **turn)) is not None and len(d["turns"]) < MAX_EVENTS:
      d["turns"].append({**done, "t": round(done["t"] - self.first_t, 1)})

    # alerts, once each time one comes up
    if alert[0] != self.last_alert:
      self.last_alert = alert[0]
      if alert[0].endswith("/noEntry"):
        self._event("refused", t, v, why=alert[1])
      elif alert[2] == "critical":
        self._event("takeovers", t, v, why=alert[1])

    was_cruise, was_steering = self.prev
    self.prev = (cruise, steering)
    lost = [k for k, was, now in (("cruise", was_cruise, cruise), ("steering", was_steering, steering)) if was and not now]
    if lost and v > MOVING:
      last = d["ended"][-1] if d["ended"] else None
      if last is not None and len(lost) == 1 and last["kind"] not in ("both", lost[0]) and t - self.first_t - last["t"] <= WINDOW:
        last["kind"] = "both"
        last["why"] = cause_text(self.seen, t, gear, alert[:2], "both")
      else:
        kind = "both" if len(lost) == 2 else lost[0]
        self._event("ended", t, v, kind=kind, why=cause_text(self.seen, t, gear, alert[:2], kind))
    if t - self.saved_t >= SAVE_EVERY:
      self.save(t)

  def _event(self, which: str, t: float, v: float, **more) -> None:
    if len(self.data[which]) < MAX_EVENTS:
      self.data[which].append({"t": round(t - self.first_t, 1), "v": round(v, 1), **more})

  def save(self, t: float) -> None:
    self.saved_t = t
    d = self.data
    if d is None or d["moving"] < MIN_MOVING:
      return
    now = self.wall()
    if d["name"] is None:  # the recording it belongs to; that name comes a moment after the car turns on
      d["name"] = re.sub(r"[^\w-]", "_", self.route() or f"drive-{now:.0f}")[:80]
    if now > CLOCK_VALID:  # worked out backwards, so a clock that was wrong at the start does not matter
      d["started"] = round(now - (t - self.first_t))
    try:
      os.makedirs(self.folder, exist_ok=True)
      with atomic_write(os.path.join(self.folder, d["name"] + ".json"), overwrite=True) as f:
        json.dump({k: round(x, 1) if isinstance(x, float) else x for k, x in d.items()}, f)
      for old in self._files()[MAX_FILES:]:
        with suppress(OSError):
          os.unlink(old)
    except OSError:  # a full disk must not stop the loop
      cloudlog.exception("drive report not saved")

  def stop(self, t: float) -> None:
    self.save(t)
    self.data = None

  def _files(self) -> list[str]:
    """Newest first."""
    with suppress(FileNotFoundError):
      return sorted((e.path for e in os.scandir(self.folder) if e.name.endswith(".json")), key=lambda p: os.stat(p).st_mtime, reverse=True)
    return []

  def load(self, limit: int = 60) -> list[dict]:
    drives = []
    for path in self._files()[:limit]:
      with suppress(OSError, ValueError):
        with open(path) as f:
          drives.append(json.load(f))
    return drives


def turn_sample(sm) -> dict:
  cs = sm['carState']
  turn = {"angle": float(cs.steeringAngleDeg), "left": bool(cs.leftBlinker), "right": bool(cs.rightBlinker), "pressed": bool(cs.steeringPressed)}
  if sm.alive['modelDataV2SP']:
    m = sm['modelDataV2SP']
    turn |= {"command": {"turnLeft": "left", "turnRight": "right"}.get(str(m.laneTurnDirection)), "too_late": bool(m.navTurnTooLate),
             "held": str(m.turnHeld) != "none"}
  return turn


def sample(sm) -> dict:
  """DriveReport.add's arguments from the messages. Old information counts as off."""
  cs = sm['carState']
  on = sm.alive['selfdriveState']
  sd = sm['selfdriveState']
  mads = sm['selfdriveStateSP'].mads
  steering = mads.active if sm.alive['selfdriveStateSP'] and mads.available else sd.active
  pressed = tuple(k for k, is_on in (("brake", cs.brakePressed), ("wheel", cs.steeringPressed or cs.steeringDisengage), ("door", cs.doorOpen),
                                     ("belt", cs.seatbeltUnlatched)) if is_on)
  text = ": ".join(x for x in (str(sd.alertText1), str(sd.alertText2)) if x)
  return {"v": float(cs.vEgo), "cruise": bool(on and sd.enabled), "steering": bool(on and steering), "gear": str(cs.gearShifter).split('.')[-1],
          "turn": turn_sample(sm), "pressed": pressed, "alert": (str(sd.alertType), text, str(sd.alertStatus).split('.')[-1]) if on else ("", "", "")}
