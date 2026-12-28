"""Turns the driver signals for: what is beside the car, sensors that fail, and one turn command per turn."""
import math
import time
from types import SimpleNamespace
from unittest.mock import patch

import openpilot.cereal.messaging as messaging
from openpilot.cereal import custom, log
from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.parameterized import parameterized
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.controls.lib.desire_helper import TURN_COOLDOWN, DesireHelper
from openpilot.sunnypilot.selfdrive.controls.lib.auto_lane_change import AutoLaneChangeMode
from openpilot.sunnypilot.selfdrive.controls.lib.nav_desire import NavInputs
from openpilot.sunnypilot.selfdrive.controls.lib.nav_turn_speed import NavTurnSpeedController
from openpilot.sunnypilot.selfdrive.controls.lib.route_turn import RouteTurn
import itertools

Desire, TurnDirection, LaneChangeState = log.Desire, custom.ModelDataV2SP.TurnDirection, log.LaneChangeState
RIGHT_ROUTE = NavInputs(instruction=SimpleNamespace(maneuverType='turn', maneuverModifier='right', maneuverDistance=20., distanceRemaining=500., lanes=[]),
                        long_active=True)


def helper(blinker_turns=True, route_turns=False, lane_change=AutoLaneChangeMode.NUDGE, slowdown=False):
  params = Params()
  params.put_bool('LaneTurnDesire', blinker_turns, block=True)
  params.put_bool('NavTurnDesire', route_turns, block=True)
  params.put('LaneTurnValue', 20., block=True)
  params.put_bool('TurnSlowdown', slowdown, block=True)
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
    assert set(run(dh, .5, 'right', v=4.5, beside=True, nav=RIGHT_ROUTE)) == {Desire.none} and dh.turn_held == TurnDirection.turnRight
    assert Desire.turnRight in run(dh, .5, 'right', v=4.5, beside=True, push=1.5, nav=RIGHT_ROUTE)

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
  def test_the_next_turn_on_the_map_right_after_a_turn(self):
    for known, desire in ((TurnDirection.turnRight, Desire.turnRight), (TurnDirection.turnLeft, Desire.none), (TurnDirection.none, Desire.none)):
      dh = helper()
      run(dh, 1., 'left')
      run(dh, 1., 'left', angle=200.)
      run(dh, 1.5)
      with patch.object(RouteTurn, 'active', known != TurnDirection.none), patch.object(RouteTurn, 'update', lambda s, *a, k=known: setattr(s, 'direction', k)):
        assert set(run(dh, 2.5, 'right')) == {Desire.none}  # not at once: that would be the street right here
        assert run(dh, TURN_COOLDOWN, 'right')[-1] == desire, known

  def test_waiting_at_a_light_keeps_telling_the_model(self):
    out = run(helper(), 30., 'right', v=0.)
    # every 5 s, and never more often: told every second before the corner, the model steered too much in it (Dec 28, 2026)
    assert 5 <= sum(a == Desire.none and b == Desire.turnRight for a, b in itertools.pairwise(out)) <= 7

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


