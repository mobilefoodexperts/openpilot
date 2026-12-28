import math
import time

from openpilot.cereal import log, custom
from openpilot.common.constants import CV
from openpilot.common.realtime import DT_MDL
from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.controls.lib.auto_lane_change import AutoLaneChangeController, AutoLaneChangeMode
from openpilot.sunnypilot.selfdrive.controls.lib.blinker_turn_speed import BlinkerTurnSpeed
from openpilot.sunnypilot.selfdrive.controls.lib.lane_turn_desire import LaneTurnController
from openpilot.sunnypilot.selfdrive.controls.lib.nav_desire import NavDesireController, blinker_side
from openpilot.sunnypilot.selfdrive.controls.lib.turn_blind_spot import ClearedBlindSpots, TurnBlindSpot
from openpilot.sunnypilot.selfdrive.controls.lib.route_turn import RouteTurn

LaneChangeState = log.LaneChangeState
LaneChangeDirection = log.LaneChangeDirection
TurnDirection = custom.ModelDataV2SP.TurnDirection

LANE_CHANGE_SPEED_MIN = 20 * CV.MPH_TO_MS
LANE_CHANGE_TIME_MAX = 10.
LANE_CHANGE_START_TIME = 0.5

# A signaled turn without a route (from EVPilot, where each number comes from a drive). The model only sees a turn desire on its
# rising edge and forgets it about 5 s later, so it is sent again until the car has really turned: wheel near center, and the
# heading not changed toward the signal yet. A pulse after that reads as another turn, into the next street or driveway.
# Not more often than that: played over a left turn that waited for traffic (Model X, Dec 28, 2026), pulses every second before the corner
# made the model ask for up to 90 deg more wheel in it. In a slow corner LaneTurnController.remind sends it again.
TURN_REPULSE_MAX_ANGLE = 30.  # deg of steering wheel
TURN_STARTED_HEADING = math.radians(30.)  # latched until the turn desire ends
TURN_STARTED_ANGLE = 150.  # deg of steering wheel, also latched: lining up reaches about 80
TURN_HEADING_STEER_RATIO = 15.  # a rough heading estimate for the latch only (Model S/X)
TURN_HEADING_WHEELBASE = 2.96  # m
TURN_COOLDOWN = 5.  # s after a finished turn in which a new blinker gets no turn: it would take the next side street

TURN_DESIRES = {
  TurnDirection.none: log.Desire.none,
  TurnDirection.turnLeft: log.Desire.turnLeft,
  TurnDirection.turnRight: log.Desire.turnRight,
}

