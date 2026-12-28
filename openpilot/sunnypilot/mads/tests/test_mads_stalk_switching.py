"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

from openpilot.cereal import log, custom
from opendbc.car import structs
from openpilot.common.params import Params
from openpilot.selfdrive.selfdrived.events import Events, ET
from openpilot.sunnypilot.selfdrive.selfdrived.events import EventsSP
from openpilot.sunnypilot.mads.helpers import MadsSteeringModeOnBrake
from openpilot.sunnypilot.mads.mads import JOIN_FRAMES, ROLLING, ModularAssistiveDrivingSystem, State
from openpilot.sunnypilot.selfdrive.car.car_specific import CarSpecificEventsSP
from opendbc.sunnypilot.car.tesla.values import TeslaFlagsSP
from openpilot.common.test import OpenpilotTestCase

EventName = log.OnroadEvent.EventName
EventNameSP = custom.OnroadEventSP.EventName
ButtonType = structs.CarState.ButtonEvent.Type


def make_car_state(*buttons):
  cs = structs.CarState()
  cs.cruiseState.available = True
  cs.buttonEvents = [structs.CarState.ButtonEvent(type=t, pressed=p) for t, p in buttons]
  return cs


def make_mads(mocker, stalk=True, unified=True):
  sd = mocker.MagicMock()
  sd.CP = structs.CarParams()
  sd.CP.brand = "tesla"
  sd.CP_SP = structs.CarParamsSP()
  sd.CP_SP.flags = TeslaFlagsSP.MADS_STALK.value if stalk else 0
  sd.params = mocker.MagicMock()
  sd.params.get_bool = mocker.MagicMock(side_effect=lambda k: {
    "Mads": True, "MadsMainCruiseAllowed": False,
    "DisengageOnAccelerator": True, "MadsUnifiedEngagementMode": unified,
  }.get(k, False))
  sd.params.get = mocker.MagicMock(return_value=MadsSteeringModeOnBrake.REMAIN_ACTIVE)
  sd.events = Events()
  sd.events_sp = EventsSP()
  sd.enabled = False
  sd.enabled_prev = False
  sd.CS_prev = make_car_state()

  mads = ModularAssistiveDrivingSystem(sd)
  mads.enabled_toggle = True
  return mads, sd


