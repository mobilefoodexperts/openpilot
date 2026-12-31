import math

import numpy as np
import pytest

from openpilot.pitstop.corner_memory import follow
from openpilot.pitstop.corner_memory.follow import Follow

DT = .01


def corner(side=1, radius=11., before=40., after=40.):
  """straight, a quarter circle, straight"""
  h = np.r_[np.zeros(int(before * 10)), np.linspace(0., math.pi / 2, int(radius * math.pi / 2 * 10)), np.full(int(after * 10), math.pi / 2)] * side
  return np.cumsum(np.cos(h)) * .1, np.cumsum(np.sin(h)) * .1


def drive(model, side=1, v=5., seconds=14., off=0., turn=0., blinker=None, torque=0., active=None, wrong=0., lesson=1, plan=None):
  """The car does what it is told 0.2 s late. model(x, turned) toward the turn. wrong: m the known place is beside the real one"""
  f = Follow(*corner(side * lesson), side * lesson)
  x, y, h, late, out = 10., off * side, turn * side, [0.] * 20, []
  for i in range(int(seconds / DT)):
    turned = h * side
    on = side if (blinker(turned) if blinker else turned < math.radians(75.)) else 0
    a = side * model(x, turned)
    k = f.update(x, y + wrong, h, a, v, on, 100. + i * DT, DT, active(turned) if active else True, torque(turned) if callable(torque) else torque,
                 plan=side * plan(x, turned) if plan else 0.)
    out.append((x, y * side, math.degrees(turned), side * a, side * k, f.share, f.why))
    late.append(k)
    h += v * late.pop(0) * DT
    x += v * math.cos(h) * DT
    y += v * math.sin(h) * DT
  return f, out


def lazy(x, turned):
  """a model that asks for the turn, but for too little"""
  return float(np.interp(x, [36., 41.], [0., .04]) * np.interp(turned, [1.2, 1.5], [1., 0.]))


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("v", [3., 5.])
def test_drives_the_known_corner(side, v):
  f, out = drive(lazy, side, v=v, seconds=70. / v)
  x, y = corner(side)
  away = max(np.hypot(x - q[0], y - q[1] * side).min() for q in out)
  # this corner bends at once, no car can: smoothing it alone is most of the distance
  assert away < .9 and 85. < max(q[2] for q in out) < 95.
  assert f.why == "done" and out[-1][5] == 0.
  assert max(q[5] for q in out) == 1.


@pytest.mark.parametrize("asks", [0., .003, -.02])
def test_a_turn_the_model_never_wanted_is_given_up(asks):
  f, out = drive(lambda x, h: asks if x > 36. else 0., seconds=9.)
  assert f.why in ("model does not plan it", "model against it")
  gone = next(i for i, q in enumerate(out) if q[6])
  assert out[gone][2] < 6. and all(abs(q[4] - q[3]) < 1e-9 for q in out[gone + int(follow.BLEND / DT) + 2:])


def test_no_blinker_no_steering():
  assert all(q[4] == q[3] for q in drive(lazy, blinker=lambda h: False)[1])


def test_the_other_blinker_is_another_turn():
  assert all(q[4] == q[3] for q in drive(lazy, lesson=-1)[1])


def test_blinker_off_before_the_turn_ends_it():
  f, _ = drive(lazy, blinker=lambda h: h < math.radians(15.))
  assert f.why == "blinker"


def test_a_hand_on_the_wheel_ends_it_at_once_and_for_this_blinker():
  f, out = drive(lazy, torque=lambda h: 2. if h > math.radians(30.) else 0.)
  gone = next(i for i, q in enumerate(out) if q[2] > 30.) + int(follow.HAND_TIME / DT) + 2
  assert f.why == "driver" and all(q[4] == q[3] for q in out[gone:])


def test_not_active_changes_nothing():
  assert all(q[4] == q[3] for q in drive(lazy, active=lambda h: False)[1])


