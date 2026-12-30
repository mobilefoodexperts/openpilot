import math
from itertools import pairwise
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.sunnypilot.selfdrive.controls.lib import turn_rails as tr
from openpilot.sunnypilot.selfdrive.controls.lib.turn_rails import TurnRails

DT = .01


def path(k, side=1):
  """The path of a model that plans to turn with this curvature, 1/m toward the turn"""
  x = [float(q) for q in range(0, 31)]
  return x, [side * k * q * q / 2. for q in x]


@pytest.fixture(autouse=True)
def both_sides(monkeypatch):
  """the mechanism works for both sides, the right one is switched off in it"""
  monkeypatch.setattr(tr, "RIGHT_TURNS", True)


def test_right_turns_are_left_alone(monkeypatch):
  monkeypatch.setattr(tr, "RIGHT_TURNS", False)

  def early(way, turned):
    return .1 if way < 18. else 0.
  assert all(k == a for _, _, a, k in drive(early, 1, seconds=8.))
  assert any(k < a for _, _, a, k in drive(early, -1, seconds=8.))


def drive(asks, side=1, v=5., start=35., angle=90., seconds=14., road=True, torque=0., blinker=None, active=None, edge=(6., 7.), streets=None, plans=None):
  """A car that follows its steering 0.2 s late, on its way to a crossing. asks(way, turned) toward the turn. -> [(way, turned, asked, given)]"""
  h, t, way, turned, late, out = TurnRails(), 100., start, 0., [0.] * 20, []
  for i in range(int(seconds / DT)):
    if i % 20 == 0 and road and way > 0. and turned < 1.:
      q = [way] if streets is None else [way + s for s in streets]
      msg = NS(right=q if side > 0 else [], left=q if side < 0 else [], rightAngles=[angle] * len(q), leftAngles=[-angle] * len(q))
      h.road_ahead(msg, t)
    if i % 5 == 0:
      plan = asks(way, turned) if plans is None else plans(way, turned)
      h.model(edge, *path(plan, side))
    car = late.pop(0)
    a = asks(way, turned)
    on = blinker(way, turned) if blinker else turned < math.radians(70)
    hand = torque(way) if callable(torque) else torque
    k = side * h.update(side * a, side * car, v, on and side < 0, on and side > 0, t, DT, active(way) if active else True, hand)
    out.append((way, math.degrees(turned), a, k))
    late.append(k)
    turned += v * car * DT
    way -= v * math.cos(turned) * DT
    t += DT
  return out


def way_at(out, deg):
  return next((w for w, h, _, _ in out if h > deg), None)


@pytest.mark.parametrize("side", [1, -1])
def test_a_normal_turn_is_hardly_touched(side):
  middle = tr.RIGHT_MIDDLE if side > 0 else tr.LEFT_MIDDLE

  def like_a_real_one(way, turned):
    return max((math.radians(np.interp(way - 3., tr.WAY, middle)) - turned) / 3., 0.)
  out = drive(like_a_real_one, side, v=4.)
  assert max(abs(k - a) for w, _, a, k in out if w > 0.) < .03
  assert 78 < out[-1][1] < 100


@pytest.mark.parametrize("side", [1, -1])
def test_too_early_is_held_back(side):

  def early(way, turned):
    return .1 if way < 18. and turned < math.radians(85) else 0.
  assert way_at(drive(early, side, road=False), 45) > 9.
  assert way_at(drive(early, side), 45) < 8.


@pytest.mark.parametrize("side", [1, -1])
def test_too_little_gets_help(side):

  def shy(way, turned):
    return .05 if way < 6. and turned < math.radians(80) else 0.
  without, out = drive(shy, side, road=False), drive(shy, side)
  assert way_at(out, 45) > way_at(without, 45) + 1.
  assert out[-1][1] > 80


@pytest.mark.parametrize("side", [1, -1])
def test_does_not_turn_on_past_the_street(side):

  def on_and_on(way, turned):
    return .1 if way < 6. else 0.
  assert drive(on_and_on, side, road=False, blinker=lambda w, h: True)[-1][1] > 180
  assert max(h for _, h, _, _ in drive(on_and_on, side, blinker=lambda w, h: h < math.radians(70), seconds=9.)) < 115


@pytest.mark.parametrize("case", [
  {"road": False}, {"angle": 50.}, {"angle": 130.}, {"v": .5}, {"v": 9.5}, {"active": lambda way: False}, {"blinker": lambda w, h: False},
  {"torque": 1.5}, {"torque": -1.5},
])
def test_no_change_at_all(case):
  out = drive(lambda way, turned: .1 if 2. < way < 18. else .02, **case)
  after = out[30:]  # the hand counts after 0.15 s
  assert all(k == a for _, _, a, k in after)


def test_a_hand_on_the_wheel_ends_it_for_this_blinker():
  out = drive(lambda way, turned: .0, torque=lambda way: 1.5 if 3. < way < 5. else 0., plans=lambda way, turned: .1)
  assert any(k > .01 for w, _, _, k in out if w > 5.)
  assert all(k == 0. for w, _, _, k in out if w < 4.)


