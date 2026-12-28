"""
Blind spots for turns, apart from lane changes.

On HW1 the blind spots are the parking sensors: anything within 3 m of the car's side, so also the parked cars, poles and walls
at a corner. That is right for a lane change, but it silently dropped the turn the driver signaled for, often at the very corner.

- Something beside the car holds a turn that has not started, and says so (`held`), so the driver knows to look.
- The driver looks and nudges the wheel toward the turn: that clears it, for this blinker only.
- A turn that has started is no longer dropped by it. The driving model keeps a turn command for about 5 s whatever happens
  here, so dropping it halfway only left half a turn. The driver steers, brakes or switches the blinker off to stop it.
"""


class TurnBlindSpot:
  def __init__(self):
    self.side: bool | None = None  # the blinker's side (left)
    self.cleared = False  # the driver nudged toward the turn, or the turn started, for this blinker
    self.held: bool | None = None  # the side (left) of a turn that waits for the driver to look

  def update(self, side: bool | None, blindspot: bool, wants_turn: bool, nudged: bool) -> bool:
    """side: the single blinker's side (left). blindspot: something is beside the car there. wants_turn: a turn would go
    out now. nudged: the driver steers toward that side. Returns whether the turn must wait."""
    if side != self.side:
      self.side, self.cleared = side, False
    self.held = None
    if side is None:
      return False
    if blindspot and wants_turn and nudged:
      self.cleared = True
    if not blindspot or self.cleared:
      return False
    if wants_turn:
      self.held = side
    return True

  def started(self) -> None:
    self.cleared = True


class ClearedBlindSpots:
  """carState with the blind spot on the driver's cleared side read as empty, for the route's turns."""

  def __init__(self, carstate, left: bool, right: bool):
    self._carstate = carstate
    self.leftBlindspot = left
    self.rightBlindspot = right

  def __getattr__(self, name):
    return getattr(self._carstate, name)
