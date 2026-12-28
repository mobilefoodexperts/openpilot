"""
From EVPilot (https://github.com/evpilotgo/openpilot, MIT), whose routes below are Rivian drives. Not driven on a Tesla yet: behind
the TurnPlanFollow setting, off by default.

Follow the model's planned path in signalled low-speed turns.

The model's steering request (action) lags its own planned path in turns. On route
c17ea97dc5472650/0000009e, just before the driver took over a failed right turn, the action was
0.003-0.025 1/m while the plan 1 s ahead was 0.036-0.076 and its tightest point within 3 s 0.093-0.141
(driver 0.110-0.163). While a lane turn desire is active, steer to the plan's curvature TURN_PLAN_LEAD
ahead when it bends further toward the signalled side than the action.

- Only the signalled direction, only plans bending more than TURN_PLAN_MIN_CURVATURE (not lane keeping),
  never past TURN_PLAN_MAX_CURVATURE, and never loosening the action.
- By speed (TURN_PLAN_SPEED_BP): none at a crawl, where the car may be waiting for oncoming traffic with the wheel near center and the
  plan's curvature is yaw rate over almost no speed; full from ~7 to ~12 mph, none from ~18 mph. The low end is ours: on a recorded
  Model X left turn (Dec 28, 2026), waiting at 3 mph, it asked for 338 deg of wheel where the model asked for 31.
- Slow corners, also ours: once the car has turned TURN_IN_CORNER toward the signalled side it no longer waits, it is in the corner, and
  the plan is followed down to a walk. Two right turns of that day stalled there at 2 to 5 mph: the model asked for 50 to 90 deg of wheel
  while its path 1 s ahead needed 400 to 700, until the driver took over. The path 0.3 s ahead is noise at that speed, so there it is
  read TURN_PLAN_FAR_LEAD ahead. The caps are the same.
- Blended in and out over ~0.5 s, so the blinker cancelling mid-unwind doesn't step the command.
- The plan curvature is low-passed (TURN_PLAN_SMOOTH_TAU): read raw it jumps frame to frame and the wheel wobbles.
- Right turns are capped at TURN_RIGHT_MAX_RATIO x the action (not below TURN_RIGHT_MIN_CAP): on route 000000b3
  right turns ran 1.5-1.9x the model and clipped the curb (rear wheels track inside). Left turns had the full plan there. On the Model X
  it asked for 337 deg in a left turn that the car made well with 130 to 210 (Dec 28, 2026), so they have a cap too, a looser one.
- Only on the way in: once the action unwinds below TURN_EXIT_FRACTION of its peak, following fades out and the
  action steers the exit. Route 000000b4: the plan (smoothed, with the turn desire still on) stayed above
  TURN_RIGHT_MIN_CAP while the action straightened, so the wheel held ~-250 deg after the turn until the driver took over.
- clip_curvature and the car's steering limits (EPAS angle envelope, ISO lateral accel) still apply.

A fixed gain on top (Left/Right Turn Strength, 0798a46..b83f28e) was dropped after route 000000a2:
with the plan followed, the request already exceeded the EPAS angle envelope at 8-12 mph in every turn.

Curvature sign: positive = right (controls steer from -desired_curvature).
"""
import numpy as np

from openpilot.cereal import custom
from openpilot.common.realtime import DT_CTRL

TurnDirection = custom.ModelDataV2SP.TurnDirection

TURN_BLEND_RATE = 2.0              # blend units per second (0 -> 1 in 0.5 s)

