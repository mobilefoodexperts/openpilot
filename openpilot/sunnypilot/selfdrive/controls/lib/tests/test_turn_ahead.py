from types import SimpleNamespace

import pytest

from openpilot.common.constants import CV
from openpilot.common.realtime import DT_MDL
from openpilot.sunnypilot.selfdrive.controls.lib.route_turn import TurnDirection
from openpilot.sunnypilot.selfdrive.controls.lib.turn_ahead import OFF_SAY, BlinkerOff, TurnAhead

MPH = CV.MPH_TO_MS
LEFT, RIGHT, NONE = TurnDirection.turnLeft, TurnDirection.turnRight, TurnDirection.none


def drive(mph, turns, blinker_at=None, lag=0., until=20.):
  """Along a route, turns = [(m, kind, modifier)]. Returns [(m, what is said)] at each change. navd moves on 10 m past a turn."""
  ahead, x, t, said, frame = TurnAhead(), 0., 0., [], 0
  while x < turns[-1][0] + until:
    nav = None
    if frame % 20 == 0:
      seen = x - lag * mph * MPH
      m, kind, modifier = next((q for q in turns if seen < q[0] + 10.), turns[-1])
      nav = SimpleNamespace(maneuverDistance=m - seen, maneuverType=kind, maneuverModifier=modifier)
    on = blinker_at is not None and turns[0][0] - blinker_at < x < turns[0][0]
    ahead.step(on and "left" in turns[0][2], on and "right" in turns[0][2], mph * MPH, t, nav)
    if ahead.saying != (said[-1][1] if said else NONE):
      said.append((x, ahead.saying))
    x, t, frame = x + mph * MPH * DT_MDL, t + DT_MDL, frame + 1
  return said


@pytest.mark.parametrize("mph", [10, 20, 30, 45, 65])
@pytest.mark.parametrize("side,modifier", [(LEFT, "left"), (RIGHT, "right"), (RIGHT, "sharp right")])
@pytest.mark.parametrize("lag", [0., 1.])
def test_said_once_in_time(mph, side, modifier, lag):
  said = drive(mph, [(800., "turn", modifier)], lag=lag)
  assert [s for _, s in said] == [side, NONE]
  assert 95. - 30. * lag <= 800. - said[0][0] <= 352.
  assert mph < 20 or (800. - said[0][0]) / (mph * MPH) > (6.5 if lag == 0. else 5.)


def test_quiet_once_signaled():
  said = drive(25, [(400., "turn", "left")], blinker_at=70.)
  assert [s for _, s in said] == [LEFT, NONE] and said[1][0] == pytest.approx(330., abs=1.)


def test_not_for_ramps_and_straight_on():
  for kind, modifier in (("off ramp", "right"), ("fork", "left"), ("merge", "left"), ("turn", "straight"), ("turn", "slight left"), ("arrive", "left")):
    assert drive(45, [(400., kind, modifier)]) == [], (kind, modifier)


def test_two_turns_close_together():
  said = drive(15, [(300., "turn", "left"), (370., "turn", "right")])
  assert [s for _, s in said] == [LEFT, NONE, RIGHT, NONE]
  said = drive(15, [(300., "turn", "left"), (380., "turn", "left")])
  assert [s for _, s in said] == [LEFT, NONE, LEFT, NONE]


def test_route_gone():
  ahead = TurnAhead()
  nav = SimpleNamespace(maneuverDistance=80., maneuverType="turn", maneuverModifier="left")
  ahead.step(False, False, 10., 0., nav)
  assert ahead.saying == LEFT
  ahead.step(False, False, 10., 1., nav, valid=False)
  assert ahead.saying == NONE
  ahead.step(False, False, 0., 2., nav)
  ahead.step(False, False, 0., 20.)  # navd is gone
  assert ahead.saying == NONE


def blinker(off_at, mph=12., on_for=3., side=LEFT, street=None, curvature=0., active=True, hazard=False, again=None):
  """Rolls up to a street, the blinker goes off this far before. Returns the seconds it says so"""
  b, t, d, said = BlinkerOff(), 0., 80., 0.
  v = mph * MPH
  while d > -5.:
    on = off_at < d < off_at + on_for * v or (again is not None and d < again)
    k = curvature if d < off_at else 0.
    b.step((on and side == LEFT) or hazard, (on and side == RIGHT) or hazard, v, t, {LEFT: [d] if street in (None, LEFT) and d > 0 else [],
                                                                                 RIGHT: [d] if street in (None, RIGHT) and d > 0 else []}, k, active)
    said += DT_MDL * b.saying
    t, d = t + DT_MDL, d - v * DT_MDL
  return said


@pytest.mark.parametrize("side", [LEFT, RIGHT])
def test_blinker_off_before_the_corner(side):
  assert blinker(30., side=side) == pytest.approx(OFF_SAY, abs=.15)
  assert blinker(12., side=side) > 0.


@pytest.mark.parametrize("case", [
  {"off_at": 3.}, {"off_at": 60.}, {"off_at": 30., "mph": 25.}, {"off_at": 30., "on_for": .8}, {"off_at": 30., "street": RIGHT},
  {"off_at": 30., "active": False}, {"off_at": 30., "hazard": True}, {"off_at": 12., "curvature": .05},
])
def test_blinker_off_says_nothing(case):
  assert blinker(**case) <= DT_MDL + 1e-9


def test_signalling_again_ends_it():
  assert blinker(40., again=35.) < 1.2


def test_hazards_end_it():
  b = BlinkerOff()
  for i in range(60):
    b.step(i < 40, False, 5., i * DT_MDL, {LEFT: [20.]}, 0., True)
  assert b.saying
  b.step(True, True, 5., 60 * DT_MDL, {LEFT: [20.]}, 0., True)
  assert not b.saying