@pytest.mark.parametrize("off,turn", [(1.3, 0.), (-1.3, 0.), (0., .3)])
def test_does_not_start_off_the_way(off, turn):
  _, out = drive(lazy, off=off, turn=turn, seconds=5.)
  assert all(q[5] == 0. for q in out)


def test_too_fast():
  assert all(q[4] == q[3] for q in drive(lazy, v=9.)[1])


def test_never_over_the_limits_and_no_jumps():
  for v in (2., 4., 5.5):
    _, out = drive(lazy, v=v, seconds=60. / v, wrong=.6)
    k = np.array([q[4] for q in out])
    assert np.abs(k).max() <= min(follow.MOST, follow.SIDEWAYS / v ** 2) + 1e-9
    assert np.abs(np.diff(k)).max() < .012


def test_odd_numbers_go_back_to_the_model():
  f = Follow(*corner(), 1)
  assert f.update(math.nan, 0., 0., .01, 5., 1, 100., DT, True) == .01 and f.over
  assert f.update(0., 0., 0., math.nan, 5., 1, 100.1, DT, True) == 0.


def test_a_tight_corner_wants_less_speed():
  f, _ = drive(lazy, v=5., seconds=5.6)
  assert f.on and 3.5 < f.speed(5.) < 7.


def test_not_connected_to_the_car():
  import pathlib
  root = pathlib.Path(follow.__file__).parents[2]
  files = [p for d in ("selfdrive", "sunnypilot", "system") for p in (root / d).rglob("*.py")]
  users = [p for p in files if any(f"corner_memory.{m}" in p.read_text(errors="ignore") for m in ("follow", "free", "agree"))]
  assert users == []


def test_blocked_gives_the_corner_back():
  f = Follow(*corner(), 1)
  k = [f.update(30. + i * .05, 0., 0., .02, 5., 1, 100. + i * DT, DT, True, blocked=i > 60) for i in range(200)]
  assert f.why == "blocked" and all(q == .02 for q in k[61:])  # from the first moment on (Codex, Dec 30 2026)


def test_its_part_stays_under_the_limit_whatever_the_model_asks():
  """a model over the limit once switched the limit off: Codex, Dec 30 2026"""
  f = Follow(*corner(radius=6.), 1)
  f.on, f.share, f.first, f.last, f.n, f.meant = True, 1., 380, 520, 400, 1.
  k = f.update(f.way.x[430], f.way.y[430], f.way.h[430], .08, 7.9, 1, 100., DT, True)
  assert f.on and abs(k) <= follow.SIDEWAYS / 7.9 ** 2 + 1e-9


@pytest.mark.parametrize("x,y", [(-60., 0.), (-5., 0.), (-.4, .9)])
def test_does_not_start_before_the_first_point(x, y):
  f = Follow(*corner(before=8.), 1)
  assert f.update(x, y, 0., .02, 5., 1, 100., DT, True) == .02 and not f.on


@pytest.mark.parametrize("deg", [30., 50.])
def test_a_model_that_pulls_the_other_way_gets_the_wheel(deg):
  f, _ = drive(lambda x, h: lazy(x, h) if h < math.radians(deg) else -.03)
  assert f.why == "model against it"


def test_a_plan_is_enough_to_begin_and_to_go_on():
  """it planned the turn long before it asked for it: given back at 20 deg, Dec 30 2026"""
  f, out = drive(lambda x, h: 0. if h < math.radians(25.) else .04 if h < 1.3 else 0., plan=lambda x, h: .03 if x > 33. and h < 1.3 else 0.)
  assert f.why == "done" and 85. < max(q[2] for q in out) < 95.


def test_a_plan_that_goes_away_is_given_up():
  f, out = drive(lambda x, h: 0., plan=lambda x, h: .03 if x > 33. and h < math.radians(10.) else 0., seconds=9.)
  assert f.why == "model never wanted it" and max(q[2] for q in out) < 45.
