import asyncio
import json
import logging
import time
from typing import Any

import capnp

from opendbc.car.structs import car
from openpilot.cereal import messaging
from openpilot.common.params import Params
from openpilot.system.webrtc import opview_slim
from openpilot.system.webrtc.opview_nav import nav_destination


class CerealOutgoingMessageProxy:
  def __init__(self, services: list[str], enabled: bool = True, raw: bool = False, viewer: bool = False):
    self.logger = logging.getLogger("webrtcd")
    self.services = list(services)
    self.raw = raw
    if raw:
      self.socks = [messaging.sub_sock(s) for s in self.services]
    else:
      self.sm = messaging.SubMaster(self.services)
    self.channels = []
    self._enabled = enabled
    self.viewer = viewer  # RiView: slim each service (opview_slim.py) and also send the settings the app can't see
    self.params = Params() if viewer else None
    self._last_sent: dict[str, float] = {}
    self._car: dict[str, Any] | None = None

  def add_channel(self, channel):
    self.channels.append(channel)

  def enable(self, enable: bool):
    self._enabled = enable

  def to_json(self, msg_content: Any):
    if isinstance(msg_content, capnp._DynamicStructReader):
      msg_dict = msg_content.to_dict()
    elif isinstance(msg_content, capnp._DynamicListReader):
      msg_dict = [self.to_json(msg) for msg in msg_content]
    elif isinstance(msg_content, bytes):
      msg_dict = msg_content.decode()
    else:
      msg_dict = msg_content

    return msg_dict

  def _send(self, service: str, data: Any, mono_time: int, valid: bool = True):
    encoded_msg = json.dumps({"type": service, "logMonoTime": mono_time, "valid": valid, "data": data}).encode()
    for channel in self.channels:
      if channel.is_open():
        channel.send(encoded_msg)

  def _viewer_params(self) -> dict[str, Any]:
    assert self.params is not None
    if self._car is None and (cp_bytes := self.params.get("CarParamsPersistent")):  # carParams is only published every ~50 s
      cp = messaging.log_from_bytes(cp_bytes, car.CarParams)
      self._car = {"CarBrand": cp.brand, "CarFlags": cp.flags, "CarMaxLateralAccel": round(cp.maxLateralAccel, 3)}
    return {
      **(self._car or {"CarBrand": "", "CarFlags": 0}),
      **{k: self.params.get_bool(k) for k in ("IsMetric", "RoadNameToggle", "TrueVEgoUI", "ShowTurnSignals", "BlindSpot", "NavigationEnabled")},
      "LaneGuardEnabled": self.params.get_bool("LaneGuardEnabled"),
      "SpeedLimitMode": int(self.params.get("SpeedLimitMode", return_default=True) or 0),
      "NavDestination": nav_destination(self.params),
    }

  def update_viewer(self):
    now = time.monotonic()
    for service, updated in self.sm.updated.items():
      if updated and now - self._last_sent.get(service, 0.) >= opview_slim.min_gap_s(service):
        self._last_sent[service] = now
        self._send(service, opview_slim.slim(service, self.sm[service]), self.sm.logMonoTime[service], self.sm.valid[service])
    if now - self._last_sent.get("opviewParams", 0.) >= 1.:
      self._last_sent["opviewParams"] = now
      self._send("opviewParams", self._viewer_params(), time.monotonic_ns())

  def update_raw(self):
    for sock in self.socks:
      for dat in messaging.drain_sock_raw(sock):
        for channel in self.channels:
          if channel.is_open() and len(dat) <= channel.max_message_size():
            channel.send(dat)

  def update(self):
    if self.raw:
      self.update_raw()
      return

    # this is blocking in async context...
    self.sm.update(0)
    if self.viewer:
      self.update_viewer()
      return
    for service, updated in self.sm.updated.items():
      if not updated:
        continue
      msg_dict = self.to_json(self.sm[service])
      mono_time, valid = self.sm.logMonoTime[service], self.sm.valid[service]
      outgoing_msg = {"type": service, "logMonoTime": mono_time, "valid": valid, "data": msg_dict}
      encoded_msg = json.dumps(outgoing_msg).encode()
      for channel in self.channels:
        if not channel.is_open():
          continue
        channel.send(encoded_msg)

  async def run(self):
    while True:
      if not self._enabled:
        await asyncio.sleep(0.01)
        continue
      try:
        self.update()
      except Exception:
        self.logger.exception("Cereal outgoing proxy failure")
      await asyncio.sleep(0.01)


class CerealIncomingMessageProxy:
  def __init__(self, pm: messaging.PubMaster):
    self.pm = pm

  def send(self, message: bytes | str):
    msg_json = json.loads(message)
    msg_type, msg_data = msg_json["type"], msg_json["data"]
    size = None
    if not isinstance(msg_data, dict):
      size = len(msg_data)

    msg = messaging.new_message(msg_type, size=size)
    setattr(msg, msg_type, msg_data)
    self.pm.send(msg_type, msg)


class DynamicPubMaster(messaging.PubMaster):
  def __init__(self, *args, **kwargs):
    super().__init__(*args, **kwargs)
    self.lock = asyncio.Lock()

  async def add_services_if_needed(self, services):
    async with self.lock:
      for service in services:
        if service not in self.sock:
          self.sock[service] = messaging.pub_sock(service)
