# From EVPilot (github.com/evpilotgo/openpilot, MIT)
import numpy as np

from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL

MAX_BOOST = (0.7, 0.5, 0.3)  # m/s^2 above the model, by driving personality: aggressive, standard, relaxed. comma's accel boost counts toward it
MIN_SPEED = 5 * CV.MPH_TO_MS
LAT_ACCEL_FADE, MAX_LAT_ACCEL = 0.5, 1.0  # m/s^2, the cap shrinks to 0 through a turn, off above
MODEL_SLOWING, MODEL_BRAKING = 0.1, 0.  # m/s^2, the cap shrinks from full at 0.1 to 0 at 0: never against a model that slows down (EVPilot: -0.1, -0.5)
RAMP_UP, RAMP_DOWN = 0.5, 1.5  # m/s^3


class SetSpeedAssist:
  """Raises only the model's accel toward the cruise ramp, which tapers to 0 at the set speed. Lead MPC and cruise stay in the min(), model braking wins."""
  def __init__(self):
    self.params, self.enabled, self.frame, self.boost = Params(), False, 0, 0.

  def update(self, sm, a_e2e: float, a_cruise: float, curve_offset: float = 0., boosted: float = 0.) -> float:
    """boosted: the part of a_e2e that comma's personality accel boost already added."""
    if self.frame % int(1. / DT_MDL) == 0:
      self.enabled = self.params.get_bool("SetSpeedAssist")
    self.frame += 1

    v, action, engaged = sm['carState'].vEgo, sm['modelV2'].action, sm['selfdriveState'].enabled
    lat_accel = abs(action.desiredCurvature) * v ** 2
    # curve_offset < 0: the planner's curve slowdown is on, so leave it to the model like a turn
    ok = self.enabled and engaged and not action.shouldStop and lat_accel < MAX_LAT_ACCEL and curve_offset >= 0.
    allowed = ok and v > MIN_SPEED

    # EVPilot rides through the model's braking for 3 s after an engage. Left out: the model may be braking for a red light, and a
    # light is not a lead that the lead MPC would still stop for.
    if a_e2e < MODEL_BRAKING or action.shouldStop:
      self.boost = 0.
    else:
      # Proportional, not cutoffs: the model slows a little as the boost speeds it past what it wants, and hard gates there and in turns pulsed
      cap = MAX_BOOST[sm['selfdriveState'].personality.raw] * float(np.interp(a_e2e, [MODEL_BRAKING, MODEL_SLOWING], [0., 1.]) *
                                                                    np.interp(lat_accel, [LAT_ACCEL_FADE, MAX_LAT_ACCEL], [1., 0.]))
      cap = max(cap - boosted, 0.)  # top up to the cap, don't stack on comma's boost
      target = float(np.clip(a_cruise - a_e2e, 0., cap)) if allowed else 0.
      self.boost = float(np.clip(target, self.boost - RAMP_DOWN * DT_MDL, self.boost + RAMP_UP * DT_MDL))
    return a_e2e + self.boost
