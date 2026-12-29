from openpilot.sunnypilot.system.parked_pause import AFTER, ParkedPause


def frames(gear, brake=False, address=0x118, bus=0):
  return [(address, bytes([0, gear << 4 | brake << 7, 0, 0, 0, 0]), bus)]


PARK, DRIVE = frames(1), frames(4)


def run(p, t, seconds, parked=True, ignition=True, enabled=True, can=PARK):
  for _ in range(int(seconds * 10)):
    t += .1
    p.update(t, ignition, enabled, parked, can if p.listening else ())
  return t


def paused():
  p = ParkedPause()
  return p, run(p, 0., AFTER + 1.)


def test_pauses_after_a_few_minutes_and_only_then():
  p = ParkedPause()
  t = run(p, 0., AFTER - 10.)
  assert not p.paused and not p.listening
  run(p, t, 12.)
  assert p.paused


def test_brake_or_gear_starts_it_again_at_once():
  for can in (frames(1, True), DRIVE, frames(2), frames(0), frames(7)):
    p, t = paused()
    assert not p.update(t + .1, True, True, False, can)
    assert not p.refused


def test_not_parked_starts_over():
  p = ParkedPause()
  t = run(p, 0., AFTER - 2.)
  t = run(p, t, 1., parked=False)
  run(p, t, AFTER - 2.)
  assert not p.paused


def test_never_without_the_cars_own_word():
  for can in ((), DRIVE, frames(1, address=0x119), frames(1, bus=128), [(0x118, b"\x00\x10", 0)]):
    p = ParkedPause()
    run(p, 0., AFTER * 2, can=can)
    assert not p.paused, can


def test_lost_message_wakes_it_and_it_does_not_try_again():
  p, t = paused()
  t = run(p, t, 2., can=())
  assert not p.paused and p.refused
  t = run(p, t, AFTER * 2)
  assert not p.paused
  t = run(p, t, 1., ignition=False)
  run(p, t, AFTER + 1.)
  assert p.paused


def test_car_off_or_switch_off():
  for off in ({"ignition": False}, {"enabled": False}):
    p, t = paused()
    run(p, t, .2, **off)
    assert not p.paused
