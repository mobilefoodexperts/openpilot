"""How each signaled turn went, for the drive report: made, finished by the driver, or not made, and why.

Judged from the wheel: the heading the car gained toward the blinker's side since the turn command went out (or was held back, or came too
late). It says what happened, not whose mistake it was, and a blinker for pulling over at the curb counts as a turn not made.
"""
import math

STEER_RATIO, WHEELBASE = 15.5, 2.96  # Model S/X, close enough to tell a corner from a bend
TURNED = 50.       # deg of heading that make it a turn
STRAIGHT = 40.     # deg of steering wheel, below it the car is through the corner
OVER = 3.          # s without blinker and command, then it is over
SHORT_BLINKER = 5.  # s
PEDAL_WHY = "You steered"


class TurnScore:
  def __init__(self):
    self.turn: dict | None = None
    self.last_t: float | None = None
    self.blinker: str | None = None
    self.blinker_t = 0.
    self.counted = False  # this blinker had its turn

  def add(self, t: float, v: float, steering: bool, angle: float, left: bool, right: bool, command: str | None = None,
          too_late: bool = False, held: bool = False, pressed: bool = False) -> dict | None:
    """Call for every sample. angle: deg of steering wheel, left positive. command: the side of the turn command out now.
    pressed: the driver's hands steer. Returns a turn when one is over."""
    dt = min(max(t - self.last_t, 0.), 1.) if self.last_t is not None else 0.
    self.last_t = t
    blinker = None if left == right else "left" if left else "right"
    if blinker != self.blinker:
      self.blinker, self.blinker_t, self.counted = blinker, t, False

    done = None
    if self.turn is not None and blinker is not None and blinker != self.turn["side"]:
      done = self._finish()
    if self.turn is None and blinker is not None and not self.counted and steering and (command == blinker or too_late or held):
      self.turn = {"side": blinker, "t": t, "v": v, "since": self.blinker_t, "seconds": 0., "heading": 0., "corner_v": v, "angle": 0.,
                   "on": True, "hands": 0., "turning": 0., "too_late": False, "held": False, "over": None}
    turn = self.turn
    if turn is None:
      return done

    toward = angle if turn["side"] == "left" else -angle
    turn["heading"] += math.degrees(v * math.tan(math.radians(toward / STEER_RATIO)) / WHEELBASE) * dt
    if turn["heading"] < TURNED:
      turn["on"] &= steering
    if toward > STRAIGHT:
      turn["turning"] += dt
      turn["hands"] += dt if pressed else 0.
    if toward > turn["angle"]:
      turn["angle"], turn["corner_v"] = toward, v
    turn["too_late"] |= too_late
    turn["held"] = held or (turn["held"] and command is None)
    if blinker == turn["side"]:
      turn["seconds"] = t - turn["since"]
    waiting = blinker == turn["side"] or command == turn["side"]
    turn["over"] = None if waiting else turn["over"] if turn["over"] is not None else t
    if (turn["heading"] >= TURNED and toward < STRAIGHT) or (turn["over"] is not None and t - turn["over"] >= OVER):
      done = self._finish()
      self.counted = True
    return done

  def _finish(self) -> dict:
    turn, self.turn = self.turn, None
    turned = turn["heading"] >= TURNED
    result = ("made" if turn["on"] else "driver") if turned else "missed"
    why = ""
    if result == "driver":
      why = PEDAL_WHY
    elif result == "missed":
      if not turn["on"]:
        why = "Steering ended before the corner"
      elif turn["too_late"]:
        why = "Signaled too late for the speed"
      elif turn["held"]:
        why = "Something was beside the car"
      elif turn["seconds"] < SHORT_BLINKER:
        why = f"The blinker was on for only {max(round(turn['seconds']), 1)} s"
      else:
        why = "It drove straight on"
    elif turn["turning"] > 0. and turn["hands"] > .5 * turn["turning"]:
      why = "With your hands helping"
    return {"t": turn["t"], "v": round(turn["corner_v"] if turned else turn["v"], 1), "side": turn["side"], "result": result, "why": why}
