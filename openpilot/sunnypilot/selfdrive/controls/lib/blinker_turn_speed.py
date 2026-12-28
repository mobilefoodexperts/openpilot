"""
Slows the car for a turn the driver signals for, without a route.

Nothing knows where that corner is, so it starts when the turn does: the blinker is on, the turn command goes to the driving model
and the car is already slow enough to turn (LaneTurnValue, at most 20 mph). From there it slows gently to the speed a corner can
be taken at, 15 mph for the wide turn and 12 for the tight one, and holds it until the car has made the turn.

Off by default, and only while openpilot controls the speed. The gas ends it for that turn, and so does switching the blinker off.
It never makes the car go faster, and it never slows a car that is above turning speed: up there the blinker is a lane change.
"""
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.sunnypilot.selfdrive.controls.lib.nav_desire import NAV_TURN_DECEL, NAV_TURN_FAR_SPEED, NAV_TURN_NEAR_SPEED

STRAIGHT_ANGLE = 30.  # deg of steering wheel, below this after the turn started, the car is through it


class BlinkerTurnSpeed:
  def __init__(self):
    self.params = Params()
    self.param_read_counter = 0
    self.enabled = False
    self.side: bool | None = None  # the side (left) of the turn it slows for
    self.done = False  # the turn was made, or the driver pressed the gas: nothing more for this blinker
    self.limit = 0.  # m/s, 0 for none
    self.final = 0.  # m/s the limit comes down to

  def update_params(self) -> None:
    if self.param_read_counter % 50 == 0:
      self.enabled = self.params.get_bool("TurnSlowdown")
    self.param_read_counter += 1

  def update(self, side: bool | None, signaled: bool | None, turn_started: bool, carstate, right_hand_traffic: bool) -> None:
    """side: the side (left) of the turn command out now, or held for something beside the car, None without one.
    signaled: the blinker's side (left)."""
    self.update_params()
    if signaled is None or signaled != self.side:
      self.side, self.done, self.limit, self.final = None, False, 0., 0.
    if side is not None and self.side is None:
      self.side = side
    through = turn_started and abs(carstate.steeringAngleDeg) < STRAIGHT_ANGLE
    self.done |= self.side is not None and (through or carstate.gasPressed)
    if not self.enabled or side is None or self.side is None or self.done:
      self.limit = self.final = 0.
      return

    final = NAV_TURN_FAR_SPEED if self.side == right_hand_traffic else NAV_TURN_NEAR_SPEED
    if self.limit <= 0.:
      self.limit = max(carstate.vEgo, final)  # from the speed the car has, so it eases in
    self.limit = max(self.limit - NAV_TURN_DECEL * DT_MDL, final)
    self.final = final
