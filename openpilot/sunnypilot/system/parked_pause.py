"""
Parked with the car still on: after a few minutes the comma stops as if the car was off, so it does not record the parking spot, and it starts again
the moment the brake is pressed or the car leaves Park. While it is stopped nothing decodes the car, so it looks at one message of the car itself: the
gear, in DI_torque2 of the older Model S and X. Without that message saying Park, before and during, it never pauses. Never while cruise or steering is
on, and never while the car moves.
"""
import math

GEAR_ADDR = 0x118  # DI_torque2
GEAR_PARK = 1
AFTER = 180.  # s in Park
FRESH = 1.  # s


def read_gear(frames) -> tuple[int, bool] | None:
  """(gear, brake pedal) from the car's own message, the last one of these (address, data, bus)."""
  found = None
  for address, data, bus in frames:
    if address == GEAR_ADDR and bus < 128 and len(data) == 6:
      found = (data[1] >> 4) & 7, bool(data[1] >> 7)
  return found


class ParkedPause:
  def __init__(self):
    self.paused = False
    self.parked_t: float | None = None
    self.heard_t = -math.inf
    self.gear: tuple[int, bool] | None = None
    self.near = False
    self.refused = False  # a pause that lost the message: not again until the car was off

  @property
  def listening(self) -> bool:
    """Reading every message costs something, so only shortly before a pause and during it."""
    return self.paused or self.near

  def update(self, now: float, ignition: bool, enabled: bool, parked: bool, frames=()) -> bool:
    """parked: the comma's own reading while it runs: in Park, standing, cruise and steering off."""
    if (gear := read_gear(frames)) is not None:
      self.gear, self.heard_t = gear, now
    agrees = self.gear == (GEAR_PARK, False) and now - self.heard_t < FRESH
    if not ignition or not enabled:
      self.paused, self.parked_t, self.refused = False, None, self.refused and ignition
      self.near = False
    elif self.paused:
      if not agrees:
        self.refused = now - self.heard_t >= FRESH
        self.paused, self.parked_t, self.near = False, None, False
    elif not parked or self.refused:
      self.parked_t, self.near = None, False
    else:
      self.parked_t = now if self.parked_t is None else self.parked_t
      self.near = now - self.parked_t > AFTER - 5.
      self.paused = now - self.parked_t >= AFTER and agrees
    return self.paused
