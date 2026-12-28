from types import SimpleNamespace

from openpilot.cereal import custom
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
from openpilot.sunnypilot.selfdrive.controls.lib.stop_hold import StopHold
from openpilot.sunnypilot.selfdrive.controls.lib.tests.test_blinker_turns import RIGHT_ROUTE, helper
from openpilot.sunnypilot.selfdrive.controls.lib.turn_wait import GasFromStop, TurnWait
from openpilot.sunnypilot.selfdrive.selfdrived.events import EVENTS_SP


def wait(slowdown=True, route=False):
  Params().put_bool("TurnSlowdown", slowdown, block=True)
  Params().put_bool("NavTurnDesire", route, block=True)
  return TurnWait()


class TestTurnWait(OpenpilotTestCase):
  def test_waits_for_the_gas_after_a_stop(self):
    for left in (True, False):
      w = wait()
      assert not w.update(left, not left, 5., False, True)
      assert all(w.update(left, not left, 0., False, True) for _ in range(2000))  # however long the light is red
      assert not w.update(left, not left, 0., True, True)
      assert not any(w.update(left, not left, .1 * i, False, True) for i in range(60))  # a tap is enough

  def test_the_model_creeping_does_not_end_it(self):
    w = wait()
    w.update(False, True, 0., False, True)
    assert all(w.update(False, True, v, False, True) for v in (.2, .5, .9, 1.5))

  def test_every_stop_needs_its_own_tap(self):
    w = wait()
    w.update(False, True, 0., False, True)
    w.update(False, True, 0., True, True)
    assert not w.update(False, True, 1.5, False, True)  # a car length on in the queue
    assert w.update(False, True, 0., False, True)

  def test_only_for_a_signaled_turn_with_the_switch_on(self):
    assert not wait().update(False, False, 0., False, True)  # straight on
    assert not wait().update(True, True, 0., False, True)  # hazard lights
    assert not wait().update(False, True, 0., False, False)  # the driver has the speed
    assert not wait(slowdown=False).update(False, True, 0., False, True)
    assert wait(slowdown=False, route=True).update(False, True, 0., False, True)

  def test_the_blinker_off_ends_it(self):
    w = wait()
    w.update(False, True, 0., False, True)
    assert not w.update(False, False, 0., False, True)

  def test_the_planner_holds_the_stop(self):
    planner = object.__new__(LongitudinalPlanner)
    planner.stop_hold, planner.turn_wait = StopHold(), SimpleNamespace(waiting=True)
    planner.output_should_stop = False
    assert planner.output_should_stop
    planner.turn_wait.waiting = False
    assert not planner.output_should_stop

  def test_says_so(self):
    assert custom.OnroadEventSP.EventName.turnWaiting in EVENTS_SP


class TestGasFromAStop(OpenpilotTestCase):
  def test_getting_going_is_not_a_no(self):
    g = GasFromStop()
    assert g.update(5., True)
    assert not g.update(0., True) and not g.update(5., True)
    assert g.update(8., True) and g.update(5., True)

  def drive(self, dh, nav, press):
    limits = []
    for i in range(round(6. / DT_MDL)):
      t = i * DT_MDL
      v = 0. if t < 3. else min((t - 3.) * 2., 6.)
      gas = press and 3. <= t < 4.
      cs = SimpleNamespace(vEgo=v, standstill=v < .01, steeringAngleDeg=0., leftBlinker=False, rightBlinker=True, leftBlindspot=False,
                           rightBlindspot=False, steeringPressed=False, steeringTorque=0., brakePressed=False, gasPressed=gas,
                           cruiseState=SimpleNamespace(enabled=True, speed=18.))
      dh.update(cs, True, 1., nav=nav)
      limits.append(dh.turn_speed_limit[0])
    return limits

  def test_the_corner_is_still_taken_slowly_after_the_tap(self):
    for kwargs, nav in (({"slowdown": True}, None), ({"route_turns": True}, RIGHT_ROUTE)):
      assert 0. < self.drive(helper(**kwargs), nav, press=True)[-1] <= 7., kwargs
