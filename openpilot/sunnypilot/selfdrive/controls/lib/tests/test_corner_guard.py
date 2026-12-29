import math
from types import SimpleNamespace as NS

import pytest

from openpilot.sunnypilot.selfdrive.controls.lib.corner_guard import ROOM, CornerGuard

DT = .01


def road(points=(0., 0., 0.), off=1., left=(), right=()):
  return NS(streetPoints=list(points), streetOff=off, left=list(left), right=list(right))


def after_corner(side=1., ask=.024, seconds=3., v=5.5, wait=1.5, blinker=(False, False), blinker_after=None, on=True, turn=True, **street):
  """A 90 degree corner, a moment straight, then the model asks for `ask` to the same side. Returns what is steered at the end."""
  g, t = CornerGuard(), 100.

  def run(sec, ask, car, blink):
    nonlocal t
    out = ask
    for i in range(int(sec / DT)):
      t += DT
      if i % 50 == 0:
        g.road_ahead(road(**street), t)
        g.since = 0.
      out = g.update(ask, car, v, *blink, t, DT, on)
    return out
  if turn:
    run(math.radians(90.) / (.15 * v), side * .15, side * .15, blinker)
  run(wait, 0., 0., blinker)
  return run(seconds, side * ask, 0., blinker if blinker_after is None else blinker_after)


@pytest.mark.parametrize("side", [1., -1.])
def test_no_second_turn_where_the_street_goes_straight_or_away(side):
  assert abs(after_corner(side)) == pytest.approx(ROOM, abs=1e-3)
  assert abs(after_corner(side, points=[-side * 10.] * 3)) == pytest.approx(ROOM, abs=1e-3)


def test_a_real_bend_to_that_side_is_driven():
  assert after_corner(points=[0., 10., 30.]) == pytest.approx(.024)


@pytest.mark.parametrize("change", [
  {"turn": False}, {"v": 9.5}, {"on": False}, {"off": 6.}, {"off": -1.}, {"points": []}, {"wait": 8.5},
  {"blinker": (False, True), "right": [20.]}, {"blinker_after": (False, True)}, {"blinker_after": (True, False)}])
def test_when_it_stays_out_of_it(change):
  assert after_corner(**change) == pytest.approx(.024)


def test_blinker_left_on_from_the_corner_without_a_street_there():
  assert after_corner(blinker=(False, True)) == pytest.approx(ROOM, abs=1e-3)
  assert after_corner(blinker=(False, True), right=[80.]) == pytest.approx(ROOM, abs=1e-3)


def test_never_adds_never_turns_the_other_way_and_never_jumps():
  g, t, last = CornerGuard(), 0., None
  for i in range(3000):
    t += DT
    if i % 40 == 0:
      g.road_ahead(road(points=[(-1) ** (i // 40) * 20.] * 3), t)
    ask = .15 if i < 300 else .03 * math.sin(i / 90.)
    out = g.update(ask, .15 if i < 300 else 0., 5., False, False, t, DT, True)
    assert abs(out) <= abs(ask) + 1e-9 and out * ask >= 0.
    if last is not None:
      assert abs((ask - out) - last) < .0012
    last = ask - out
