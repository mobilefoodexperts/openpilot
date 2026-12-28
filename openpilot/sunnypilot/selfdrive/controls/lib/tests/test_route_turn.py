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
from openpilot.sunnypilot.selfdrive.controls.lib.route_turn import RoadSides, RouteTurn, TurnDirection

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
    assert not one_step(190, v=25.).active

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
    turn.step(True, False, 0., 15.)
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
  """lanes our way on a two way road, 0 unknown."""
  return SimpleNamespace(lanes=lanes, left=list(left), right=list(right), noLaneLeft=lanes <= 1, noLaneRight=lanes == 1, oneWay=False)


RIGHT_LANE, LEFT_LANE = (2.2, 0., 0.), (5.6, .9, .1)


class Car:
  """Steps a RouteTurn at 20 Hz with the map shifting under the car."""
  def __init__(self, lanes=2, left=(), right=(), v=12., route=None, see=(None, 0., 0.)):
    self.turn, self.t, self.v, self.driven = RouteTurn(), 0., v, 0.
    self.lanes, self.left, self.right, self.map_on, self.route = lanes, left, right, True, route
    self.see(*see)
    self.run(1.5)

  def see(self, edge, line=0., outer=0.):
    self.turn.sides.edge, self.turn.sides.line, self.turn.sides.outer = edge, line, outer

  def run(self, seconds, left=False, right=False, gas=False, v=None):
    self.v = self.v if v is None else v
    for _ in range(round(seconds / DT_MDL)):
      self.t += DT_MDL
      self.driven += self.v * DT_MDL
      if self.map_on:
        self.turn.set_road(road(self.lanes, [d - self.driven for d in self.left if d > self.driven],
                                [d - self.driven for d in self.right if d > self.driven]), self.t)
      message = nav(self.route[0] - self.driven, *self.route[1:]) if self.route else None
      self.turn.step(left, right, self.v, self.t, message, True, gas)
    return self.turn


class TestMap(OpenpilotTestCase):
  # the first 18 m are driven before the blinker; on more lanes a left turn is made from the left lane
  def test_street_close_is_a_turn(self):
    for lanes in (0, 1, 2):
      for side in ("left", "right"):
        turn = Car(lanes, see=LEFT_LANE if side == "left" else RIGHT_LANE, **{side: [80.]}).run(.1, **{side: True})
        assert turn.hold and turn.active, (lanes, side)
    assert not Car(2, right=[80.]).run(.1, left=True).hold  # the other side
    assert not Car(2, left=[250.]).run(.1, left=True).hold
    assert not Car(2, left=[140.]).run(.1, left=True).hold
    assert not Car(2, left=[80.], v=17.).run(.1, left=True).hold  # 38 mph
    assert not Car(2, left=[80.]).run(.1, left=True, gas=True).hold
    assert not Car(2, left=[80.], route=(900., "turn", "right")).run(.1, left=True).hold  # the route goes on

  def test_late_blinker_holds_without_braking_hard(self):
    turn = Car(2, left=[34.], v=13.).run(.1, left=True)
    assert turn.hold and not turn.active

  def test_no_lane_on_that_side(self):
    for v in (12., 25.):
      assert Car(1, v=v).run(.1, left=True).hold
      assert Car(1, v=v).run(.1, right=True).hold
      assert Car(0, v=v).run(.1, left=True).hold
      assert not Car(0, v=v).run(.1, right=True).hold
      assert not Car(2, v=v).run(.1, left=True).hold

  def test_hold_lasts_as_long_as_the_blinker(self):
    car = Car(1)
    car.run(.5, left=True)
    car.map_on = False
    assert car.run(10., left=True).hold
    car.map_on, car.lanes = True, 2
    assert car.run(5., left=True).hold
    assert not car.run(.1).hold

  def test_one_wrong_match_on_a_highway(self):
    car = Car(2, v=29.)
    car.lanes, car.left = 1, [car.driven + 200.]
    car.run(.2)
    assert not car.run(.2, left=True).active
    car.lanes, car.left = 2, ()
    turn = car.run(1., left=True)
    assert not turn.active and turn.speed(29.) == math.inf

  def test_street_that_goes_away(self):
    car = Car(1, left=[100.])
    assert car.run(.5, left=True).active
    car.left = ()
    assert not car.run(1.5, left=True).active

  def test_gas(self):
    # before the corner it ends the slowing, and only that
    car = Car(1, left=[100.])
    car.run(.2, left=True)
    turn = car.run(.2, left=True, gas=True)
    assert turn.hold and not turn.active
    assert not car.run(1., left=True).active
    # overtaking on a two lane road: no braking when the foot lifts
    car = Car(1, left=[300.], v=18.)
    car.run(2., left=True, gas=True)
    assert not car.run(3., left=True).active
    # a tap in the corner keeps the slow speed
    car = Car(1, left=[60.])
    car.run(2.5, left=True, v=6.)
    car.run(.3, left=True, gas=True)
    assert car.run(.5, left=True).active

  def test_slow_until_through_and_not_the_next_street(self):
    car = Car(2, left=[60., 120.], v=6., see=LEFT_LANE)
    assert car.run(7., left=True).active  # just past the middle
    assert car.run(.2).active  # the blinker goes off while the car still turns
    assert not car.run(6.).active
    car = Car(2, left=[60., 120.], v=6., see=LEFT_LANE)
    car.run(13., left=True)
    assert not car.run(.5, left=True).active

  def test_no_slowing_before_the_blinker(self):
    assert Car(1, left=[80.], right=[80.]).turn.speed(12.) == math.inf


