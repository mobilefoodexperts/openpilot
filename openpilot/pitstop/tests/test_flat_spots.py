import json
import math

import pytest

from openpilot.pitstop.flat_spots import A_DEGREE, FlatSpots

LAT, LON = 43.6, -96.7


def drive(f, thing_at=20., prob=0., speed=0., appears=99., gone=None, gas=True, brake=False, left=.3, shift=0., bearing=0., accuracy=2., stops_at=None):
  """Up to 4 m before the thing, stands 3 s, the driver's gas, over it. -> what it said while standing"""
  x, v, t, said = 0., 4., 100., []
  for i in range(400):
    ahead = thing_at - x
    stands = 60 <= i < 120
    v = 0. if stands else 4. if i < 60 and ahead > 4. else 2. if i >= 120 else 0.
    if stops_at and ahead < stops_at:
      v, brake, i = 0., True, max(i, 118)
    b = math.radians(bearing)
    gps = (LAT + (x * math.cos(b) + shift) / A_DEGREE, LON + x * math.sin(b) / (A_DEGREE * math.cos(math.radians(LAT))), bearing, accuracy)
    there = .8 < ahead < appears and not (gone and ahead < gone)
    out = f.update(t, v, gas and i >= 118, brake and i >= 118, (7, ahead, left, speed, prob) if there else None, gps)
    if stands and v == 0.:
      said.append(out)
    x += v * .05
    t += .05
  return said


def test_learned_after_two_times():
  f = FlatSpots()
  assert not any(drive(f)) and [s[3] for s in f.spots] == [1]
  assert not any(drive(f)) and [s[3] for s in f.spots] == [2]
  assert all(drive(f))


@pytest.mark.parametrize("case", [
  {"gone": 3.5},  # it walked away before the car was there
  {"prob": .6},  # the model sees it
  {"speed": 1.},  # it moves
  {"appears": 5.},  # it came when the car stood
  {"gas": False},  # nobody said go
  {"brake": True},
  {"left": 1.4},  # beside the car
  {"stops_at": 2.},  # drove closer and stopped again: Codex, Dec 30 2026
  {"accuracy": 9.}, {"accuracy": 0.}, {"accuracy": math.nan},
])
def test_never_learned(case):
  f = FlatSpots()
  for _ in range(4):
    assert not any(drive(f, **case))
  assert f.spots == []


@pytest.mark.parametrize("case", [
  {"shift": 6.},  # another place
  {"bearing": 90.},  # another way
  {"prob": .6}, {"speed": 1.}, {"appears": 5.}, {"accuracy": 9.}, {"left": 1.6},
])
def test_known_place_but_not_the_same_thing(case):
  f = FlatSpots()
  drive(f)
  drive(f)
  assert not any(drive(f, **case))


def test_keeps_its_places(tmp_path):
  p = str(tmp_path / "flat.json")
  f = FlatSpots(p)
  drive(f)
  drive(f)
  assert all(drive(FlatSpots(p)))
  (tmp_path / "flat.json").write_text("nothing")
  assert FlatSpots(p).spots == []
  (tmp_path / "flat.json").write_text(json.dumps([[1, 2]]))
  assert FlatSpots(p).spots == []


def test_not_connected_to_the_car():
  import pathlib

  import openpilot.pitstop.flat_spots as me
  root = pathlib.Path(me.__file__).parents[1]
  assert [p for d in ("selfdrive", "sunnypilot", "system") for p in (root / d).rglob("*.py") if "flat_spots" in p.read_text(errors="ignore")] == []


def test_a_number_used_again_starts_new():
  f = FlatSpots()
  f.update(100., 4., False, False, (7, 20., 0., 0., 0.), None)
  f.update(105., 0., False, False, (7, 4., 0., 0., 0.), None)
  assert f.thing.first == 4.
