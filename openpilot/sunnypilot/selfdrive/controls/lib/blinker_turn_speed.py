"""
Slows the car for a turn the driver signals for, without a route.

Nothing knows where that corner is, so it starts when the turn does: the blinker is on, the turn command goes to the driving model
and the car is already slow enough to turn (LaneTurnValue, at most 20 mph). From there it slows gently to the speed a corner can
be taken at, 15 mph, or less for a tighter corner (plannerd reads that from the driving model's plan, nav_turn_speed.py), and
holds it until the car comes out of the turn.

Off by default, and only while openpilot controls the speed. The gas ends it for that turn, except to get going after a stop.
Switching the blinker off ends it too.
It never makes the car go faster, and it never slows a car that is above turning speed: up there the blinker is a lane change.
"""
import math

from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.sunnypilot.selfdrive.controls.lib.nav_desire import NAV_TURN_DECEL, NAV_TURN_FAR_SPEED
from openpilot.sunnypilot.selfdrive.controls.lib.turn_wait import GasFromStop

STRAIGHT_ANGLE = 30.  # deg of steering wheel, below this after the turn started, the car is through it
UNWIND_FRACTION = 0.4  # or below this much of the turn's largest angle: it is coming out, where a driver speeds up...
UNWIND_HEADING = math.radians(45.)  # ...once it turned this far: a car lining up while it waits also moves the wheel back


class BlinkerTurnSpeed:
  def __init__(self):
    self.params = Params()
    self.param_read_counter = 0
    self.enabled = False
    self.gas = GasFromStop()
    self.side: bool | None = None  # the side (left) of the turn it slows for
    self.done = False  # the turn was made, or the driver pressed the gas: nothing more for this blinker
    self.peak_angle = 0.  # deg, the largest since the turn started
    self.limit = 0.  # m/s, 0 for none
    self.final = 0.  # m/s the limit comes down to

  def update_params(self) -> None:
    if self.param_read_counter % 50 == 0:
      self.enabled = self.params.get_bool("TurnSlowdown")
    self.param_read_counter += 1

  def update(self, side: bool | None, signaled: bool | None, turn_started: bool, turn_heading: float, carstate) -> None:
    """side: the side (left) of the turn command out now, or held for something beside the car, None without one.
    signaled: the blinker's side (left). turn_heading: rad turned toward it, roughly."""
    self.update_params()
    gas = self.gas.update(carstate.vEgo, carstate.gasPressed)
    if signaled is None or signaled != self.side:
      self.side, self.done, self.limit, self.final = None, False, 0., 0.
    if side is not None and self.side is None:
      self.side = side
    angle = abs(carstate.steeringAngleDeg)
    self.peak_angle = max(self.peak_angle, angle) if turn_started else 0.
    unwound = UNWIND_FRACTION * self.peak_angle if turn_heading > UNWIND_HEADING else 0.
    through = turn_started and angle < max(STRAIGHT_ANGLE, unwound)
    self.done |= self.side is not None and (through or gas)
    if not self.enabled or side is None or self.side is None or self.done:
      self.limit = self.final = 0.
      return

    final = NAV_TURN_FAR_SPEED
    if self.limit <= 0.:
      self.limit = max(carstate.vEgo, final)  # from the speed the car has, so it eases in
    self.limit = max(self.limit - NAV_TURN_DECEL * DT_MDL, final)
    self.final = final
