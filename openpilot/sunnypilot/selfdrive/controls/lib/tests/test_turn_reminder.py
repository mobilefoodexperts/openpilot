from itertools import pairwise
from types import SimpleNamespace

from openpilot.cereal import log
from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper

MPH = CV.MPH_TO_MS


class TestTurnReminder(OpenpilotTestCase):
  def told(self, speed, stronger=True, seconds=6., right=True):
    """The times the model is told about a right turn. speed(t) in mph."""
    params = Params()
    params.put_bool("LaneTurnDesire", True, block=True)
    params.put_bool("TurnPlanFollow", stronger, block=True)
    params.put_bool("RouteTurns", False, block=True)
    helper, times, last = DesireHelper(), [], log.Desire.none
    for frame in range(round(seconds * 20)):
      CS = SimpleNamespace(vEgo=speed(frame / 20) * MPH, leftBlinker=False, rightBlinker=right, leftBlindspot=False, rightBlindspot=False,
                           steeringPressed=False, steeringTorque=0, brakePressed=False)
      helper.update(CS, True, 0.)
      assert helper.desire in (log.Desire.none, log.Desire.turnRight)
      if helper.desire != last and helper.desire == log.Desire.turnRight:
        times.append(frame / 20)
      last = helper.desire
    return times

  def test_every_second_while_crawling(self):
    times = self.told(lambda t: 4.)
    assert len(times) == 6
    assert all(.95 <= b - a <= 1.1 for a, b in pairwise(times)), times

  def test_as_before_otherwise(self):
    normal = [0., 4.9]
    assert self.told(lambda t: 4., stronger=False) == normal
    assert self.told(lambda t: 12.) == normal  # a normal turn
    assert self.told(lambda t: 0.) == normal  # waiting
    assert self.told(lambda t: 2.5 * t) == normal  # starting off
    assert self.told(lambda t: 4., right=False) == []

  def test_slowing_down_into_a_crawl(self):
    times = self.told(lambda t: max(14. - 3. * t, 4.))
    assert times[0] == 0. and 2. <= times[1] <= 2.1, times
