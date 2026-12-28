"""Turns the driver signals for: what is beside the car, sensors that fail, and one turn command per turn."""
from types import SimpleNamespace

import openpilot.cereal.messaging as messaging
from openpilot.cereal import custom, log
from openpilot.common.params import Params
from openpilot.common.parameterized import parameterized
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.controls.lib.desire_helper import TURN_COOLDOWN, DesireHelper
from openpilot.sunnypilot.selfdrive.controls.lib.auto_lane_change import AutoLaneChangeMode
from openpilot.sunnypilot.selfdrive.controls.lib.nav_desire import NavInputs
import itertools

Desire, TurnDirection, LaneChangeState = log.Desire, custom.ModelDataV2SP.TurnDirection, log.LaneChangeState
RIGHT_ROUTE = NavInputs(instruction=SimpleNamespace(maneuverType='turn', maneuverModifier='right', maneuverDistance=20., distanceRemaining=500., lanes=[]),
                        long_active=True)


def helper(blinker_turns=True, route_turns=False, lane_change=AutoLaneChangeMode.NUDGE):
  params = Params()
  params.put_bool('LaneTurnDesire', blinker_turns, block=True)
  params.put_bool('NavTurnDesire', route_turns, block=True)
  params.put('LaneTurnValue', 19., block=True)
  params.put('AutoLaneChangeTimer', int(lane_change), block=True)
  return DesireHelper()


def run(dh, seconds, side=None, v=6., angle=0., beside=False, push=0., nav=None, active=True):
  """push: Nm toward the blinker's side."""
  sign = 1. if side == 'left' else -1.
  out = []
  for _ in range(round(seconds / DT_MDL)):
    cs = SimpleNamespace(vEgo=v, standstill=v < .01, steeringAngleDeg=sign * angle, leftBlinker=side == 'left', rightBlinker=side == 'right',
                         leftBlindspot=beside and side == 'left', rightBlindspot=beside and side == 'right', steeringPressed=abs(push) > 1.,
                         steeringTorque=sign * push, brakePressed=False, gasPressed=False, cruiseState=SimpleNamespace(enabled=True, speed=10.))
    dh.update(cs, active, 1., nav=nav)
    out.append(dh.desire)
  return out


SIDES = [('left', Desire.turnLeft, TurnDirection.turnLeft), ('right', Desire.turnRight, TurnDirection.turnRight)]


class TestBesideTheCar(OpenpilotTestCase):
  @parameterized.expand(SIDES)
  def test_parked_car_at_the_corner_holds_the_turn_and_says_so(self, side, desire, held):
    dh = helper()
    assert set(run(dh, 1., side, beside=True)) == {Desire.none} and dh.turn_held == held
    # the driver looks and nudges toward the turn
    assert desire in run(dh, .5, side, beside=True, push=1.5) and dh.turn_held == TurnDirection.none
    assert run(dh, 1., side, beside=True)[-1] == desire  # and it stays cleared for this blinker

  @parameterized.expand(SIDES)
  def test_nudge_the_other_way_does_not_clear(self, side, desire, held):
    dh = helper()
    assert desire not in run(dh, 1., side, beside=True, push=-1.5) and dh.turn_held == held

  def test_next_blinker_is_checked_again(self):
    dh = helper()
    run(dh, .5, 'right', beside=True, push=1.5)
    run(dh, .5)
    assert set(run(dh, 1., 'right', beside=True)) == {Desire.none} and dh.turn_held == TurnDirection.turnRight

  def test_goes_on_once_it_is_clear(self):
    dh = helper()
    run(dh, 1., 'right', beside=True)
    assert run(dh, .2, 'right')[-1] == Desire.turnRight

  @parameterized.expand(SIDES)
  def test_something_passing_does_not_stop_half_a_turn(self, side, desire, held):
    dh = helper()
    run(dh, 1., side)
    run(dh, .5, side, angle=100.)  # the wheel is in the turn
    assert set(run(dh, 2., side, angle=200., beside=True)) == {desire} and dh.turn_held == TurnDirection.none

  def test_route_turn_the_same_way(self):
    dh = helper(blinker_turns=False, route_turns=True)
    assert set(run(dh, .5, 'right', beside=True, nav=RIGHT_ROUTE)) == {Desire.none} and dh.turn_held == TurnDirection.turnRight
    assert Desire.turnRight in run(dh, .5, 'right', beside=True, push=1.5, nav=RIGHT_ROUTE)

  def test_nothing_said_without_a_turn(self):
    dh = helper()
    run(dh, 1., 'right', v=15., beside=True)  # a lane change, too fast to turn
    assert dh.turn_held == TurnDirection.none
    run(dh, 1., 'right', beside=True, active=False)  # steering off
    assert dh.turn_held == TurnDirection.none


class TestSensorsFail(OpenpilotTestCase):
  def test_automatic_lane_change_needs_a_nudge(self):
    for unavailable, expected in ((False, LaneChangeState.laneChangeStarting), (True, LaneChangeState.preLaneChange)):
      dh = helper(lane_change=AutoLaneChangeMode.NUDGELESS)
      dh.blind_spot_unavailable = unavailable
      run(dh, .5, v=25.)
      run(dh, 1., 'left', v=25.)
      assert dh.lane_change_state == expected
    run(dh, .5, 'left', v=25., push=1.5)
    assert dh.lane_change_state == LaneChangeState.laneChangeStarting

  def test_turns_still_work(self):
    dh = helper()
    dh.blind_spot_unavailable = True
    assert run(dh, 1., 'right')[-1] == Desire.turnRight


class TestOneTurn(OpenpilotTestCase):
  def test_waiting_at_a_light_keeps_telling_the_model(self):
    out = run(helper(), 30., 'right', v=0.)
    assert 8 <= sum(a == Desire.none and b == Desire.turnRight for a, b in itertools.pairwise(out)) <= 11

  def test_no_new_command_once_the_car_turns(self):
    dh = helper()
    run(dh, 1., 'right')
    run(dh, 1., 'right', angle=200.)
    assert set(run(dh, 10., 'right')) == {Desire.turnRight}  # wheel back to center, blinker still on: no new edge

  def test_blinker_back_on_after_a_turn_does_not_take_the_next_street(self):
    dh = helper()
    run(dh, 1., 'right')
    run(dh, 1., 'right', angle=200.)
    run(dh, 1.5)
    assert set(run(dh, 10., 'right')) == {Desire.none}
    run(dh, TURN_COOLDOWN)
    assert run(dh, .5, 'right')[-1] == Desire.turnRight

  def test_switched_off_changes_nothing(self):
    assert set(run(helper(blinker_turns=False), 3., 'right')) == {Desire.none}


class TestAlerts(OpenpilotTestCase):
  def test_text(self):
    from openpilot.sunnypilot.selfdrive.selfdrived.events import ET, EVENTS_SP, EventNameSP
    for direction, side in ((TurnDirection.turnLeft, 'Left'), (TurnDirection.turnRight, 'Right')):
      msg = messaging.new_message('modelDataV2SP')
      msg.modelDataV2SP.turnHeld = direction
      alert = EVENTS_SP[EventNameSP.turnHeld][ET.WARNING](None, None, {'modelDataV2SP': msg.modelDataV2SP}, False, 0, None)
      assert (alert.alert_text_1, alert.alert_text_2) == (f'Something on Your {side}', 'Look, Then Nudge Wheel to Turn')
