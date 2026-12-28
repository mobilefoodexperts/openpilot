import asyncio
import unittest
from types import SimpleNamespace
from typing import Any, cast

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.pitstop.handlers import HandlerMixin
from openpilot.pitstop.web_guard import ACTION_KEYS, SECRET_KEYS, own_host, web_guard_middleware


class TestWebGuard(unittest.TestCase):
  def test_own_host(self):
    for host in ("192.168.1.5", "100.100.0.1:80", "localhost:8080", "comma-abc.local", "comma", "[::1]:8080"):
      self.assertTrue(own_host(host), host)
    for host in ("evil.com", "192.168.1.5.evil.com", "comma.local.evil.com", ""):
      self.assertFalse(own_host(host), host)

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

  def test_action_and_secret_keys_are_refused(self):
    server = cast(Any, HandlerMixin())
    server._setting_gates, server._is_engaged = {}, False
    server.params = SimpleNamespace(get_bool=lambda k: True)
    for key in ACTION_KEYS | SECRET_KEYS:  # parked too: they have their own buttons
      with self.assertRaises(web.HTTPConflict):
        server._check_setting_write(key)
    server._check_setting_write("IsMetric")
