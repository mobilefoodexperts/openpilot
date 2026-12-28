from types import SimpleNamespace

from opendbc.car.structs import car
from openpilot.sunnypilot.selfdrive.controls.controlsd_ext import ControlsExt

Gear = car.CarState.GearShifter


class SM(dict):
  def __init__(self, gear, v, wanted, alive):
    super().__init__(carState=SimpleNamespace(gearShifter=gear, vEgoRaw=v), longitudinalPlanSP=SimpleNamespace(turnSignal=wanted))
    self.alive = self.valid = {"longitudinalPlanSP": alive}


def request(gear=Gear.drive, v=5., wanted=0, alive=True, steering=True, test=0):
  controls = ControlsExt.__new__(ControlsExt)
  controls.turn_signal_frame, controls.lat_active = 0, steering
  controls.params = SimpleNamespace(get=lambda key: test or None)
  return controls.get_turn_signal(SM(gear, v, wanted, alive))


class TestTurnSignalRequest:
  def test_driving(self):
    assert request(wanted=2) == 2
    assert request(wanted=2, steering=False) == 0
    assert request(wanted=2, alive=False) == 0
    assert request(wanted=0, test=1) == 0  # the test is for Park only
    assert request(gear=Gear.reverse, test=1) == 0

  def test_parked(self):
    assert request(Gear.park, 0., test=1) == 11
    assert request(Gear.park, 0., test=2) == 12
    assert request(Gear.park, 0., wanted=2) == 0
    assert request(Gear.park, 1., test=2) == 0
