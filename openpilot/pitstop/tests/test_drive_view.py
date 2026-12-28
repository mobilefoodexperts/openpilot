import asyncio
import io
import json
import unittest
from types import SimpleNamespace
from typing import Any, cast
from unittest import mock

import numpy as np
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from openpilot.cereal import log
from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.pitstop import drive_view
from openpilot.pitstop.tests.test_cameras import nv12

CAM = DEVICE_CAMERAS[("mici", "os04c10")].narrow_road


def reader(service, build=lambda m: None):
  ev = log.Event.new_message()
  build(ev.init(service))
  return getattr(ev.as_reader(), service)


def straight_model():
  def build(m):
    x = [float(i * 4) for i in range(33)]
    m.position.x, m.position.y, m.position.z = x, [0.] * 33, [0.] * 33
    for line, y in zip(m.init("laneLines", 4), (-5.4, -1.8, 1.8, 5.4), strict=True):
      line.x, line.y, line.z = x, [y] * 33, [1.2] * 33
    m.laneLineProbs = [.1, .9, .9, .1]
    m.init("roadEdges", 2)
    m.roadEdgeStds = [.5, 2.]
  return reader("modelV2", build)


class FakeSM(dict):
  def __init__(self, **msgs):
    super().__init__({s: reader(s, (lambda m: None)) if s != "onroadEvents" else [] for s in drive_view.SERVICES} | msgs)
    self.alive = {s: s in msgs for s in drive_view.SERVICES}
    self.valid = dict(self.alive)

  def update(self, timeout):
    pass


def car(m):
  m.vEgo, m.vEgoCluster, m.vCruiseCluster, m.gearShifter = 20., 20.1, 80., "drive"
  m.cruiseState.enabled = True


def calib(m):
  m.calStatus, m.rpyCalib, m.height = "calibrated", [0., 0., 0.], [1.2]


def device(m):
  m.deviceType = "mici"


def sensor(m):
  m.sensor = "os04c10"


def lead(m):
  m.leadOne.present, m.leadOne.dRel, m.leadOne.vRel = True, 30., -2.


def feed(**extra):
  f = drive_view.DriveFeed(SimpleNamespace(get_bool=lambda k: False))
  f.sm = FakeSM(carState=reader("carState", car), modelV2=straight_model(), extrinsicsCalibration=reader("extrinsicsCalibration", calib),
                deviceState=reader("deviceState", device), narrowRoadCameraState=reader("narrowRoadCameraState", sensor),
                radarState=reader("radarState", lead), **extra)
  f.grabbers = cast(Any, {n: SimpleNamespace(jpeg=lambda step: b"jpg") for n in ("road", "wide")})
  return f


class TestPicture(unittest.TestCase):
  def test_jpeg_size_and_colour(self):
    img = Image.open(io.BytesIO(drive_view.frame_to_jpeg(nv12(1344, 760, 1408, 76, 85, 255)))).convert("RGB")
    self.assertEqual((672, 380), img.size)
    r, g, b = cast(Any, img.getpixel((300, 200)))
    self.assertTrue(r > 200 and g < 60 and b < 60)


class TestOverlay(unittest.TestCase):
  def test_matches_the_commas_own_drawing(self):
    # the comma's screen: intrinsics @ view_frame_from_device_frame @ rot_from_euler(rpyCalib)
    try:
      from openpilot.common.transformations.camera import view_frame_from_device_frame
      from openpilot.common.transformations.orientation import rot_from_euler
      rpy = [.01, -.03, .02]
      want = CAM.intrinsics @ view_frame_from_device_frame @ rot_from_euler(rpy) @ np.array([20., 1., 1.2])
    except (ImportError, AttributeError) as e:
      self.skipTest(str(e))
    x, y = drive_view.project(drive_view.image_from_road(CAM, rpy), [20.], [1.], [1.2])[0]
    self.assertAlmostEqual(want[0] / want[2] / CAM.width, x, 3)
    self.assertAlmostEqual(want[1] / want[2] / CAM.height, y, 3)

  def test_straight_road(self):
    m = drive_view.image_from_road(CAM, [0., 0., 0.])
    out = drive_view.overlay(m, straight_model(), 1.2, 30., 0.)
    left, right = (np.array(p) for p in out["path"])
    np.testing.assert_allclose(left[:, 0] + right[:, 0], 1., atol=1e-3)  # centred
    self.assertTrue(np.all(np.diff(left[:, 1]) < 0) and left[-1][1] > .5)  # runs up towards the horizon, never above it
    self.assertAlmostEqual(.5, out["lead"][0], 3)
    self.assertLess(out["lanes"][1][1][3][0], .5)  # the left line is on the left
    self.assertGreater(out["lanes"][2][1][3][0], .5)

  def test_pitch_moves_the_horizon(self):
    far = ([1000.], [0.], [0.])
    up = drive_view.project(drive_view.image_from_road(CAM, [0., .05, 0.]), *far)[0][1]
    down = drive_view.project(drive_view.image_from_road(CAM, [0., -.05, 0.]), *far)[0][1]
    self.assertLess(up, .5)
    self.assertGreater(down, .5)

  def test_nothing_behind_the_camera_or_broken(self):
    m = drive_view.image_from_road(CAM, [0., 0., 0.])
    self.assertEqual([], drive_view.project(m, [-5., 0., float("nan")], [0., 0., 0.], [1., 1., 1.]))