class DesireHelper:
  def __init__(self):
    self.lane_change_state = LaneChangeState.off
    self.lane_change_direction = LaneChangeDirection.none
    self.lane_change_timer = 0.0
    self.prev_one_blinker = False
    self.prev_steering_pressed = False
    self.steering_pressed = False
    self.desire = log.Desire.none
    self.alc = AutoLaneChangeController(self)
    self.lane_turn_controller = LaneTurnController(self)
    self.lane_turn_direction = TurnDirection.none
    self.nav_desire = NavDesireController()
    self.nav_desire_failed = False
    self.route_blinker_side: bool | None = None  # the side (left) of a blinker a route turn has had, until it goes off
    self.ahead_blinker_side: bool | None = None  # the side (left) of a blinker toward the route's next turn ahead, until it goes off
    self.turn_lane_change: bool | None = None  # the side (left) of the route's own lane change into a turn lane, while under way
    self.turn_frames = 0
    self.turn_repulse = 98
    # the turn desire held, route's or lane turn's, also on the frame turn_repulse drops it to pulse it again
    self.turn_desire = log.Desire.none
    self.turn_blind_spot = TurnBlindSpot()
    self.blinker_turn_speed = BlinkerTurnSpeed()
    self.turn_held = TurnDirection.none  # a turn waiting for the driver to look at what is beside the car
    # the blind spot sensors don't work, so nothing seen does not mean clear: automatic lane changes need a nudge
    self.blind_spot_unavailable = False
    self.turn_started = False
    self.turn_heading = 0.  # rad turned toward the signaled side since the turn desire came on
    self.turn_cooldown = 0.  # s left in which a new blinker gets no turn
    self.turn_suppressed = False  # this blinker came on during the cooldown
    self.prev_turn_signalled = False
    self.route_turn = RouteTurn()

  @staticmethod
  def get_lane_change_direction(CS):
    return LaneChangeDirection.left if CS.leftBlinker else LaneChangeDirection.right

  def update(self, carstate, lateral_active, lane_change_prob, left_edge_detected=False, right_edge_detected=False, nav=None, model=None,
             curvature=None):
    if model is not None:
      self.route_turn.sides.update(model)
    self.alc.update_params()
    self.lane_turn_controller.update_params()
    self.nav_desire.update_params()
    v_ego = carstate.vEgo
    one_blinker = carstate.leftBlinker != carstate.rightBlinker
    below_lane_change_speed = v_ego < self.lane_turn_controller.lane_change_speed_min

    # only count steering presses that start after engaging
    self.steering_pressed = lateral_active and carstate.steeringPressed and (self.steering_pressed or not self.prev_steering_pressed)
    self.prev_steering_pressed = carstate.steeringPressed

    # Lane turn controller update
    self.lane_turn_controller.update_lane_turn(blindspot_left=False, blindspot_right=False,
                                               left_blinker=carstate.leftBlinker, right_blinker=carstate.rightBlinker, v_ego=v_ego)
    self.lane_turn_direction = self.lane_turn_controller.get_turn_direction()
    self.update_turn_cooldown()

    # what is beside the car holds a turn until the driver has looked, never silently (turn_blind_spot.py)
    signaled = blinker_side(carstate)
    blindspot = signaled is not None and bool(carstate.leftBlindspot if signaled else carstate.rightBlindspot)
    nudged = self.steering_pressed and (carstate.steeringTorque > 0) == signaled and carstate.steeringTorque != 0
    wants_turn = lateral_active and (self.lane_turn_direction != TurnDirection.none or self.nav_desire.turn_due)
    holds = self.turn_blind_spot.update(signaled, blindspot, wants_turn, nudged)
    held = self.turn_blind_spot.held
    self.turn_held = TurnDirection.none if held is None else TurnDirection.turnLeft if held else TurnDirection.turnRight
    if holds:
      self.lane_turn_direction = TurnDirection.none
    turn_carstate = carstate
    if blindspot and not holds:
      turn_carstate = ClearedBlindSpots(carstate, carstate.leftBlindspot and not signaled, carstate.rightBlindspot and signaled)

    # Route turns: a blinker for the route's next turn gets that turn's desire shortly before it, and no other desire, and
    # from a route turn's start to its maneuver point no lane turn desire pulses either way. A blinker the route has had
    # stays the route's until it goes off, whatever navd, the steering or the controller do meanwhile, so the lane turn
    # desire never adds a turn pulse of its own for it.
    # A route message the controller cannot read must never stop the driving model, so it only drops the route turn.
    side = blinker_side(carstate)
    if side != self.route_blinker_side:
      self.route_blinker_side = None
    if side != self.ahead_blinker_side:
      self.ahead_blinker_side = None
    route_owned = self.nav_desire.owns_turn_desire or self.route_blinker_side is not None
    lane_turning = self.turn_desire in (log.Desire.turnLeft, log.Desire.turnRight) and not route_owned
    failed = False
    try:
      self.nav_desire.update(turn_carstate, lateral_active, nav, self.lane_change_state == LaneChangeState.laneChangeStarting, lane_turning)
    except Exception:
      if not self.nav_desire_failed:
        cloudlog.exception("desire_helper.nav_desire_failed")
      self.nav_desire_failed = failed = True
      self.nav_desire.reset()
    if self.nav_desire.owns_turn_desire and side is not None:
      self.route_blinker_side = side
    if self.nav_desire.turn_blinker_ahead and side is not None:
      self.ahead_blinker_side = side
    route_turning = self.nav_desire.turning is not None
    if self.nav_desire.owns_turn_desire or self.route_blinker_side is not None:
      self.lane_turn_direction = self.nav_desire.turn_direction
    elif self.nav_desire.route_active and not failed and not (lane_turning and TURN_DESIRES[self.lane_turn_direction] == self.turn_desire):
      # with route turns on and a route, the route has the turns: a lane turn desire for a blinker the route cannot latch
      # yet (steering off, beyond the signal distance, the last turn not yet behind) would turn at once, then keep the route
      # from latching that blinker at all. One that went out while there was no route keeps going, and keeps the route off
      # that blinker, which would pulse again.
      self.lane_turn_direction = TurnDirection.none

    # A route turn lane: the route's own lane change toward the turn into the turn lane opening beside the car, with no
    # blinker and at any speed it allows, through the same states as any other. It ends early, and for good, as the route
    # says: the driver signaling, pressing the gas, steering against it or calling the turn off, or a car in that blind spot
    # before the car moved. That ends this lane change and its alert, not the driving model's, which already has its one
    # pulse: only the driver steering against it holds the car in its lane. The blinker that ends it never starts a lane
    # change of its own: it is no new blinker after.
    turn_lane = self.nav_desire.turn_lane
    turn_lane_completed = False

    # route_turn.py: this blinker is for a turn, or there is no lane on that side: never start a lane change. One that is already
    # moving finishes
    self.route_turn.update(carstate.leftBlinker, carstate.rightBlinker, v_ego, time.monotonic(),
                           getattr(carstate, "gasPressed", False))
    lane_change_held = self.route_turn.hold and self.lane_change_state in (LaneChangeState.off, LaneChangeState.preLaneChange)

    # a route turn holds the lane change off, so no lane change waits hidden behind its turn desire
    if (not lateral_active or self.lane_change_timer > LANE_CHANGE_TIME_MAX or self.alc.lane_change_set_timer == AutoLaneChangeMode.OFF
        or route_turning or lane_change_held):
      self.lane_change_state = LaneChangeState.off
      self.lane_change_direction = LaneChangeDirection.none
      self.lane_change_timer = 0.0
    elif self.turn_lane_change is not None and turn_lane != self.turn_lane_change:
      self.lane_change_state = LaneChangeState.off
      self.lane_change_direction = LaneChangeDirection.none
      self.lane_change_timer = 0.0
    else:
      if self.lane_change_state == LaneChangeState.off and one_blinker and not self.prev_one_blinker and not below_lane_change_speed:
        self.lane_change_state = LaneChangeState.preLaneChange
        self.lane_change_timer = 0.0
        # Initialize lane change direction to prevent UI alert flicker
        self.lane_change_direction = self.get_lane_change_direction(carstate)

      elif (self.lane_change_state == LaneChangeState.off and turn_lane is not None
            and not (left_edge_detected if turn_lane else right_edge_detected)):
        self.lane_change_state = LaneChangeState.laneChangeStarting
        self.lane_change_timer = 0.0
        self.lane_change_direction = LaneChangeDirection.left if turn_lane else LaneChangeDirection.right
        self.turn_lane_change = turn_lane
        self.nav_desire.start_turn_lane()

      elif self.lane_change_state == LaneChangeState.preLaneChange:
        # Update lane change direction
        self.lane_change_direction = self.get_lane_change_direction(carstate)

        torque_applied = self.steering_pressed and \
                         ((carstate.steeringTorque > 0 and self.lane_change_direction == LaneChangeDirection.left) or
                          (carstate.steeringTorque < 0 and self.lane_change_direction == LaneChangeDirection.right))

        blindspot_detected = ((carstate.leftBlindspot and self.lane_change_direction == LaneChangeDirection.left) or
                              (carstate.rightBlindspot and self.lane_change_direction == LaneChangeDirection.right))

        edge_detected = ((left_edge_detected and self.lane_change_direction == LaneChangeDirection.left) or
                         (right_edge_detected and self.lane_change_direction == LaneChangeDirection.right))

        self.alc.update_lane_change(blindspot_detected, edge_detected, carstate.brakePressed, torque_applied)

        # A blinker for the route's next turn needs a nudge to change lanes, so it never starts a nudgeless one, also once
        # the route let go of it (a reroute, or navd moving on) while it stays on, nor does one toward the turn switched on
        # before it latches, which may be the early signal the guide asks for on a fast road
        auto_lane_change_allowed = (self.alc.auto_lane_change_allowed and not self.nav_desire.route_turn_signal
                                    and self.route_blinker_side is None and self.ahead_blinker_side is None
                                    and not self.blind_spot_unavailable)

        if not one_blinker or below_lane_change_speed:
          self.lane_change_state = LaneChangeState.off
          self.lane_change_direction = LaneChangeDirection.none
          self.lane_change_timer = 0.0
        elif (torque_applied or auto_lane_change_allowed) and not self.alc.lane_change_blocked:
          self.lane_change_state = LaneChangeState.laneChangeStarting
          self.lane_change_timer = 0.0

      elif self.lane_change_state == LaneChangeState.laneChangeStarting:
        self.lane_change_timer += DT_MDL

        if lane_change_prob < 0.02 and self.lane_change_timer >= LANE_CHANGE_START_TIME:
          self.lane_change_timer = 0.0
          turn_lane_completed = self.turn_lane_change is not None
          if one_blinker:
            self.lane_change_state = LaneChangeState.preLaneChange
            self.lane_change_direction = self.get_lane_change_direction(carstate)
          else:
            self.lane_change_state = LaneChangeState.off
            self.lane_change_direction = LaneChangeDirection.none

    # the route's lane change into the turn lane is over: done, the model finished it with nothing ending it early, the car
    # is in the turn lane
    if self.turn_lane_change is not None and self.lane_change_state != LaneChangeState.laneChangeStarting:
      self.nav_desire.end_turn_lane(turn_lane_completed)
      self.turn_lane_change = None

    self.prev_one_blinker = one_blinker and lateral_active

    remind = self.lane_turn_controller.remind(v_ego, self.turn_frames, curvature)
    if self.lane_turn_direction != TurnDirection.none:
      # A held lane turn desire goes out again every turn_repulse frames, the model keeping one for about 5 s. A route turn's
      # desire is the route's own: NavDesireController decides each of its pulses, and a turn command it did not give is
      # worse than none, so it goes out as the route has it.
      route_turn = self.nav_desire.owns_turn_desire or self.route_blinker_side is not None
      self.turn_frames = 0 if route_turn else self.turn_frames + 1
      self.turn_desire = self.desire = TURN_DESIRES[self.lane_turn_direction]
      self.update_turn_progress(carstate, v_ego)
      if self.turn_started or (carstate.steeringAngleDeg if signaled else -carstate.steeringAngleDeg) > TURN_REPULSE_MAX_ANGLE:
        self.turn_blind_spot.started()  # the wheel is in the turn
      before_turn = not self.turn_started and abs(carstate.steeringAngleDeg) < TURN_REPULSE_MAX_ANGLE
      if not route_turn and (remind or (before_turn and self.turn_frames >= self.turn_repulse)):
        self.turn_frames = 1
        self.desire = log.Desire.none  # one frame off, so the next is a new rising edge
    else:
      if self.turn_started:
        self.turn_cooldown = TURN_COOLDOWN
      self.turn_started, self.turn_heading = False, 0.
      self.turn_frames = 0
      self.turn_desire = log.Desire.none
      self.desire = log.Desire.none
      if self.lane_change_state == LaneChangeState.laneChangeStarting:
        if self.lane_change_direction == LaneChangeDirection.left:
          self.desire = log.Desire.laneChangeLeft
        elif self.lane_change_direction == LaneChangeDirection.right:
          self.desire = log.Desire.laneChangeRight
      elif self.lane_change_state == LaneChangeState.off:
        self.desire = self.nav_desire.keep_desire

    self.update_turn_speed(carstate, signaled, held if lateral_active else None)
    self.alc.update_state()

  def update_turn_speed(self, carstate, signaled: bool | None, held: bool | None) -> None:
    """The slowdown for a signaled turn without a route: a route's turn has its own."""
    route = self.nav_desire.owns_turn_desire or self.route_blinker_side is not None or self.nav_desire.speed_limit > 0.
    side = None
    if not route:
      side = held if self.lane_turn_direction == TurnDirection.none else self.lane_turn_direction == TurnDirection.turnLeft
    self.blinker_turn_speed.update(side, signaled, self.turn_started, self.turn_heading, carstate)

  @property
  def turn_speed_limit(self) -> tuple[float, float]:
    """(m/s a turn limits the speed to now, m/s it comes down to), 0 without one: the route's turn, else the blinker's."""
    if self.nav_desire.speed_limit > 0.:
      return self.nav_desire.speed_limit, self.nav_desire.limit_turn_speed
    return self.blinker_turn_speed.limit, self.blinker_turn_speed.final

  @property
  def nav_turn_cue(self):
    """The side the driver should signal to now, for the route's turn."""
    cue = self.nav_desire.signal_cue
    return TurnDirection.none if cue is None else TurnDirection.turnLeft if cue else TurnDirection.turnRight

  def update_turn_cooldown(self) -> None:
    """A blinker back on right after a finished turn gets no turn of its own, for as long as it stays on: it would take the next side street.
    Unless the car slows for a turn to that side that the route or the map knows: then it does, once the cooldown is over."""
    self.turn_cooldown = max(0., self.turn_cooldown - DT_MDL)
    signalled = self.lane_turn_direction != TurnDirection.none
    if not signalled:
      self.turn_suppressed = False
    elif not self.prev_turn_signalled and self.turn_cooldown > 0.:
      self.turn_suppressed = True
    elif self.turn_cooldown <= 0. and self.route_turn.active and self.route_turn.direction == self.lane_turn_direction:
      self.turn_suppressed = False
    self.prev_turn_signalled = signalled
    if self.turn_suppressed:
      self.lane_turn_direction = TurnDirection.none

  def update_turn_progress(self, carstate, v_ego: float) -> None:
    sign = 1. if self.lane_turn_direction == TurnDirection.turnLeft else -1.  # steering angle + = left
    yaw_rate = v_ego * math.tan(math.radians(carstate.steeringAngleDeg) / TURN_HEADING_STEER_RATIO) / TURN_HEADING_WHEELBASE
    self.turn_heading += sign * yaw_rate * DT_MDL
    self.turn_started |= self.turn_heading > TURN_STARTED_HEADING or abs(carstate.steeringAngleDeg) > TURN_STARTED_ANGLE