TURN_PLAN_LEAD = 0.3               # s ahead on the model's planned path (0.7 turned in too early: ~2x at turn-in, same mid-turn help)
TURN_PLAN_MIN_CURVATURE = 0.02     # 1/m, a plan bending less than this is lane keeping, left alone
TURN_PLAN_MAX_CURVATURE = 0.135    # 1/m (~7.4 m radius), following the plan never pushes past this: 0.15 is HW1's one turn of the wheel
TURN_PLAN_SPEED_BP = [2.0, 3.0, 5.4, 8.0]  # m/s
TURN_PLAN_SPEED_V = [0.0, 1.0, 1.0, 0.0]
TURN_PLAN_FAR_LEAD = 1.0           # s ahead on the plan in a slow corner
TURN_IN_CORNER = np.radians(6.)    # turned toward the signalled side over about the last...
TURN_IN_CORNER_OVER = 8.           # m, so a street that bends before the turn is not the corner
TURN_EXIT_HEADING = np.radians(30.)  # a slow car that turned less than this is not on its way out: there the action also drops as it stalls
TURN_WAIT_SPEED = [3.6, 4.5]       # m/s (8 to 10 mph), slower a car that has not turned yet may be rolling up to a gap: no help before the corner
TURN_OTHER_WAY = 0.01              # 1/m
TURN_STOPPED = 0.3                 # m/s
TURN_SLOW_BP = [1.0, 1.6]          # m/s, in the corner: from a walk, never as the car stands
TURN_PLAN_SMOOTH_TAU = 0.3         # s, low-pass on the plan curvature (route 000000b3: raw plan jitter ~3x the action, wobbly wheel)
TURN_RIGHT_MAX_RATIO = 1.3         # right turns: follow the plan to at most 1.3x the action's curvature...
TURN_RIGHT_MIN_CAP = 0.08          # 1/m ...but always allow up to this, so a lagging action can still turn in
TURN_LEFT_MAX_RATIO = 1.3          # the same for left turns. 1.6 added up to 105 deg in left turns the car made by itself (Dec 28, 2026)
TURN_LEFT_MIN_CAP = 0.08
TURN_EXIT_FRACTION = 0.8           # once the action falls below this share of its peak in the turn, the turn is unwinding...
TURN_EASE_OFF = [0.85, 0.97]       # share of the peak: the request eases off, so the help does first. Not latched, a dip on the way in is over soon
TURN_EXIT_MIN_PEAK = 0.04          # 1/m ...(only for a real turn: peak tighter than ~25 m radius)
AGAINST_TORQUE = 3.0               # Nm out of the turn is the driver, at once. As the comma turns the wheel it pushes back by itself: on the
                                   # drives of Dec 28, 2026 up to 2.1 Nm for 0.02 to 0.16 s, many times in a turn. A real pull had 5.2 Nm
AGAINST_SECONDS = 0.3              # s, a lighter hand has to stay this long
TURN_EXIT_RATE = 4.0               # follow-the-plan fades out at this rate once unwinding (1 -> 0 in 0.25 s)


def plan_curvature(t, yaw_rate, vel_x, lead: float = TURN_PLAN_LEAD) -> float | None:
  """Curvature of the model's planned path `lead` seconds ahead (orientationRate.z / velocity.x, same sign
  as action.desiredCurvature). None if the plan is unusable."""
  if len(t) < 2 or len(yaw_rate) != len(t) or len(vel_x) != len(t):
    return None
  k = float(np.interp(lead, t, yaw_rate)) / max(float(np.interp(lead, t, vel_x)), 1.0)
  return k if np.isfinite(k) else None


def turn_sign(turn_direction) -> float:
  # compare with ==: a capnp enum read from a message doesn't hash like the int, so a dict lookup always misses
  if turn_direction == TurnDirection.turnLeft:
    return -1.0
  if turn_direction == TurnDirection.turnRight:
    return 1.0
  return 0.0


