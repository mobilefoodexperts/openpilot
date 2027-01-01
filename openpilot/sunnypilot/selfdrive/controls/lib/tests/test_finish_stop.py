import math
from types import SimpleNamespace as NS

import pytest

from openpilot.common.params import Params
from openpilot.sunnypilot.selfdrive.controls.lib import finish_stop
from openpilot.sunnypilot.selfdrive.controls.lib.finish_stop import ACCEL, FinishStop

DT = .05


def drive(model, seconds=20., v=13., angle=0., blinker=False, lead=False, gives=None):
  """The car follows what is asked. model(t, v) -> m/s^2. Returns [(t, v, asked, stand)]."""
  f, out = FinishStop(), []
  for i in range(int(seconds / DT)):
    t = 100. + i * DT
    m = model(i * DT, v)
    a, stand = f.step(t, v, m, m, angle, blinker, lead)
    v = max(v + a * DT, 0.)
    out.append((i * DT, v, a - m, stand))
  return out


def rolls(lowest):
  """Brakes from speed to `lowest`, then drives on, as the model did at a sign."""
  state = {"go": False}

  def model(t, v):
    state["go"] |= v <= lowest
    return 1.2 if state["go"] else -1.8
  return model


@pytest.mark.parametrize("lowest", [.4, 1.3, 2.2])
def test_stops_fully_and_goes_on(lowest):
  out = drive(rolls(lowest))
  still = [t for t, v, *_ in out if v < .05]
  assert still and .8 < still[-1] - still[0] < 2.5
  assert out[-1][1] > 5.  # and then the model decides again
  assert any(s for *_, s in out)


@pytest.mark.parametrize("case", [{"angle": 40.}, {"blinker": True}, {"lead": True}])
def test_not_in_turns_or_behind_a_car(case):
  assert all(extra == 0. and not s for _, _, extra, s in drive(rolls(1.3), **case))


def test_not_for_a_bump_a_crawl_or_a_soft_slowdown():
  assert all(e == 0. for _, _, e, _ in drive(rolls(3.)))  # slowed to 7 mph
  assert all(e == 0. for _, _, e, _ in drive(rolls(1.3), v=5.))  # never was fast
  assert all(e == 0. for _, _, e, _ in drive(lambda t, v: -.8 if v > 1.5 and t < 15 else .5))


def test_only_ever_less_and_only_slow():
  for lowest in (.4, 1.3, 2.2):
    for _, v, extra, _ in drive(rolls(lowest)):
      assert extra <= 0. and (extra == 0. or v < 2.5)


def test_a_car_that_does_not_stand_is_let_go():
  f = FinishStop()
  t = 0.
  for v, m in [(13., -1.8)] * 20 + [(4., -1.8)] * 20:
    t += DT
    f.step(t, v, m, m, 0., False, False)
  on = 0
  for _ in range(400):
    t += DT
    on += f.step(t, 1.5, 1., 1., 0., False, False)[0] == ACCEL
  assert 0 < on * DT < 6.5


class Road(dict):
  """roadAheadSP with a sign this far ahead"""
  def __init__(self, distance):
    super().__init__(roadAheadSP=NS(stopSign=distance))
    self.updated = self.valid = {"roadAheadSP": True}

  def update(self, _):
    pass


def test_only_with_the_switch_and_a_known_sign():
  sm = {"carState": NS(vEgo=1.5, steeringAngleDeg=0., leftBlinker=False, rightBlinker=False), "radarState": NS(leadOne=NS(present=False, dRel=0.)),
        "modelV2": NS(action=NS(desiredAcceleration=1.))}

  def asks(switch, distance, off=False):
    Params().put_bool("FinishStop", switch, block=True)
    f = FinishStop()
    f.road = Road(distance)
    f.update(sm, 1., False)
    f.braked, f.fast_t = True, 0.
    return f.update(sm, 1., off)[0]
  assert asks(True, 5.) == ACCEL
  assert asks(False, 5.) == 1. and asks(True, -1.) == 1. and asks(True, 40.) == 1. and asks(True, 5., off=True) == 1.
  assert finish_stop.SPEED < 2.5


def test_the_sign_stays_known_without_a_position():
  f = FinishStop()
  assert not f.sign_here(5., None) and not f.sign_here(5., 30.)
  assert [f.sign_here(4., None) for _ in range(200)].count(True) > 90  # driven on: 30 m to -6 m
  assert not f.sign_here(4., None)
  f.sign_here(2., 10.)
  assert f.sign_here(2., -1.)  # just past it, or a bad direction
  f = FinishStop()
  f.sign_here(5., 60.)
  assert not f.sign_here(5., -1.) and f.sign_at == math.inf  # turned off before it
