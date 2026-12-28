"""A drive on a route PitStop made (the Tesla's own, or on the offline maps): navd follows it and modeld's controller makes its
turns, each confirmed with the blinker."""
import math
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import openpilot.cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.navigation.navd import RouteEngine
from openpilot.selfdrive.navigation.route import METERS_PER_DEGREE
from openpilot.sunnypilot.selfdrive.controls.lib.nav_desire import NavDesireController, NavInputs, TurnDirection

# north 200 m, right, east 200 m, left, north 200 m
CORNERS = [(0., 0.), (0., 200.), (200., 200.), (200., 400.)]


def lonlat(x, y):
  return [x / METERS_PER_DEGREE, y / METERS_PER_DEGREE]


def pitstop_route(version=1):
  maneuvers = [{'type': 'depart', 'modifier': ''}, {'type': 'turn', 'modifier': 'right'}, {'type': 'turn', 'modifier': 'left'}]
  steps = [{'geometry': {'coordinates': [lonlat(*a), lonlat(*b)]}, 'distance': math.dist(a, b), 'duration': 20., 'name': 'St', 'maneuver': m}
           for a, b, m in zip(CORNERS, CORNERS[1:], maneuvers, strict=False)]
  end = CORNERS[-1]
  steps.append({'geometry': {'coordinates': [lonlat(*end)] * 2}, 'distance': 0., 'duration': 0., 'name': '', 'maneuver': {'type': 'arrive', 'modifier': ''}})
  longitude, latitude = lonlat(*end)
  return {'version': version, 'source': 'tesla', 'destination': {'latitude': latitude, 'longitude': longitude}, 'code': 'Ok',
          'routes': [{'legs': [{'steps': steps}], 'distance': 600., 'duration': 60.}]}


class FakeSM(dict):
  def __init__(self):
    super().__init__()
    self.valid, self.recv_time, self.logMonoTime, self.frame = {}, {}, {}, 0

  def update(self, _timeout):
    self.frame += 1


def drive(blinker):
  """Drive the corners at 5 m/s with 1 Hz GPS. blinker(distance to the next corner, corner index) -> 'left', 'right' or None.
  Returns [(corner index, m before it, direction)] of each turn command."""
  params = Params()
  params.put_bool('NavTurnDesire', True, block=True)
  route = pitstop_route()
  values = {'NavRouteOverride': route, 'NavDestination': route['destination']}
  nav_params, pm, sm, now = MagicMock(), MagicMock(), FakeSM(), [1000.]
  nav_params.get.side_effect = values.get
  nav_params.remove.side_effect = lambda key: values.pop(key, None)
  commands, previous = [], TurnDirection.none
  with patch('openpilot.selfdrive.navigation.navd.Api'), patch('requests.get', side_effect=AssertionError('no online routing')), \
       patch.object(time, 'monotonic', side_effect=lambda: now[0]):
    engine, c = RouteEngine(sm, pm, params=nav_params), NavDesireController()
    leg, along, v, instruction, received = 0, 0., 5., None, 0.
    for frame in range(round(590. / v / DT_MDL)):
      a, b = CORNERS[leg], CORNERS[leg + 1]
      length = math.dist(a, b)
      heading = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1]))
      x, y = (a[i] + (b[i] - a[i]) * along / length for i in (0, 1))
      if frame % 20 == 0:
        longitude, latitude = lonlat(x, y)
        sm['gpsLocationExternal'] = SimpleNamespace(hasFix=True, latitude=latitude, longitude=longitude, bearingDeg=heading, speed=v, bearingAccuracyDeg=1.)
        sm['gpsLocation'] = SimpleNamespace(hasFix=False)
        sm.valid = {'gpsLocation': False, 'gpsLocationExternal': True}
        sm.recv_time = dict.fromkeys(sm.valid, now[0])
        sm.logMonoTime = dict.fromkeys(sm.valid, int(now[0] * 1e9))
        engine.update()
        msg = next(call.args[1] for call in reversed(pm.send.call_args_list) if call.args[0] == 'navInstruction')
        instruction = messaging.log_from_bytes(msg.to_bytes()).navInstruction if msg.valid else None
        received = now[0]
      side = blinker(length - along, leg)
      cs = SimpleNamespace(vEgo=v, standstill=False, leftBlinker=side == 'left', rightBlinker=side == 'right', leftBlindspot=False, rightBlindspot=False,
                           gasPressed=False, steeringPressed=False, steeringTorque=0., brakePressed=False, cruiseState=SimpleNamespace(enabled=True, speed=10.))
      c.update(cs, True, NavInputs(instruction=instruction, age=now[0] - received, long_active=True))
      if c.turn_direction != TurnDirection.none and previous == TurnDirection.none:
        commands.append((leg, length - along, c.turn_direction))
      previous = c.turn_direction
      along += v * DT_MDL
      now[0] += DT_MDL
      if along >= length and leg + 2 < len(CORNERS):
        leg, along = leg + 1, along - length
  return commands


class TestPitstopRouteTurns(OpenpilotTestCase):
  def test_makes_each_signaled_turn_once(self):
    commands = drive(lambda distance, leg: None if distance > 60. else ('right', 'left', None)[leg])
    assert [(leg, direction) for leg, _, direction in commands] == [(0, TurnDirection.turnRight), (1, TurnDirection.turnLeft)], commands
    for _, distance, _ in commands:
      assert 15. < distance < 30., commands  # about 3 s before the car steers, 8 m from the corner

  def test_no_turn_without_the_blinker(self):
    assert drive(lambda distance, leg: None) == []

  def test_no_turn_with_the_wrong_blinker(self):
    assert drive(lambda distance, leg: None if distance > 60. else ('left', 'right', None)[leg]) == []

  def test_signaled_far_from_any_turn(self):
    # a driveway halfway along the block
    assert drive(lambda distance, leg: 'right' if 100. < distance < 130. else None) == []
