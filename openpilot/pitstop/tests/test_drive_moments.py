import pytest

from openpilot.pitstop.drive_moments import DriveMoments

DT = 0.2
OFF = {"yaw": 0., "accel": 0., "cruise": True, "steering": True, "wheel": False, "brake": False, "gas": False}


def drive(*parts):
  """parts: (seconds, {what is different}), v 8 m/s unless given."""
  out, t = [], 0.
  m = DriveMoments(lambda what, at, v, **more: out.append((what, round(at, 1), round(v, 1), more)))
  for seconds, more in parts:
    for _ in range(round(seconds / DT)):
      t += DT
      m.add(t, **{"v": 8., **OFF, **more})
  return out


CORNER = {"v": 4., "yaw": -.4}


@pytest.mark.parametrize("first,last,who", [
  ({}, {}, "car"), ({"wheel": True}, {}, "helped"), ({}, {"steering": False}, "you"), ({"steering": False}, {"steering": False}, "you"),
])
def test_who_made_the_corner(first, last, who):
  out = drive((3, {}), (2, {**CORNER, **first}), (2, {**CORNER, **last}), (3, {}))
  assert [(k, m) for k, _, _, m in out] == [("turns", {"side": "left", "who": who})]


def test_taking_over_after_the_corner_is_not_in_it():
  out = drive((3, {}), (4, {"v": 4., "yaw": .4}), (1.4, {"steering": False, "yaw": .02}), (3, {"steering": False}))
  assert out[0][3] == {"side": "right", "who": "car"}


def test_a_bend_a_fast_curve_and_two_lefts():
  assert drive((3, {}), (2, {"yaw": -.3}), (3, {})) == []
  assert drive((3, {"v": 20.}), (10, {"v": 20., "yaw": -.15}), (3, {"v": 20.})) == []
  assert len(drive((3, {}), (4, CORNER), (4, {}), (4, CORNER), (3, {}))) == 2


def test_waiting_in_the_middle_is_one_corner():
  out = drive((3, {}), (2, CORNER), (8, {"v": 0.}), (2, CORNER), (3, {}))
  assert [k for k, *_ in out] == ["stops", "turns"]


def test_stops():
  stop = (5, {"v": 0.})
  assert drive((3, {}), stop, (3, {}))[0][3] == {"kind": "stop", "who": "car"}
  assert drive((3, {}), (2, {"v": 3., "brake": True}), stop)[0][3]["who"] == "you"
  assert drive((3, {"cruise": False}), (5, {"v": 0., "cruise": False})) == []


def test_slowed_and_drove_on():
  out = drive((5, {}), (2, {"v": 2.3}), (3, {}))
  assert out[0][0] == "stops" and out[0][2] == 2.3 and out[0][3]["kind"] == "slow"
  assert drive((5, {}), (2, {"v": 2.3, "brake": True}), (3, {})) == []
  assert drive((5, {}), (2, {"v": 3.5}), (3, {})) == []


def test_braking_once():
  assert [k for k, *_ in drive((3, {}), (2, {"accel": -3.}), (3, {}))] == ["braking"]
  assert drive((3, {}), (2, {"accel": -3., "brake": True}), (3, {})) == []
