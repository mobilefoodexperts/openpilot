"""Tesla view: the road camera with the planned path, lane lines and lead car drawn over it, as one full-screen page (/tesla).

Made for the car's own browser. A Tesla's browser won't open 192.168.x.x addresses and may not play video while driving, so
this is a page of small pictures drawn on a canvas, reached on the comma's hotspot (http://100.100.0.1/tesla).

At most two pictures are on their way: the next is only made once the page says it has drawn one, so a slow browser or weak
Wi-Fi lowers the picture rate instead of falling behind. Making pictures may take a quarter of one processor core at most:
when the comma is busy they take longer to make, and the rate drops by itself. Nothing runs while no page is open. Read-only: the page can only pick a camera.
"""
import asyncio
import io
import json
import logging
import math
import os
import threading
from functools import partial
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
from aiohttp import WSMsgType, web

from openpilot.sunnypilot.common import hub_link

from .base import PitStopBase
from .cameras import CAMERAS, CameraGrabber
from .constants import STATIC_DIR

logger = logging.getLogger("pitstop")

SERVICES = ["modelV2", "carState", "carControl", "selfdriveState", "selfdriveStateSP", "radarState", "extrinsicsCalibration", "deviceState",
            "narrowRoadCameraState", "longitudinalPlanSP", "onroadEvents", "navInstruction", "driverMonitoringState"]
PERIOD = 0.05  # s between pictures at best, the camera's own rate
MAX_PERIOD = 0.5
MAX_SHARE = 0.25  # of one core
IN_FLIGHT = 2  # pictures sent and not yet drawn
STEP = 2  # every 2nd pixel
MAX_VIEWERS = 3
PATH_HALF_WIDTH = 0.9  # m
NEAR = 0.5  # m in front of the camera, nearer points can't be drawn
V_CRUISE_UNSET = 255
# the comma is struggling: stop taking pictures for a while, driving comes first
OVERLOAD_EVENTS = {"commIssue", "commIssueAvgFreq", "selfdrivedLagging", "locationdTemporaryError", "modeldLagging", "cameraFrameRate"}
REST_S = 30.

# why it won't start, in plain words; the first match is shown, so what the driver can fix comes first
BLOCKED = {
  "seatbeltNotLatched": "Seat belt is off", "doorOpen": "A door is open", "parkBrake": "The parking brake is on", "brakeHold": "Brake hold is on",
  "wrongGear": "Not in Drive", "reverseGear": "In Reverse", "pedalPressed": "A pedal is pressed", "steerDisengage": "The wheel is being turned",
  "driverDistracted3": "Eyes on the road",
  "tooDistracted": "Locked after too many attention warnings: restart the car", "driverUnresponsive3": "Hands on the wheel",
  "wrongCarMode": "Cruise is not ready in the car", "wrongCruiseMode": "Cruise is not in the right mode", "cruiseDisabled": "Cruise is off",
  "belowEngageSpeed": "Too slow to start", "speedTooLow": "Too slow", "speedTooHigh": "Too fast", "espDisabled": "Traction control is off",
  "resumeRequired": "Press the gas or resume to go", "manualRestart": "Press the gas or resume to go", "accFaulted": "The car's cruise reports a fault",
  "steerTempUnavailable": "Steering is not available right now", "steerTempUnavailableSilent": "Steering is not available right now",
  "steerUnavailable": "Steering fault: restart the car", "calibrationIncomplete": "Still learning the camera position: keep driving",
  "calibrationRecalibrating": "Learning the camera position again: keep driving", "calibrationInvalid": "The comma is mounted at a wrong angle",
  "overheat": "The comma is too hot", "outOfSpace": "The comma is out of space", "lowMemory": "The comma is low on memory: restart it",
  "selfdriveInitializing": "Still starting up", "bigModelLoading": "Still loading the driving model",
  "carNotReady": "The car is still starting up",
  "radarFault": "Radar fault", "radarTempUnavailable": "Radar is not available right now", "canError": "Bad data from the car",
  "canBusMissing": "No data from the car",
}

VIEW_FROM_DEVICE = np.array([[0., 1., 0.], [0., 0., 1.], [1., 0., 0.]])


