from types import SimpleNamespace

import pytest

from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.sunnypilot.selfdrive.controls.lib.set_speed_assist import MAX_BOOST, RAMP_DOWN, RAMP_UP, SetSpeedAssist


def run(ssa, frames, a_e2e=0.1, a_cruise=1.2, v_mph=40., should_stop=False, curvature=0., enabled=True, personality=0, a_ego=0., lead=False,
        curve_offset=0., boosted=0.):
  sm = {'carState': SimpleNamespace(vEgo=v_mph * CV.MPH_TO_MS, aEgo=a_ego),
        'selfdriveState': SimpleNamespace(enabled=enabled, personality=SimpleNamespace(raw=personality)),
        'modelV2': SimpleNamespace(action=SimpleNamespace(shouldStop=should_stop, desiredCurvature=curvature)),
        'radarState': SimpleNamespace(leadOne=SimpleNamespace(present=lead))}
  return [ssa.update(sm, a_e2e, a_cruise, curve_offset, boosted) for _ in range(frames)][-1]


@pytest.mark.parametrize("on, personality", [(True, 0), (True, 1), (True, 2), (False, 0)])
def test_ramps_to_the_personality_cap_under_cruise(on, personality):
  Params().put_bool("SetSpeedAssist", on)
  ssa = SetSpeedAssist()
  assert run(ssa, 1, personality=personality) == pytest.approx(0.1 + RAMP_UP * DT_MDL * on)
  assert run(ssa, 100, personality=personality) == pytest.approx(0.1 + MAX_BOOST[personality] * on)
  assert run(ssa, 100, a_cruise=0.35, personality=personality) == pytest.approx(0.35 if on else 0.1)  # never above the cruise ramp



@pytest.mark.parametrize("boosted, extra", [(0.3, 0.4), (0.7, 0.), (1.0, 0.)])
def test_counts_commas_boost_toward_the_cap(boosted, extra):
  # a_e2e already holds comma's personality boost; SSA only tops up to its aggressive cap of 0.7 above the model
  Params().put_bool("SetSpeedAssist", True)
  a_model = 0.1
  assert run(SetSpeedAssist(), 200, a_e2e=a_model + boosted, a_cruise=2.0, boosted=boosted) == pytest.approx(a_model + boosted + extra)

@pytest.mark.parametrize("kw, at_once", [({"a_e2e": -0.6}, True), ({"a_e2e": -0.05}, True), ({"should_stop": True}, True), ({"v_mph": 4.}, False),
                                         ({"a_cruise": -0.3}, False), ({"curvature": 0.01}, False), ({"enabled": False}, False),
                                         ({"curve_offset": -0.2}, False)])
def test_backs_off(kw, at_once):
  Params().put_bool("SetSpeedAssist", True)
  ssa = SetSpeedAssist()
  run(ssa, 100)
  a_e2e = kw.get("a_e2e", 0.1)
  assert (run(ssa, 1, **kw) == pytest.approx(a_e2e)) == at_once
  assert run(ssa, 100, **kw) == pytest.approx(a_e2e)


@pytest.mark.parametrize("v_mph, active", [(4., False), (6., True), (10., True), (19., True)])
def test_works_down_to_5_mph(v_mph, active):
  Params().put_bool("SetSpeedAssist", True)
  ssa = SetSpeedAssist()
  assert (run(ssa, 100, v_mph=v_mph) > 0.1 + 0.01) == active


@pytest.mark.parametrize("a_e2e, share", [(0.2, 1.), (0.1, 1.), (0.075, 0.75), (0.05, 0.5), (0.025, 0.25), (0., 0.)])
def test_a_model_slow_down_shrinks_the_cap_in_proportion(a_e2e, share):
  Params().put_bool("SetSpeedAssist", True)
  ssa = SetSpeedAssist()
  assert run(ssa, 100, a_e2e=a_e2e, a_cruise=2.0) == pytest.approx(a_e2e + MAX_BOOST[0] * share)


