from types import SimpleNamespace

import pytest

from openpilot.common.constants import CV
from openpilot.common.realtime import DT_MDL
from openpilot.sunnypilot.selfdrive.controls.lib.route_turn import TurnDirection
from openpilot.sunnypilot.selfdrive.controls.lib.turn_ahead import TurnAhead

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
