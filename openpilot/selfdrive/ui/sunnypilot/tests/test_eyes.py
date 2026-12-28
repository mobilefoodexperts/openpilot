from openpilot.selfdrive.ui.sunnypilot.mici.onroad.eyes import GRAY, GREEN, ORANGE, look

ROAD = {"v": 20., "a": 0., "curvature": 0., "left": False, "right": False, "standstill": False, "cruise": True, "steering": True}


def test_looks_into_curves_and_toward_the_blinker():
  assert look(**ROAD).side == 0.
  assert look(**ROAD | {"curvature": .005}).side > .5  # right
  assert look(**ROAD | {"curvature": -.005}).side < -.5
  assert look(**ROAD | {"curvature": .005, "left": True}).side == -1.
  assert look(**ROAD | {"left": True, "right": True}).side == 0.  # hazards
  assert look(**ROAD | {"curvature": float("nan")}).side == 0.


def test_lids():
  assert look(**ROAD).lid == 0.
  assert 0. < look(**ROAD | {"a": -1.5}).lid < look(**ROAD | {"a": -9.}).lid < .5
  assert look(**ROAD | {"standstill": True}).lid > .4


def test_color_says_who_steers():
  assert look(**ROAD).color == GREEN
  assert look(**ROAD | {"steering": False}).color == ORANGE
  assert look(**ROAD | {"cruise": False}).color == GREEN
  assert look(**ROAD | {"cruise": False, "steering": False}).color == GRAY