def test_the_model_easing_off_trims_the_boost_without_a_drop():
  Params().put_bool("SetSpeedAssist", True)
  ssa = SetSpeedAssist()
  run(ssa, 100, a_e2e=0.1, a_cruise=2.0)
  boosts = []
  for a_e2e in [0.1 - 0.0025 * i for i in range(31)]:  # the model eases from 0.1 to 0.025 over 1.5 s
    run(ssa, 1, a_e2e=a_e2e, a_cruise=2.0)
    boosts.append(ssa.boost)
  assert boosts[-1] == pytest.approx(MAX_BOOST[0] * 0.25)
  assert all(b - a > -RAMP_DOWN * DT_MDL / 2 for b, a in zip(boosts[1:], boosts, strict=False))  # never drains at the full rate


@pytest.mark.parametrize("lat_accel, share", [(0.3, 1.), (0.5, 1.), (0.75, 0.5), (1.0, 0.)])
def test_a_turn_shrinks_the_cap_in_proportion(lat_accel, share):
  Params().put_bool("SetSpeedAssist", True)
  ssa = SetSpeedAssist()
  v = 40. * CV.MPH_TO_MS
  assert run(ssa, 100, a_cruise=2.0, curvature=lat_accel / v ** 2) == pytest.approx(0.1 + MAX_BOOST[0] * share)


def test_a_lead_leaving_mid_boost_does_not_step_the_accel_down():
  Params().put_bool("SetSpeedAssist", True)
  ssa = SetSpeedAssist()
  run(ssa, 100, a_e2e=0.08, a_cruise=2.0, a_ego=-0.2, lead=True)  # boost near the cap, a lead far ahead, the truck easing off
  before = run(ssa, 1, a_e2e=0.08, a_cruise=2.0, a_ego=-0.2, lead=True)
  assert before > 0.08 + 0.1  # it is boosting, so there is something to lose
  assert run(ssa, 1, a_e2e=0.08, a_cruise=2.0, a_ego=-0.2) == pytest.approx(before)  # the lead leaves: the usual capped boost goes on


SLOWING = {"a_e2e": -0.8, "a_cruise": -0.5, "a_ego": -1.0}  # the model carries the truck's slowdown past the engage


def engaged_ssa():
  Params().put_bool("SetSpeedAssist", True)
  ssa = SetSpeedAssist()
  run(ssa, 1, enabled=False)
  return ssa


@pytest.mark.parametrize("a_e2e", [-0.02, -0.15, -0.3, -0.45, -0.8, -1.2, -2.0])
def test_never_against_the_models_braking_after_an_engage(a_e2e):
  # one pull while already slowing for a red light: the model's braking stands from the first frame
  ssa = engaged_ssa()
  for _ in range(60):
    assert run(ssa, 1, **(SLOWING | {"a_e2e": a_e2e})) == a_e2e


@pytest.mark.parametrize("a_ego, v_mph", [(-1.0, 15.), (-2.0, 47.), (0., 15.)])
def test_no_grace_when_a_lead_leaves(a_ego, v_mph):
  # route fc7a/00000106: a 0.5 s phantom lead left while the model braked for a red light, and the old lead-leaves grace sped
  # the truck up toward it. Now the model's braking stands: no boost while it brakes past MODEL_BRAKING.
  ssa = engaged_ssa()
  run(ssa, int(3. / DT_MDL) + 10, a_e2e=-2.0, a_cruise=2.0, a_ego=a_ego, v_mph=v_mph)  # braking
  run(ssa, 10, a_e2e=-2.0, a_cruise=2.0, a_ego=a_ego, v_mph=v_mph, lead=True)  # a lead blips in
  assert run(ssa, 60, a_e2e=-2.0, a_cruise=2.0, a_ego=a_ego, v_mph=v_mph) == -2.0  # and leaves: still the model's -2.0


def test_leaves_the_planner_curve_slowdown_alone():
  # the planner's CurveSpeed slows ahead of a curve the truck isn't in yet: like a turn, no boost against it
  Params().put_bool("SetSpeedAssist", True)
  ssa = SetSpeedAssist()
  assert run(ssa, 100, a_e2e=0.05, a_cruise=2.0, curve_offset=-0.2) == pytest.approx(0.05)
  assert run(ssa, 100, a_e2e=0.05, a_cruise=2.0) > 0.05 + 0.1  # the same model slow-down without the curve gets the boost

  ssa = SetSpeedAssist()
  run(ssa, 1, enabled=False)
  assert run(ssa, 5, a_e2e=-0.3, a_ego=-0.3, curve_offset=-0.3) == pytest.approx(-0.3)  # an engage inside a curve slowdown