class TestFeed(unittest.TestCase):
  def test_readouts(self):
    text, jpg = feed().take("road")
    d = json.loads(text)
    self.assertEqual((b"jpg", 20.1, 80.0, [30.0, -2.0], "drive"), (jpg, d["v"], d["set"], d["lead"], d["gear"]))
    self.assertEqual(None, d["limit"])
    self.assertIn("draw", d)

  def test_turn_guide(self):
    def turn(speed_limit=0., route="left", **fields):
      def model(m):
        m.navTurnSpeed = speed_limit
        for k, v in fields.items():
          setattr(m, k, v)

      def nav(m):
        m.maneuverModifier, m.maneuverDistance, m.maneuverPrimaryText = route, 90., "Main St"
      d = json.loads(feed(modelDataV2SP=reader("modelDataV2SP", model), **({"navInstruction": reader("navInstruction", nav)} if route else {})).take("road")[0])
      return d["turn"]

    self.assertEqual(None, turn())
    self.assertEqual(["signal", "left"], turn(navTurnCue="turnLeft", speed_limit=15.))
    self.assertEqual(["slowing", "left"], turn(speed_limit=15.))
    self.assertEqual(None, turn(speed_limit=40.))  # the car is far below it
    self.assertEqual(["turning", "right"], turn(laneTurnDirection="turnRight", speed_limit=7., route="right"))
    self.assertEqual(["turning", "right"], turn(laneTurnDirection="turnRight", route=None))  # with no route, only the blinker
    self.assertEqual(["late", "left"], turn(navTurnTooLate=True))
    self.assertEqual(None, turn(route="straight", speed_limit=10.))

  def test_details(self):
    f = feed(driverMonitoringState=reader("driverMonitoringState", lambda m: setattr(m.visionPolicyState, "awarenessPercent", 90)))
    more = json.loads(f.take("road")[0])["more"]
    self.assertEqual(([None, 0.0], 1.5, [90, False]), (more["steer"], more["gap"], more["driver"]))  # not steering: nothing wanted
    self.assertAlmostEqual(.9, more["lanes"][0], 2)

  @staticmethod
  def events(*names):
    ev = log.Event.new_message()
    for e, (name, no_entry) in zip(ev.init("onroadEvents", len(names)), names, strict=True):
      e.name, e.noEntry = name, no_entry
    return ev.as_reader().onroadEvents

  def state(self, cruise=False, steering=False, wanted=False, events=(), dead=(), started=True, refused=False):
    def sp(m):
      m.mads.available, m.mads.active, m.mads.enabled = True, steering, steering or wanted

    def dev(m):
      m.deviceType, m.started = "mici", started
    f = feed(onroadEvents=self.events(*events), selfdriveState=reader("selfdriveState", lambda m: setattr(m, "enabled", cruise)),
             selfdriveStateSP=reader("selfdriveStateSP", sp), carControl=reader("carControl", lambda m: setattr(m, "latActive", steering and not refused)))
    f.sm["deviceState"] = reader("deviceState", dev)
    for service in dead:
      f.sm.alive[service] = False
    return drive_view.driving_state(f.sm)

  def test_who_is_driving(self):
    self.assertEqual(("both", "Cruise and steering on"), self.state(cruise=True, steering=True))
    self.assertEqual(("cruise", "Cruise only: you steer"), self.state(cruise=True))
    self.assertEqual("steering", self.state(steering=True)[0])
    self.assertEqual(("off", "Steering paused: you steer"), self.state(wanted=True))
    self.assertEqual(("off", "Ready"), self.state())
    # the power steering refuses for a moment
    self.assertEqual(("cruise", "Steering paused: you steer"), self.state(cruise=True, steering=True, refused=True))
    self.assertEqual(("off", "Steering paused: you steer"), self.state(steering=True, refused=True))
    self.assertEqual("cruise", self.state(cruise=True, steering=True, dead=("carControl",))[0])

  def test_never_driving_or_ready_on_old_information(self):
    for service in ("selfdriveState", "onroadEvents"):
      self.assertEqual(("off", "Starting up"), self.state(cruise=True, steering=True, dead=(service,)))
    self.assertEqual(("off", "Waiting for the car"), self.state(cruise=True, dead=("carState",)))
    self.assertEqual(("off", "The car is off"), self.state(dead=("carState",), started=False))

  def test_says_why_it_will_not_start(self):
    # what the driver can fix comes first
    self.assertEqual("Can't start: Seat belt is off", self.state(events=(("calibrationIncomplete", True), ("seatbeltNotLatched", True)))[1])
    self.assertEqual("Can't start: the comma is not ready (posenetInvalid)", self.state(events=(("posenetInvalid", True),))[1])
    self.assertEqual("Ready", self.state(events=(("seatbeltNotLatched", False),))[1])
    self.assertEqual("both", self.state(cruise=True, steering=True, events=(("doorOpen", True),))[0])

  def test_both_cameras_share_the_quarter(self):
    f = feed()
    f.cost = .02
    f.take("road")
    f.cost = .02
    one = f.period
    f.take("wide")
    f.cost = .02
    self.assertAlmostEqual(2 * one, f.period)

  def test_reasons_are_real_events(self):
    self.assertLessEqual(set(drive_view.BLOCKED), set(log.OnroadEvent.EventName.schema.enumerants))

  def test_no_drawing_without_calibration(self):
    f = feed()
    f.sm["extrinsicsCalibration"] = reader("extrinsicsCalibration")
    self.assertNotIn("draw", json.loads(f.take("road")[0]))

  def test_old_model_output_is_not_drawn(self):
    f = feed()
    f.sm.alive["modelV2"] = False
    self.assertNotIn("draw", json.loads(f.take("road")[0]))

  def test_picture_rests_when_the_comma_struggles(self):
    ev = log.Event.new_message()
    ev.init("onroadEvents", 1)[0].name = "selfdrivedLagging"
    f = feed(onroadEvents=ev.as_reader().onroadEvents)
    text, jpg = f.take("road")
    self.assertTrue(json.loads(text)["rest"])
    self.assertEqual(b"", jpg)
    f.sm["onroadEvents"], f.last = [], {}
    self.assertEqual(b"", f.take("road")[1])  # still resting after the event is gone

  def test_overload_events_exist(self):
    self.assertLessEqual(drive_view.OVERLOAD_EVENTS, set(log.OnroadEvent.EventName.schema.enumerants))

  def test_pages_share_a_picture(self):
    f, n = feed(), []
    f.grabbers = cast(Any, {"road": SimpleNamespace(jpeg=lambda step: n.append(1) or b"jpg")})
    f.take("road")
    f.take("road")
    self.assertEqual(1, len(n))