def test_blinker_off_before_the_turn_ends_it():
  out = drive(lambda way, turned: 0., blinker=lambda way, turned: way > 6., plans=lambda way, turned: .1)
  assert all(k == 0. for w, _, _, k in out if w < 5.9)


def test_nothing_against_a_model_that_steers_away():
  out = drive(lambda way, turned: -.03 if way < 8. else 0.)
  assert all(k <= a + 1e-9 for w, _, a, k in out if a < 0.)


def test_two_streets_close_together_add_nothing():
  out = drive(lambda way, turned: 0., streets=[0., 25.], plans=lambda way, turned: .1)
  assert all(k <= a + 1e-9 for _, _, a, k in out)


def test_near_curb_leaves_little_help_to_the_right():

  def most(out):
    return max(k - a for _, _, a, k in out)

  def asks(way, turned):
    return .02
  assert most(drive(asks, edge=None)) < .3 * most(drive(asks))
  assert most(drive(asks, -1, edge=None)) == pytest.approx(most(drive(asks, -1)))


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("v", [1., 3., 5., 7., 8.9])
def test_limits(side, v):
  for asks in (lambda w, h: 0., lambda w, h: .05, lambda w, h: .15, lambda w, h: .1 * math.sin(w), lambda w, h: -.05):
    out = drive(asks, side, v=v, seconds=min(14., 50. / v))
    last = 0.
    for _, _, a, k in out:
      add = k - a
      assert math.isfinite(k)
      assert k <= max(a, tr.MOST, 0.) + 1e-9
      assert k <= a + 1e-9 or k * v ** 2 <= max(tr.SIDEWAYS, a * v ** 2 + tr.RATE * .3 * v ** 2) + .4
      assert add - last <= tr.RATE * DT + 1e-9 or add <= 0. or last < 0.
      last = add


def test_odd_input():
  h = TurnRails()
  for a in (math.nan, math.inf):
    assert h.update(a, 0., 5., False, True, 1., DT, True) is a
  h.road_ahead(NS(right=[20.], left=[], rightAngles=[], leftAngles=[]), 1.)
  assert h.way == math.inf
  assert h.update(.05, 0., -1., False, True, 1., DT, True) == .05
  assert h.update(.05, 0., 5., True, True, 1., DT, True) == .05


def test_the_curves():
  for q in (tr.LEFT_FIRST, tr.LEFT_MIDDLE, tr.RIGHT_FIRST, tr.RIGHT_MIDDLE):
    assert len(q) == len(tr.WAY) and all(a >= b for a, b in pairwise(q)) and 0. <= q[-1] and q[0] <= 100.
  assert all(a >= b for a, b in zip(tr.LEFT_FIRST + tr.RIGHT_FIRST, tr.LEFT_MIDDLE + tr.RIGHT_MIDDLE, strict=True))


def at_work(side=1):
  """Rolls up with a model that plans the turn but does not steer yet, until it adds steering"""
  h, t, way = TurnRails(), 100., 14.
  while h.add < .04:
    if round((t - 100.) / DT) % 20 == 0:
      h.road_ahead(NS(right=[way], left=[way], rightAngles=[90.], leftAngles=[-90.]), t)
    h.model((6., 7.), *path(.1, side))
    h.update(0., 0., 5., side < 0, side > 0, t, DT, True)
    t, way = t + DT, way - 5. * DT
    assert way > -5.
  return h, t, way


@pytest.mark.parametrize("side", [1, -1])
def test_lets_go_at_once_when_it_may_not(side):
  for v, active, torque in ((9.5, True, 0.), (.5, True, 0.), (5., False, 0.)):
    h, t, _ = at_work(side)
    assert h.update(0., 0., v, side < 0, side > 0, t, DT, active, torque) == 0.
  h, t, _ = at_work(side)
  given = [abs(h.update(0., 0., 5., side < 0, side > 0, t + i * DT, DT, True, 2.)) for i in range(20)]
  assert all(k == 0. for k in given[16:])


def test_a_curb_that_comes_close():
  h, t, _ = at_work()
  h.model((3., 3.), *path(.1))
  given = [h.update(0., 0., 5., False, True, t + i * DT, DT, True) for i in range(12)]
  assert given[-1] <= .15 * tr.MOST + 1e-9


@pytest.mark.parametrize("side", [1, -1])
def test_never_steers_the_other_way(side):
  for asks in (0., .01, .05, .1, .2):
    for start in (12., 20., 30.):
      out = drive(lambda way, turned, asks=asks: asks, side, start=start)
      assert all(k >= -1e-9 for _, _, _, k in out)


def test_an_old_map_ends_it():
  h, t, _ = at_work()
  h.turned = math.radians(20.)
  given = [h.update(0., 0., 1., False, True, t + i * DT, DT, True) for i in range(int(16. / DT))]
  assert given[-1] == 0.


def test_a_position_that_jumps_adds_nothing_until_it_is_steady():
  h, t, way = at_work()
  h.road_ahead(NS(right=[way + 9.], left=[], rightAngles=[90.], leftAngles=[]), t)
  given = [h.update(0., 0., 5., False, True, t + i * DT, DT, True) for i in range(12)]
  assert given[-1] == 0.


