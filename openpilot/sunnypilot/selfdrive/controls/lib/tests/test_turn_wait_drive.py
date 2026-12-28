"""A stop with the blinker on, driven through the real planner and speed controller: the model stops the car, then wants to go again."""
from types import SimpleNamespace

from openpilot.common.params import Params
from openpilot.common.realtime import DT_CTRL, DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.controls.lib.longcontrol import LongControl
from openpilot.selfdrive.test.longitudinal_maneuvers.plant import Plant
from openpilot.sunnypilot.selfdrive.selfdrived.events import EVENTS_SP, ET
from openpilot.cereal import custom

WAITING = custom.OnroadEventSP.EventName.turnWaiting
GREEN = 14.  # s, from here on the model wants to go


def drive(tap_at=None, blinker=True, blinker_off_at=None, switch="TurnSlowdown", seconds=30., creep=False):
  """[(t, m/s, waiting)] each frame. creep: the model rolls on a little while it is still red."""
  for key in ("TurnSlowdown", "NavTurnDesire"):
    Params().put_bool(key, key == switch, block=True)
  plant = Plant(speed=9.)
  plant.planner.openpilot_longitudinal = True
  CP = SimpleNamespace(longitudinalTuning=SimpleNamespace(kiBP=[0.], kiV=[0.]), stopAccel=-2.)
  control = LongControl(CP, SimpleNamespace(enableGasInterceptor=False))
  v, a = 9., 0.
  out = []
  for i in range(round(seconds / DT_MDL)):
    t = i * DT_MDL
    gas = tap_at is not None and tap_at <= t < tap_at + .5
    on = blinker and (blinker_off_at is None or t < blinker_off_at)
    want = 1. if t >= GREEN else .4 if creep and 9. < t < 10. else -1.5
    plant.speed, plant.acceleration = v, a
    plant.step(v_cruise=9., right_blinker=on, gas=gas, model_accel=want)
    for _ in range(round(DT_MDL / DT_CTRL)):
      cs = SimpleNamespace(vEgo=v, aEgo=a, brakePressed=False, cruiseState=SimpleNamespace(standstill=False))
      a = 1. if gas else control.update(True, cs, plant.planner.output_a_target, plant.planner.output_should_stop, (-3.5, 2.))
      v = max(v + a * DT_CTRL, 0.)
      a = a if v > 0. else 0.
    out.append((t, v, WAITING in plant.planner.events_sp.names))
  return out


def speed_at(run, t):
  return run[round(t / DT_MDL)][1]


class TestTurnWaitDrive(OpenpilotTestCase):
  def test_stays_stopped_when_the_model_wants_to_go(self):
    for switch in ("TurnSlowdown", "NavTurnDesire"):
      run = drive(switch=switch)
      assert speed_at(run, 8.) == 0.
      assert max(v for t, v, _ in run if t > 8.) == 0. and all(w for t, _, w in run if t > 8.), switch

  def test_without_the_rule_it_drives_off(self):
    for kwargs in ({"switch": None}, {"blinker": False}):  # what the car does today, and straight on at a light
      run = drive(**kwargs)
      assert speed_at(run, 8.) == 0. and speed_at(run, 20.) > 3. and not any(w for *_, w in run), kwargs

  def test_a_tap_lets_it_go(self):
    run = drive(tap_at=18.)
    assert speed_at(run, 17.9) == 0. and speed_at(run, 24.) > 3.
    assert not any(w for t, _, w in run if t > 18.1)

  def test_the_model_creeping_at_red_does_not_move_it(self):
    assert max(v for t, v, _ in drive(creep=True) if t > 8.) == 0.

  def test_blinker_off_gives_the_car_back_to_the_model(self):
    run = drive(blinker_off_at=20.)
    assert speed_at(run, 19.9) == 0. and speed_at(run, 26.) > 3.

  def test_the_alert_exists(self):
    assert ET.WARNING in EVENTS_SP[WAITING]
