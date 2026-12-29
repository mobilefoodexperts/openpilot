"""
Finishes a stop the driving model began. At some stop signs the model brakes from speed as for a stop, lets go at 1 to 5 mph and drives on. When it braked
clearly, on a straight road, with nobody ahead and no blinker, the car keeps braking softly until it stands, for a second. Then the model decides again.
It never starts a stop by itself, does nothing above 5.5 mph, and only ever asks for less speed than the model.

Only where a stop sign is known. Dec 28, 2026: at a red light the model braked from 26 to 3 mph, the light turned green and it rightly drove on. From
speed and braking alone that looks the same as rolling through a sign, and this would have stopped the car at a green light. Nothing knows the signs
yet, so for now it never acts, whatever the switch says.
"""
import math

from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL

FROM_SPEED, WITHIN = 6.7, 12.  # m/s (15 mph), s: how fast the car was before
BRAKED, BRAKED_BELOW = -1.2, 5.5  # m/s^2 the model asked for below 12 mph: braking for a stop, not for a bend or a bump
SPEED = 2.45  # m/s, 5.5 mph
LETS_GO = -0.9  # m/s^2
ACCEL = -1.  # m/s^2: from 5 mph a stop in 8 ft
STANDS, STAND_TIME = 0.1, 1.  # m/s, s
LONGEST = 6.  # s
STRAIGHT = 25.  # degrees of wheel
LEAD_NEAR, LEAD_RECENT = 40., 3.  # m, s: behind a car the model and the radar know better


class FinishStop:
  def __init__(self):
    self.params = Params()
    self.enabled = False
    self.frame = 0
    self.reset()

  def reset(self) -> None:
    self.active = False
    self.fast_t = self.lead_t = -math.inf
    self.braked = self.done = False
    self.start_t = self.stand_t = 0.

  def update(self, sm, accel: float, off: bool, sign: bool = False) -> tuple[float, bool]:
    """Once per plan. accel: what the model's plan asks for. Returns it, or less, and whether to stand. sign: a stop sign
    is known right here, and no traffic light."""
    if self.frame % int(1. / DT_MDL) == 0:
      self.enabled = self.params.get_bool("FinishStop")
    self.frame += 1
    cs, lead = sm['carState'], sm['radarState'].leadOne
    if off or not self.enabled or not sign:
      self.reset()
      return accel, False
    return self.step(self.frame * DT_MDL, cs.vEgo, sm['modelV2'].action.desiredAcceleration, accel, cs.steeringAngleDeg, cs.leftBlinker or cs.rightBlinker,
                     lead.present and lead.dRel < LEAD_NEAR)

  def step(self, t: float, v: float, model: float, accel: float, angle: float, blinker: bool, lead: bool) -> tuple[float, bool]:
    if v > FROM_SPEED:
      self.fast_t, self.braked, self.done = t, False, False
    if lead:
      self.lead_t = t
    clear = t - self.lead_t > LEAD_RECENT and not blinker and abs(angle) < STRAIGHT
    if self.active:
      self.stand_t = self.stand_t if v < STANDS else t
      if not clear or t - self.stand_t >= STAND_TIME or t - self.start_t > LONGEST:
        self.active, self.done = False, True
    elif not self.done:
      if v < BRAKED_BELOW and model < BRAKED and t - self.fast_t < WITHIN:
        self.braked = True
      if self.braked and clear and STANDS < v < SPEED and model > LETS_GO:
        self.active, self.start_t, self.stand_t = True, t, t
    if not self.active:
      return accel, False
    return min(accel, ACCEL), v < 0.3
