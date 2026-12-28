import math
from types import SimpleNamespace

from openpilot.cereal import log
from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.selfdrive.controls.lib.longitudinal_planner import A_CRUISE_MIN, get_cruise_accel
from openpilot.sunnypilot.selfdrive.controls.lib.auto_lane_change import AutoLaneChangeMode
from openpilot.sunnypilot.selfdrive.controls.lib.route_turn import RouteTurn, TurnDirection

MPH = CV.MPH_TO_MS


def nav(distance, kind="turn", modifier="left"):
  return SimpleNamespace(maneuverDistance=distance, maneuverType=kind, maneuverModifier=modifier)


def one_step(distance, left=True, right=False, v=12., **kwargs):
  turn = RouteTurn()
  turn.step(left, right, v, 0., nav(distance, **kwargs))
  return turn


class FakeNav:
  """navd: an instruction every second, from a position `lag` seconds old."""
  def __init__(self, distance, lag=0.):
    self.distance, self.lag, self.frame, self.message = distance, lag, 0, None
    self.updated, self.valid = {"navInstruction": False}, {"navInstruction": True, "roadAheadSP": True}
    self.v = 0.

  def __getitem__(self, _):
    return self.message

  def update(self, _):
    self.updated["roadAheadSP"] = False
    self.updated["navInstruction"] = self.frame % 20 == 0
    if self.updated["navInstruction"]:
      # navd moves on to the next maneuver 10 m past the turn
      self.message = nav(self.distance + self.lag * self.v) if self.distance > -10 else nav(400., modifier="right")
    self.frame += 1


class FakeMap(FakeNav):
  """road_ahead.py: five times a second, no route."""
  def __init__(self, distance, lag=0., lanes=1):
    super().__init__(distance, lag)
    self.lanes = lanes

  def update(self, _):
    self.updated = {"navInstruction": False, "roadAheadSP": self.frame % 4 == 0}
    if self.updated["roadAheadSP"]:
      left = self.distance + self.lag * self.v
      self.message = road(self.lanes, [left] if left > 0 else [])
    self.frame += 1


class TestRouteTurn(OpenpilotTestCase):
  def test_only_for_the_turn_the_blinker_is_on_for(self):
    assert one_step(100).direction == TurnDirection.turnLeft
    assert one_step(100, left=False, right=True, modifier="sharp right").direction == TurnDirection.turnRight
    assert not one_step(100, left=False).active  # no blinker
    assert not one_step(100, right=True).active  # hazards
    assert not one_step(100, modifier="right").active  # the other side
    assert not one_step(100, modifier="slight left").active
    assert not one_step(100, kind="off ramp").active
    assert not one_step(100, kind="fork").active
    assert not one_step(300).active  # too far: a lane change
    assert one_step(190, v=25.).active  # sooner at speed

  def test_eases_down_before_the_blinker(self):
    for kwargs in ({}, {"modifier": "right"}):
      turn = one_step(60, left=False, **kwargs)
      assert not turn.active
      assert 22 * MPH < turn.speed(12.) < 29 * MPH
    assert one_step(60, left=False, kind="fork").speed(12.) == math.inf
    assert one_step(-5, left=False).speed(12.) == math.inf  # drove past it

  def test_gas_drops_it_for_this_turn_only(self):
    turn = one_step(60, left=False)
    turn.step(False, False, 12., .05, gas=True)
    turn.step(False, False, 12., .1, nav(59.))
    assert turn.speed(12.) == math.inf
    turn.step(False, False, 12., .15, nav(200.))
    assert turn.speed(12.) < math.inf

  def test_route_lost_or_changed(self):
    turn = one_step(100)
    turn.step(True, False, 12., .05, nav(100.), nav_valid=False)
    assert not turn.active
    turn = one_step(100)
    turn.step(True, False, 12., .05, nav(900.))
    assert not turn.active
    turn = one_step(100, v=0.)
    turn.step(True, False, 0., 5.)
    assert not turn.active
    # in the crossing it finishes
    turn = one_step(5)
    turn.step(True, False, 5., .05, nav(900.))
    assert turn.active
    for i in range(200):
      turn.step(True, False, 5., .1 + i * DT_MDL)
    assert not turn.active

  def test_ends_with_the_blinker(self):
    turn = one_step(50)
    turn.step(False, False, 12., .05)
    assert not turn.active

  def test_off(self):
    Params().put_bool("RouteTurns", False, block=True)
    turn = RouteTurn(FakeNav(50.))
    turn.update(True, False, 12., 0.)
    assert not turn.active


