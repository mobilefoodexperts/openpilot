import math

import numpy as np
import pytest

from openpilot.pitstop.corner_memory.free import AHEAD, RADAR_AHEAD, FreeWay

WAY = np.c_[np.arange(0., 30., .5), np.zeros(60)]


def look(tracks_at, seconds=1., v=5., h=0., way=WAY, dt=.05):
  f, out = FreeWay(), []
  for i in range(int(seconds / dt)):
    out.append(f.update(tracks_at(i * dt), 0., 0., h, v, way, 100. + i * dt))
  return out


def test_a_parked_car_in_the_way():
  out = look(lambda t: [(1, 10. - RADAR_AHEAD, .5, -5.)])
  assert out[0] is None and out[-1] == pytest.approx(10., abs=.6)


@pytest.mark.parametrize("left", [2., -2.])
def test_beside_the_way_is_free(left):
  assert set(look(lambda t: [(1, 10., left, -5.)])) == {None}


def test_a_ghost_is_too_short():
  assert set(look(lambda t: [(1, 5., 0., -5.)] if .3 < t < .5 else [])) == {None}


def test_moving_things_are_not_its_job():
  assert set(look(lambda t: [(1, 10., 0., 0.)])) == {None}


def test_too_far_and_odd_numbers():
  assert set(look(lambda t: [(1, AHEAD + 3., 0., -5.), (2, 10., math.nan, -5.), (3, -4., 0., -5.)])) == {None}


@pytest.mark.parametrize("side", [1, -1])
def test_left_and_right_around_a_corner(side):
  """the way bends, the thing stands behind the corner on that side"""
  a = np.linspace(0., math.pi / 2, 40)
  way = np.c_[np.r_[10. * np.sin(a), np.full(20, 10.)], side * np.r_[10. * (1 - np.cos(a)), 10. + np.arange(20) * .5]]
  assert look(lambda t: [(1, 10. - RADAR_AHEAD, -side * 12., -5.)], way=way)[-1] is not None
  assert look(lambda t: [(1, 10. - RADAR_AHEAD, side * 12., -5.)], way=way)[-1] is None


def test_forgets_and_does_not_grow():
  f = FreeWay()
  for i in range(500):
    f.update([(i, 10., 0., -5.)], 0., 0., 0., 5., WAY, 100. + i * .05)
  assert len(f.points) < 15


def test_one_missing_radar_picture_changes_nothing():
  out = look(lambda t: [] if .59 < t < .76 else [(1, 8., 0., -5.)])
  assert None not in out[8:]


def test_time_beside_the_way_does_not_count():
  f = FreeWay()
  assert f.update([(1, 8., 3., -5.)], 0., 0., 0., 5., WAY, 100.) is None
  assert f.update([(1, 8., 0., -5.)], 0., 0., 0., 5., WAY, 100.31) is None