class TestWhichLane(OpenpilotTestCase):
  def test_camera(self):
    def model(edge, line, outer):
      return SimpleNamespace(roadEdges=[SimpleNamespace(y=[-7.]), SimpleNamespace(y=[edge])], laneLineProbs=[.2, .8, line, outer])
    for values, right, left in ((RIGHT_LANE, True, False), (LEFT_LANE, False, True), ((4.4, .1, 0.), False, False)):
      sides = RoadSides()
      for _ in range(3):
        sides.update(model(*values))
      assert (sides.nothing_right, sides.in_left_lane(2)) == (right, left)
      assert not sides.in_left_lane(3) and not sides.in_left_lane(0)

  def test_driveway_on_the_right(self):
    assert Car(2, see=RIGHT_LANE).run(.1, right=True).hold
    assert not Car(2, see=LEFT_LANE).run(.1, right=True).hold
    assert not Car(2, see=RIGHT_LANE, v=25.).run(.1, right=True).hold  # an exit on a highway
    car = Car(2, see=RIGHT_LANE)
    car.map_on = False
    car.run(4.)
    assert car.run(.1, right=True).hold  # without a map too

  def test_left_from_the_left_lane(self):
    assert Car(2, see=LEFT_LANE).run(.1, left=True).hold
    assert Car(2, see=LEFT_LANE, left=[300.]).run(.1, left=True).hold
    assert not Car(2, see=LEFT_LANE, left=[170.]).run(.1, left=True).hold  # its turn lane
    assert Car(0, left=[170.]).run(.1, left=True).hold  # may be the oncoming side
    assert Car(1, left=[170.]).run(.1, left=True).hold
    assert not Car(2, see=RIGHT_LANE).run(.1, left=True).hold

  def test_slows_for_left_only_from_the_left_lane(self):
    unsure, painted_edge = (4.4, .1, 0.), (2.5, .9, 0.)
    for route, left in (((110., "turn", "left"), ()), (None, [110.]), ((70., "turn", "left"), ()), (None, [70.])):
      for see in (RIGHT_LANE, unsure, painted_edge):
        turn = Car(2, see=see, left=left, route=route).run(.5, left=True)
        assert turn.hold and not turn.active, (route, left, see)
      turn = Car(2, see=LEFT_LANE, left=left, route=route).run(.5, left=True)
      assert turn.hold and turn.active, (route, left)

  def test_snow_over_the_right_lane_starts_no_lane_change(self):
    for route, left in (((120., "turn", "left"), ()), (None, [110.])):
      assert Car(2, see=(2.5, .1, 0.), left=left, route=route).run(.1, left=True).hold

  def test_right_edge_that_opens_at_the_crossing(self):
    for route, left in (((90., "turn", "left"), ()), (None, [90.])):
      car = Car(2, see=RIGHT_LANE, left=left, route=route, v=8.)
      car.run(4., left=True)
      car.see(*LEFT_LANE)  # the side street
      for _ in range(20):
        assert not car.run(.2, left=True).active

  def test_moved_over_in_time(self):
    car = Car(2, see=RIGHT_LANE, route=(150., "turn", "left"))
    car.run(1.5, left=True)
    car.see(*LEFT_LANE)
    assert car.run(.1, left=True).active

  def test_right_turn_from_the_left_lane(self):
    turn = Car(2, see=LEFT_LANE, route=(130., "turn", "right")).run(.1, right=True)
    assert turn.hold and not turn.active

  def test_passing_something_in_the_right_lane_is_no_turn(self):
    turn = Car(2, see=RIGHT_LANE, left=[60.], v=12.5).run(1., left=True)
    assert turn.hold and not turn.active

  def test_the_next_street_does_not_matter(self):
    for lanes in (0, 2):
      assert Car(lanes, see=LEFT_LANE, left=[85., 170.], v=18.).run(.1, left=True).hold
      assert Car(lanes, see=LEFT_LANE, left=[85., 170.]).run(.1, left=True, gas=True).hold

  def test_merging_from_an_on_ramp(self):
    car = Car(2, see=LEFT_LANE)
    car.turn.set_road = lambda r, t, f=car.turn.set_road: f(SimpleNamespace(**{**vars(r), "oneWay": True}), t)
    car.run(1.)
    assert not car.run(.1, left=True).hold

  def test_no_map_at_all(self):
    car = Car(2, see=LEFT_LANE)
    car.turn.road, car.map_on = None, False
    assert not car.run(.1, left=True).hold