def road(lanes, left=(), right=()):
  return SimpleNamespace(lanes=lanes, left=list(left), right=list(right))


def signal(lanes, v=12., left=(), right=(), side="left", nav_msg=None, gas=False):
  """No blinker, then one, with the map known."""
  turn = RouteTurn()
  turn.set_road(road(lanes, left, right), True, 0.)
  turn.step(False, False, v, 0., nav_msg)
  turn.step(side == "left", side == "right", v, .05, gas=gas)
  return turn


class TestMap(OpenpilotTestCase):
  def test_street_close_is_a_turn(self):
    for lanes in (0, 1, 2):
      assert signal(lanes, left=[60.]).direction == TurnDirection.turnLeft
      assert signal(lanes, right=[60.], side="right").direction == TurnDirection.turnRight
      assert not signal(lanes, right=[60.]).active  # the other side
      assert not signal(lanes, left=[200.]).active
      assert not signal(lanes).active

  def test_street_too_close_to_be_the_one(self):
    assert not signal(2, v=14., left=[8.]).active
    assert abs(signal(2, v=14., left=[8., 90.]).distance - 90.) < 1.

  def test_more_lanes_decides_as_the_blinker_comes_on(self):
    turn = signal(2, left=[150.])
    for i in range(100):
      turn.step(True, False, 12., .1 + i * DT_MDL)
      turn.set_road(road(2, [150. - 12. * i * DT_MDL]), True, .1 + i * DT_MDL)
    assert not turn.active  # the lane change is on its way
    assert not signal(2, v=17., left=[60.]).active  # 38 mph
    assert not signal(2, left=[60.], gas=True).active
    assert not signal(2, left=[115.]).active
    assert signal(1, left=[115.]).active
    assert not signal(2, left=[60.], nav_msg=nav(900., modifier="right")).active  # the route goes on

  def test_one_lane_has_no_lane_to_change_to(self):
    assert signal(1).no_lane
    assert signal(1, v=25.).no_lane
    assert not signal(2).no_lane
    assert not signal(0).no_lane
    turn = signal(1, left=[160.])
    assert not turn.active
    for i in range(60):
      turn.step(True, False, 12., .1 + i * DT_MDL)
      turn.set_road(road(1, [160. - 12. * i * DT_MDL]), True, .1 + i * DT_MDL)
    assert turn.active

  def test_gas_and_passing_the_street_end_it(self):
    turn = signal(2, left=[60., 100.])
    turn.step(True, False, 12., .1, gas=True)
    turn.step(True, False, 12., .15)
    assert not turn.active
    turn = signal(2, v=6., left=[20., 70.])
    for i in range(200):
      t = .1 + i * DT_MDL
      turn.set_road(road(2, [d - 6. * t for d in (20., 70.) if d > 6. * t]), True, t)
      turn.step(True, False, 6., t)
    assert not turn.active

  def test_no_slowing_before_the_blinker(self):
    turn = RouteTurn()
    turn.set_road(road(1, [60.], [60.]), True, 0.)
    turn.step(False, False, 12., 0.)
    assert turn.speed(12.) == math.inf

  def test_old_map_position_does_not_count(self):
    turn = signal(1)
    turn.step(False, False, 12., 5.)
    assert not turn.no_lane


