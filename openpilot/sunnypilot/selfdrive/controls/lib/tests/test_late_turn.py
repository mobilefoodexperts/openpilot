import math
from itertools import pairwise
from types import SimpleNamespace as NS

import pytest

from openpilot.sunnypilot.selfdrive.controls.lib.late_turn import CURB_LEAST, MORE, MOST, UP, LateTurn, circle, curb_room, right_edge

DT = .01


def arc(k, length=20.):
  """A planned path that bends with curvature k, x ahead, y to the right"""
  s = [i * .5 for i in range(int(length / .5))]
  return ([math.sin(k * d) / k if k else d for d in s], [(1 - math.cos(k * d)) / k if k else 0. for d in s])


def drive(side=1, asks=.03, path=.1, start=20., v=4., seconds=6., torque=0., active=True, road=True, steers=None, edge=(6., 7.)):
  """Rolls up to a crossing. Returns [(m to the crossing, asked for on top)]"""
  h, out, t, d = LateTurn(), [], 100., start
  for i in range(int(seconds / DT)):
    if i % 20 == 0 and road:
      streets = [d] if d > 1. else []
      h.road_ahead(NS(right=streets if side > 0 else [], left=streets if side < 0 else []), t)
    if i % 5 == 0:
      h.model(*[[c * (side if n else 1) for c in q] for n, q in enumerate(arc(path))], v, edge)
    a = asks(d) if callable(asks) else asks
    now = [f(d) if callable(f) else f for f in (a if steers is None else steers, torque)]
    o = h.update(side * a, side * now[0], v, side < 0, side > 0, t, DT, active, now[1])
    out.append((d, side * o - a))
    t, d = t + DT, d - v * DT
  return out


def most(out):
  return max(x for _, x in out)


@pytest.mark.parametrize("side", [1, -1])
def test_late_gets_help_and_only_close_to_the_crossing(side):
  out = drive(side, asks=.01)
  assert .04 < most(out) <= MORE + 1e-9
  assert all(x < 1e-9 for d, x in out if d > 11.)


def test_in_time_is_left_alone():
  # turned in 12 m before the crossing, as good turns do
  assert most(drive(asks=lambda d: .1 if d < 12. else 0.)) < .005


@pytest.mark.parametrize("case", [{"path": 0.}, {"path": -.1}, {"road": False}, {"active": False}, {"v": 8.}, {"v": 1.}, {"asks": -.03}])
def test_no_help(case):
  assert most(drive(**{"asks": .01, **case})) == 0.


def test_limits():
  for asks in (.0, .05, .09, .11, .14):
    out = drive(asks=asks, path=.4, steers=0.)
    assert all(-1e-9 <= x <= MORE + 1e-9 and (x == 0. or asks + x <= MOST + 1e-9) for _, x in out)
    assert all(b - a <= UP * DT + 1e-9 for (_, a), (_, b) in pairwise(out))


def test_the_driver_wins():
  out = drive(asks=.01, torque=lambda d: 2. if d < 7. else 0.)  # to the left, in a right turn
  assert most(out) > .01 and all(x == 0. for d, x in out if d < 6.)
  assert most(drive(-1, asks=.01, torque=lambda d: -2.)) == 0.
  assert most(drive(asks=.01, torque=-2.)) > .04  # helps the turn himself


@pytest.mark.parametrize("side", [1, -1])
def test_the_model_steers_away_or_jumps(side):
  for then in (-.03, -.011, -.01, -.009, -.001, .11, .13):
    out = drive(side, asks=lambda d, then=then: .01 if d > 6. else then)
    assert max(x for d, x in out if d > 6.1) > .01
    for d, x in out:
      if d < 5.99:
        assert x >= 0. and then + x <= max(MOST, then) + 1e-9 and (then > 0. or x == 0.)


def helped(prepare, then):
  h = LateTurn()
  h.update(.01, 0., 4., False, True, 0., DT, True)
  prepare(h)
  h.model(*arc(.1), 4., (6., 7.))
  return max(h.update(.01, 0., 4., False, True, then + i * DT, DT, True) - .01 for i in range(100)) > 0.


def test_old_or_doubtful_position():
  fix = lambda t, *d: lambda h: h.road_ahead(NS(right=list(d), left=[]), t)  # noqa: E731
  assert helped(fix(1., 8.), 1.) and helped(fix(1., 8.), 4.) and not helped(fix(1., 8.), 8.)
  assert helped(fix(1., 8., 90.), 1.) and not helped(fix(1., 8., 30.), 1.)  # a second street close behind it

  def one_before(h):
    fix(1., 8.)(h)
    fix(1., 3., 8.)(h)
  assert not helped(one_before, 1.)

  def stands(h):
    fix(1., 8.)(h)
    h.update(.01, 0., 0., False, True, 1., DT, True)
  assert not helped(stands, 1.1)

  def jumps(h):
    for d in (8., 30., 30., 30.):
      fix(1., d)(h)
  assert not helped(jumps, 1.)


