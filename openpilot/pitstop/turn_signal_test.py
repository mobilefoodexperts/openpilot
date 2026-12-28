"""
Does this Tesla listen when the comma asks for the turn signal? (HW1, experimental, see opendbc sunnypilot/car/tesla/turn_signal.py)

With the car on and in Park, one tap asks for left or right for a few seconds. The Model X does not say whether its lights blink: carState has
the lever there, and GTW_carState's lamp status is empty in every log. So the driver looks at the arrows. A car that does say it is believed.
"""
import asyncio
import time

from aiohttp import web

import openpilot.cereal.messaging as messaging
from opendbc.sunnypilot.car.tesla.turn_signal import parked

from .base import PitStopBase

SWITCH = "TeslaTurnSignal"
REQUEST = "TeslaTurnSignalTest"  # 1 left, 2 right; only used in Park, see controlsd_ext.py
SIDES = {"left": 1, "right": 2}
ASK_SECONDS = 8.
OFF_SECONDS = 4.


class TurnSignalTestMixin(PitStopBase):
  _turn_signal_busy = False

  async def handle_turn_signal_test(self, request):
    try:
      side = (await request.json()).get("side")
    except Exception:
      raise web.HTTPBadRequest(text="Invalid JSON") from None
    if side not in SIDES:
      raise web.HTTPBadRequest(text="side must be left or right")
    if not self.params.get_bool(SWITCH):
      raise web.HTTPConflict(text="Turn the switch on first, with the car off")
    if self._turn_signal_busy:
      raise web.HTTPConflict(text="A test is already running")
    self._turn_signal_busy = True
    try:
      result = await asyncio.get_running_loop().run_in_executor(None, self.turn_signal_test, side)
    finally:
      self._turn_signal_busy = False
    return web.json_response(result)

  def turn_signal_test(self, side: str, sm=None, sleep=time.sleep, clock=time.monotonic) -> dict:
    sm = sm or messaging.SubMaster(["carState"])

    def wait(seconds: float, done) -> bool:
      end = clock() + seconds
      while clock() < end:
        sm.update(0)
        if sm.alive["carState"] and done(sm["carState"]):
          return True
        sleep(0.05)
      return False

    def lamp(cs) -> bool:
      return cs.leftBlinker if side == "left" else cs.rightBlinker

    if not wait(2., lambda cs: True):
      return {"ok": False, "message": "No data from the car. Switch it on and leave it in Park"}
    cs = sm["carState"]
    if not parked(cs):
      return {"ok": False, "message": "Only in Park"}
    if cs.leftBlinker or cs.rightBlinker:
      return {"ok": False, "message": "A turn signal is already on. Switch it off first"}
    try:
      self.params.put(REQUEST, SIDES[side], block=True)
      blinked = wait(ASK_SECONDS, lamp)
      if blinked:
        sleep(2.)  # long enough to see it outside
    finally:
      self.params.remove(REQUEST)
    if not blinked:
      return {"ok": None, "message": f"Asked for {ASK_SECONDS:.0f} seconds. Did the {side} arrow on the dash blink, and stop by itself? If yes, it works. " +
                                     "If nothing happened, the car does not listen to the comma for this"}
    if not wait(OFF_SECONDS, lambda cs: not lamp(cs)):
      return {"ok": False, "message": f"It blinked {side}, but did not stop by itself. Use the stalk to stop it"}
    return {"ok": True, "message": f"It works: the car blinked {side} and stopped again"}