class TestStalkSwitching(OpenpilotTestCase):
  def test_only_with_the_stalk_flag(self, mocker):
    assert make_mads(mocker)[0].stalk_switching
    assert not make_mads(mocker, stalk=False)[0].stalk_switching

  def test_one_pull_starts_cruise_and_steering(self, mocker):
    # with Unified Engagement Mode off, the first pull is cruise only and a second one adds steering
    for stalk in (True, False):
      for unified in (True, False):
        mads, sd = make_mads(mocker, stalk, unified)
        sd.enabled = True
        sd.events.add(EventName.pcmEnable)
        mads.update_events(make_car_state())
        assert sd.events.has(EventName.pcmEnable) == unified
        assert not sd.events_sp.has(EventNameSP.lkasEnable)

  def test_cruise_only_while_the_power_steering_refuses(self, mocker):
    mads, sd = make_mads(mocker)
    sd.enabled = True
    sd.events.add(EventName.pcmEnable)
    cs = make_car_state()
    cs.steerFaultTemporary = True
    mads.update_events(cs)
    assert not sd.events.has(EventName.pcmEnable)

  def test_cruise_already_on_never_brings_steering_back(self, mocker):
    # steering ended by a firm wheel turn stays off until the driver asks for it
    mads, sd = make_mads(mocker)
    sd.enabled = sd.enabled_prev = True
    sd.events.add(EventName.pcmEnable)
    mads.update_events(make_car_state())
    assert not sd.events.has(EventName.pcmEnable)

  def test_steering_press_only_turns_steering_on(self, mocker):
    for cruise in (False, True):
      mads, sd = make_mads(mocker)
      sd.enabled = sd.enabled_prev = cruise
      mads.update_events(make_car_state((ButtonType.lkas, True)))
      assert sd.events_sp.has(EventNameSP.lkasEnable)

      # pressing again with steering on changes nothing
      mads, sd = make_mads(mocker)
      mads.enabled = True
      sd.enabled = sd.enabled_prev = cruise
      mads.update_events(make_car_state((ButtonType.lkas, True)))
      assert not sd.events_sp.has(EventNameSP.lkasEnable)
      assert not sd.events_sp.has(EventNameSP.lkasDisable)
      assert not sd.events_sp.has(EventNameSP.manualSteeringRequired)

  def test_push_turns_steering_off(self, mocker):
    for cruise in (False, True):
      mads, sd = make_mads(mocker)
      mads.enabled = True
      sd.enabled = sd.enabled_prev = cruise
      mads.update_events(make_car_state((ButtonType.cancel, True)))
      assert sd.events_sp.has(EventNameSP.lkasDisable)

      # the release, or a push with steering already off, adds nothing
      mads, sd = make_mads(mocker)
      sd.enabled_prev = True
      mads.update_events(make_car_state((ButtonType.cancel, False), (ButtonType.cancel, True)))
      assert not sd.events_sp.has(EventNameSP.lkasDisable)
      assert not sd.events_sp.has(EventNameSP.manualLongitudinalRequired)

  def test_old_toggle_without_the_flag(self, mocker):
    mads, sd = make_mads(mocker, stalk=False)
    mads.enabled = True
    mads.update_events(make_car_state((ButtonType.lkas, True)))
    assert sd.events_sp.has(EventNameSP.lkasDisable)


class TestSteeringJoinsLate(OpenpilotTestCase):
  """One pull while the power steering still refuses: cruise first, steering by itself when it is ready."""
  def _pull(self, mocker, **kw):
    mads, sd = make_mads(mocker, **kw)
    sd.initialized = True
    sd.state_machine.current_alert_types = []
    sd.enabled = True
    sd.events.add(EventName.pcmEnable)
    self._step(mads, sd, fault=True)
    assert not mads.enabled
    return mads, sd

  def _step(self, mads, sd, fault, frames=1, turn=False, seen=None):
    for _ in range(frames):
      cs = make_car_state()
      cs.steerFaultTemporary = fault
      if turn:
        sd.events_sp.add(EventNameSP.lkasDisable)
      mads.update(cs)
      if seen is not None:
        seen += sd.events_sp.names
      sd.events.clear()
      sd.events_sp.clear()

  def test_joins_when_ready(self, mocker):
    mads, sd = self._pull(mocker)
    seen = []
    self._step(mads, sd, fault=True, frames=50, seen=seen)
    assert not mads.enabled and not seen
    self._step(mads, sd, fault=False)
    assert mads.enabled and mads.active

  def test_says_so_when_it_takes_too_long(self, mocker):
    mads, sd = self._pull(mocker)
    seen = []
    self._step(mads, sd, fault=True, frames=JOIN_FRAMES + 50, seen=seen)
    assert seen == [EventNameSP.cruiseOnly]
    self._step(mads, sd, fault=False, frames=50)  # from here on only the driver's next pull adds steering
    assert not mads.enabled

  def test_another_firm_turn_calls_it_off(self, mocker):
    mads, sd = self._pull(mocker)
    seen = []
    self._step(mads, sd, fault=True, turn=True, seen=seen)
    assert EventNameSP.cruiseOnly in seen
    self._step(mads, sd, fault=False, frames=JOIN_FRAMES)
    assert not mads.enabled

  def test_not_after_cruise_ended(self, mocker):
    mads, sd = self._pull(mocker)
    sd.enabled = False
    seen = []
    self._step(mads, sd, fault=True, seen=seen)
    sd.enabled = True
    self._step(mads, sd, fault=False, frames=JOIN_FRAMES, seen=seen)
    assert not mads.enabled and not seen

  def test_two_pull_mode_never_joins(self, mocker):
    mads, sd = self._pull(mocker, unified=False)
    seen = []
    self._step(mads, sd, fault=False, frames=JOIN_FRAMES, seen=seen)
    assert not mads.enabled and not seen

  def test_gives_up_before_the_panda_does(self):
    assert JOIN_FRAMES * .01 < 2.