class TestSlowsForTheTurn(OpenpilotTestCase):
  @staticmethod
  def drive(dh, side, mph, seconds=12., gas_at=None, blinker_off_at=None, corner_at=6., radius=None, planned_side=None):
    """modeld's desire helper and plannerd's slowdown together, from cruise set at mph. The wheel turns from corner_at for 3 s.
    radius: m of the corner in the model's plan, which sees it 4 s ahead. Returns the speeds (mph) each frame and the alerts."""
    s = NavTurnSpeedController(SimpleNamespace(openpilotLongitudinalControl=True))
    v_set, v, a, speeds, alerts = mph * CV.MPH_TO_MS, mph * CV.MPH_TO_MS, 0., [], []
    for i in range(round(seconds / DT_MDL)):
      t = i * DT_MDL
      on = t >= .5 and (blinker_off_at is None or t < blinker_off_at)
      gas = gas_at is not None and gas_at <= t < gas_at + 1.
      cs = SimpleNamespace(vEgo=v, standstill=False, steeringAngleDeg=(220. if side == 'left' else -220.) if corner_at <= t < corner_at + 3. else 0.,
                           leftBlinker=on and side == 'left', rightBlinker=on and side == 'right', leftBlindspot=False, rightBlindspot=False,
                           steeringPressed=False, steeringTorque=0., brakePressed=False, gasPressed=gas,
                           cruiseState=SimpleNamespace(enabled=True, speed=v_set))
      dh.update(cs, True, 1.)
      msg = messaging.new_message('modelDataV2SP').modelDataV2SP
      msg.navTurnSpeed, msg.navTurnSpeedFinal = dh.turn_speed_limit
      msg.laneTurnDirection = dh.lane_turn_direction
      model = messaging.new_message('modelV2').modelV2
      if radius is not None:
        plan_t = [.25 * n for n in range(33)]
        k = (-1. if (planned_side or side) == 'left' else 1.) / radius
        model.orientationRate.t, model.velocity.x = plan_t, [v] * 33
        model.orientationRate.z = [k * v if corner_at <= t + p < corner_at + 3. else 0. for p in plan_t]
      sm = type('SM', (dict,), {'seen': {'modelDataV2SP': True, 'modelV2': radius is not None},
                                'recv_time': {'modelDataV2SP': time.monotonic()}})(modelDataV2SP=msg, modelV2=model)
      s.update(sm, True, gas, v, a, SimpleNamespace(add=alerts.append))
      cruise = min(1., (v_set - v) * 2.)
      a = 1. if gas else min(s.a_target, cruise) if s.active else cruise
      v = max(v + a * DT_MDL, 0.)
      speeds.append(v / CV.MPH_TO_MS)
    return speeds, alerts

  @parameterized.expand([('left',), ('right',)])
  def test_from_cruise_at_20(self, side):
    corner_mph = 15.
    speeds, alerts = self.drive(helper(slowdown=True), side, 20.)
    at = lambda t: speeds[round(t / DT_MDL)]  # noqa: E731
    assert at(.4) > 19.9 and corner_mph - 1. < at(6.) < corner_mph + 1.5 and corner_mph - 1. < at(8.) < corner_mph + 1.
    assert at(11.9) > 17. and len(alerts) == 1  # and speeds back up after the turn
    decel = max((a - b) * CV.MPH_TO_MS / DT_MDL for a, b in itertools.pairwise(speeds))
    assert decel < 1.5  # gently

  @parameterized.expand([  # corners measured on a Model X on Dec 28, 2026, and the speed it took them at by itself
    ('left', 8.9, 9.2), ('left', 15.4, 13.4), ('left', 9.6, 8.7), ('right', 8.8, 10.4), ('right', 15.4, 13.4)])
  def test_slows_more_for_a_tight_corner(self, side, radius, driven):
    speeds, alerts = self.drive(helper(slowdown=True), side, 20., radius=radius)
    v = speeds[round(7. / DT_MDL)]
    assert (v * CV.MPH_TO_MS) ** 2 / radius < 2.9  # inside openpilot's 3 m/s^2 cap, so the car can follow the corner
    assert 9.5 < v < driven + 2.5 and len(alerts) == 1
    assert speeds[-1] > 14.  # and it lets go after

  def test_brakes_harder_only_when_signaled_late(self):
    """A 29 ft corner from 20 mph, signaled 66 ft (2.2 s) or 140 ft (4.8 s) before it."""
    def hardest(corner_at):
      speeds, _ = self.drive(helper(slowdown=True), 'left', 20., corner_at=corner_at, radius=8.9)
      # the corner is at a fixed time here and the car slows on the way, so it is a little closer than those distances
      assert speeds[round((corner_at + .5) / DT_MDL)] < 12.
      return max((a - b) * CV.MPH_TO_MS / DT_MDL for a, b in itertools.pairwise(speeds))
    late, early = hardest(2.7), hardest(5.3)
    assert early < 1.6 < late < 2.6

  @parameterized.expand(SIDES)
  def test_lets_go_as_the_wheel_unwinds(self, side, desire, held):
    dh = helper(slowdown=True)
    run(dh, 1., side)
    for angle, seconds, limited in ((200., .3, True), (320., 1.2, True), (200., .3, True), (140., .3, True), (120., .3, False), (60., .3, False)):
      run(dh, seconds, side, angle=angle)
      assert (dh.turn_speed_limit[0] > 0.) == limited, angle

  @parameterized.expand(SIDES)
  def test_lining_up_while_it_waits_is_not_the_turn(self, side, desire, held):
    dh = helper(slowdown=True)
    run(dh, 1., side)
    run(dh, 1., side, v=1., angle=160.)  # creeping, then easing the wheel back for a gap
    for angle in (60., 320.):
      run(dh, .5, side, v=1., angle=angle)
      assert dh.turn_speed_limit[0] > 0.

  @staticmethod
  def corner(s, v, a, direction=TurnDirection.none, held=TurnDirection.none, radius=8.9, start=0., limit=6.7):
    """One planner frame with a left corner in the plan, start m ahead."""
    msg, model = messaging.new_message('modelDataV2SP').modelDataV2SP, messaging.new_message('modelV2').modelV2
    msg.navTurnSpeed = msg.navTurnSpeedFinal = limit
    msg.laneTurnDirection, msg.turnHeld = direction, held
    model.orientationRate.t, model.velocity.x = [.25 * n for n in range(33)], [v] * 33
    model.orientationRate.z = [-v / radius if radius and start <= .25 * n * v < start + 14. else 0. for n in range(33)]
    sm = type('SM', (dict,), {'seen': {'modelDataV2SP': True, 'modelV2': True}, 'recv_time': {'modelDataV2SP': time.monotonic()}})
    s.update(sm(modelDataV2SP=msg, modelV2=model), True, False, v, a, SimpleNamespace(add=lambda e: None))
    return s.a_target

  def test_something_beside_the_car_does_not_drop_the_braking(self):
    s, a = NavTurnSpeedController(SimpleNamespace(openpilotLongitudinalControl=True)), 0.
    for _ in range(20):
      a = self.corner(s, 8., a, TurnDirection.turnLeft, start=14.)
    braking = a
    for _ in range(8):  # held 0.4 s
      a = self.corner(s, 8., a, held=TurnDirection.turnLeft, start=14.)
      assert a <= braking + .1 < -1.
    # and held from the start
    s, a = NavTurnSpeedController(SimpleNamespace(openpilotLongitudinalControl=True)), 0.
    for _ in range(20):
      a = self.corner(s, 6.7, a, held=TurnDirection.turnLeft)
    assert a < -.5  # at the turn speed, so only the corner slows it

  def test_route_turn_never_speeds_up_in_the_corner(self):
    """A route turn's command ends at its maneuver point, in the corner; its speed limit goes on for 20 m."""
    s, a = NavTurnSpeedController(SimpleNamespace(openpilotLongitudinalControl=True)), 0.
    for _ in range(40):
      a = self.corner(s, 4.7, a, TurnDirection.turnLeft)
    for _ in range(40):
      a = self.corner(s, 4.7, a)
      assert a < .3
    for _ in range(40):  # the plan straightens
      a = self.corner(s, 4.7, a, radius=None)
    assert a > .9
    for _ in range(40):  # and a later bend to the same side is not this turn, with the next turn's limit already there
      a = self.corner(s, 6.7, a, radius=12.)
      assert a > -.1
    self.corner(s, 4.7, a, limit=0.)
    assert s.corner == s.corner_side == 0.

  def test_a_gentle_bend_never_brakes_hard(self):
    """Above a 12 mph turn speed with the road bending a little, as coming out of a right turn."""
    s, a = NavTurnSpeedController(SimpleNamespace(openpilotLongitudinalControl=True)), 0.
    for _ in range(40):
      a = self.corner(s, 6.7, a, TurnDirection.turnLeft, radius=60., limit=5.4)
    assert -1.5 <= a < -1.

  def test_a_corner_far_ahead_does_not_slow_it_yet(self):
    s, a = NavTurnSpeedController(SimpleNamespace(openpilotLongitudinalControl=True)), 0.
    for _ in range(20):
      a = self.corner(s, 6.7, a, TurnDirection.turnLeft, start=24.)
    assert a > -.2

  def test_a_little_too_late_in_the_corner_brakes_gently(self):
    s = NavTurnSpeedController(SimpleNamespace(openpilotLongitudinalControl=True))
    msg, model = messaging.new_message('modelDataV2SP').modelDataV2SP, messaging.new_message('modelV2').modelV2
    msg.navTurnSpeed = msg.navTurnSpeedFinal = 6.7
    msg.laneTurnDirection = TurnDirection.turnLeft
    v, radius, a = 6.2, 14., 0.  # 13.9 mph where 13.2 is right
    model.orientationRate.t, model.velocity.x, model.orientationRate.z = [.25 * n for n in range(33)], [v] * 33, [-v / radius] * 33
    for _ in range(40):
      sm = type('SM', (dict,), {'seen': {'modelDataV2SP': True, 'modelV2': True}, 'recv_time': {'modelDataV2SP': time.monotonic()}})
      s.update(sm(modelDataV2SP=msg, modelV2=model), True, False, v, a, SimpleNamespace(add=lambda e: None))
      a = s.a_target
    assert -.8 < a < 0.

  def test_wide_corner_or_the_other_side_changes_nothing(self):
    plain, _ = self.drive(helper(slowdown=True), 'left', 20.)
    assert self.drive(helper(slowdown=True), 'left', 20., radius=40.)[0] == plain
    assert self.drive(helper(slowdown=True), 'left', 20., radius=9., planned_side='right')[0] == plain

  def test_tight_corner_never_slows_with_the_setting_off(self):
    speeds, alerts = self.drive(helper(), 'left', 20., radius=9.)
    assert min(speeds) > 19.9 and not alerts

  def test_off_by_default(self):
    assert Params().get_default_value('TurnSlowdown') is False
    speeds, alerts = self.drive(helper(), 'right', 20.)
    assert min(speeds) > 19.9 and not alerts

  def test_never_slows_a_lane_change(self):
    for mph in (22., 30., 60.):
      speeds, alerts = self.drive(helper(slowdown=True), 'right', mph, corner_at=99.)
      assert min(speeds) > mph - .1 and not alerts

  @parameterized.expand([({'gas_at': 3.},), ({'blinker_off_at': 3.},)])
  def test_gas_or_blinker_off_ends_it(self, how):
    speeds, _ = self.drive(helper(slowdown=True), 'right', 20., corner_at=99., **how)
    assert speeds[-1] > 19.

  def test_never_speeds_up_a_slow_car(self):
    speeds, _ = self.drive(helper(slowdown=True), 'left', 8.)
    assert max(speeds) < 8.1

  def test_a_route_turn_keeps_its_own_slowdown(self):
    dh = helper(route_turns=True, slowdown=True)
    run(dh, .5, 'right', nav=RIGHT_ROUTE)
    assert dh.blinker_turn_speed.limit == 0. and dh.turn_speed_limit == (dh.nav_desire.speed_limit, dh.nav_desire.limit_turn_speed)


