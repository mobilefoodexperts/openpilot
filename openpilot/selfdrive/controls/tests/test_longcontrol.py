from openpilot.common.test import OpenpilotTestCase
from opendbc.car.structs import car
from openpilot.cereal import custom
from openpilot.selfdrive.controls.lib.longcontrol import LongControl, LongCtrlState, long_control_state_trans


class TestLongControlStateTransition(OpenpilotTestCase):

  def test_stay_stopped(self):
    CP_SP = custom.CarParamsSP.new_message()
    active = True
    current_state = LongCtrlState.stopping
    next_state = long_control_state_trans(CP_SP, active, current_state,
                             should_stop=True, brake_pressed=False, cruise_standstill=False)
    assert next_state == LongCtrlState.stopping
    next_state = long_control_state_trans(CP_SP, active, current_state,
                             should_stop=False, brake_pressed=True, cruise_standstill=False)
    assert next_state == LongCtrlState.stopping
    next_state = long_control_state_trans(CP_SP, active, current_state,
                             should_stop=False, brake_pressed=False, cruise_standstill=True)
    assert next_state == LongCtrlState.stopping
    next_state = long_control_state_trans(CP_SP, active, current_state,
                             should_stop=False, brake_pressed=False, cruise_standstill=False)
    assert next_state == LongCtrlState.pid
    active = False
    next_state = long_control_state_trans(CP_SP, active, current_state,
                             should_stop=False, brake_pressed=False, cruise_standstill=False)
    assert next_state == LongCtrlState.off

  def test_engage(self):
    CP_SP = custom.CarParamsSP.new_message()
    active = True
    current_state = LongCtrlState.off
    next_state = long_control_state_trans(CP_SP, active, current_state,
                             should_stop=True, brake_pressed=False, cruise_standstill=False)
    assert next_state == LongCtrlState.stopping
    next_state = long_control_state_trans(CP_SP, active, current_state,
                             should_stop=False, brake_pressed=True, cruise_standstill=False)
    assert next_state == LongCtrlState.stopping
    next_state = long_control_state_trans(CP_SP, active, current_state,
                             should_stop=False, brake_pressed=False, cruise_standstill=True)
    assert next_state == LongCtrlState.stopping
    next_state = long_control_state_trans(CP_SP, active, current_state,
                             should_stop=False, brake_pressed=False, cruise_standstill=False)
    assert next_state == LongCtrlState.pid


class TestCrawlGuard(OpenpilotTestCase):
  @staticmethod
  def _run(v, a_target, built_up):
    CP = car.CarParams.new_message(stopAccel=-2.)
    CP.longitudinalTuning.kiBP, CP.longitudinalTuning.kiV = [0.], [0.5]
    loc = LongControl(CP, custom.CarParamsSP.new_message())
    CS = car.CarState.new_message(vEgo=v, aEgo=0.)
    loc.update(True, CS, a_target, False, (-3.5, 2.))
    loc.pid.i = built_up
    return loc.update(True, CS, a_target, False, (-3.5, 2.))

  def test_braking_plan_never_becomes_throttle_at_a_crawl(self):
    assert self._run(0.4, -0.13, 0.3) <= -0.13

  def test_only_at_a_crawl_and_only_when_braking(self):
    assert self._run(5., -0.13, 0.3) > 0.
    assert self._run(0.4, 0.3, 0.3) > 0.3