@pytest.mark.parametrize("side", [1, -1])
def test_gone_in_the_same_step(side):
  def helping():
    h = LateTurn()
    fix = lambda t, *d: h.road_ahead(NS(right=list(d) if side > 0 else [], left=list(d) if side < 0 else []), t)  # noqa: E731
    step = lambda t, asked=.01, active=True: side * h.update(side * asked, 0., 1.6, side < 0, side > 0, t, DT, active) - asked  # noqa: E731
    step(0.)
    fix(0., 8.)
    h.model(*[[c * (side if n else 1) for c in q] for n, q in enumerate(arc(.1))], 1.6, (6., 7.))
    for i in range(40):
      x = step(i * DT)
    assert x > .03
    return h, fix, step
  _, fix, step = helping()
  fix(.4, 7.4, 25.)
  assert step(.41) == 0.
  _, fix, step = helping()
  for _ in range(3):
    fix(.4, 30.)
  assert step(.41) == 0.
  _, fix, step = helping()
  assert step(.41, asked=-.001) == 0. and helping()[2](.41, active=False) == 0.


def test_fades_out_before_15_mph():
  assert most(drive(asks=.01, v=6.6)) < .01 < most(drive(asks=.01, v=5.5))


def test_an_old_position_stays_old():
  h = LateTurn()
  h.update(.01, 0., 2., False, True, 0., DT, True)
  h.road_ahead(NS(right=[16.], left=[]), 0.)
  h.model(*arc(.1), 2., (6., 7.))
  assert all(h.update(.01, 0., 2., False, True, i * DT, DT, True) == .01 for i in range(800))


def test_ends_in_the_turn_and_with_the_blinker():
  out = drive(asks=.01, steers=lambda d: .12 if d < 6. else 0., seconds=8.)
  assert most(out) > 0. and out[-1][1] == 0.
  h = LateTurn()
  h.road_ahead(NS(right=[8.], left=[8.]), 0.)
  assert h.update(.02, 0., 4., False, False, 0., DT, True) == .02 and h.update(.02, 0., 4., True, True, 0., DT, True) == .02


def test_short_or_broken_path():
  assert circle([], [], 5.) == 0. and circle([0., 1.], [0., 0.], 5.) == 0. and circle([0., 9.], [0., math.nan], 5.) == 0.


def test_a_near_curb_leaves_less_help_to_the_right_only():
  full = most(drive(asks=.01))
  for edge in ((3., 3.2), None, (math.nan, 5.), (5., math.nan), (-2., -2.)):
    assert 0. < most(drive(asks=.01, edge=edge)) <= CURB_LEAST * MORE + 1e-9
  assert most(drive(asks=.01, edge=(3.85, 6.))) == pytest.approx(full / 2, rel=.1)
  assert most(drive(-1, asks=.01, edge=(3., 3.2))) == pytest.approx(most(drive(-1, asks=.01)))


def test_right_edge():
  far = NS(x=[0., 10.], y=[3., 5.])
  assert right_edge([NS(x=[0., 10.], y=[-3., -3.]), far]) == pytest.approx((4., 4.8))
  assert right_edge([]) is None and right_edge([far]) is None and right_edge([far, NS(x=[], y=[])]) is None
  # not seen far enough, not seen near enough, out of order, not a number
  for x in ([0., 6.], [7., 10.], [10., 0.], [0., math.nan]):
    assert right_edge([far, NS(x=x, y=[6., 6.])]) is None


def test_help_goes_fast_when_a_curb_comes_close():
  h, t, d, v = LateTurn(), 100., 8., 4.
  lifts = []
  for i in range(150):
    if i % 20 == 0:
      h.road_ahead(NS(right=[d], left=[]), t)
    if i % 5 == 0:
      h.model(*arc(.1), v, (6., 7.) if i < 80 else (3., 7.))
    lifts.append(h.update(.01, .01, v, False, True, t, DT, True) - .01)
    t, d = t + DT, d - v * DT
  assert lifts[79] > .03 and max(lifts[95:]) <= CURB_LEAST * MORE + 1e-9


def test_curb_room():
  assert [curb_room(a, b) for a, b in ((1., 1.), (4.5, 4.5), (2.5, 5.), (5., 2.5), (99., 99.))] == [CURB_LEAST, 1., CURB_LEAST, CURB_LEAST, 1.]
  rooms = [curb_room(d / 10, 9.) for d in range(20, 60)]
  assert all(b >= a for a, b in pairwise(rooms))