class TestTooLateForARouteTurn(OpenpilotTestCase):
  @staticmethod
  def approach(mph, side='right', signal_at=60., turn_at=0., beside=False):
    """At a steady speed toward the route's right turn, 120 m ahead. The distances the alert showed at, and the turn commands."""
    dh, d, v, shown, turned = helper(route_turns=True), 120., mph * CV.MPH_TO_MS, [], []
    while d > turn_at:
      nav = NavInputs(instruction=SimpleNamespace(maneuverType='turn', maneuverModifier='right', maneuverDistance=d, distanceRemaining=500. + d, lanes=[]),
                      long_active=True)
      out = run(dh, DT_MDL, side if d < signal_at else None, v=v, nav=nav, beside=beside)
      shown += [d] * dh.nav_desire.too_late
      turned += [d] * (out[0] == Desire.turnRight)
      d -= v * DT_MDL
    return shown, turned

  def test_says_so_when_it_goes_straight(self):
    for mph in (25., 30., 45.):
      shown, turned = self.approach(mph)
      assert shown and not turned and shown[0] > 8., mph  # before the corner

  def test_quiet_when_it_turns_or_nobody_signaled_for_it(self):
    shown, turned = self.approach(13.)
    assert turned and not shown
    assert not self.approach(30., side=None)[0]
    assert not self.approach(30., side='left')[0]
    assert not self.approach(30., beside=True)[0]  # something beside the car has its own alert

  @staticmethod
  def at(dh, d, seconds, v, side='right', **kwargs):
    """At v toward the route's right turn, from d m before it. The distance after, and whether it was reported and slowed each frame."""
    late, limits = [], []
    for _ in range(round(seconds / DT_MDL)):
      nav = NavInputs(instruction=SimpleNamespace(maneuverType='turn', maneuverModifier='right', maneuverDistance=d,
                                                      distanceRemaining=kwargs.get('remaining', 500.) + d, lanes=[]),
                      long_active=not kwargs.get('gas', False), accel=kwargs.get('accel', 0.))
      cs = SimpleNamespace(vEgo=v, standstill=False, steeringAngleDeg=0., leftBlinker=side == 'left', rightBlinker=side == 'right',
                           leftBlindspot=False, rightBlindspot=False, steeringPressed=False, steeringTorque=0., brakePressed=False,
                           gasPressed=kwargs.get('gas', False), cruiseState=SimpleNamespace(enabled=True, speed=20.))
      dh.update(cs, True, 1., nav=nav)
      late.append(dh.nav_desire.too_late)
      limits.append(dh.turn_speed_limit[0])
      d -= v * DT_MDL
    return d, late, limits

  def test_lets_go_of_the_brakes(self):
    # 40 mph, signaled 45 m before: no way to make it, so it never brakes on through the intersection
    dh = helper(route_turns=True)
    self.at(dh, 80., 1.5, 17.9, side=None)
    _, late, limits = self.at(dh, 45., 3.5, 17.9)
    assert late[6] and not any(limits[6:])

  def test_said_once_and_for_a_while(self):
    dh = helper(route_turns=True)
    self.at(dh, 80., .5, 17.9, side=None)
    d, late, _ = self.at(dh, 70., .5, 17.9)
    assert late[-1]
    d, late, _ = self.at(dh, d, .1, 17.9, side=None)  # blinker off
    assert not any(late)
    _, late, _ = self.at(dh, d, .8, 17.9)  # and on again, at the same turn
    assert not any(late)
    dh = helper(route_turns=True)
    d, _, _ = self.at(dh, 9., .5, 1.6, side=None)
    _, late, _ = self.at(dh, d, 4.5, 1.6)  # 5 s to go past it
    assert any(late) and not late[-1] and 2.9 < sum(late) * DT_MDL < 3.1

  def test_in_reach_again_slows_again(self):
    # too fast for it, then the driver brakes: the turn is on again
    dh = helper(route_turns=True)
    d, _, _ = self.at(dh, 50., .5, 12., side=None)
    d, late, limits = self.at(dh, d, .5, 12.)
    assert late[-1] and limits[-1] == 0.
    _, _, limits = self.at(dh, d, .5, 5.)
    assert limits[-1] > 0.

  def test_not_said_for_a_turn_called_off_or_a_stop(self):
    dh = helper(route_turns=True)
    self.at(dh, 90., .5, 17.9)
    d, _, _ = self.at(dh, 80., .5, 17.9, gas=True)  # the gas calls the slowdown off
    _, late, _ = self.at(dh, d, 2., 17.9)
    assert not any(late)
    for accel, said in ((-1.5, False), (0., True)):  # stopping at the line it may still turn from there; slow, but past the last point
      dh = helper(route_turns=True)
      d, _, _ = self.at(dh, 11., .5, 4., side=None)
      _, late, _ = self.at(dh, d, .5, 4., accel=accel)
      assert late[-1] == said

  def test_text(self):
    from openpilot.sunnypilot.selfdrive.selfdrived.events import ET, EVENTS_SP, EventNameSP
    alert = EVENTS_SP[EventNameSP.navTurnTooLate][ET.WARNING]
    assert (alert.alert_text_1, alert.alert_text_2) == ("Too Late for This Turn", "The Car Goes Straight")

  def test_signaled_late_brakes_harder(self):
    s = NavTurnSpeedController(SimpleNamespace(openpilotLongitudinalControl=True))
    msg = messaging.new_message('modelDataV2SP').modelDataV2SP
    msg.navTurnSpeedFinal = 6.7
    hardest = {}
    for limit in (17., 12.):  # m/s the profile allows here, at 17.9 (40 mph)
      msg.navTurnSpeed, a = limit, 0.
      for _ in range(30):
        sm = type('SM', (dict,), {'seen': {'modelDataV2SP': True}, 'recv_time': {'modelDataV2SP': time.monotonic()}})(modelDataV2SP=msg)
        s.update(sm, True, False, 17.9, a, SimpleNamespace(add=lambda e: None))
        a = s.a_target
      hardest[limit] = a
    assert hardest[17.] >= -1.71 and math.isclose(hardest[12.], -2.5, abs_tol=.01)


