import math

import numpy as np
import pytest

from openpilot.pitstop.corner_memory import agree


def corner(side=1, radius=10., before=45., after=40., shift=0., out=0.):
  h = np.r_[np.zeros(int(before * 10)), np.linspace(0., math.pi / 2, int(radius * math.pi / 2 * 10)), np.full(int(after * 10), math.pi / 2)]
  return np.c_[np.cumsum(np.cos(h)) * .1 + out, side * (np.cumsum(np.sin(h)) * .1 + shift)]


@pytest.mark.parametrize("side", [1, -1])
def test_two_that_agree(side):
  way, n = agree.combine([corner(side), corner(side, radius=13., shift=.6, before=42.5)], side)
  assert n == 2
  a, b = corner(side), corner(side, radius=13., shift=.6, before=42.5)
  off = [min(np.hypot(*(a - p).T).min(), np.hypot(*(b - p).T).min()) for p in way]
  assert max(off) < 1.6
  h = agree.headings(way) * side
  assert math.degrees(h[-1] - h[0]) == pytest.approx(90., abs=4.)


@pytest.mark.parametrize("other", [
  corner(shift=2.5),  # another lane before
  corner(out=3.),  # and after
  corner(-1),  # the other way
  corner(before=5.),  # no straight part before it
  np.c_[np.arange(0., 90., .1), np.zeros(900)],  # no turn
  np.zeros((3, 2)),
])
def test_one_alone_is_not_enough(other):
  assert agree.combine([corner(), other], 1) is None
  assert agree.combine([corner()], 1) is None
  assert agree.combine([], 1) is None


def test_agreeing_goes_both_ways():
  for other in (corner(shift=1.7), corner(shift=1.8), corner(out=1.7, radius=12.), corner(out=1.9)):
    a, b = agree.cut(corner(), 1), agree.cut(other, 1)
    assert agree.same(a, b) == agree.same(b, a)


def test_the_odd_one_is_left_out():
  way, n = agree.combine([corner(), corner(shift=.3), corner(out=5.)], 1)
  assert n == 2 and np.hypot(*(corner() - way[len(way) - 20]).T).min() < .6


def test_no_corners_in_it():
  """rounder than one with a wobble"""
  rng = np.random.default_rng(0)
  wobbly = [corner() + np.cumsum(rng.normal(0, .004, (len(corner()), 2)), 0) for _ in range(3)]
  way, n = agree.combine(wobbly, 1)
  k = np.gradient(agree.headings(way)) / agree.STEP
  assert n == 3 and np.abs(np.diff(k)).max() < .015 and np.abs(k).max() < .13