class TestRoute(OpenpilotTestCase):
  def test_says_a_turn_comes_only_before_it(self):
    car = Car(1, route=(160., "turn", "left"), v=10.)
    assert not car.turn.in_window
    assert car.run(2.).in_window
    car.run((160. - 10. - car.driven) / 10., left=True)
    for distance in (12., 2., -3., 2.):  # round the corner, the blinker off, navd a little behind
      car.t += .5
      car.turn.step(False, False, 5., car.t, nav(distance))
      assert not car.turn.in_window
    car.turn.step(False, False, 10., car.t + .5, nav(100., modifier="right"))
    assert car.turn.in_window

  def after_the_turn(self, gas=False):
    """On the new road navd's distance along the old one stands still at -3."""
    car = Car(1, route=(60., "turn", "left"), v=6.)
    car.run(7., left=True)
    for i in range(200):
      car.t += DT_MDL
      car.turn.step(True, False, 6. if not gas else 12., car.t, nav(-3. + .6 * (i % 2)) if i % 20 == 0 else None, True, gas and i > 20)
      yield i, car.turn

  def test_done_after_the_turn(self):
    for i, turn in self.after_the_turn():
      if i > 100:  # 30 m on
        assert turn.speed(12.) == math.inf, i

  def test_gas_out_of_the_turn(self):
    for i, turn in self.after_the_turn(gas=True):
      if i > 24:
        assert turn.speed(12.) == math.inf, i

  def test_uturn_only_holds(self):
    turn = Car(2, route=(100., "continue", "uturn")).run(.1, left=True)
    assert turn.hold and not turn.active

  def test_navd_silent_or_repeating_itself(self):
    car = Car(2, route=(120., "turn", "left"), see=LEFT_LANE)
    car.run(.5, left=True)
    car.route = None
    turn = car.run(3., left=True)
    assert turn.active and abs(turn.distance - (120. - car.driven)) < 1.
    for _ in range(40):
      car.t += DT_MDL
      car.driven += car.v * DT_MDL
      turn.step(True, False, car.v, car.t, nav(turn.nav_last))
    assert abs(turn.distance - (120. - car.driven)) < 1.

  def test_through_the_corner_by_hand_without_a_blinker(self):
    car = Car(2, route=(60., "turn", "left"), v=8.)
    car.run((60. - car.driven) / 8.)
    car.route = (500., "turn", "right")
    assert car.run(1.).speed(8.) < 10.
    assert car.run(3.).speed(8.) > 15.


