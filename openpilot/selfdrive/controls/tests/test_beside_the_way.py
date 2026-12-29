import math
from types import SimpleNamespace

from openpilot.cereal import log
from openpilot.selfdrive.controls.radard import KalmanParams, RadarD, Track, get_lead

CP = SimpleNamespace(brand="tesla", flags=0, wheelbase=2.96)
NO_CAMERA = SimpleNamespace(x=[30.], xStd=[5.], y=[0.], yStd=[1.], v=[0.], vStd=[1.], a=[0.])

NOTHING = {'prob': 0., 'x': [0.], 'y': [0.], 'v': [0.], 'a': [0.], 'xStd': [1.], 'yStd': [1.], 'vStd': [1.]}


def sees(d, y, wheel, v_lead=0., v_ego=3.):
  """What the car stops for. d, y: where the radar sees something, m. wheel: degrees, positive to the left"""
  track = Track(1, v_lead, KalmanParams(.05))
  track.update(d, y, v_lead - v_ego, v_lead)
  curvature = math.tan(math.radians(wheel / 15.5)) / CP.wheelbase
  return get_lead(v_ego, True, {1: track}, NO_CAMERA, v_ego, 0., CP, SimpleNamespace(flags=0), curvature=curvature)['present']


def test_parked_across_the_street_in_a_corner():
  # from our drives: 24 m and 12 m ahead in left turns, 9 m and 12 m in right turns
  for d, y, wheel in ((24.4, .8, 84), (12.4, 0., 237), (9.6, -.9, -262), (11.8, .6, -234)):
    assert not sees(d, y, wheel)


def test_everything_straight_ahead_counts():
  for d in (1., 5., 12., 24.):
    for y in (-.9, 0., .9):
      assert sees(d, y, 0) and sees(d, y, 10) and sees(d, y, -10)


def test_close_in_front_counts_with_any_wheel():
  for wheel in (-450, -250, 250, 450):
    for y in (-.9, 0., .9):
      for d in (1., 2.5, 3.9):
        assert sees(d, y, wheel)


def test_both_sides_the_same():
  for d in (5., 9., 15., 24.):
    for y in (-.9, 0., .9):
      for wheel in (30, 90, 200, 400):
        assert sees(d, y, wheel) == sees(d, -y, -wheel)


def test_what_the_camera_sees_counts():
  camera = SimpleNamespace(x=[13.5], xStd=[1.], y=[0.], yStd=[1.], v=[0.], vStd=[1.], a=[0.])
  track = Track(1, 0., KalmanParams(.05))
  track.update(12., 0., -3., 0.)
  assert get_lead(3., True, {1: track}, camera, 3., .9, CP, SimpleNamespace(flags=0), curvature=.1)['present']


def radard(brand="tesla", alive=True, wheel=237., wheelbase=2.96, ratio=15.5):
  """One step of the real RadarD with something 12 m ahead"""
  rd = RadarD(SimpleNamespace(brand=brand, flags=0, wheelbase=wheelbase, steerRatio=ratio), SimpleNamespace(flags=0))

  class SM(dict):
    seen = {'modelV2': True}
    recv_frame = {'carState': 1}
    logMonoTime = {'modelV2': 1}

    def all_checks(self):
      return True
  sm = SM(carState=SimpleNamespace(vEgo=3., steeringAngleDeg=wheel), modelV2=log.ModelDataV2.new_message(leadsV3=[NOTHING, NOTHING]))
  sm.alive = {'carState': alive}
  rd.update(sm, SimpleNamespace(points=[SimpleNamespace(trackId=1, dRel=12., yRel=0., vRel=-3.)], errors={}))
  return rd.radar_state.leadOne.present


def test_only_with_a_fresh_wheel_and_a_tesla():
  assert not radard()
  assert radard(wheel=0.)
  assert radard(alive=False)
  assert radard(brand="hyundai")
  assert radard(ratio=0.) and radard(wheelbase=0.)


def test_what_moves_counts():
  assert sees(12., 0., 237, v_lead=2.) and sees(12., 0., 237, v_lead=-2.)
  assert sees(12., 0., 237, v_lead=1.) and sees(12., 0., 237, v_lead=-1.)


def test_back_as_soon_as_the_wheel_is():
  assert not sees(12., 0., 237)
  assert sees(12., 0., 40)
