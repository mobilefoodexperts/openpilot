from types import SimpleNamespace as NS

from openpilot.cereal import log
from openpilot.common.constants import CV
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib.accel_boost import AccelBoost, get_accel_boost
from openpilot.selfdrive.controls.lib.drive_helpers import should_stop

AGGRESSIVE = log.LongitudinalPersonality.aggressive


def messages(v, ahead):
  """The model's 10 s plan averages `ahead` m/s more than the car's speed."""
  return {'selfdriveState': NS(personality=AGGRESSIVE), 'carState': NS(vEgo=v),
          'modelV2': NS(position=NS(x=[0., 10. * (max(v, 1.) + ahead)], t=[0., 10.]))}


def settled(v, accel, ahead=2., curve_offset=0.):
  boost = AccelBoost()
  for _ in range(200):
    out = boost.update(messages(v, ahead), accel, curve_offset)
  return out - accel


def test_stops_at_a_sign_with_a_go_plan_behind_it():
  # the model brakes at 0.25 to the end, but its plan is already "then go": the bias used to hold the car at a walk
  v, boost = 3., AccelBoost()
  for _ in range(int(20 / DT_MDL)):
    accel = boost.update(messages(v, 2.), -.25, 0.)
    if should_stop(v, accel):
      return
    v = max(v + accel * DT_MDL, 0.)
  raise AssertionError(f"rolled on at {v * CV.MS_TO_MPH:.1f} mph")


def test_only_braking_at_low_speed_loses_the_bias():
  bias, gain = get_accel_boost(AGGRESSIVE)
  assert abs(settled(1., -.3)) < 1e-3
  assert abs(settled(1., 0.) - bias) < 1e-3  # pulling away
  assert abs(settled(1., 1.) - bias - gain) < 1e-3
  assert abs(settled(1., -.05) - bias / 2) < 1e-3
  for mph in (15., 20., 45., 75.):
    assert abs(settled(mph * CV.MPH_TO_MS, -.3) - bias) < 1e-3, mph


def test_braking_never_gets_a_push_at_low_speed_and_the_bias_returns_slowly():
  boost = AccelBoost()
  for _ in range(100):
    boost.update(messages(2., 2.), .5, 0.)
  assert boost.update(messages(2., 2.), -.3, 0.) <= -.3 + 1e-9  # gone at once
  first = boost.update(messages(2., 2.), 0., 0.)
  assert first < .05
