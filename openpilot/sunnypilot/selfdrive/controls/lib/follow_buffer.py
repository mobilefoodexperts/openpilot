# From EVPilot (github.com/evpilotgo/openpilot, MIT)
import numpy as np

from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import STOP_DISTANCE

# The MPC keeps STOP_DISTANCE (6 m) on top of the follow time at every speed, which is also its whole gap behind a stopped car.
# Closer gap: 3 m at every speed. It used to fade to 0 by 45 mph; at 43 mph behind a lead that braked to -4.2 m/s^2 that left
# 24 m and a ~1 m stop in replay (route c17ea97dc5472650/0000003f seg 4). Keeping 3 m plus the hard-braking restore below
# gives ~4.5 m there.
REDUCED_BUFFER = 3.

# The full 6 m comes back while the lead brakes hard at speed, or while the MPC's crash check sees a collision coming.
RESTORE_MIN_SPEED = 25. * CV.MPH_TO_MS
RESTORE_LEAD_ACCEL = -2.  # m/s^2, radar aLeadK
RESTORE_HOLD_T = 3.  # s after the last trigger before the reduction fades back in
RESTORE_FADE_T = 2.  # s to fade the reduction back in, only while moving at RESTORE_MIN_SPEED or more


class FollowBuffer:
  def __init__(self):
    self.params, self.enabled, self.frame = Params(), False, 0
    self.hold_t = 0.
    self.scale = 1.  # how much of the reduction applies: 0 = full 6 m buffer

  def update(self, v_plan: np.ndarray, v_ego: float = 0., lead=None, crash: bool = False) -> np.ndarray:
    """Metres to take off the MPC's buffer at each node of the planned speed (0 when off or restored)."""
    if self.frame % int(1. / DT_MDL) == 0:
      self.enabled = self.params.get_bool("FollowBufferReduced")
    self.frame += 1

    hard_lead = lead is not None and lead.present and lead.aLeadK < RESTORE_LEAD_ACCEL and v_ego > RESTORE_MIN_SPEED
    if hard_lead or crash:
      self.hold_t = RESTORE_HOLD_T
      self.scale = 0.
    elif self.hold_t > 0.:
      self.hold_t = max(0., self.hold_t - DT_MDL)
    elif v_ego >= RESTORE_MIN_SPEED:
      # after a stop the full buffer stays until we're back up to speed, so a stopped car is never asked to creep closer
      self.scale = min(1., self.scale + DT_MDL / RESTORE_FADE_T)

    if not self.enabled:
      return np.zeros_like(v_plan)
    return np.full_like(v_plan, self.scale * (STOP_DISTANCE - REDUCED_BUFFER))
