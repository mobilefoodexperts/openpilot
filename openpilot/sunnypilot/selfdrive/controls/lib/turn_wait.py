"""
A car that stopped with the blinker on starts into its turn only once the driver taps the gas.

Nothing here can tell a red light or a stop sign: the driving model stops for some of them, mostly, and starts again when it thinks it can. The
driver looks, and the gas is the word that it is clear. It never makes the car stop: braking for the light or the sign stays the driver's job.

On with "Slow for turns" or "Route turns", and only while openpilot controls the speed. Every stop needs its own tap, in a queue too.
"""
from openpilot.common.params import Params

STOPPED = 0.3  # m/s
ROLLING = 1.   # m/s, from here on the next stop is a new one
AWAY = 7.7     # m/s (17 mph), faster than any corner is taken


class TurnWait:
  def __init__(self):
    self.params = Params()
    self.frame = 0
    self.enabled = False
    self.waiting = False
    self.go = False  # the driver tapped the gas since the car stopped

  def update(self, left_blinker: bool, right_blinker: bool, v_ego: float, gas: bool, long_active: bool) -> bool:
    if self.frame % 50 == 0:
      self.enabled = self.params.get_bool("TurnSlowdown") or self.params.get_bool("NavTurnDesire")
    self.frame += 1
    if not self.enabled or not long_active or left_blinker == right_blinker:
      self.waiting = self.go = False
      return False
    if v_ego > ROLLING and not gas:
      self.go = False
    self.go |= gas
    self.waiting = not self.go and (self.waiting or v_ego < STOPPED)
    return self.waiting


class GasFromStop:
  """The gas on the way to a turn means the driver takes it from here, except to get going after a stop."""
  def __init__(self):
    self.from_stop = False

  def update(self, v_ego: float, gas: bool) -> bool:
    self.from_stop = v_ego < STOPPED or (self.from_stop and v_ego < AWAY)
    return gas and not self.from_stop