class TestPark(OpenpilotTestCase):
  """Steering that was on comes back by itself after Park or Reverse, but only once the car rolls, and you can hear it."""
  def test_waits_until_rolling(self, mocker):
    mads, sd = make_mads(mocker)
    sd.initialized = True
    mads.enabled = mads.active = True
    mads.state_machine.state = State.enabled
    sounds = []

    def step(v, *events, frames=20):
      for _ in range(frames):
        sd.state_machine.current_alert_types = []
        for e in events:
          sd.events.add(e)
        cs = make_car_state()
        cs.vEgo = v
        mads.update(cs)
        if ET.ENABLE in sd.state_machine.current_alert_types:
          sounds.append(sd.events_sp.names[:])
        sd.events.clear()
        sd.events_sp.clear()
    step(0., EventName.wrongGear)
    assert mads.enabled and not mads.active
    step(0.)  # back in Drive, not moving
    assert not mads.active and not sounds
    step(ROLLING + .1)
    assert mads.active and sounds == [[EventNameSP.lkasEnable]]  # once, with the sound
    step(0.)
    assert mads.active  # an ordinary stop changes nothing

  def test_a_refused_pull_does_not_start_steering_later(self, mocker):
    mads, sd = make_mads(mocker)
    sd.initialized = True
    sd.state_machine.current_alert_types = []
    sd.events.add(EventName.pcmEnable)
    sd.events.add(EventName.seatbeltNotLatched)  # cruise was refused: sd.enabled is False
    mads.update(make_car_state())
    assert not mads.enabled
    sd.events.clear()
    sd.events_sp.clear()
    for _ in range(50):
      cs = make_car_state()
      cs.vEgo = 10.
      mads.update(cs)
    assert not mads.enabled


class TestCruiseEndedByCar(OpenpilotTestCase):
  def _end(self, mocker, steering=True, stalk=True, before=None, frames=1):
    """Cruise ends; before changes the car state of a moment earlier, frames later cruise is off."""
    mads, sd = make_mads(mocker, stalk=stalk)
    sd.initialized = True
    sd.enabled = sd.enabled_prev = True
    if steering:
      mads.enabled = mads.active = True
      mads.state_machine.state = State.enabled
    seen = []
    for i in range(frames + 100):
      sd.state_machine.current_alert_types = []
      cs = make_car_state()
      cs.gearShifter = structs.CarState.GearShifter.drive
      cs.vEgo = 20.
      if i == 0 and before is not None:
        before(cs)
      sd.enabled = i < frames
      mads.update(cs)
      seen += [e for e in sd.events_sp.names if e == EventNameSP.cruiseEndedByCar]
      if seen and i == frames:
        assert ET.WARNING in sd.state_machine.current_alert_types  # so it is shown
      sd.events.clear()
      sd.events_sp.clear()
    return len(seen)

  def test_said_once(self, mocker):
    assert self._end(mocker) == 1

  def test_not_when_the_driver_did_it(self, mocker):
    def brake(cs):
      cs.brakePressed = True

    def stalk(cs):
      cs.buttonEvents = [structs.CarState.ButtonEvent(type=ButtonType.decelCruise, pressed=True)]
    assert self._end(mocker, before=brake, frames=10) == 0
    assert self._end(mocker, before=stalk, frames=10) == 0
    assert self._end(mocker, before=brake, frames=200) == 1  # a brake long before is not the cause

  def test_not_without_steering_or_on_other_cars(self, mocker):
    assert self._end(mocker, steering=False) == 0
    assert self._end(mocker, stalk=False) == 0


