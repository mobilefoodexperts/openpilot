"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

import math
import time

from openpilot.cereal import messaging, custom, log
from opendbc.car import structs
from openpilot.common.constants import CV
from openpilot.selfdrive.car.cruise import V_CRUISE_MAX
from openpilot.selfdrive.controls.lib.curve_speed import CurveSpeed
from openpilot.sunnypilot.selfdrive.controls.lib.e2e_alerts_helper import E2EAlertsHelper
from openpilot.sunnypilot.selfdrive.controls.lib.follow_buffer import FollowBuffer
from openpilot.sunnypilot.selfdrive.controls.lib.nav_turn_speed import NavTurnSpeedController
from openpilot.sunnypilot.selfdrive.controls.lib.lane_turn_desire import LANE_CHANGE_SPEED_MIN
from openpilot.sunnypilot.selfdrive.controls.lib.route_turn import RouteTurn, TurnDirection
from openpilot.sunnypilot.selfdrive.controls.lib.smart_cruise_control.smart_cruise_control import SmartCruiseControl
from openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.speed_limit_assist import SpeedLimitAssist
from openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.speed_limit_resolver import SpeedLimitResolver
from openpilot.sunnypilot.selfdrive.controls.lib.stop_hold import StopHold
from openpilot.sunnypilot.selfdrive.controls.lib.stop_warning import STOP, StopWarning
from openpilot.sunnypilot.selfdrive.controls.lib.turn_wait import TurnWait
from openpilot.sunnypilot.selfdrive.selfdrived.events import EventsSP
from openpilot.sunnypilot.models.helpers import get_active_bundle

LongitudinalPlanSource = custom.LongitudinalPlanSP.LongitudinalPlanSource
EventNameSP = custom.OnroadEventSP.EventName
LaneChangeState = log.LaneChangeState


class NoCurveSpeed:
  def reset(self):
    pass

  def update(self, model, roll) -> float:
    return 0.0