def frame_to_jpeg(buf, step: int = STEP, quality: int = 60) -> bytes:
  """An NV12 frame as a JPEG. JPEG stores Y, U and V too, so there is no colour conversion to pay for."""
  from PIL import Image
  w, h, stride = buf.width, buf.height, buf.stride
  data = np.asarray(buf.data, dtype=np.uint8)
  y = data[:buf.uv_offset].reshape(-1, stride)[:h:step, :w:step]
  uv = data[buf.uv_offset:buf.uv_offset + stride * (h // 2)].reshape(-1, stride)[::step // 2, :w]
  planes = [y, uv[:y.shape[0], 0::step], uv[:y.shape[0], 1::step]]
  out = io.BytesIO()
  Image.merge("YCbCr", [Image.fromarray(np.ascontiguousarray(p)) for p in planes]).save(out, "JPEG", quality=quality)
  return out.getvalue()


def frame_to_clean_jpeg(buf, step: int = STEP, quality: int = 50) -> bytes:
  """Like frame_to_jpeg, but every pixel is the average of the ones it stands for. Skipping them turns night noise and street lights into blocks,
  and noise is also what a JPEG spends its bytes on."""
  from PIL import Image
  w, h, stride = buf.width, buf.height, buf.stride
  data = np.asarray(buf.data, dtype=np.uint8)
  y = data[:buf.uv_offset].reshape(-1, stride)[:h, :w]
  uv = data[buf.uv_offset:buf.uv_offset + stride * (h // 2)].reshape(-1, stride)[:, :w]
  planes = [Image.fromarray(np.ascontiguousarray(p)) for p in (y, uv[:, 0::2], uv[:, 1::2])]
  out = io.BytesIO()
  Image.merge("YCbCr", [planes[0].reduce(step)] + [p.reduce(step // 2) if step > 2 else p for p in planes[1:]]).save(out, "JPEG", quality=quality)
  return out.getvalue()


def rot(rpy) -> np.ndarray:
  (sr, sp, sy), (cr, cp, cy) = np.sin(rpy), np.cos(rpy)
  return np.array([[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
                   [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
                   [-sp, cp * sr, cp * cr]])


def image_from_road(cam, rpy, wide_euler=None) -> np.ndarray:
  """Road points (x forward, y right, z down, from the camera) to the picture, as fractions of its width and height."""
  m = VIEW_FROM_DEVICE @ (rot(wide_euler) if wide_euler is not None else np.eye(3)) @ rot(rpy)
  k = np.array([[cam.focal_length / cam.width, 0., .5], [0., cam.focal_length / cam.height, .5], [0., 0., 1.]])
  return k @ m


def project(m: np.ndarray, x, y, z) -> list[list[float]]:
  p = m @ np.vstack((x, y, z)).astype(np.float64)
  p = p[:, np.isfinite(p).all(axis=0) & (p[2] > NEAR)]
  return np.round((p[:2] / p[2]).T, 4).tolist() if p.shape[1] else []


def overlay(m: np.ndarray, model, height: float, lead_d: float | None, lead_y: float) -> dict[str, Any]:
  x, y, z = (np.array(v) for v in (model.position.x, model.position.y, model.position.z))
  far = min(max(lead_d - 5., 10.), 100.) if lead_d is not None else 100.
  keep = x <= far
  x, y, z = x[keep], y[keep], z[keep] + height
  out: dict[str, Any] = {
    "path": [project(m, x, y - PATH_HALF_WIDTH, z), project(m, x, y + PATH_HALF_WIDTH, z)],
    "lanes": [[round(float(p), 2), project(m, line.x, line.y, line.z)] for line, p in zip(model.laneLines, model.laneLineProbs, strict=False)],
    "edges": [[round(max(0., 1. - float(s)), 2), project(m, line.x, line.y, line.z)] for line, s in zip(model.roadEdges, model.roadEdgeStds, strict=False)],
  }
  if lead_d is not None and len(x):
    lead_z = float(np.interp(lead_d, model.position.x, model.position.z)) + height
    pt = project(m, [lead_d], [lead_y], [lead_z])
    out["lead"] = pt[0] if pt else None
  return out


def finite(v: float, digits: int = 1) -> float | None:
  return round(v, digits) if math.isfinite(v) else None


def details(sm) -> dict[str, Any]:
  """For the Details screen: [wanted, actual] pairs and gauges."""
  cs, cc, lead, dev = sm["carState"], sm["carControl"], sm["radarState"].leadOne, sm["deviceState"]
  dm, probs = sm["driverMonitoringState"].visionPolicyState, sm["modelV2"].laneLineProbs
  temps = [t for t in dev.cpuTempC if math.isfinite(t)]
  return {
    "steer": [finite(cc.actuators.steeringAngleDeg) if cc.latActive else None, finite(cs.steeringAngleDeg)],
    "accel": [finite(cc.actuators.accel, 2) if cc.longActive else None, finite(cs.aEgo, 2)],
    "gap": finite(lead.dRel / cs.vEgo, 2) if lead.present and cs.vEgo > 2. else None,  # s
    "driver": [int(dm.awarenessPercent), bool(dm.faceDetected)] if sm.alive["driverMonitoringState"] else None,
    "lanes": [finite(p, 2) for p in list(probs)[1:3]] if sm.alive["modelV2"] and len(probs) == 4 else None,
    "comma": [finite(max(temps), 0) if temps else None, int(dev.memoryUsagePercent), int(sm["extrinsicsCalibration"].calPerc)],
  }


def driving_state(sm) -> tuple[str, str]:
  """(mode, what to tell the driver). mode: both, cruise, steering, or off. Never says it is driving on old information."""
  if not sm.alive["carState"]:
    return "off", "Waiting for the car" if sm.alive["deviceState"] and sm["deviceState"].started else "The car is off"
  if not sm.alive["selfdriveState"] or not sm.alive["onroadEvents"]:
    return "off", "Starting up"
  ss, mads = sm["selfdriveState"], sm["selfdriveStateSP"].mads
  separate = sm.alive["selfdriveStateSP"] and mads.available  # steering can be on without cruise and the other way round
  wanted = mads.enabled if separate else ss.active
  # also off for a moment while the power steering refuses, or with the blinker when that is set
  steering = (mads.active if separate else ss.active) and sm.alive["carControl"] and sm["carControl"].latActive
  paused = wanted and not steering
  if ss.enabled:
    return ("both", "Cruise and steering on") if steering else ("cruise", "Steering paused: you steer" if paused else "Cruise only: you steer")
  if steering:
    return "steering", "Steering only: you control the speed"
  if paused:
    return "off", "Steering paused: you steer"
  names = [str(e.name) for e in sm["onroadEvents"] if e.noEntry]
  if names:
    return "off", "Can't start: " + next((text for name, text in BLOCKED.items() if name in names), f"the comma is not ready ({names[0]})")
  return "off", "Ready"


def confidence(sm) -> float | None:
  """What the comma's own ball shows: 1 sure, 0 a driver would take over."""
  if not sm.alive["modelV2"]:
    return None
  p = sm["modelV2"].meta.disengagePredictions
  return finite((1. - max(p.brakeDisengageProbs, default=1.)) * (1. - max(p.steerOverrideProbs, default=1.)), 2)


def readouts(sm) -> dict[str, Any]:
  cs, ss, lead = sm["carState"], sm["selfdriveState"], sm["radarState"].leadOne
  resolver = sm["longitudinalPlanSP"].speedLimit.resolver
  nav = sm["navInstruction"] if sm.alive["navInstruction"] and sm.valid["navInstruction"] else None
  mode, state = driving_state(sm)
  unset = cs.vCruiseCluster in (0, V_CRUISE_UNSET) or not cs.cruiseState.enabled
  return {
    "live": bool(sm.alive["carState"]),
    "v": finite(cs.vEgoCluster or cs.vEgo, 2),
    "set": None if unset else finite(cs.vCruiseCluster),  # km/h
    "limit": finite(resolver.speedLimit, 2) if resolver.speedLimitValid else None,
    "gear": str(cs.gearShifter),
    "steer": finite(cs.steeringAngleDeg),
    "blink": [bool(cs.leftBlinker), bool(cs.rightBlinker)],
    "bsm": [bool(cs.leftBlindspot), bool(cs.rightBlindspot)],
    "gas": bool(cs.gasPressed), "brake": bool(cs.brakePressed),
    "mode": mode, "state": state, "sure": confidence(sm),
    "alert": [ss.alertText1, ss.alertText2, str(ss.alertStatus)] if ss.alertText1 and sm.alive["selfdriveState"] else None,
    "lead": [finite(lead.dRel), finite(lead.vRel, 2)] if lead.present and sm.alive["radarState"] else None,
    "nav": [nav.maneuverPrimaryText, finite(nav.maneuverDistance, 0), nav.maneuverModifier] if nav is not None else None,
  }


class DriveFeed:
  """Everything here runs on one low-priority thread, shared by all open pages."""

  def __init__(self, params, step: int = STEP, quality: int = 60, encode=frame_to_jpeg):
    self.params, self.step, self.encode = params, step, partial(encode, quality=quality)
    self.grabbers: dict[str, CameraGrabber] = {}
    self.sm: Any = None
    self.metric = False
    self.metric_at = float("-inf")
    self.rest_until = float("-inf")
    self.last: dict[str, tuple[float, str, bytes]] = {}
    self.cost = 0.  # s of processor time a picture takes, smoothed

  @staticmethod
  def lower_priority() -> None:
    try:
      os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 19)
    except (AttributeError, OSError):
      logger.warning("drive view: could not lower its priority")

  def resting(self, now: float) -> bool:
    if self.sm.alive["onroadEvents"] and any(str(e.name) in OVERLOAD_EVENTS for e in self.sm["onroadEvents"]):
      self.rest_until = now + REST_S
    return now < self.rest_until

  @property
  def period(self) -> float:
    cameras = sum(time.monotonic() - taken < 2. for taken, *_ in self.last.values())  # both share the quarter
    return min(max(PERIOD, max(cameras, 1) * self.cost / MAX_SHARE), MAX_PERIOD)

  def take(self, name: str) -> tuple[str, bytes]:
    """(JSON readouts and overlay, JPEG) for one camera; the JPEG is empty when there is no picture."""
    from openpilot.common.transformations.camera import DEVICE_CAMERAS
    now = time.monotonic()
    hit = self.last.get(name)
    if hit is not None and now - hit[0] < self.period * .8:
      return hit[1], hit[2]
    if self.sm is None:
      from openpilot.cereal import messaging
      self.sm = messaging.SubMaster(SERVICES)
    if now - self.metric_at > 5.:
      self.metric, self.metric_at = self.params.get_bool("IsMetric"), now

    cpu = time.thread_time()
    rest, jpg = self.resting(now), b""
    if not rest:
      jpg = self.grabbers.setdefault(name, CameraGrabber(CAMERAS[name], encode=self.encode, max_age=0.)).jpeg(self.step) or b""
    self.sm.update(0)  # after the picture, so the overlay belongs to it

    data = readouts(self.sm) | {"metric": self.metric, "rest": rest, "cam": name, "more": details(self.sm)}
    calib, model = self.sm["extrinsicsCalibration"], self.sm["modelV2"]
    cams = DEVICE_CAMERAS.get((str(self.sm["deviceState"].deviceType), str(self.sm["narrowRoadCameraState"].sensor)))
    if jpg and cams is not None and self.sm.alive["modelV2"] and len(model.position.x) and str(calib.calStatus) == "calibrated" and len(calib.rpyCalib) == 3:
      wide = name == "wide"
      if not wide or len(calib.wideFromDeviceEuler) == 3:
        m = image_from_road(cams.wide_road if wide else cams.narrow_road, list(calib.rpyCalib), list(calib.wideFromDeviceEuler) if wide else None)
        lead = self.sm["radarState"].leadOne
        height = float(calib.height[0]) if len(calib.height) else 1.22
        data["draw"] = overlay(m, model, height, float(lead.dRel) if lead.present else None, -float(lead.yRel))
    text = json.dumps(data)
    if jpg:
      self.cost += (time.thread_time() - cpu - self.cost) * .1
    self.last[name] = (time.monotonic(), text, jpg)
    return text, jpg


def make_feed(params) -> DriveFeed:
  return DriveFeed(params)


class DriveViewMixin(PitStopBase):
  _drive_feed: DriveFeed | None = None
  _drive_pool: ThreadPoolExecutor | None = None
  _drive_viewers = 0

  async def handle_drive_page(self, request):
    return web.FileResponse(os.path.join(STATIC_DIR, "drive.html"), headers={"Cache-Control": "no-cache"})

  async def handle_features_page(self, request):
    return web.FileResponse(os.path.join(STATIC_DIR, "features.html"), headers={"Cache-Control": "no-cache"})

  async def handle_report_page(self, request):
    return web.FileResponse(os.path.join(STATIC_DIR, "report.html"), headers={"Cache-Control": "no-cache"})

  async def handle_link_page(self, request):
    return web.FileResponse(os.path.join(STATIC_DIR, "link.html"), headers={"Cache-Control": "no-cache"})

  async def handle_hub_link(self, request):
    """The page's name only, never the key."""
    waiting = hub_link.pending()
    data = {"linked": hub_link.linked(), "pending": hub_link.host_of(waiting["url"]) if waiting else ""}
    return web.json_response(data, headers={"Cache-Control": "no-store"})

  async def handle_hub_propose(self, request):
    if not self.params.get_bool("IsOffroad"):
      return web.json_response({"error": "Turn the car off first"}, status=409)
    try:
      line = (await request.json())["line"]
    except (ValueError, KeyError, TypeError):
      line = ""
    host = hub_link.propose(line)
    if host is None:
      return web.json_response({"error": "That is not a line from the installer. Copy all of it and paste it again."}, status=400)
    return web.json_response({"pending": host})

  async def handle_drives(self, request):
    drives = await asyncio.get_running_loop().run_in_executor(None, self._drive_report.load)
    return web.json_response({"metric": self.params.get_bool("IsMetric"), "drives": drives})

  async def handle_drive_ws(self, request):
    """Sends the readouts (text) then the picture (binary, may be empty), and waits for {"ok": 1} or {"cam": "road"|"wide"}."""
    origin = request.headers.get("Origin")
    if origin and origin.split("://", 1)[-1] != request.host:
      raise web.HTTPForbidden(text="only PitStop's own page may open this")
    if self._drive_viewers >= MAX_VIEWERS:
      raise web.HTTPServiceUnavailable(text="the Tesla view is open too many times")
    ws = web.WebSocketResponse(heartbeat=5, max_msg_size=1024)
    self._drive_viewers += 1
    try:
      await ws.prepare(request)
      if self._drive_feed is None:
        self._drive_feed = make_feed(self.params)
        self._drive_pool = ThreadPoolExecutor(1, "drive_view", initializer=DriveFeed.lower_priority)
      loop, cam, waiting = asyncio.get_running_loop(), "road", 0
      while not ws.closed:
        start = time.monotonic()
        text, jpg = await loop.run_in_executor(self._drive_pool, self._drive_feed.take, cam)
        await ws.send_str(text)
        await ws.send_bytes(jpg)
        waiting += 1
        left = (self._drive_feed.period if jpg else .5) - (time.monotonic() - start)
        while waiting:  # answers that are already here, and, with enough pictures on their way, the next one
          try:
            msg = await ws.receive(timeout=None if waiting >= IN_FLIGHT else 1e-3)
          except TimeoutError:
            break
          if msg.type != WSMsgType.TEXT:
            return ws
          try:
            want = json.loads(msg.data).get("cam")
          except (ValueError, AttributeError):
            return ws
          cam = want if want in ("road", "wide") else cam
          waiting -= 1
        await asyncio.sleep(max(0., min(left, (self._drive_feed.period if jpg else .5) - (time.monotonic() - start))))
    except ConnectionError:
      pass  # the page was closed
    finally:
      self._drive_viewers -= 1
    return ws
