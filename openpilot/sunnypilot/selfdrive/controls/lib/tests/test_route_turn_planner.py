import math
from types import SimpleNamespace

from openpilot.cereal import custom, log
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlannerSP
from openpilot.sunnypilot.selfdrive.controls.lib.route_turn import TurnDirection

EventNameSP = custom.OnroadEventSP.EventName


class TestRouteTurnPlanner(OpenpilotTestCase):
  def run_targets(self, enabled=True, longitudinal=True, override=False, active=True, nav_turn=False, v_ego=12., hold=True, changing=False):
    """update_targets with every other source out of the way."""
    idle = SimpleNamespace(update=lambda *a: None, output_v_target=99., output_a_target=0.)
    planner = SimpleNamespace(
      openpilot_longitudinal=longitudinal, turn_a_min=0., events_sp=SimpleNamespace(names=[]),
      scc=SimpleNamespace(update=lambda *a: None, vision=idle, map=idle), sla=idle,
      nav_turn=SimpleNamespace(update=lambda *a: None, v_target=99., active=nav_turn),
      resolver=SimpleNamespace(update=lambda *a: None, speed_limit_valid=False, speed_limit_last_valid=False, speed_limit=0.,
                               speed_limit_final_last=0., distance=0.),
      route_turn=SimpleNamespace(speed=lambda v: 7., decel_max=lambda: 2., active=active, hold=hold, in_window=True, turn_speed=6.7,
                                 direction=TurnDirection.turnLeft, nav_direction=TurnDirection.turnLeft))
    planner.events_sp.add = planner.events_sp.names.append
    sm = {"carState": SimpleNamespace(vCruiseCluster=50.),
          "modelV2": SimpleNamespace(meta=SimpleNamespace(laneChangeState=getattr(log.LaneChangeState, "laneChangeStarting" if changing else "off"))),
          "carControl": SimpleNamespace(enabled=enabled, latActive=True, cruiseControl=SimpleNamespace(override=override))}
    v_target, _ = LongitudinalPlannerSP.update_targets(planner, sm, v_ego, 0., 13.)
    assert math.isfinite(v_target)
    return v_target, planner.turn_a_min, planner.events_sp.names

  def test_slows_and_says_so(self):
    assert self.run_targets() == (7., -2., [EventNameSP.routeTurnLeft])
    assert self.run_targets(active=False, hold=False)[2] == [EventNameSP.routeTurnAheadLeft]
    assert EventNameSP.laneChangeHeld in self.run_targets(active=False)[2]

  def test_never_while_changing_lanes(self):
    assert self.run_targets(changing=True) == (13., 0., [])

  def test_no_braking_when_already_slow(self):
    assert self.run_targets(v_ego=6.) == (7., 0., [])

  def test_not_when_the_driver_has_the_speed(self):
    assert self.run_targets(enabled=False) == (13., 0., [])
    assert self.run_targets(longitudinal=False) == (13., 0., [])
    assert self.run_targets(override=True)[2] == []

  def test_no_lane_change_message_while_slowing_for_a_route_turn(self):
    assert EventNameSP.laneChangeHeld in self.run_targets(active=False, v_ego=14.)[2]
    assert EventNameSP.laneChangeHeld not in self.run_targets(active=False, nav_turn=True, v_ego=14.)[2]
