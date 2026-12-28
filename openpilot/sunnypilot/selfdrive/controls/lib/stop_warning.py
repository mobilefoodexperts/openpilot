"""
"Stop Sign Ahead" and "Traffic Light Ahead", from the map, while the comma drives. The driver brakes: this never does, and nothing here knows
what a light shows. No warning does not mean no sign: many are missing on the map.
"""
import math

import openpilot.cereal.messaging as messaging
from openpilot.common.params import Params

REACTION = 3.  # s
DECEL = 1.5  # m/s^2, a normal stop
SLOW = 2.5  # m/s, the driver or the driving model already handles it
JUMP = 25.  # m, more is another sign, not a better position
TIMEOUT = 3.  # s without the map

STOP, LIGHT = "stop", "light"


class StopWarning:
  def __init__(self, sm=None):
    self.params = Params()
    self.sm = sm
    self.frame = 0
    self.enabled = False
    self.reset()

  def reset(self) -> None:
    self.distance = {STOP: math.inf, LIGHT: math.inf}
    self.done = {STOP: False, LIGHT: False}  # the driver braked for it
    self.seen_t = -math.inf
    self.last_t: float | None = None

  def update(self, v_ego: float, braking: bool, driving: bool, t: float) -> str | None:
    """What to warn of now. driving: the comma steers or controls the speed."""
    if self.frame % 50 == 0:
      self.enabled = self.params.get_bool("StopSignWarning")
    self.frame += 1
    if not self.enabled:
      self.reset()
      return None
    if self.sm is None:
      self.sm = messaging.SubMaster(["roadAheadSP"])
    self.sm.update(0)
    road = self.sm["roadAheadSP"] if self.sm.updated["roadAheadSP"] and self.sm.valid["roadAheadSP"] else None
    return self.step(v_ego, braking, driving, t, road)

  def step(self, v_ego: float, braking: bool, driving: bool, t: float, road=None) -> str | None:
    gone = v_ego * min(max(t - self.last_t, 0.), 1.) if self.last_t is not None else 0.
    self.last_t = t
    for kind in (STOP, LIGHT):
      self.distance[kind] -= gone
    if road is not None:
      self.seen_t = t
      for kind, new in ((STOP, road.stopSign), (LIGHT, road.trafficLight)):
        new = new if new > 0. else math.inf
        if new > self.distance[kind] + JUMP:
          self.done[kind] = False
        self.distance[kind] = new
    elif t - self.seen_t > TIMEOUT:
      self.distance = {STOP: math.inf, LIGHT: math.inf}

    in_time = v_ego * REACTION + v_ego ** 2 / (2. * DECEL)
    now = None
    for kind in (LIGHT, STOP):
      close = 0. < self.distance[kind] < in_time
      self.done[kind] |= close and braking
      if close and driving and v_ego > SLOW and not self.done[kind]:
        now = kind  # a stop sign goes before a light
    return now
