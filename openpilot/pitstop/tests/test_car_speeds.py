import json
import unittest

from openpilot.cereal import log
from openpilot.pitstop.subscribers import car_speeds


def car_state(**kw):
  ev = log.Event.new_message()
  cs = ev.init("carState")
  for k, v in kw.items():
    setattr(cs, k, v)
  return ev.as_reader().carState


class TestCarSpeeds(unittest.TestCase):
  def test_driving(self):
    out = car_speeds(car_state(vEgo=20., aEgo=.5, vCruise=80., vCruiseCluster=80.))
    self.assertEqual({"speed": 20., "aEgo": .5, "standstill": False}, out["ego"])
    self.assertAlmostEqual(80 / 3.6, out["cruise"]["setSpeed"])
    self.assertIsNone(out["wheels"])  # moving with all wheels at 0: the car doesn't report them
    json.dumps(out)

  def test_no_set_speed(self):
    for unset in (0., 255.):
      self.assertIsNone(car_speeds(car_state(vCruiseCluster=unset))["cruise"]["clusterSpeed"])

  def test_wheels(self):
    ws = {"fl": 1., "fr": 1., "rl": 1., "rr": 2.}
    self.assertEqual(ws, car_speeds(car_state(wheelSpeeds=ws))["wheels"])

  def test_car_off(self):
    self.assertIsNone(car_speeds(None)["ego"]["speed"])
