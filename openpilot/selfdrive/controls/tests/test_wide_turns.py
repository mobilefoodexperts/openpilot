import math

import pytest

from openpilot.selfdrive.controls.lib.wide_turns import wide_turn_curvature

WHEELBASE = 2.96


@pytest.mark.parametrize("radius", [6., 10., 19., 50.])
@pytest.mark.parametrize("side", [-1, 1])
def test_rear_wheels_follow_the_planned_radius(radius, side):
  k = wide_turn_curvature(side / radius, WHEELBASE)
  assert k * side > 0
  assert 1 / abs(k) - radius == pytest.approx(radius - math.sqrt(radius ** 2 - WHEELBASE ** 2))


def test_size_on_real_roads():
  assert 1 / wide_turn_curvature(1 / 19., WHEELBASE) - 19. == pytest.approx(.23, abs=.01)  # the tightest assisted turn on route 0000009f
  assert wide_turn_curvature(1 / 200., WHEELBASE) == pytest.approx(1 / 200., rel=2e-4)


@pytest.mark.parametrize("k", [0., 1e-200, -1e-200, .34, 5., math.inf, -math.inf])
def test_odd_values_come_back(k):
  assert wide_turn_curvature(k, WHEELBASE) == k
  assert math.isnan(wide_turn_curvature(math.nan, WHEELBASE))


def test_never_tightens():
  for i in range(-400, 401):
    k = i / 1000
    assert abs(wide_turn_curvature(k, WHEELBASE)) <= abs(k)