class TestDrive(OpenpilotTestCase):
  def drive(self, mph, blinker_at, start=350., lag=0., route=True, lanes=None):
    """Drives up to a left turn with the lane changes set to no nudge. The car follows the cruise law."""
    params = Params()
    params.put_bool("LaneTurnDesire", True, block=True)
    params.put("LaneTurnValue", 19.0, block=True)
    params.put("AutoLaneChangeTimer", AutoLaneChangeMode.NUDGELESS, block=True)
    params.put_bool("RouteTurns", route, block=True)
    helper = DesireHelper()
    if lanes is not None:
      helper.route_turn.sides.edge, helper.route_turn.sides.line = LEFT_LANE[:2]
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
  def signal(route, elsewhere, one_lane=False, v=9., see=LEFT_LANE):
    """A left blinker 2 s after the start, 60 m before a street, for half a second."""
    turn = RouteTurn()
    turn.sides.edge, turn.sides.line, turn.sides.outer = see
    turn.route_elsewhere = elsewhere
    d = 60. + 2.5 * v
    for i in range(50):
      t, d = i * .05, d - v * .05
      turn.set_road(SimpleNamespace(lanes=1 if one_lane else 2, noLaneLeft=one_lane, noLaneRight=False, oneWay=False, left=[d], right=[]), t)
      turn.step(t >= 2., False, v, t, nav(d) if route else None)
    return turn

  def test_never_both_on_a_route(self):
    turn = self.signal(True, False)
    assert turn.active and turn.hold and turn.speed(9.) < 20.
    # in the left lane there is still no lane to change to. Where the camera can't tell, nav_desire.py holds the lane change for its turns
    for see, hold in ((LEFT_LANE, True), ((None, 0., 0.), False)):
      turn = self.signal(True, True, see=see)
      assert not turn.active and turn.hold is hold and turn.speed(9.) == math.inf and not turn.in_window

  def test_still_no_lane_change_into_oncoming_traffic(self):
    turn = self.signal(True, True, one_lane=True)
    assert turn.hold and not turn.active and turn.speed(9.) == math.inf

  def test_a_route_that_comes_up_mid_turn_does_not_end_the_slowdown(self):
    for appears_at in (60., 40., 22., 5.):
      turn = RouteTurn()
      turn.sides.edge, turn.sides.line, turn.sides.outer = LEFT_LANE
      turn.route_elsewhere = True
      d, v = 130., 9.
      for i in range(400):
        t, d = i * .05, d - v * .05
        turn.set_road(SimpleNamespace(lanes=2, noLaneLeft=False, noLaneRight=False, oneWay=False, left=[d] if d > 0. else [], right=[]), t)
        turn.step(t >= 4., False, v, t, nav(d + 300., modifier="right") if d < appears_at else None)
        if t > 5. and d > -10.:  # through the corner, and a little past it
          assert turn.active and turn.speed(v) < 13., (appears_at, d)
        if d < -30.:
          assert not turn.active and turn.speed(v) == math.inf
          break
      else:
        raise AssertionError("never past the corner")

  def test_no_lane_change_while_navd_is_silent(self):
    for silent, hold in ((.5, False), (4., True), (11., True), (13., False)):
      turn = RouteTurn()
      turn.sides.edge, turn.sides.line, turn.sides.outer = LEFT_LANE
      turn.route_elsewhere = True
      v, d = 13., 60. + 13. * silent
      for i in range(round(silent / .05)):
        turn.step(False, False, v, i * .05, nav(d) if i == 0 else None)
      turn.step(True, False, v, silent, None)
      assert turn.hold is hold, silent
      assert not turn.active and turn.speed(v) == math.inf  # nor does it slow for a turn it does not have

  def test_the_map_still_counts_without_a_route(self):
    turn = self.signal(False, True)
    assert turn.active and turn.from_map and turn.hold

  def test_setting(self):
    params = Params()
    for other in (False, True):
      params.put_bool("NavTurnDesire", other, block=True)
      turn = RouteTurn(FakeNav(50.))
      turn.read_params()
      assert turn.route_elsewhere is other

  def two_turns(self, gap, first, second, wait, lag, mph=30.):
    """Two turns `gap` m apart. The lever goes back 8 m past the first, the driver signals again `wait` s later."""
    params = Params()
    params.put_bool("LaneTurnDesire", True, block=True)
    params.put("LaneTurnValue", 20.0, block=True)
    params.put_bool("RouteTurns", True, block=True)
    params.put("AutoLaneChangeTimer", AutoLaneChangeMode.NUDGELESS, block=True)
    helper = DesireHelper()
    source = FakeNav(200., lag)
    helper.route_turn.sm = source
    x, v, a, t, off, desires, speeds = 0., mph * MPH, 0., 0., None, [], []
    update = helper.route_turn.update
    helper.route_turn.update = lambda left, right, v, _, gas=False: update(left, right, v, t, gas)
    while x < 200. + gap + 5. and t < 90.:
      source.updated = {"navInstruction": source.frame % 20 == 0, "roadAheadSP": False}
      seen = x - lag * v  # navd is behind, and moves on 10 m past a turn
      source.message = nav(200. - seen, modifier=first) if seen < 210. else nav(200. + gap - seen, modifier=second)
      source.update = lambda _: None
      source.frame += 1
      if off is None and x > 208.:
        off = t
      side = first if 120. < x and off is None else second if off is not None and t - off >= wait else None
      CS = SimpleNamespace(vEgo=v, leftBlinker=side == "left", rightBlinker=side == "right", leftBlindspot=False, rightBlindspot=False,
                           steeringPressed=False, steeringTorque=0, brakePressed=False, gasPressed=False, standstill=False,
                           steeringAngleDeg=0., cruiseState=SimpleNamespace(enabled=True, speed=mph * MPH))
      helper.update(CS, True, 1.0)
      a = get_cruise_accel(min(mph * MPH, helper.route_turn.speed(v)), v, a, a, DT_MDL,
                           a_min=-helper.route_turn.decel_max() if helper.route_turn.speed(v) < v else A_CRUISE_MIN)
      v = max(v + a * DT_MDL, 0.)
      x += v * DT_MDL
      t += DT_MDL
      if x > 200. + gap - 15.:
        desires.append(helper.desire)
        speeds.append(v / MPH)
    return desires, max(speeds)

  def test_new_blinker_in_the_crossing_is_not_for_the_same_turn(self):
    car = Car(1, route=(60., "turn", "left"), v=6.)
    car.run((60. - car.driven) / 6., left=True)
    car.run(1.)  # 6 m past the middle, the lever is back
    turn = car.run(3., left=True)  # again to the left, navd still at the same turn
    assert not turn.active
    car.route = (car.driven + 50., "turn", "left")
    assert car.run(.2, left=True).active

  def test_two_turns_close_together(self):
    wanted = {"left": log.Desire.turnLeft, "right": log.Desire.turnRight}
    bad = []
    for gap in (50., 60., 80., 100.):
      for first, second in (("left", "left"), ("left", "right"), ("right", "left"), ("right", "right")):
        for wait in (.2, .5, 1.5):
          for lag in (0., 1.):
            desires, speed = self.two_turns(gap, first, second, wait, lag)
            # the command is repeated: one frame off now and then
            if not set(desires) <= {wanted[second], log.Desire.none} or desires.count(wanted[second]) < .9 * len(desires) or speed > 18.8:
              bad.append((gap, first, second, wait, lag, round(speed, 1)))
    assert not bad, f"{len(bad)} of 96: {bad}"