class TestDrive(OpenpilotTestCase):
  def drive(self, mph, blinker_at, start=350., lag=0., route=True, lanes=None):
    """Drives up to a left turn with the lane changes set to no nudge. The car follows the cruise law."""
    params = Params()
    params.put_bool("LaneTurnDesire", True, block=True)
    params.put("LaneTurnValue", 19.0, block=True)
    params.put("AutoLaneChangeTimer", AutoLaneChangeMode.NUDGELESS, block=True)
    params.put_bool("RouteTurns", route, block=True)
    helper = DesireHelper()
    source = FakeNav(start, lag) if lanes is None else FakeMap(start, lag, lanes)
    helper.route_turn.sm = source
    clock = [0.]
    update = helper.route_turn.update
    helper.route_turn.update = lambda left, right, v, _, gas=False: update(left, right, v, clock[0], gas)
    v, a, distance, desires, slowest = mph * MPH, 0., start, set(), 0.
    speed_at_turn = None
    while distance > -20 and clock[0] < 60:
      source.distance, source.v = distance, v
      left = distance < blinker_at
      CS = SimpleNamespace(vEgo=v, standstill=False, steeringAngleDeg=0., gasPressed=False, leftBlinker=left, rightBlinker=False,
                           leftBlindspot=False, rightBlindspot=False, steeringPressed=False, steeringTorque=0, brakePressed=False)
      helper.update(CS, True, 1.0)
      desires.add(helper.desire)
      a = get_cruise_accel(min(mph * MPH, helper.route_turn.speed(v)), v, a, a, DT_MDL,
                           a_min=-helper.route_turn.decel_max() if helper.route_turn.speed(v) < v else A_CRUISE_MIN)
      slowest = min(slowest, a)
      v = max(v + a * DT_MDL, 0.)
      distance -= v * DT_MDL
      clock[0] += DT_MDL
      if speed_at_turn is None and distance < 10:
        speed_at_turn = v / MPH
    return desires, speed_at_turn, slowest

  def test_without_a_route_turn_it_changes_lanes(self):
    assert log.Desire.laneChangeLeft in self.drive(29, 80., route=False)[0]

  def test_slows_and_turns_instead(self):
    for mph in (22, 25, 29, 35, 45):
      for blinker in (100., 65., 35.):
        for lag in (0., 1.):
          case = (mph, blinker, lag)
          desires, speed, slowest = self.drive(mph, blinker, lag=lag)
          assert log.Desire.laneChangeLeft not in desires, case
          assert log.Desire.turnLeft in desires, case
          assert speed < 18.8, (case, speed)
          assert slowest > -2.05, (case, slowest)

  def test_early_blinker_still_changes_into_the_turn_lane(self):
    desires = self.drive(29, 240.)[0]
    assert log.Desire.laneChangeLeft in desires
    assert log.Desire.turnLeft in desires

  def test_without_a_destination(self):
    for lanes in (1, 2):
      for mph in (22, 25, 29, 33):
        for blinker in (90., 55.) if mph < 30 else (90.,):
          for lag in (0., .4):
            case = (lanes, mph, blinker, lag)
            desires, speed, slowest = self.drive(mph, blinker, lag=lag, lanes=lanes)
            assert log.Desire.laneChangeLeft not in desires, case
            assert log.Desire.turnLeft in desires, case
            assert speed < 18.8, (case, speed)
            assert slowest > -2.05, (case, slowest)
    # too late to be slow enough: no lane change either
    assert log.Desire.laneChangeLeft not in self.drive(33, 45., lanes=2)[0]

  def test_one_lane_never_changes_lanes_by_itself(self):
    for blinker in (300., 200., 100., 30.):
      assert log.Desire.laneChangeLeft not in self.drive(29, blinker, lanes=1)[0]
    assert log.Desire.laneChangeLeft in self.drive(29, 200., lanes=2)[0]


class TestWithTheOtherRouteTurns(OpenpilotTestCase):
  """NavTurnDesire (nav_desire.py) makes the turns on the route its own way: this one leaves them alone, and keeps the map's."""
  @staticmethod
  def signal(distance, nav, elsewhere, lanes=2):
    turn = RouteTurn()
    turn.route_elsewhere = elsewhere
    streets = SimpleNamespace(lanes=lanes, left=[distance], right=[])
    for i in range(20):
      turn.set_road(streets, True, i * .05)
      turn.step(i > 5, False, 9., i * .05, nav)
    return turn

  def test_never_both_on_a_route(self):
    for lanes in (1, 2):
      assert self.signal(60., nav(60.), False, lanes).active
      turn = self.signal(60., nav(60.), True, lanes)
      assert not turn.active and turn.speed(9.) == math.inf and turn.no_lane is (lanes == 1)

  def test_the_map_still_counts_without_a_route(self):
    turn = self.signal(60., None, True)
    assert turn.active and turn.from_map

  def test_setting(self):
    params = Params()
    for other in (False, True):
      params.put_bool("NavTurnDesire", other, block=True)
      turn = RouteTurn(FakeNav(50.))
      turn.read_params()
      assert turn.route_elsewhere is other
