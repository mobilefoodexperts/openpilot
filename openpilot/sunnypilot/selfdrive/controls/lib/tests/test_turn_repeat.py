import types

from openpilot.cereal import log
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper

RIGHT, LEFT = log.Desire.turnRight, log.Desire.turnLeft


class TestTurnRepeat(OpenpilotTestCase):
  """The model hears a turn as the desire comes on. When, in frames of 0.05 s, for a drive of (frames, m/s, curvature, blinker, blind spot)"""
  def setUp(self):
    super().setUp()
    params = Params()
    params.put_bool("LaneTurnDesire", True)
    params.put("LaneTurnValue", 20.)
    params.put_bool("TurnPlanFollow", False)
    params.put_bool("RouteTurns", False)

  def told(self, *drive, side=RIGHT):
    dh, before, said, n = DesireHelper(), log.Desire.none, [], 0
    for frames, v, curvature, blinker, spot in drive:
      for _ in range(frames):
        right = side == RIGHT
        cs = types.SimpleNamespace(vEgo=v, leftBlinker=blinker and not right, rightBlinker=blinker and right, leftBlindspot=spot and not right,
                                   rightBlindspot=spot and right, steeringPressed=False, steeringTorque=0., brakePressed=False)
        dh.update(cs, True, 0., curvature=curvature if right else -curvature)
        if dh.desire == side and before != side:
          said.append(n)
        before = dh.desire
        n += 1
    return said

  def test_again_on_the_way_to_the_corner(self):
    assert self.told((250, 6., 0., True, False)) == [0, 98, 196]

  def test_not_while_turning_in(self):
    # as on Dec 28, 2026: blinker, 4 s to the corner, about 20 deg into it after 5 s, out of it after 8 s
    for side in (RIGHT, LEFT):
      assert self.told((80, 6., 0., True, False), (70, 4.5, .12, True, False), (60, 5., 0., True, False), side=side) == [0]

  def test_a_bend_on_the_way_to_the_light_does_not_use_it_up(self):
    said = self.told((60, 4., .02, True, False), (300, 0., 0., True, False))
    assert len(said) >= 3

  def test_again_after_standing_in_the_corner(self):
    said = self.told((20, 4., 0., True, False), (15, 4., .1, True, False), (150, 0., .1, True, False))
    assert len(said) >= 2

  def test_a_command_that_comes_back_while_turning_in(self):
    assert self.told((60, 5., 0., True, False), (12, 4.5, .12, True, False), (5, 4.5, .12, True, True), (60, 4.5, .12, True, False)) == [0]

  def test_a_new_blinker_is_a_new_turn(self):
    corner = ((40, 6., 0., True, False), (70, 4.5, .12, True, False), (10, 5., 0., False, False))
    assert self.told(*corner, *corner) == [0, 120]
