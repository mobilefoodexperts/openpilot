"""
Runs the corner memory in the car, watching only: it reads the camera, the car's own way and GPS, and writes lessons and notes on this device.
It publishes nothing, so nothing in the car can depend on it. It has the lowest priority and stays on the small cores.
"""
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # before numpy: one core at most
import threading
import time

import numpy as np

import openpilot.cereal.messaging as messaging
from openpilot.cereal.visionipc import VisionStreamType
from openpilot.common.realtime import drop_realtime, set_core_affinity
from openpilot.common.swaglog import cloudlog
from openpilot.common.transformations.camera import DEVICE_CAMERAS, view_frame_from_device_frame
from openpilot.common.transformations.orientation import rot_from_euler
from openpilot.pitstop.corner_memory import eyes
from openpilot.pitstop.corner_memory.memory import CornerMemory, note_to

FOLDER = "/data/corner_memory"  # outside the software, so an update keeps it. Never uploaded: it knows where the car was
LONGEST = 0.5  # s between two car messages; after a longer gap the way is not known
GPS_POOR = 10.  # m


class Rays:
  """Points in the small picture -> where they are seen from the car: ahead, right, down"""
  def __init__(self):
    self.back = None

  def set(self, camera, rpy) -> None:
    small = np.diag([camera.width / eyes.WIDTH, camera.height / eyes.HEIGHT, 1.])
    small[0, 2], small[1, 2] = small[0, 0] / 2 - .5, small[1, 1] / 2 - .5  # middles of pixels
    turn = view_frame_from_device_frame @ rot_from_euler(np.array(rpy, float))
    self.back = turn.T @ camera.intrinsics_inv @ small

  def __call__(self, points: np.ndarray) -> np.ndarray:
    r = (self.back @ np.c_[points, np.ones(len(points))].T).T
    return r / np.linalg.norm(r, axis=1, keepdims=True)


class Way(threading.Thread):
  """The car's own way, kept up while a picture is worked on"""
  def __init__(self, memory: CornerMemory):
    super().__init__(daemon=True)
    self.memory, self.v, self.broken = memory, 0., False

  def run(self) -> None:
    sm = messaging.SubMaster(["carState", "controlsState", "carControl", "gpsLocation", "gpsLocationExternal"], poll="controlsState")
    last = 0
    while True:
      sm.update(200)
      if sm.updated["controlsState"] and sm.seen["carState"]:
        now = sm.logMonoTime["controlsState"]
        dt, last = (now - last) * 1e-9 if last else 0., now
        fresh = sm.alive["carControl"] and sm.valid["carControl"] and sm.alive["carState"]
        self.step(sm["carState"].vEgo, sm["controlsState"].curvature, dt, fresh and not sm["carControl"].latActive, now * 1e-9)
      for source in ("gpsLocationExternal", "gpsLocation"):
        if sm.updated[source] and sm.valid[source] and sm[source].hasFix:
          g = sm[source]
          if g.speed > 2. and 0. < (g.horizontalAccuracy or g.verticalAccuracy) < GPS_POOR:
            self.memory.position(g.latitude, g.longitude, g.bearingDeg)
          break

  def step(self, v: float, curvature: float, dt: float, by_hand: bool, t: float = 0.) -> None:
    moving, self.v = max(v, self.v) > .5, v
    if dt > LONGEST and moving:
      self.broken = True
    elif dt > 0.:
      self.memory.drive(v, curvature, dt, by_hand, t)


def grey(buf) -> np.ndarray:
  """A copy: the camera uses its own memory again soon"""
  return np.array(np.asarray(buf.data, dtype=np.uint8)[:buf.uv_offset].reshape(-1, buf.stride)[:buf.height, :buf.width])


def main() -> None:
  from msgq.visionipc import VisionIpcClient
  drop_realtime()
  os.nice(19)
  set_core_affinity([0, 1, 2, 3])
  rays = Rays()
  os.makedirs(FOLDER, exist_ok=True)
  note = note_to(os.path.join(FOLDER, "notes.jsonl"))
  memory = CornerMemory(FOLDER, rays, note)
  note({"kind": "drive", "at": int(time.time()), "lessons": len(memory.lessons)})
  way = Way(memory)
  way.start()
  sm = messaging.SubMaster(["extrinsicsCalibration", "deviceState", "narrowRoadCameraState"])
  client = None
  spent: list[float] = []
  retry_at = 0.
  while way.is_alive():
    sm.update(0)
    if way.broken:
      way.broken = False  # first, so that another gap during the reset is not lost
      memory.reset()
    try:
      memory.settle()
      calibration = sm["extrinsicsCalibration"]
      ready = str(calibration.calStatus) == "calibrated" and len(calibration.rpyCalib) == 3
      if ready and memory.wants_picture(way.v) and time.monotonic() > retry_at:
        if client is None:
          client = VisionIpcClient("camerad", VisionStreamType.VISION_STREAM_NARROW_ROAD, True)
        camera = DEVICE_CAMERAS.get((str(sm["deviceState"].deviceType), str(sm["narrowRoadCameraState"].sensor)))
        if camera is not None and (client.is_connected() or client.connect(False)):
          buf = client.recv(100)
          at = memory.where(client.timestamp_sof * 1e-9) if buf is not None else None
          if buf is None:
            client = None
          elif at is not None and (buf.width, buf.height) == camera.narrow_road.size:
            start = time.monotonic()
            small = eyes.shrink(grey(buf))
            rays.set(camera.narrow_road, calibration.rpyCalib)
            memory.picture(small, at)
            spent.append(time.monotonic() - start)
            if len(spent) == 100:
              note({"kind": "speed", "middle": round(float(np.median(spent)), 3), "longest": round(max(spent), 2)})
              spent = []
    except Exception:  # it only watches: try again later
      cloudlog.exception("corner_memory.failed")
      retry_at = time.monotonic() + 60.
      memory.reset()
    time.sleep(.05)


if __name__ == "__main__":
  main()
