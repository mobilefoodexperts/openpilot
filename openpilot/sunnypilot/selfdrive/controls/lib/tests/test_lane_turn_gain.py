import itertools
import math
import unittest

import numpy as np

from openpilot.cereal import log
from openpilot.sunnypilot.selfdrive.controls.lib.lane_turn_gain import (
  LaneTurnGain, TurnDirection, TURN_PLAN_LEAD, TURN_PLAN_MAX_CURVATURE, TURN_PLAN_SPEED_BP, plan_curvature,
  TURN_RIGHT_MAX_RATIO, TURN_LEFT_MAX_RATIO, TURN_EXIT_RATE,
)

LEFT, RIGHT, NONE = TurnDirection.turnLeft, TurnDirection.turnRight, TurnDirection.none
FULL_BLEND_FRAMES = 60  # > 0.5 s at 100 Hz


def settle(g, k, v, direction, active=True, frames=FULL_BLEND_FRAMES, plan_k=None):
  out = None
  for _ in range(frames):
    out = g.update(k, v, direction, active, plan_k)
  return out


class TestLaneTurnPlanFollow(unittest.TestCase):
  def test_plan_curvature_from_model_plan(self):
    t = np.linspace(0, 10, 1001)  # 10 ms steps
    vel = np.full(1001, 4.0)
    yaw = np.where(t < TURN_PLAN_LEAD - 0.1, 0.1, 0.4)  # yaw rate rising before the lead point
    self.assertAlmostEqual(plan_curvature(t, yaw, vel), 0.4 / 4.0, places=6)
    self.assertAlmostEqual(plan_curvature(t, yaw, vel, lead=0.05), 0.1 / 4.0, places=6)  # read nearer: not yet turning
    self.assertAlmostEqual(plan_curvature(t, yaw, np.full(1001, 0.2)), 0.4, places=6)  # speed floored at 1 m/s
    self.assertIsNone(plan_curvature([], [], []))
    self.assertIsNone(plan_curvature(t, yaw[:5], vel))

  def test_follows_plan_into_the_turn(self):
    # route 0000009e seg 16 before the driver steered: action 0.019, plan ahead 0.076
    self.assertAlmostEqual(settle(LaneTurnGain(), 0.019, 5.0, RIGHT, plan_k=0.076), 0.019 * TURN_RIGHT_MAX_RATIO, places=6)
    self.assertAlmostEqual(settle(LaneTurnGain(), -0.025, 5.0, LEFT, plan_k=-0.072), -0.025 * TURN_LEFT_MAX_RATIO, places=6)
    self.assertAlmostEqual(settle(LaneTurnGain(), 0.065, 5.0, RIGHT, plan_k=0.076), 0.076, places=6)  # the plan is within the share

  def test_nothing_from_nothing(self):
    # Dec 28, 2026: the car turned in 95 ft early, the model asked for 41 deg of wheel at most and got 98
    for side, k in ((RIGHT, 1.), (LEFT, -1.)):
      for asks in (0., -.005):
        self.assertAlmostEqual(settle(LaneTurnGain(), k * asks, 5.0, side, frames=300, plan_k=k * .1), k * asks, places=6)
      for asks in np.linspace(.001, .1, 30):
        self.assertLessEqual(k * settle(LaneTurnGain(), k * asks, 5.0, side, frames=300, plan_k=k * .13), asks * 1.3 + 1e-6)

  def test_no_plan_no_change(self):
    # nothing beyond the model's action without a plan: no fixed gain any more
    self.assertEqual(settle(LaneTurnGain(), 0.08, 3.0, RIGHT), 0.08)
    self.assertEqual(settle(LaneTurnGain(), -0.08, 3.0, LEFT), -0.08)

  def test_plan_never_loosens(self):
    # the plan bending less than the action: keep the action
    self.assertEqual(settle(LaneTurnGain(), 0.09, 5.0, RIGHT, plan_k=0.05), 0.09)
    # plan bending the other way
    self.assertEqual(settle(LaneTurnGain(), 0.03, 5.0, RIGHT, plan_k=-0.08), 0.03)

  def test_plan_ignored_for_lane_keeping(self):
    self.assertEqual(settle(LaneTurnGain(), 0.004, 5.0, RIGHT, plan_k=0.015), 0.004)

  def test_plan_needs_turn_desire(self):
    self.assertEqual(settle(LaneTurnGain(), 0.02, 5.0, NONE, plan_k=0.1), 0.02)
    self.assertEqual(settle(LaneTurnGain(), 0.02, 5.0, None, plan_k=0.1), 0.02)  # modelDataV2SP not alive
    self.assertEqual(settle(LaneTurnGain(), 0.02, 5.0, RIGHT, active=False, plan_k=0.1), 0.02)

  def test_plan_capped(self):
    # both sides also have a cap relative to the action (test_right_turn_capped_relative_to_action)
    self.assertAlmostEqual(settle(LaneTurnGain(), -0.11, 5.0, LEFT, plan_k=-0.3), -TURN_PLAN_MAX_CURVATURE, places=6)
    # the action alone past the cap is left alone
    self.assertEqual(settle(LaneTurnGain(), 0.19, 3.0, RIGHT, plan_k=0.3), 0.19)
    self.assertEqual(settle(LaneTurnGain(), -0.19, 3.0, LEFT, plan_k=-0.3), -0.19)

  def test_plan_speed_window(self):
    full = -settle(LaneTurnGain(), -0.02, TURN_PLAN_SPEED_BP[2], LEFT, plan_k=-0.07)
    mid = -settle(LaneTurnGain(), -0.02, sum(TURN_PLAN_SPEED_BP[2:]) / 2, LEFT, plan_k=-0.07)
    off = -settle(LaneTurnGain(), -0.02, TURN_PLAN_SPEED_BP[3] + 0.5, LEFT, plan_k=-0.07)
    self.assertAlmostEqual(full, 0.026, places=6)  # full strength up to ~12 mph
    self.assertLess(mid, full)
    self.assertGreater(mid, 0.02)
    self.assertEqual(off, 0.02)

  def test_never_pre_turns_the_wheel_at_a_crawl(self):
    # waiting to turn left across traffic: the wheel stays where the model asks for it
    for v in (0.0, 0.5, 1.25, 2.0, 3.0, 3.6):
      self.assertAlmostEqual(settle(LaneTurnGain(), -0.012, v, LEFT, plan_k=-0.13), -0.012, places=6)
    self.assertAlmostEqual(settle(LaneTurnGain(), -0.012, 5.0, LEFT, plan_k=-0.13), -0.012 * TURN_LEFT_MAX_RATIO, places=6)

  def test_plan_blends_in_and_out(self):
    g = LaneTurnGain()
    outs = [g.update(0.02, 5.0, RIGHT, True, 0.1) for _ in range(FULL_BLEND_FRAMES)]
    steps = [abs(b - a) for a, b in itertools.pairwise(outs)]
    self.assertLess(max(steps), 0.002)  # no step in the command
    first_off = g.update(0.02, 5.0, NONE, True, 0.1)
    self.assertLess(abs(first_off - outs[-1]), 0.002)  # no jump when the turn desire ends
    self.assertEqual(settle(g, 0.02, 5.0, NONE, plan_k=0.1), 0.02)

  def test_enum_read_from_message(self):
    # controlsd gets the direction from a capnp reader, not a plain int: a dict lookup on it missed once
    for name, k, p in (('turnLeft', -0.065, -0.08), ('turnRight', 0.065, 0.08)):
      msg = log.Event.new_message()
      msg.init('modelDataV2SP')
      msg.modelDataV2SP.laneTurnDirection = name
      with log.Event.from_bytes(msg.to_bytes()) as ev:
        direction = ev.modelDataV2SP.laneTurnDirection
        out = settle(LaneTurnGain(), k, 5.0, direction, plan_k=p)
      self.assertAlmostEqual(out, p, places=6, msg=name)

  def test_plan_lead_reasonable(self):
    self.assertTrue(0.3 <= TURN_PLAN_LEAD <= 1.0)

  def test_plan_noise_smoothed(self):
    # route 000000b3: the plan jumps frame to frame; the command must not follow every jump
    rng = np.random.default_rng(0)
    g = LaneTurnGain()
    outs = [g.update(-0.085, 5.0, LEFT, True, -0.10 + rng.normal(0, 0.01)) for _ in range(500)]
    tail = np.array(outs[200:])
    self.assertAlmostEqual(float(tail.mean()), -0.10, delta=0.005)
    self.assertLess(float(np.std(np.diff(tail))), 0.002)

  def test_the_help_eases_off_before_the_request_does(self):
    # Dec 28, 2026, 2:00 PM, a left turn the car made: the request fell from 178 to 152 deg of wheel and the help still added 60
    for side, k in ((RIGHT, 1.), (LEFT, -1.)):
      g = LaneTurnGain()
      top = [k * g.update(k * .065, 4.8, side, True, k * .12, k * .12, k * .06) for _ in range(100)][-1]
      self.assertGreater(top, .075)
      self.assertAlmostEqual([k * g.update(k * .054, 4.8, side, True, k * .12, k * .12, k * .06) for _ in range(60)][-1], .054, places=3)
      # only a dip on the way in: the help is back
      self.assertGreater([k * g.update(k * .066, 4.8, side, True, k * .12, k * .12, k * .06) for _ in range(60)][-1], .075)

  def test_right_turn_capped_relative_to_action(self):
    # route 000000b3 468 s: action 0.071, plan ~0.14 -> clipped the curb; capped at 1.3x
    out = settle(LaneTurnGain(), 0.071, 5.0, RIGHT, frames=300, plan_k=0.14)
    self.assertAlmostEqual(out, TURN_RIGHT_MAX_RATIO * 0.071, places=4)
    # no more for a lagging action
    out = settle(LaneTurnGain(), 0.019, 5.0, RIGHT, frames=300, plan_k=0.14)
    self.assertAlmostEqual(out, TURN_RIGHT_MAX_RATIO * 0.019, places=4)
    # left turns get more, up to HW1's wheel limit
    out = settle(LaneTurnGain(), -0.071, 5.0, LEFT, frames=300, plan_k=-0.14)
    self.assertAlmostEqual(out, -TURN_LEFT_MAX_RATIO * 0.071, places=4)
    out = settle(LaneTurnGain(), -0.11, 5.0, LEFT, frames=300, plan_k=-0.16)
    self.assertAlmostEqual(out, -TURN_PLAN_MAX_CURVATURE, places=4)

  def test_exit_follows_action_unwind(self):
    # route 000000b4: action unwinds 0.10 -> 0 after the turn while the smoothed plan stays at ~0.13;
    # the command must come back with the action, not hold at the plan
    for direction, k in ((RIGHT, 1.0), (LEFT, -1.0)):
      g = LaneTurnGain()
      for _ in range(200):
        g.update(k * 0.10, 3.5, direction, True, k * 0.13)
      outs = []
      for i in range(200):
        a = k * max(0.10 - 0.0006 * i, 0.0)
        outs.append(g.update(a, 3.5, direction, True, k * 0.13))
      # well into the unwind (action 0.04) the command is the action
      self.assertAlmostEqual(outs[100], k * 0.04, places=4)
      self.assertAlmostEqual(outs[-1], 0.0, places=4)

  def test_exit_does_not_touch_turn_in(self):
    # the action rising with the plan ahead of it is still followed
    g = LaneTurnGain()
    out = 0.0
    for i in range(150):
      out = g.update(0.02 + 0.0004 * i, 5.0, RIGHT, True, 0.12)
    self.assertGreater(out, 0.02 + 0.0004 * 149 + 0.005)
    self.assertEqual(g.exit, 0.0)
    self.assertGreater(TURN_EXIT_RATE, 0.0)

  def slow_corner(self, side, v, turned_deg, frames=200, action=0.02, plan=0.0, far=0.2, driven=0.):
    """The car has turned so far at 3 m/s, then goes on at v, on a curve of driven 1/m."""
    g, k = LaneTurnGain(), 1. if side == RIGHT else -1.
    for _ in range(100):
      g.update(k * action, 3.0, side, True, k * plan, k * far, k * np.radians(turned_deg) / 3.0)
    return [k * g.update(k * action, v, side, True, k * plan, k * far, k * driven) for _ in range(frames)]

  def test_follows_the_plan_in_a_slow_corner(self):
    # Dec 28, 2026, 11:50 and 13:05 min: 1.6 to 2.4 m/s, 8 to 18 deg into a right turn, action ~0.03, the path ahead ~0.2
    for v in (1.6, 2.0, 2.4):
      self.assertAlmostEqual(self.slow_corner(RIGHT, v, 10., action=0.03, driven=0.03)[-1], 0.03 * TURN_RIGHT_MAX_RATIO, delta=0.002)
      self.assertAlmostEqual(self.slow_corner(LEFT, v, 10., action=0.03, driven=0.03)[-1], 0.03 * TURN_LEFT_MAX_RATIO, delta=0.002)

  def test_waiting_to_turn_is_not_a_slow_corner(self):
    for v in (0., 0.5, 1.6, 2.0):
      self.assertAlmostEqual(self.slow_corner(LEFT, v, 3.)[-1], 0.02, places=6)  # hardly turned yet
    self.assertAlmostEqual(self.slow_corner(LEFT, 0.9, 20.)[-1], 0.02, places=6)  # stopped in the corner
    self.assertAlmostEqual(self.slow_corner(LEFT, 2.0, -20.)[-1], 0.02, places=6)  # turned the other way

  def test_slow_corner_has_no_jumps(self):
    g, outs = LaneTurnGain(), []
    for i in range(600):
      v = 3.5 - 0.005 * i  # from a normal corner speed down to a walk
      outs.append(g.update(0.05, v, RIGHT, True, 0.07, 0.2, 0.05))
    self.assertLess(max(abs(b - a) for a, b in itertools.pairwise(outs)), 0.002)
    self.assertLessEqual(max(outs), 0.05 * TURN_RIGHT_MAX_RATIO + 1e-6)

  def test_a_stall_in_the_corner_is_not_its_end(self):
    # Dec 28, 2026, 11:50 min: 10 to 20 deg into the turn the action fell from 110 to 50 deg of wheel as the car slowed to a walk
    for turned, helped in ((15., True), (60., False)):
      g = LaneTurnGain()
      for _ in range(100):
        g.update(0.045, 3.0, RIGHT, True, 0.05, 0.2, np.radians(turned) / 3.0)
      out = [g.update(0.025, 1.8, RIGHT, True, 0.0, 0.2, 0.) for _ in range(150)][-1]
      self.assertEqual(out > 0.03, helped, turned)

  def test_the_driver_steering_out_of_the_turn_ends_it(self):
    # Dec 28, 2026, 10:06 min: the driver straightened the wheel in a left turn
    for side, k in ((RIGHT, 1.), (LEFT, -1.)):
      g = LaneTurnGain()
      helped = [k * g.update(k * 0.05, 5.0, side, True, k * 0.12, k * 0.2, k * 0.05) for _ in range(100)][-1]
      self.assertGreater(helped, 0.06)
      out = [k * g.update(k * 0.05, 5.0, side, True, k * 0.12, k * 0.2, k * 0.05, torque=k * 5.2 * (i < 5)) for i in range(200)]
      self.assertAlmostEqual(out[40], 0.05, places=6)  # gone within half a second
      self.assertAlmostEqual(out[-1], 0.05, places=6)  # and it stays away for this turn
      settle(g, 0.0, 5.0, NONE)
      self.assertGreater(k * settle(g, k * 0.05, 5.0, side, plan_k=k * 0.12), 0.06)  # the next turn is a new one

  def test_no_help_before_the_corner(self):
    """Rolling up to a gap with the blinker on: whatever the plan says, the steering stays the model's."""
    for side, k in ((LEFT, -1.), (RIGHT, 1.)):
      for v in (0.5, 1., 2., 3., 3.5):
        for request in (0., .01, .03):
          for wheel in (0., .008, None):  # straight, a bend, not known
            g = LaneTurnGain()
            for _ in range(600):
              out = g.update(k * request, v, side, True, k * .08, k * .3, None if wheel is None else k * wheel)
              self.assertEqual(out, k * request, (side, v, request, wheel))

  def test_a_curved_street_and_then_waiting_straight(self):
    for k, side in ((1., RIGHT), (-1., LEFT)):
      g = LaneTurnGain()
      for _ in range(200):
        g.update(0., 3., side, True, k * .08, k * .2, k * .04)
      out = [k * g.update(0., 3., side, True, k * .08, k * .2, 0.) for _ in range(800)]
      self.assertAlmostEqual(max(out[330:]), 0., places=9)  # 8 m on, and half a second to let go
      self.assertLess(max(abs(b - a) for a, b in itertools.pairwise(out)), .002)

  def test_a_strong_pull_counts_after_the_blinker(self):
    for k, side in ((1., RIGHT), (-1., LEFT)):
      g = LaneTurnGain()
      settle(g, k * .05, 5., side, plan_k=k * .12)
      self.assertGreater(k * g.update(k * .05, 5., NONE, True, k * .12), .06)  # fades out
      self.assertEqual(g.update(k * .05, 5., NONE, True, k * .12, torque=k * 3.5), k * .05)
      self.assertEqual(g.update(k * .05, 5., NONE, True, k * .12), k * .05)
      # into the turn is no reason to let go
      g = LaneTurnGain()
      settle(g, k * .05, 5., side, plan_k=k * .12)
      self.assertGreater(k * g.update(k * .05, 5., side, True, k * .12, torque=-k * 6., pressed=True), .06)

  def test_a_stop_in_the_junction_starts_over(self):
    for k, side in ((1., RIGHT), (-1., LEFT)):
      for creep in (1.2, 1.6, 3.):
        g = LaneTurnGain()
        for _ in range(200):
          g.update(0., 3., side, True, k * .08, k * .08, k * .04)
        for _ in range(3000):
          self.assertEqual(g.update(0., 0., side, True, k * .08, k * .08, 0.), 0.)
        for _ in range(1000):
          self.assertEqual(g.update(0., creep, side, True, k * .08, k * .08, 0.), 0.)
        out = [k * g.update(k * .03, creep, side, True, k * .08, k * .08, k * .08) for _ in range(500)]
        self.assertGreater(out[-1], .031)  # it really turns: the help is back, weaker at a walk

  def test_hovering_around_the_limit_does_not_flicker(self):
    g, outs = LaneTurnGain(), []
    for i in range(2000):
      outs.append(g.update(.03, 1.7, RIGHT, True, .05, .2, .0131 + .004 * math.sin(i / 30)))
    self.assertLess(max(abs(b - a) for a, b in itertools.pairwise(outs)), .002)

  def test_the_next_turn_is_helped_again(self):
    # on the way out of a turn the wheel pushes back by itself, and that must not count for the next one
    for gap in (0, 1000):  # the other side at once, or 10 s straight on
      g = LaneTurnGain()
      settle(g, 0.05, 5.0, RIGHT, plan_k=0.12)
      for _ in range(80):
        g.update(0.02, 5.0, RIGHT, True, 0.12, torque=1.5, pressed=True)
      for _ in range(gap):
        g.update(0.0, 10.0, NONE, True, 0.0)
      self.assertLess(settle(g, -0.04, 5.0, LEFT, plan_k=-0.1), -0.05)

  def test_no_plan_is_no_help(self):
    g = LaneTurnGain()
    self.assertGreater(settle(g, 0.05, 5.0, RIGHT, plan_k=0.12), 0.06)
    self.assertEqual(g.update(0.05, 5.0, RIGHT, True), 0.05)  # lost in the turn
    settle(g, 0.05, 5.0, RIGHT, plan_k=0.12)
    settle(g, 0.0, 5.0, NONE)
    for _ in range(300):  # and in the next turn
      self.assertEqual(g.update(0.0, 5.0, RIGHT, True), 0.0)

  def test_never_against_a_model_that_steers_the_other_way(self):
    for k, side in ((1., RIGHT), (-1., LEFT)):
      for away in (-0.01, -0.03, -0.1):
        for v, driven in ((5., 0.), (3., .05), (1.7, .05)):
          g = LaneTurnGain()
          for _ in range(300):
            self.assertEqual(g.update(k * away, v, side, True, k * .12, k * .2, k * driven), k * away)

  def test_a_strong_pull_ends_it_at_once(self):
    g = LaneTurnGain()
    self.assertGreater(settle(g, 0.05, 5.0, RIGHT, plan_k=0.12), 0.06)
    self.assertEqual(g.update(0.05, 5.0, RIGHT, True, 0.12, torque=3.1), 0.05)

  def test_the_wheel_pushing_back_is_not_the_driver(self):
    # as measured on a Model X while the comma turned the wheel: up to 2.1 Nm for up to 0.16 s, every 0.3 s or so
    g = LaneTurnGain()
    out = [g.update(0.05, 5.0, RIGHT, True, 0.12, 0.2, 0.05, torque=2.1 * (i % 40 < 16), pressed=i % 40 < 16) for i in range(200)]
    self.assertGreater(min(out[60:120]), 0.06)

  def test_a_light_hand_that_stays_ends_it(self):
    g = LaneTurnGain()
    settle(g, 0.05, 5.0, RIGHT, plan_k=0.12)
    out = [g.update(0.05, 5.0, RIGHT, True, 0.12, 0.2, 0.05, torque=1.3, pressed=True) for _ in range(100)]
    self.assertGreater(out[20], 0.06)
    self.assertAlmostEqual(out[60], 0.05, places=6)

  def test_a_curved_street_before_the_turn_is_not_the_corner(self):
    # 60 m of street that bends 34 deg toward the turn, the blinker on, then creeping up to a gap in the traffic
    g = LaneTurnGain()
    for _ in range(1200):
      g.update(-0.01, 5.0, LEFT, True, -0.01, -0.2, -0.01)
    out = [-g.update(-0.012, 2.0, LEFT, True, -0.01, -0.2, -0.01) for _ in range(300)]
    self.assertAlmostEqual(max(out), 0.012, places=6)

  def test_the_next_corner_starts_over(self):
    g = LaneTurnGain()
    for _ in range(100):
      g.update(0.02, 3.0, RIGHT, True, 0.0, 0.2, 0.05)
    settle(g, 0.0, 2.0, NONE)
    self.assertEqual(g.turned, 0.0)

  def test_right_is_positive_as_in_controlsd(self):
    from opendbc.car.tesla.interface import CarInterface
    from opendbc.car.tesla.values import CAR
    from opendbc.car.vehicle_model import VehicleModel
    VM = VehicleModel(CarInterface.get_non_essential_params(CAR.TESLA_MODEL_X_HW1))
    curvature = -VM.calc_curvature(np.radians(-100.), 2.0, 0.)  # controlsd's own line, with the wheel to the right
    g = LaneTurnGain()
    g.update(0.02, 2.0, RIGHT, True, 0.0, 0.2, curvature)
    self.assertGreater(g.turned, 0.0)


if __name__ == "__main__":
  unittest.main()
