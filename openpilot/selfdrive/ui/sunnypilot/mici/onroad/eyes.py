"""Eyes: an optional face on the comma four instead of the road picture, for when the Tesla's own screen shows the road.

They look into curves and toward the blinker, close a little while slowing, and rest when stopped. Green: it steers, orange: only
cruise is on, gray: you drive. Alerts, set speed and the side panel are drawn by the usual code on top.
"""
import math
from typing import NamedTuple

import raylib_nb as rl

from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app

GREEN, ORANGE, GRAY = (46, 204, 113), (255, 176, 46), (150, 158, 170)
BLINK_EVERY, BLINK_TIME = 4.6, .16  # s
LOOK_AHEAD = 2.5                    # s of the curve ahead
LOOK_FULL = .25                     # rad of turning over that time for most of the gaze


class Look(NamedTuple):
  side: float  # -1 left .. 1 right
  lid: float   # 0 open .. 1 closed
  color: tuple[int, int, int]


def look(v: float, a: float, curvature: float, left: bool, right: bool, standstill: bool, cruise: bool, steering: bool) -> Look:
  """What the eyes do. curvature: 1/m, positive to the right."""
  if left != right:  # not the hazards
    side = -1. if left else 1.
  else:
    side = 0. if standstill or not math.isfinite(curvature) else math.tanh(curvature * v * LOOK_AHEAD / LOOK_FULL)
  lid = .45 if standstill else min(max(-a - .5, 0.) / 5., .4)
  return Look(side, lid, GREEN if steering else ORANGE if cruise else GRAY)


def look_now(sm) -> Look:
  cs = sm["carState"]
  cruise = sm["selfdriveState"].enabled
  steering = sm.alive["carControl"] and sm["carControl"].latActive
  curvature = sm["modelV2"].action.desiredCurvature if sm.alive["modelV2"] else 0.
  return look(cs.vEgo, cs.aEgo, curvature, cs.leftBlinker, cs.rightBlinker, cs.standstill, cruise, steering)


class Eyes:
  def __init__(self):
    dt = 1 / gui_app.target_fps
    self._side = FirstOrderFilter(0., .15, dt)
    self._lid = FirstOrderFilter(0., .2, dt)

  def render(self, rect: rl.Rectangle) -> None:
    now = look_now(ui_state.sm)
    side, lid = self._side.update(now.side), self._lid.update(now.lid)
    if rl.get_time() % BLINK_EVERY < BLINK_TIME:
      lid = 1.
    rl.draw_rectangle_rec(rect, rl.BLACK)

    w, h = rect.height * .28, rect.height * .40  # clear of the set speed above and the steering bar below
    cx, cy = rect.x + rect.width * .56 + side * w * .35, rect.y + rect.height * .63
    color = rl.Color(*now.color, 255)
    open_h = max(h * (1 - lid), 8.)
    for eye in (-1, 1):
      x = cx + eye * w * .85 - w / 2
      # the upper lid comes down, so the eye keeps its lower edge
      rl.draw_rectangle_rounded(rl.Rectangle(x, cy + h / 2 - open_h, w, open_h), 1. if open_h < w else .9, 16, color)
      if open_h > h * .4:
        r = w * .2
        rl.draw_circle_v(rl.Vector2(x + w / 2 + side * (w / 2 - r * 1.3), cy + h / 2 - open_h / 2), r, rl.Color(10, 12, 15, 255))