class TestEasesOffBeforeTheSignal(OpenpilotTestCase):
  at = staticmethod(TestTooLateForARouteTurn.at)

  def test_slows_gently_to_22_mph(self):
    dh, d, v, slowest = helper(route_turns=True), 260., 40. * CV.MPH_TO_MS, 0.
    while d > 1.:
      d, _, limits = self.at(dh, d, DT_MDL, v, side=None)
      v_new = min(v, limits[-1]) if limits[-1] else v
      slowest, v = max(slowest, (v - v_new) / DT_MDL), v_new
      if d > 200.:
        assert v > 39. * CV.MPH_TO_MS  # not from far away
    assert 21.5 < v / CV.MPH_TO_MS < 22.5 and dh.desire == Desire.none  # and it never turns without the signal

  def test_a_new_route_with_the_turn_close_ahead_never_brakes_hard(self):
    dh = helper(route_turns=True)
    _, _, limits = self.at(dh, 45., .5, 17.9, side=None)
    assert all(17. < limit < 17.9 for limit in limits)

  def test_not_on_a_highway(self):
    # navd takes a car up to 25 m beside the route for one on it: the turn may be the frontage road's
    for mph, eased in ((45., True), (60., False)):
      _, _, limits = self.at(helper(route_turns=True), 120., .5, mph * CV.MPH_TO_MS, side=None)
      assert (limits[-1] > 0.) == eased, mph

  def test_also_with_the_blinker_on_from_far_out(self):
    dh = helper(route_turns=True)
    _, _, limits = self.at(dh, 300., .3, 20.)  # too far out to be this turn's signal yet
    assert dh.nav_desire.route_blinker is None and limits[-1] > 0.

  def test_not_again_at_every_corner_after_driving_past_one(self):
    dh = helper(route_turns=True)
    d, _, limits = self.at(dh, 60., 5.5, 10., side=None)
    assert any(limits) and d < 10.
    d, _, _ = self.at(dh, d, 4., 10., side=None)
    _, _, limits = self.at(dh, 100., 4., 10., side=None, remaining=400.)  # the next turn, on the new route
    assert not any(limits)
    d, _, limits = self.at(dh, 60., .5, 10., remaining=400.)  # signaled for: it slows, and eases down again from here on
    assert limits[-1] > 0. and not dh.nav_desire.easing_ignored

  def test_who_calls_it_off(self):
    for how in ({'gas': True}, {'side': 'left'}):
      dh = helper(route_turns=True)
      d, _, limits = self.at(dh, 100., .5, 13., **({'side': None} | {}))
      assert limits[-1] > 0.
      d, _, _ = self.at(dh, d, .3, 13., **({'side': None} | how))
      _, _, limits = self.at(dh, d, .5, 13., side=None)
      assert limits[-1] == 0., how  # and it stays off for this turn

  def test_only_with_route_turns_and_openpilot_on_the_speed(self):
    _, _, limits = self.at(helper(), 60., .5, 17.9, side=None)
    assert not any(limits)
    dh = helper(route_turns=True)
    nav = NavInputs(instruction=RIGHT_ROUTE.instruction, long_active=False)
    run(dh, .5, None, v=17.9, nav=nav)
    assert dh.turn_speed_limit[0] == 0.