@pytest.mark.parametrize("side", [1, -1])
def test_a_model_that_catches_up_is_not_helped_over_the_limit(side):
  for v in (2., 4., 5., 6.5, 8.):
    for jump in (.02, .05, .08, .1, .12, .2):
      h, t, _ = at_work(side)
      h.add = .08
      limit = min(tr.MOST, tr.SIDEWAYS / v ** 2)
      for i in range(40):
        k = side * h.update(side * jump, 0., v, side < 0, side > 0, t + i * DT, DT, True)
        assert k <= max(jump, limit) + 1e-9


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("v", [2., 4., 6., 8.])
@pytest.mark.parametrize("start", [12., 20., 35.])
def test_never_starts_a_turn_the_model_does_not_want(side, v, start):
  out = drive(lambda way, turned: 0., side, v=v, start=start, blinker=lambda way, turned: True)
  assert all(k == 0. for _, _, _, k in out)


@pytest.mark.parametrize("side", [1, -1])
def test_a_small_wobble_is_not_a_turn(side):
  out = drive(lambda way, turned: .008 * math.sin(way), side, blinker=lambda way, turned: True)
  assert max(abs(h) for _, h, _, _ in out) < 5.


def test_a_plan_to_the_other_side_is_not_a_turn():
  out = drive(lambda way, turned: 0., plans=lambda way, turned: -.1)
  assert all(k == 0. for _, _, _, k in out)


@pytest.mark.parametrize("side", [1, -1])
def test_a_model_that_gives_up_before_the_turn_gets_no_help(side):
  """It starts toward the turn and then wants to go straight on, before the car is well around"""
  out = drive(lambda way, turned: .04 if way > 9. and way < 11. else 0., side, blinker=lambda way, turned: True)
  assert out[-1][1] < 30.


@pytest.mark.parametrize("v", [3., 5., 8.])
@pytest.mark.parametrize("start", [12., 28.])
@pytest.mark.parametrize("asked", [0., .0099, .01, .0101])
def test_a_plan_alone_does_not_drive_the_corner(v, start, asked):
  """It planned a turn and hardly asked for it: 96 deg before, Dec 30 2026"""
  def turns(**kw):
    return max(h for _, h, _, _ in drive(lambda w, h: asked, -1, v=v, start=start, plans=lambda w, h: .03, seconds=5., **kw))
  assert turns() < turns(road=False) + 25.


def test_steering_back_takes_the_credit_away():
  """left, right, then nothing: Codex, Dec 30 2026"""
  h, t, out = TurnRails(), 100., []
  for i in range(520):
    way = 29. - i * .05
    if i % 20 == 0:
      h.road_ahead(NS(right=[], left=[max(way, .1)], rightAngles=[], leftAngles=[-90.]), t)
    if i % 5 == 0:
      h.model((6., 7.), *path(0., -1))
    ask = -.05 if i < 190 else .05 if i < 380 else 0.
    out.append(h.update(ask, ask, 5., True, False, t, DT, True))
    t += DT
  assert all(abs(k) < 1e-9 for k in out[390:])


def test_a_turn_the_car_is_in_without_the_model_is_no_reason():
  """turned far by something else, the model never asked: Codex, Dec 30 2026"""
  h = TurnRails()
  h.road_ahead(NS(right=[], left=[], rightAngles=[], leftAngles=[]), 100.)
  t, out = 100., []
  for i in range(300):
    if i % 20 == 0:
      h.road_ahead(NS(right=[], left=[max(12. - i * .05, .1)], rightAngles=[], leftAngles=[-90.]), t)
    h.model((6., 7.), *path(0., -1))
    out.append(h.update(0., -.06, 5., True, False, t, DT, True))
    t += DT
  assert h.turned > math.radians(45.) and all(k >= 0. for k in out)


def test_an_old_plan_does_not_count():
  h, t, out = TurnRails(), 100., []
  for i in range(150):
    if i % 20 == 0:
      h.road_ahead(NS(right=[], left=[14. - i * .05], rightAngles=[], leftAngles=[-90.]), t)
    if i < 5:
      h.model((6., 7.), *path(.05, -1))
    out.append(h.update(0., 0., 5., True, False, t, DT, True))
    t += DT
  assert all(abs(k) < 1e-9 for k in out[60:])


@pytest.mark.parametrize("deg", [15., 24.])
def test_help_ends_quickly_when_the_model_no_longer_wants_the_turn(deg):
  """before it asked for enough of it"""
  out = drive(lambda w, h: .05 if h < math.radians(deg) / 2 and w < 14. else 0., -1, v=5.)
  gone = next(i for i, (w, _, a, _) in enumerate(out) if w < 14. and a == 0.)
  assert all(k < 1e-9 for _, _, _, k in out[gone + 15:])


def test_a_model_that_lets_go_halfway_gets_help():
  out = drive(lambda w, h: .08 if h < math.radians(40.) and w < 10. else 0., -1, v=5.)
  assert 70. < out[-1][1] < 105.