class LaneTurnGain:
  def __init__(self):
    self.blend = 0.0
    self.direction = 0.0  # sign of the turn being blended, held while blending out
    self.plan_k = None    # low-passed plan curvature
    self.peak = 0.0       # tightest action curvature (into the turn) in this turn
    self.exit = 0.0       # 0 -> 1 as following fades out at the turn exit
    self.turned = 0.0     # rad turned toward the signalled side
    self.far_k = None     # low-passed plan curvature further ahead
    self.corner = 0.0     # 0 -> 1 over 0.5 s while the car has lately turned TURN_IN_CORNER, and back
    self.pushed = 0.0     # s of the driver steering out of the turn, forgotten half as fast

  def reset(self):
    self.blend = 0.0
    self.direction = 0.0
    self.plan_k = None
    self.peak = 0.0
    self.exit = 0.0
    self.turned = 0.0
    self.far_k = None
    self.pushed = 0.0
    self.corner = 0.0

  @staticmethod
  def _smooth(old: float | None, new: float | None) -> float | None:
    if new is None or old is None:
      return new  # no plan now is no plan: never go on with an old one
    return old + DT_CTRL / (TURN_PLAN_SMOOTH_TAU + DT_CTRL) * (new - old)

  def update(self, curvature: float, v_ego: float, turn_direction, active: bool, plan_k: float | None = None, far_k: float | None = None,
             car_curvature: float | None = None, torque: float = 0.0, pressed: bool = False) -> float:
    """far_k: the plan's curvature TURN_PLAN_FAR_LEAD ahead. car_curvature: what the car drives now, None if not known.
    torque: the driver's, positive to the left, and whether it counts as a press. Steering out ends the help until the next turn."""
    plan_k = self.plan_k = self._smooth(self.plan_k, plan_k)
    far_k = self.far_k = self._smooth(self.far_k, far_k)
    sign = turn_sign(turn_direction) if active else 0.0
    if sign != 0.0 and sign != self.direction:
      # a new turn (or the other direction): start the blend from 0 for it
      self.direction = sign
      self.blend = 0.0
      self.peak = 0.0
      self.exit = 0.0
      self.turned = 0.0
      self.corner = 0.0
      self.pushed = 0.0
    target = 1.0 if sign != 0.0 else 0.0
    step = TURN_BLEND_RATE * DT_CTRL
    self.blend = float(np.clip(target, self.blend - step, self.blend + step))
    if self.blend <= 0.0:
      self.direction = 0.0
      self.peak = 0.0
      self.exit = 0.0
      self.turned = 0.0
      self.corner = 0.0
      self.pushed = 0.0
      return curvature

    # turn exit: the action is unwinding from its peak, so stop pulling it back toward the plan
    s_action = self.direction * curvature
    gone = max(v_ego, 0.) * DT_CTRL
    self.turned += self.direction * (car_curvature or 0.) * gone - self.turned * gone / TURN_IN_CORNER_OVER
    if v_ego < TURN_STOPPED:
      self.turned = self.corner = 0.0  # it waits: what it does next has to show again that it turns
    self.peak = max(self.peak, s_action)
    stalling = car_curvature is not None and v_ego < TURN_PLAN_SPEED_BP[1] and self.turned < TURN_EXIT_HEADING
    # against the turn that is being helped, also while it fades out after the blinker. A strong pull counts at once, pressed or not
    against = max(torque * self.direction, 0.0)
    self.pushed = self.pushed + DT_CTRL if pressed and against > 0.0 else max(self.pushed - DT_CTRL / 2, 0.0)
    let_go = against > AGAINST_TORQUE or self.pushed > AGAINST_SECONDS
    if against > AGAINST_TORQUE:
      self.exit = 1.0  # the driver pulls it out: gone at once
    if let_go or self.exit > 0.0 or (self.peak >= TURN_EXIT_MIN_PEAK and s_action < TURN_EXIT_FRACTION * self.peak and not stalling):
      self.exit = min(1.0, self.exit + TURN_EXIT_RATE * DT_CTRL)

    # follow the plan: move toward the plan's curvature when it bends further into the turn than the action
    # in the corner or not, blended: a stalling car hovers around the limit, and the help must not come and go with it. And not once and for
    # all: after a curved street, or a stop in the junction, the car can still wait for a gap
    self.corner = min(self.corner + step, 1.0) if self.turned > TURN_IN_CORNER else max(self.corner - step, 0.0)
    near = float(np.interp(v_ego, TURN_PLAN_SPEED_BP, TURN_PLAN_SPEED_V))
    speed = near * max(self.corner, float(np.interp(v_ego, TURN_WAIT_SPEED, [0., 1.])))
    if v_ego < TURN_PLAN_SPEED_BP[1] and self.corner > 0.0 and far_k is not None:
      slow = self.corner * float(np.interp(v_ego, TURN_SLOW_BP, [0., 1.]))
      if slow > speed:
        # further ahead only as far as the near plan drops out, so nothing jumps as the car slows down
        ahead = plan_k if plan_k is not None else far_k
        plan_k, speed = ahead + (1. - near) * (far_k - ahead), slow
    follow = self.blend * (1.0 - self.exit) * speed
    if self.peak >= TURN_EXIT_MIN_PEAK and not stalling:
      follow *= float(np.interp(s_action / self.peak, TURN_EASE_OFF, [0., 1.]))
    if plan_k is not None and follow > 0.0:
      s, p = self.direction * curvature, self.direction * plan_k
      # the model steers the other way, around something or to swing out: leave it alone
      follow *= float(np.interp(s, [-TURN_OTHER_WAY, 0.0], [0.0, 1.0]))
      if p > TURN_PLAN_MIN_CURVATURE and p > s:
        target = min(p, max(s, TURN_PLAN_MAX_CURVATURE))
        ratio, cap = (TURN_RIGHT_MAX_RATIO, TURN_RIGHT_MIN_CAP) if self.direction > 0.0 else (TURN_LEFT_MAX_RATIO, TURN_LEFT_MIN_CAP)
        target = min(target, max(s, ratio * s, cap))
        curvature = self.direction * (s + follow * (target - s))

    return curvature
