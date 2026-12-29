from itertools import pairwise
from types import SimpleNamespace

from openpilot.cereal import log
from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper

MPH = CV.MPH_TO_MS


class TestTurnReminder(OpenpilotTestCase):
  def told(self, speed, curvature=lambda t: .03, stronger=True, seconds=6., left=False, blinker=True, blind=lambda t: False):
    """The times the model is told about a turn. speed(t) in mph, curvature(t) in 1/m, positive to the right."""
    params = Params()
    params.put_bool("LaneTurnDesire", True, block=True)
    params.put_bool("TurnPlanFollow", stronger, block=True)
    params.put_bool("RouteTurns", False, block=True)
    helper, times, last = DesireHelper(), [], log.Desire.none
    turn = log.Desire.turnLeft if left else log.Desire.turnRight
    for frame in range(round(seconds * 20)):
      t = frame / 20
      CS = SimpleNamespace(vEgo=speed(t) * MPH, leftBlinker=left and blinker, rightBlinker=not left and blinker, leftBlindspot=blind(t),
                           rightBlindspot=blind(t), steeringPressed=False, steeringTorque=0, brakePressed=False)
      helper.update(CS, True, 0., curvature=curvature(t) if curvature else None)
      assert helper.desire in (log.Desire.none, turn)
      if helper.desire != last and helper.desire == turn:
        times.append(t)
      last = helper.desire
    return times

  def test_every_second_while_crawling_in_the_corner(self):
    for left in (False, True):
      times = self.told(lambda t: 3., lambda t, k=-.05 if left else .05: k, left=left)  # 6 deg after 1.6 s
      assert 1.5 < times[1] < 2.5 and len(times) == 5, times
      assert all(.95 <= b - a <= 1.1 for a, b in pairwise(times[1:])), times

  def test_never_while_waiting_for_a_gap(self):
    """Rolling up to the corner with the blinker on: the model must not be told to go."""
    normal = [0., 4.9]
    assert self.told(lambda t: 4., lambda t: 0.) == normal
    assert self.told(lambda t: 3., lambda t: .008) == normal  # a bend before the corner
    assert self.told(lambda t: 3., lambda t: -.05) == normal  # turned to the other side
    assert self.told(lambda t: 3., None) == normal  # not known
    # turned in, and then stopped to wait
    times = self.told(lambda t: 3. if t < 2.5 else 0., lambda t: .05, seconds=7.)
    assert not [t for t in times if 2.6 < t < 5.], times

  def test_a_stop_in_the_corner_starts_over(self):
    # turned in for 2.5 s, stands until 6 s, then creeps straight on, still waiting
    times = self.told(lambda t: 4. if t < 2.5 else 0. if t < 6. else 3., lambda t: .05 if t < 2.5 else 0., seconds=11.)
    before = [t for t in times if t < 2.6]
    after = [t for t in times if t > 2.6]
    assert len(before) > 1 and all(b - a > 4.8 for a, b in pairwise([before[-1], *after])), times

  def test_as_before_otherwise(self):
    normal = [0., 4.9]
    assert self.told(lambda t: 4., lambda t: .005, stronger=False) == normal
    assert self.told(lambda t: 12., stronger=False) == [0.]  # also with the switch off: it is a fault
    # the model reads a late one as another turn (Dec 28, 2026: it steered left again after the turn)
    assert self.told(lambda t: 12.) == [0.]
    assert self.told(lambda t: 12., lambda t: .005) == normal  # hardly turned yet
    assert self.told(lambda t: 0.) == normal  # standing
    assert self.told(lambda t: 2.5 * t) == [0.]  # starting off: 20 deg into the corner by then
    assert self.told(lambda t: 2.5 * t, lambda t: .005) == normal
    assert self.told(lambda t: 4., blinker=False) == []

  def test_a_blip_late_in_the_turn_is_not_one_more_turn(self):
    # a car in the blind spot for half a second, 60 deg round
    assert self.told(lambda t: 12., lambda t: .06, blind=lambda t: 3.5 < t < 4.) == [0.]
    assert self.told(lambda t: 21. if 3.5 < t < 4. else 12., lambda t: .06) == [0.]
    # early in the turn it is told again
    assert len(self.told(lambda t: 12., lambda t: .002, blind=lambda t: 1. < t < 1.5)) == 2

  def test_the_first_one_always_comes(self):
    # the blinker on at 25 mph on a street that bends more than 30 deg, then slowing down for the corner
    times = self.told(lambda t: max(25. - 2. * t, 12.), lambda t: .02 if t < 4. else .001, seconds=7.)
    assert len(times) == 1 and 2. < times[0] < 3.2, times

  def test_not_on_the_way_out(self):
    # 60 deg are turned after 2.8 s
    times = self.told(lambda t: 6., lambda t: .14)
    assert not [t for t in times if 3. < t < 3.7], times
    assert len([t for t in times if t > 3.]) <= 1, times