class TestFeedback(OpenpilotTestCase):
  def _steering_joins(self, mocker, stalk, cruise):
    mads, sd = make_mads(mocker, stalk)
    sd.initialized = True
    sd.state_machine.current_alert_types = []
    sd.enabled = sd.enabled_prev = cruise
    mads.update(make_car_state((structs.CarState.ButtonEvent.Type.lkas, True)))
    return mads, sd

  def test_engage_sound_when_steering_joins_cruise(self, mocker):
    mads, sd = self._steering_joins(mocker, stalk=True, cruise=True)
    assert mads.enabled
    assert ET.ENABLE in sd.state_machine.current_alert_types

  def test_one_sound_when_one_pull_starts_both(self, mocker):
    mads, sd = make_mads(mocker)
    sd.initialized = True
    sd.state_machine.current_alert_types = [ET.ENABLE]
    sd.enabled = True
    sd.events.add(EventName.pcmEnable)
    mads.update(make_car_state())
    assert mads.enabled and mads.active
    assert sd.state_machine.current_alert_types.count(ET.ENABLE) == 1

  def test_no_extra_sound_without_cruise(self, mocker):
    # with cruise off the MADS state machine already adds it once
    mads, sd = self._steering_joins(mocker, stalk=True, cruise=False)
    assert mads.enabled
    assert sd.state_machine.current_alert_types.count(ET.ENABLE) == 1


class TestSteeringFaultWhileOff(OpenpilotTestCase):
  FAULTS = (EventName.steerTempUnavailable, EventName.steerTempUnavailableSilent)

  def _run(self, mocker, stalk=True, steering=False, disabling=False, mads_on=True):
    mads, sd = make_mads(mocker, stalk)
    mads.enabled_toggle = mads_on
    mads.enabled = steering
    for e in self.FAULTS:
      sd.events.add(e)
    if disabling:
      sd.events_sp.add(EventNameSP.lkasDisable)
    mads.remove_steering_faults_while_off()
    return [sd.events.has(e) for e in self.FAULTS]

  def test_ignored_with_steering_off(self, mocker):
    assert self._run(mocker) == [False, False]

  def test_ignored_on_the_frame_steering_ends(self, mocker):
    assert self._run(mocker, steering=True, disabling=True) == [False, False]

  def test_kept_with_steering_on(self, mocker):
    assert self._run(mocker, steering=True) == [True, True]

  def test_kept_without_the_flag(self, mocker):
    assert self._run(mocker, stalk=False) == [True, True]

  def test_kept_with_mads_off(self, mocker):
    assert self._run(mocker, mads_on=False) == [True, True]


class TestWheelTurn(OpenpilotTestCase):
  def _run(self, flags, mads=True):
    Params().put_bool("Mads", mads, block=True)
    CP = structs.CarParams()
    CP.brand = "tesla"
    CP_SP = structs.CarParamsSP()
    CP_SP.flags = flags
    events = Events()
    events.add(EventName.steerDisengage)
    return events, CarSpecificEventsSP(CP, CP_SP).update(structs.CarState(), events)

  def test_firm_turn_only_ends_steering(self):
    events, events_sp = self._run(TeslaFlagsSP.MADS_STALK.value)
    assert not events.has(EventName.steerDisengage)
    assert events_sp.has(EventNameSP.lkasDisable)

  def test_firm_turn_ends_everything_with_mads_off(self):
    events, events_sp = self._run(TeslaFlagsSP.MADS_STALK.value, mads=False)
    assert events.has(EventName.steerDisengage)
    assert not events_sp.has(EventNameSP.lkasDisable)

  def test_firm_turn_ends_everything_without_the_flag(self):
    events, events_sp = self._run(0)
    assert events.has(EventName.steerDisengage)
    assert not events_sp.has(EventNameSP.lkasDisable)
