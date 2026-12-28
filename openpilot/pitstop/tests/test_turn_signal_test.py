from types import SimpleNamespace

from opendbc.car.structs import car
from openpilot.pitstop.turn_signal_test import REQUEST, TurnSignalTestMixin

Gear = car.CarState.GearShifter


class Params(dict):
  def put(self, key, value, block=False):
    self[key] = value

  def remove(self, key):
    self.pop(key, None)


class Car:
  """Blinks a second after it is asked to, when it listens."""
  def __init__(self, params, listens=True, stops=True, gear=Gear.park, alive=True):
    self.params, self.listens, self.stops, self.t, self.since = params, listens, stops, 0., None
    self.state = SimpleNamespace(leftBlinker=False, rightBlinker=False, vEgoRaw=0., gearShifter=gear)
    self.alive = {"carState": alive}
    self.asked = []

  def update(self, _):
    side = self.params.get(REQUEST)
    if side:
      self.asked.append(side)
      self.since = self.since if self.since is not None else self.t
    if self.listens and side and self.t - self.since > 1.:
      self.state.leftBlinker, self.state.rightBlinker = side == 1, side == 2
    elif not side and self.stops:
      self.state.leftBlinker = self.state.rightBlinker = False

  def __getitem__(self, _):
    return self.state

  def sleep(self, seconds):
    self.t += seconds


def run(side="right", **kwargs):
  server = TurnSignalTestMixin.__new__(TurnSignalTestMixin)
  server.params = Params()
  fake = Car(server.params, **kwargs)
  result = server.turn_signal_test(side, fake, fake.sleep, lambda: fake.t)
  assert REQUEST not in server.params
  return result, fake


class TestTurnSignalTest:
  def test_works(self):
    for side, number in (("left", 1), ("right", 2)):
      result, fake = run(side)
      assert result["ok"] and side in result["message"]
      assert set(fake.asked) == {number}

  def test_car_that_does_not_say_it(self):
    result, fake = run(listens=False)
    assert result["ok"] is None and "Did the right arrow" in result["message"]
    assert 7.5 < fake.t < 9. and set(fake.asked) == {2}

  def test_does_not_stop(self):
    result, _ = run(stops=False)
    assert not result["ok"] and "did not stop" in result["message"]

  def test_only_in_park_with_the_car_on(self):
    for kwargs in ({"gear": Gear.drive}, {"alive": False}):
      result, fake = run(**kwargs)
      assert not result["ok"] and fake.asked == []