class LongitudinalPlannerSP:
  dt: float

  def __init__(self, CP: structs.CarParams, CP_SP: structs.CarParamsSP, mpc):
    self.events_sp = EventsSP()
    self.resolver = SpeedLimitResolver()
    self.scc = SmartCruiseControl()
    self.resolver = SpeedLimitResolver()
    self.sla = SpeedLimitAssist(CP, CP_SP)
    self.nav_turn = NavTurnSpeedController(CP)
    self.generation = int(model_bundle.generation) if (model_bundle := get_active_bundle()) else None
    self.source = LongitudinalPlanSource.cruise
    self.e2e_alerts_helper = E2EAlertsHelper()
    self.openpilot_longitudinal = CP.openpilotLongitudinalControl

    self.output_v_target = 0.
    self.output_a_target = 0.
    self.stop_hold = StopHold()
    self.turn_wait = TurnWait()
    self.stop_warning = StopWarning()
    self.mpc = mpc
    self.follow_buffer = FollowBuffer()
    self.route_turn = RouteTurn()
    self.turn_a_min = 0.  # how hard it may brake for the turn on the route

  # LongitudinalPlanner assigns this every frame: a release shorter than the debounce keeps the stop
  @property
  def output_should_stop(self) -> bool:
    return self.stop_hold.should_stop or self.turn_wait.waiting

  @output_should_stop.setter
  def output_should_stop(self, should_stop: bool) -> None:
    self.stop_hold.update(should_stop)

  def update_targets(self, sm: messaging.SubMaster, v_ego: float, a_ego: float, v_cruise: float) -> tuple[float, float]:
    CS = sm['carState']
    v_cruise_cluster_kph = min(CS.vCruiseCluster, V_CRUISE_MAX)
    v_cruise_cluster = v_cruise_cluster_kph * CV.KPH_TO_MS

    long_enabled = sm['carControl'].enabled
    long_override = sm['carControl'].cruiseControl.override

    # Smart Cruise Control
    self.scc.update(sm, long_enabled, long_override, v_ego, a_ego, v_cruise)

    # Speed Limit Resolver
    self.resolver.update(v_ego, sm)

    # Speed Limit Assist
    has_speed_limit = self.resolver.speed_limit_valid or self.resolver.speed_limit_last_valid
    self.sla.update(long_enabled, long_override, v_ego, a_ego, v_cruise_cluster, self.resolver.speed_limit,
                    self.resolver.speed_limit_final_last, has_speed_limit, self.resolver.distance, self.events_sp)

    # Route turn
    self.nav_turn.update(sm, long_enabled, long_override, v_ego, a_ego, self.events_sp)

    targets = {
      LongitudinalPlanSource.cruise: (v_cruise, a_ego),
      LongitudinalPlanSource.sccVision: (self.scc.vision.output_v_target, self.scc.vision.output_a_target),
      LongitudinalPlanSource.sccMap: (self.scc.map.output_v_target, self.scc.map.output_a_target),
      LongitudinalPlanSource.speedLimitAssist: (self.sla.output_v_target, self.sla.output_a_target),
      LongitudinalPlanSource.navTurn: (self.nav_turn.v_target, a_ego),
    }

    self.source = min(targets, key=lambda k: targets[k][0])
    self.output_v_target, self.output_a_target = targets[self.source]

    # slow down for the turn on the route that the blinker is on for
    # modeld decides on lane changes by itself: never brake for a turn while the car changes lanes
    changing = sm['modelV2'].meta.laneChangeState in (LaneChangeState.laneChangeStarting, LaneChangeState.laneChangeFinishing)
    turn_speed = self.route_turn.speed(v_ego) if long_enabled and self.openpilot_longitudinal and not changing else math.inf
    self.turn_a_min = 0.
    if turn_speed < self.output_v_target:
      self.output_v_target, self.output_a_target = turn_speed, a_ego
      if turn_speed < v_ego:
        self.turn_a_min = -self.route_turn.decel_max()
    if turn_speed < math.inf and not long_override:
      if self.route_turn.active:
        if v_ego > self.route_turn.turn_speed + 1.5:  # below it "Turning Left" takes over
          left = self.route_turn.direction == TurnDirection.turnLeft
          self.events_sp.add(EventNameSP.routeTurnLeft if left else EventNameSP.routeTurnRight)
      elif self.route_turn.in_window:
        left = self.route_turn.nav_direction == TurnDirection.turnLeft
        self.events_sp.add(EventNameSP.routeTurnAheadLeft if left else EventNameSP.routeTurnAheadRight)
    # not while the car already slows for the route's turn the driver signaled for
    if self.route_turn.hold and not self.route_turn.active and not self.nav_turn.active and v_ego > LANE_CHANGE_SPEED_MIN and sm['carControl'].latActive:
      self.events_sp.add(EventNameSP.laneChangeHeld)
    return self.output_v_target, self.output_a_target

  def nav_turn_accel(self) -> float | None:
    """The route turn's acceleration while it limits the speed: it may slow harder than the gentle cruise limit."""
    return self.nav_turn.a_target if self.nav_turn.active else None

  def _update_curve_speed(self) -> None:
    # with Smart Cruise Control vision on, curve slowdown is its job, not upstream's e2e curve offset
    scc_curves = self.scc.vision.enabled and self.openpilot_longitudinal
    if scc_curves != isinstance(self.curve_speed, NoCurveSpeed):
      self.curve_speed = NoCurveSpeed() if scc_curves else CurveSpeed(self.dt)

  def update(self, sm: messaging.SubMaster) -> None:
    self._update_curve_speed()

    self.events_sp.clear()
    self.e2e_alerts_helper.update(sm, self.events_sp)
    CS = sm['carState']
    self.route_turn.sides.update(sm['modelV2'])
    self.route_turn.update(CS.leftBlinker, CS.rightBlinker, CS.vEgo, time.monotonic(), CS.gasPressed)
    # stopped with the blinker on: into the turn only once the driver says it is clear
    if self.turn_wait.update(CS.leftBlinker, CS.rightBlinker, CS.vEgo, CS.gasPressed, sm['carControl'].enabled and self.openpilot_longitudinal):
      self.events_sp.add(EventNameSP.turnWaiting)
    driving = sm['carControl'].enabled or sm['carControl'].latActive
    if (warn := self.stop_warning.update(CS.vEgo, CS.brakePressed, driving, time.monotonic())) is not None:
      self.events_sp.add(EventNameSP.stopSignAhead if warn == STOP else EventNameSP.trafficLightAhead)

    # full buffer while the lead brakes hard at speed or the last solve predicted a collision
    self.mpc.follow_buffer_removed = self.follow_buffer.update(self.mpc.x_sol[:, 1], sm['carState'].vEgo,
                                                               sm['radarState'].leadOne, self.mpc.crash_cnt > 0)

  def publish_longitudinal_plan_sp(self, sm: messaging.SubMaster, pm: messaging.PubMaster) -> None:
    plan_sp_send = messaging.new_message('longitudinalPlanSP')

    plan_sp_send.valid = sm.all_checks(service_list=['carState', 'controlsState'])

    longitudinalPlanSP = plan_sp_send.longitudinalPlanSP
    longitudinalPlanSP.longitudinalPlanSource = self.source
    longitudinalPlanSP.vTarget = float(self.output_v_target)
    longitudinalPlanSP.aTarget = float(self.output_a_target)
    longitudinalPlanSP.events = self.events_sp.to_msg()

    # Smart Cruise Control
    smartCruiseControl = longitudinalPlanSP.smartCruiseControl
    # Vision Control
    sccVision = smartCruiseControl.vision
    sccVision.state = self.scc.vision.state
    sccVision.vTarget = float(self.scc.vision.output_v_target)
    sccVision.aTarget = float(self.scc.vision.output_a_target)
    sccVision.currentLateralAccel = float(self.scc.vision.current_lat_acc)
    sccVision.maxPredictedLateralAccel = float(self.scc.vision.max_pred_lat_acc)
    sccVision.enabled = self.scc.vision.is_enabled
    sccVision.active = self.scc.vision.is_active
    # Map Control
    sccMap = smartCruiseControl.map
    sccMap.state = self.scc.map.state
    sccMap.vTarget = float(self.scc.map.output_v_target)
    sccMap.aTarget = float(self.scc.map.output_a_target)
    sccMap.enabled = self.scc.map.is_enabled
    sccMap.active = self.scc.map.is_active

    # Speed Limit
    speedLimit = longitudinalPlanSP.speedLimit
    resolver = speedLimit.resolver
    resolver.speedLimit = float(self.resolver.speed_limit)
    resolver.speedLimitLast = float(self.resolver.speed_limit_last)
    resolver.speedLimitFinal = float(self.resolver.speed_limit_final)
    resolver.speedLimitFinalLast = float(self.resolver.speed_limit_final_last)
    resolver.speedLimitValid = self.resolver.speed_limit_valid
    resolver.speedLimitLastValid = self.resolver.speed_limit_last_valid
    resolver.speedLimitOffset = float(self.resolver.speed_limit_offset)
    resolver.distToSpeedLimit = float(self.resolver.distance)
    resolver.source = self.resolver.source
    assist = speedLimit.assist
    assist.state = self.sla.state
    assist.enabled = self.sla.is_enabled
    assist.active = self.sla.is_active
    assist.vTarget = float(self.sla.output_v_target)
    assist.aTarget = float(self.sla.output_a_target)

    # E2E Alerts
    e2eAlerts = longitudinalPlanSP.e2eAlerts
    e2eAlerts.greenLightAlert = self.e2e_alerts_helper.green_light_alert
    e2eAlerts.leadDepartAlert = self.e2e_alerts_helper.lead_depart_alert

    pm.send('longitudinalPlanSP', plan_sp_send)
