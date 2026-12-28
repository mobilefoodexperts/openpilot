"""Route turns at the speed for their side: 12 mph for a near side turn, 15 mph for a far side one, 10 mph for a sharp one."""
import time
from types import SimpleNamespace

import openpilot.cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.common.parameterized import parameterized
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.nav_desire import NAV_TURN_FAR_SPEED, NAV_TURN_HOLD, NAV_TURN_MARGIN, NAV_TURN_NEAR_SPEED, \
  NAV_TURN_SPEED, NavDesireController, NavInputs, TurnDirection, route_turn_speed
from openpilot.sunnypilot.selfdrive.controls.lib.nav_turn_speed import NavTurnSpeedController

MPH = 0.44704
MAX_LATERAL_ACCEL = 3.0  # m/s^2, openpilot's cap (clip_curvature)


def approach(modifier, v0, signal_at=110., signal=True, rht=True, stop_at=None, start=200.):
  """modeld's controller and plannerd's together, driving up to a turn and through it. Returns the pulses' distances to the
  maneuver, the speed at each distance, and the alerts."""
  params = Params()
  for key in ('NavAutoTurn', 'NavAutoTurnFarSide', 'NavExitDesire'):
    params.put_bool(key, False, block=True)
  params.put_bool('NavTurnDesire', True, block=True)
  c, s = NavDesireController(), NavTurnSpeedController(SimpleNamespace(openpilotLongitudinalControl=True))
  left = 'left' in modifier
  v, a, d, previous, waited = v0, 0., start, TurnDirection.none, 0.
  pulses, speeds, alerts = [], [], []
  while d > -NAV_TURN_HOLD:
    on = signal and d <= signal_at
    cs = SimpleNamespace(vEgo=v, standstill=v < 0.01, leftBlinker=on and left, rightBlinker=on and not left, leftBlindspot=False, rightBlindspot=False,
                         gasPressed=False, steeringPressed=False, steeringTorque=0., brakePressed=False,
                         cruiseState=SimpleNamespace(enabled=True, speed=v0))
    instruction = SimpleNamespace(maneuverType='turn', maneuverModifier=modifier, maneuverDistance=d, distanceRemaining=d + 500., lanes=[])
    c.update(cs, True, NavInputs(instruction=instruction, long_active=True, right_hand_traffic=rht, accel=max(a, 0.)))
    if c.turn_direction != TurnDirection.none and previous == TurnDirection.none:
      pulses.append((d, c.turn_direction))
    previous = c.turn_direction
    msg = messaging.new_message('modelDataV2SP').modelDataV2SP
    msg.navTurnSpeed, msg.navTurnSpeedFinal = c.speed_limit, c.limit_turn_speed
    sm = type('SM', (dict,), {'seen': {'modelDataV2SP': True}, 'recv_time': {'modelDataV2SP': time.monotonic()}})(modelDataV2SP=msg)
    events = SimpleNamespace(add=alerts.append)
    s.update(sm, True, False, v, a, events)
    a = min(s.a_target, 0.5 if v < v0 else 0.) if s.active else (0.5 if v < v0 else 0.)
    if stop_at is not None and d <= stop_at + 12. and waited < 30.:  # a red light at the stop line, 30 s
      a = -v ** 2 / (2 * max(d - stop_at, 0.3)) if v > 0.05 else 0.
      waited += DT_MDL if v <= 0.05 else 0.
      v = 0. if v <= 0.05 else v
    v = max(v + a * DT_MDL, 0.)
    speeds.append((d, v))
    d -= v * DT_MDL
  return pulses, speeds, alerts


class TestSideSpeeds(OpenpilotTestCase):
  def test_speed_by_side_and_sharpness(self):
    for direction, rht, expected in [('right', True, NAV_TURN_NEAR_SPEED), ('left', True, NAV_TURN_FAR_SPEED), ('right', False, NAV_TURN_FAR_SPEED),
                                     ('left', False, NAV_TURN_NEAR_SPEED), ('sharpRight', True, NAV_TURN_SPEED), ('sharpLeft', True, NAV_TURN_SPEED)]:
      assert route_turn_speed(('turn', direction), rht) == expected
    assert route_turn_speed(None, True) == NAV_TURN_SPEED
    assert 14. < NAV_TURN_NEAR_SPEED / MPH < 16. and 14. < NAV_TURN_FAR_SPEED / MPH < 16.  # a tight corner lowers it, not the side

  def test_corners_fit_the_lateral_cap(self):
    # the tightest path at turn speed: a wide corner to either side, and a tight sharp one. Tighter ones: test_blinker_turns.py
    for speed, radius in [(NAV_TURN_NEAR_SPEED, 15.), (NAV_TURN_FAR_SPEED, 15.), (NAV_TURN_SPEED, 7.)]:
      assert speed ** 2 / MAX_LATERAL_ACCEL <= radius

  @parameterized.expand([(modifier, speed, mph) for modifier, speed in (('right', NAV_TURN_NEAR_SPEED), ('left', NAV_TURN_FAR_SPEED), ('sharp right',
                         NAV_TURN_SPEED))
                         for mph in (25, 30, 35, 40)])
  def test_signaled_turn(self, modifier, speed, mph):
    pulses, speeds, alerts = approach(modifier, mph * MPH, signal_at=15. + 12. * mph * MPH)
    side = TurnDirection.turnLeft if 'left' in modifier else TurnDirection.turnRight
    assert len(pulses) == 1 and pulses[0][1] == side
    assert 8. < pulses[0][0] < 40.  # about 3 s before it steers
    through = [v for d, v in speeds if -NAV_TURN_HOLD < d <= 8.]
    assert speed - 0.5 <= min(through) and max(through) <= speed + 0.5  # holds the speed for its side, no slower and no faster
    assert next(v for d, v in speeds if d <= NAV_TURN_MARGIN) <= speed + 0.6
    assert len(alerts) == 1

  @parameterized.expand([('right',), ('left',)])
  def test_no_signal_no_turn(self, modifier):
    pulses, speeds, alerts = approach(modifier, 30. * MPH, signal=False)
    assert not pulses and len(alerts) <= 1  # it eases off for the turn on the route, ready for a signal, and drives on straight
    assert 21. * MPH < min(v for _, v in speeds) < 23. * MPH and speeds[-1][1] > 23. * MPH

  @parameterized.expand([('right',), ('left',)])
  def test_too_late_goes_straight(self, modifier):
    pulses, _, _ = approach(modifier, 40. * MPH, signal_at=20.)
    assert not pulses

  @parameterized.expand([('right', 12.), ('left', 14.)])
  def test_red_light(self, modifier, stop_line):
    # signaled, then 30 s at a stop line: the model still has the turn as the car pulls away
    pulses, speeds, _ = approach(modifier, 30. * MPH, signal_at=170., stop_at=stop_line)
    assert len(pulses) >= 5 and pulses[-1][0] >= 5.
    assert max(v for d, v in speeds if d < stop_line) <= (NAV_TURN_FAR_SPEED if modifier == 'left' else NAV_TURN_NEAR_SPEED) + 0.5