class TestSignalCue(OpenpilotTestCase):
  @staticmethod
  def drive(mph, side='right', signal_at=0., route_turns=True, active=True):
    """At a steady speed toward the route's right turn, 300 m ahead, to 5 m before it. The seconds before it each cue showed at."""
    dh, d, v, shown = helper(route_turns=route_turns), 300., mph * CV.MPH_TO_MS, []
    long_active = side != 'stock'
    side = side if long_active else None
    while d > 5.:
      nav = NavInputs(instruction=SimpleNamespace(maneuverType='turn', maneuverModifier='right', maneuverDistance=d, distanceRemaining=500. + d, lanes=[]),
                      long_active=long_active)
      run(dh, DT_MDL, side if d < signal_at else None, v=v, nav=nav, active=active)
      if dh.nav_turn_cue != TurnDirection.none:
        assert dh.nav_turn_cue == TurnDirection.turnRight
        shown.append(d / v)
      d -= v * DT_MDL
    return shown

  @parameterized.expand([(15., 6., 8.), (25., 8., 10.), (40., 11., 13.), (50., 10., 12.)])
  def test_asks_in_time_and_stops_when_it_is_too_late(self, mph, least, most):
    shown = self.drive(mph)
    assert least < shown[0] < most  # time to react and to slow gently
    assert len(shown) > 40 and shown[-1] > 1.  # over 2 s of it, and quiet once a signal no longer helps

  def test_a_signal_in_the_first_3_s_makes_the_turn(self):
    for mph in (15., 25., 40.):
      v = mph * CV.MPH_TO_MS
      assert self.drive(mph)[0] - 3. > self.drive(mph)[-1], mph
      signaled = (self.drive(mph)[0] - 3.) * v
      assert self.drive(mph, signal_at=signaled)[-1] * v >= signaled - 1.  # off as the blinker comes on

  def test_not_without_route_turns_steering_or_a_plain_turn(self):
    assert not self.drive(25., route_turns=False) and not self.drive(25., active=False)
    assert not self.drive(25., side='left', signal_at=300.)  # the blinker is on for something else
    assert not self.drive(25., signal_at=300.)  # already signaled

  def test_without_openpilot_on_the_speed_only_where_a_signal_turns(self):
    assert not self.drive(45., side='stock') and not self.drive(20., side='stock')
    assert self.drive(11., side='stock')

  def test_never_for_another_turn(self):
    dh = helper(route_turns=True)
    TestTooLateForARouteTurn.at(dh, 80., 1., 13., side=None)
    assert dh.nav_turn_cue == TurnDirection.turnRight
    TestTooLateForARouteTurn.at(dh, 400., 1., 13., side=None, remaining=900.)  # a new route
    assert dh.nav_turn_cue == TurnDirection.none

  def test_waits_with_the_driver_at_a_red_light(self):
    dh = helper(route_turns=True)
    TestTooLateForARouteTurn.at(dh, 40., 2., 6., side=None)
    TestTooLateForARouteTurn.at(dh, 28., 5., .01, side=None)
    assert dh.nav_turn_cue == TurnDirection.turnRight

  def test_text(self):
    from openpilot.sunnypilot.selfdrive.selfdrived.events import ET, EVENTS_SP, EventNameSP
    for direction, side in ((TurnDirection.turnLeft, 'Left'), (TurnDirection.turnRight, 'Right')):
      msg = messaging.new_message('modelDataV2SP')
      msg.modelDataV2SP.navTurnCue = direction
      alert = EVENTS_SP[EventNameSP.navTurnCue][ET.WARNING](None, None, {'modelDataV2SP': msg.modelDataV2SP}, False, 0, 0)
      assert alert.alert_text_1 == f'Signal {side}' and alert.alert_text_2 == 'For the Turn on Your Route'


class TestAlerts(OpenpilotTestCase):
  def test_text(self):
    from openpilot.sunnypilot.selfdrive.selfdrived.events import ET, EVENTS_SP, EventNameSP
    for direction, side in ((TurnDirection.turnLeft, 'Left'), (TurnDirection.turnRight, 'Right')):
      msg = messaging.new_message('modelDataV2SP')
      msg.modelDataV2SP.turnHeld = direction
      alert = EVENTS_SP[EventNameSP.turnHeld][ET.WARNING](None, None, {'modelDataV2SP': msg.modelDataV2SP}, False, 0, None)
      assert (alert.alert_text_1, alert.alert_text_2) == (f'Something on Your {side}', 'Look, Then Nudge Wheel to Turn')