class TestSocket(unittest.TestCase):
  def run_ws(self, check):
    async def go():
      server = cast(Any, drive_view.DriveViewMixin())
      server.params = None
      app = web.Application()
      app.router.add_get("/drive", server.handle_drive_page)
      app.router.add_get("/tesla", server.handle_drive_page)
      app.router.add_get("/api/drive/ws", server.handle_drive_ws)
      async with TestClient(TestServer(app)) as client:
        await check(client, server)
    with mock.patch.object(drive_view, "make_feed", lambda params: feed()):
      asyncio.run(go())

  def test_rate_follows_the_cost(self):
    f = feed()
    self.assertEqual(.05, f.period)  # 20 a second when a picture is cheap
    f.cost = .03
    self.assertAlmostEqual(.12, f.period)  # 30 ms each: a quarter of a core is 8 a second
    f.cost = 1.
    self.assertEqual(drive_view.MAX_PERIOD, f.period)

  def test_waits_for_the_page_and_switches_camera(self):
    async def check(client, server):
      self.assertEqual(200, (await client.get("/drive")).status)
      self.assertEqual(200, (await client.get("/tesla")).status)
      async with client.ws_connect("/api/drive/ws") as ws:
        for _ in range(drive_view.IN_FLIGHT):
          self.assertEqual("road", json.loads(await ws.receive_str())["cam"])
          self.assertEqual(b"jpg", await ws.receive_bytes())
        with self.assertRaises(asyncio.TimeoutError):
          await ws.receive(timeout=.3)  # nothing more until the page answers
    self.run_ws(check)

  def test_camera_choice(self):
    async def check(client, server):
      async with client.ws_connect("/api/drive/ws") as ws:
        async def seen():
          cam = json.loads(await ws.receive_str())["cam"]
          await ws.receive_bytes()
          return cam
        for want, got in (("wide", "wide"), ("driver", "wide"), ("road", "road")):
          cams = [await seen()]
          for _ in range(4):  # pictures that were on their way still have the old camera
            await ws.send_json({"ok": 1, "cam": want})
            cams.append(await seen())
          self.assertEqual(got, cams[-1])
          self.assertNotIn("driver", cams)
          await ws.send_json({"ok": 1, "cam": want})
      await asyncio.sleep(.2)
      self.assertEqual(0, server._drive_viewers)
    self.run_ws(check)

  def test_other_websites_are_refused(self):
    async def check(client, server):
      self.assertEqual(403, (await client.get("/api/drive/ws", headers={"Origin": "https://example.com"})).status)
    self.run_ws(check)
