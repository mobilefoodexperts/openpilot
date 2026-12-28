import asyncio
import unittest
from types import SimpleNamespace
from typing import Any, cast

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.pitstop.handlers import ONROAD_KEYS, HandlerMixin
from openpilot.pitstop.web_guard import SECRET_KEYS, SYSTEM_KEYS, web_guard_middleware


class TestWebGuard(unittest.TestCase):
  def test_requests(self):
    async def go():
      app = web.Application(middlewares=[web_guard_middleware])

      async def ok(request):
        return web.Response(text="ok")
      app.router.add_route("*", "/{path:.*}", ok)
      async with TestClient(TestServer(app)) as client:
        async def status(method, path, **headers):
          return (await client.request(method, path, headers=headers)).status
        own = f"http://{client.host}:{client.port}"
        self.assertEqual(200, await status("GET", "/drive"))
        self.assertEqual(200, await status("POST", "/api/x"))  # not a browser
        self.assertEqual(200, await status("POST", "/api/x", Origin=own))
        self.assertEqual(403, await status("POST", "/api/x", Origin="https://evil.com"))
        self.assertEqual(403, await status("POST", "/api/x", Origin="null"))
        self.assertEqual(403, await status("GET", "/api/ws", Origin="https://evil.com", Upgrade="websocket"))
        self.assertEqual(403, await status("GET", "/api/params/x", Host="evil.com"))
        self.assertEqual(200, await status("GET", "/online/status.html", Host="connman.vn.tesla.services"))
    asyncio.run(go())

  def server(self, offroad=True, started=False):
    server = cast(Any, HandlerMixin())
    server._setting_gates, server._is_engaged, server._device_state = {"IsLdwEnabled": {"blocked": False, "rules": []}}, False, SimpleNamespace(started=started)
    server.written = {}
    server.params = SimpleNamespace(get_bool=lambda k: k == "IsOffroad" and offroad, put_bool=lambda k, v: server.written.update({k: v}))
    return server

  def refused(self, server, key):
    try:
      server._check_setting_write(key)
    except web.HTTPConflict:
      return True
    return False

  def test_system_and_secret_keys_are_always_refused(self):
    for key in SYSTEM_KEYS | SECRET_KEYS:
      self.assertTrue(self.refused(self.server(), key), key)
    for key in ("IsOffroad", "OnroadCycleRequested", "DoReboot", "GithubSshKeys", "PitStopCode"):
      self.assertIn(key, SYSTEM_KEYS | SECRET_KEYS)

  def test_with_the_car_on_only_known_settings_change(self):
    parked, driving = self.server(), self.server(offroad=False, started=True)
    self.assertFalse(self.refused(parked, "SomeRawParam"))
    self.assertTrue(self.refused(driving, "SomeRawParam"))
    for key in ONROAD_KEYS | {"IsLdwEnabled"}:
      self.assertFalse(self.refused(driving, key), key)

  def test_no_reboot_restart_or_restore_while_driving(self):
    # also when IsOffroad says otherwise: the device's own message counts
    for server in (self.server(offroad=False, started=True), self.server(offroad=True, started=True)):
      for handler in (server.handle_system_reboot, server.handle_system_restart, server.handle_backup_restore):
        with self.assertRaises(web.HTTPConflict):
          asyncio.run(handler(None))
      self.assertEqual({}, server.written)
    parked = self.server()
    asyncio.run(parked.handle_system_reboot(None))
    self.assertEqual({"DoReboot": True}, parked.written)
