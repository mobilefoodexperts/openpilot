import math
from types import SimpleNamespace

from openpilot.cereal import custom, log
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlannerSP
from openpilot.sunnypilot.selfdrive.controls.lib.route_turn import TurnDirection

EventNameSP = custom.OnroadEventSP.EventName


class TestRouteTurnPlanner(OpenpilotTestCase):
  def run_targets(self, enabled=True, longitudinal=True, override=False, active=True, v_ego=12., hold=True, changing=False, speed=7., saying=TurnDirection.turnLeft):
    """update_targets with every other source out of the way."""
    idle = SimpleNamespace(update=lambda *a: None, output_v_target=99., output_a_target=0.)
    planner = SimpleNamespace(
      openpilot_longitudinal=longitudinal, turn_a_min=0., events_sp=SimpleNamespace(names=[]),
      scc=SimpleNamespace(update=lambda *a: None, vision=idle, map=idle), sla=idle,
      resolver=SimpleNamespace(update=lambda *a: None, speed_limit_valid=False, speed_limit_last_valid=False, speed_limit=0.,
                               speed_limit_final_last=0., distance=0.),
      turn_ahead=SimpleNamespace(saying=saying), blinker_off=SimpleNamespace(saying=False),
      route_turn=SimpleNamespace(speed=lambda v: speed, lane_change_moves=lambda: None, decel_max=lambda: 2., active=active, no_lane_change=hold, turn_speed=6.7,
                                 direction=TurnDirection.turnLeft))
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

  def test_words_change_nothing_else(self):
    """Smarter turns off: the turn ahead is said, the plan is the same with it and without."""
    off = dict(active=False, hold=False, speed=math.inf)
    for enabled in (True, False):
      quiet = self.run_targets(enabled=enabled, saying=TurnDirection.none, **off)
      for side, event in ((TurnDirection.turnLeft, EventNameSP.routeTurnAheadLeft), (TurnDirection.turnRight, EventNameSP.routeTurnAheadRight)):
        said = self.run_targets(enabled=enabled, saying=side, **off)
        assert said[:2] == quiet[:2] == (13., 0.) and quiet[2] == [] and said[2] == [event]
