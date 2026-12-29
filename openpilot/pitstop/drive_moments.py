"""
What a drive's report says besides times: each corner (made by the car, with help, or by the driver), stops, hard braking by the car, and the
moments the driver called bad. Worked out live from 5 looks a second, without any places. Only for the report: nothing here drives.
"""
import math

CORNER_YAW, CORNER_OVER = 0.10, 0.05  # rad/s
CORNER_END = 1.  # s below CORNER_OVER
CORNER_ANGLE = math.radians(55.)
CORNER_SPEED = 11.2  # m/s, 25 mph
HANDS = 0.35  # of the corner with a firm hand is help, less is a touch
MOSTLY = 0.75  # of the angle: what the driver does after that is the next road
CRUISE_JUST = 3.  # s
STOPPED, STOP_TIME = 0.15, 1.
SLOW, WAS_FAST, FAST_AGAIN = 2.8, 5., 4.  # m/s: down to 6 mph from 11, and on again without a stop
BRAKING = -2.3  # m/s^2
BRAKING_APART = 5.


class DriveMoments:
  """event(kind, t, v, **more) is called once for each. yaw: right is positive, as the comma's curvature."""
  def __init__(self, event):
    self.event = event
    self.last: float | None = None
    self.corner: dict | None = None
    self.quiet = 0.
    self.cruise_t = self.brake_t = self.gas_t = self.braked_t = self.corner_t = -math.inf
    self.still = 0.
    self.stop_told = False
    self.dip: list | None = None  # [t, lowest speed] since the car was last fast

  def add(self, t: float, v: float, yaw: float, accel: float, cruise: bool, steering: bool, wheel: bool, brake: bool, gas: bool) -> None:
    dt = min(max(t - self.last, 0.), 1.) if self.last is not None else 0.
    self.last = t
    self._corner(t, dt, v, yaw, steering, wheel)
    self._stop(t, dt, v, cruise, brake, gas)
    if cruise and not brake and accel < BRAKING and t - self.braked_t > BRAKING_APART and v > 1.:
      self.braked_t = t
      self.event("braking", t, v, accel=round(accel, 1), corner=self.corner is not None)
    if cruise:
      self.cruise_t = t

  def _corner(self, t, dt, v, yaw, steering, wheel) -> None:
    c = self.corner
    if c is None:
      if abs(yaw) > CORNER_YAW and v > 1.:
        self.corner = {"t": t, "sign": math.copysign(1., yaw), "angle": 0., "v": v, "top": v, "time": 0., "on": 0., "hands": 0., "lost": None}
        self.quiet = 0.
      return
    c["angle"] += yaw * dt
    if v > .5:
      c["time"] += dt
      c["on"] += dt * steering
      c["hands"] += dt * wheel
      if c["lost"] is None and c["on"] > 0. and not steering:
        c["lost"] = abs(c["angle"])
      c["v"], c["top"] = min(c["v"], v), max(c["top"], v)
    self.quiet = 0. if yaw * c["sign"] > CORNER_OVER else self.quiet + dt * (v > .5)  # waiting in the middle is still the same corner
    if self.quiet < CORNER_END and yaw * c["sign"] > -CORNER_YAW:
      return
    self.corner = None
    if abs(c["angle"]) < CORNER_ANGLE or c["angle"] * c["sign"] < 0. or c["v"] > CORNER_SPEED:
      return
    self.corner_t = t
    lost = c["lost"] is not None and c["lost"] < MOSTLY * abs(c["angle"])
    who = "you" if lost or c["on"] < .5 * c["time"] else "helped" if c["hands"] >= HANDS * c["time"] else "car"
    self.event("turns", c["t"], c["v"], side="left" if c["sign"] < 0 else "right", who=who)

  def _stop(self, t, dt, v, cruise, brake, gas) -> None:
    if brake:
      self.brake_t = t
    if gas:
      self.gas_t = t
    self.still = self.still + dt if v < STOPPED else 0.
    if v > 1.:
      self.stop_told = False
    if self.still >= STOP_TIME and not self.stop_told:
      self.stop_told, self.dip = True, None
      if t - self.cruise_t < CRUISE_JUST:
        self.event("stops", t - self.still, 0., kind="stop", who="you" if t - self.brake_t < CRUISE_JUST + 1. else "car")
    if v > WAS_FAST and self.dip is None:
      self.dip = [t, v]
    if self.dip is None:
      return
    if v < self.dip[1] or self.dip[1] > SLOW:
      self.dip = [t, v]
    elif v > FAST_AGAIN:  # was slow, is fast again, did not stop
      at, low = self.dip
      self.dip = None
      turning = self.corner is not None or t - self.corner_t < 5.
      if cruise and not turning and min(t - self.brake_t, t - self.gas_t) > t - at + 3.:
        self.event("stops", at, low, kind="slow", who="car")
