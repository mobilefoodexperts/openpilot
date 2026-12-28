import asyncio
import tempfile
import unittest
from unittest import mock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.pitstop import login


class FakeParams(dict):
  lock = True

  def get_bool(self, key):
    assert key == "PitStopLock"
    return self.lock

  def put(self, key, value, block=False):
    self[key] = value


class TestLogin(unittest.TestCase):
  def run_app(self, check, code="012345"):
    async def go():
      with tempfile.TemporaryDirectory() as d:
        params = FakeParams(PitStopCode=code) if code else FakeParams()
        lock = login.Login(params, d)
        app = web.Application(middlewares=[login.login_middleware(lock)])

        async def ok(request):
          return web.json_response({"path": request.path})
        app.router.add_get("/login", lock.page)
        app.router.add_post("/login", lock.submit)
        app.router.add_route("*", "/{path:.*}", ok)
        async with TestClient(TestServer(app)) as client:
          await check(client, params, lock, d)
    asyncio.run(go())

  def test_locked_without_the_code(self):
    async def check(client, params, lock, d):
      for method, path in (("GET", "/api/status"), ("GET", "/api/ws"), ("GET", "/api/drive/ws"), ("GET", "/api/cockpit/camera/driver"),
                           ("POST", "/api/params/Mads"), ("POST", "/anything"), ("OPTIONS", "/drive")):
        self.assertEqual(401, (await client.request(method, path)).status, path)
      res = await client.get("/drive", allow_redirects=False)
      self.assertEqual((303, "/login?next=/drive"), (res.status, res.headers["Location"]))
      self.assertEqual(200, (await client.get("/online/status.html")).status)  # the Tesla's own check
    self.run_app(check)

  def test_open_with_the_lock_off(self):
    async def check(client, params, lock, d):
      params.lock = False
      self.assertEqual(200, (await client.get("/api/status")).status)
      self.assertEqual(200, (await client.post("/api/params/Mads")).status)
      params.lock = True  # takes effect at once
      self.assertEqual(401, (await client.get("/api/status")).status)
    self.run_app(check)

  def test_code_opens_it_and_a_new_code_signs_out(self):
    async def check(client, params, lock, d):
      self.assertEqual(403, (await client.post("/login", data={"code": "111111"})).status)
      res = await client.post("/login", data={"code": " 012345 ", "next": "/drive"}, allow_redirects=False)
      self.assertEqual((303, "/drive"), (res.status, res.headers["Location"]))
      cookie = res.cookies[login.COOKIE]
      self.assertTrue(cookie["httponly"])
      self.assertEqual("Strict", cookie["samesite"])
      self.assertEqual(200, (await client.get("/api/status")).status)
      self.assertEqual(lock.token(), login.Login(params, d).token())  # still signed in after a restart
      params["PitStopCode"] = "999999"
      self.assertEqual(401, (await client.get("/api/status")).status)
    self.run_app(check)

  def test_guessing_is_stopped(self):
    async def check(client, params, lock, d):
      for _ in range(login.MAX_WRONG):
        self.assertEqual(403, (await client.post("/login", data={"code": "1"})).status)
      self.assertEqual(429, (await client.post("/login", data={"code": "012345"})).status)
      with mock.patch.object(login.time, "monotonic", lambda: 1e12):
        self.assertEqual(200, (await client.post("/login", data={"code": "012345"})).status)
    self.run_app(check)

  def test_makes_its_own_code(self):
    async def check(client, params, lock, d):
      await client.get("/api/status")
      self.assertRegex(params["PitStopCode"], r"^\d{6}$")
      self.assertEqual(403, (await client.post("/login", data={"code": ""})).status)
    self.run_app(check, code=None)

  def test_next_stays_on_this_server(self):
    for path in ("//evil.com", "https://evil.com", "/\\evil.com", '/"><script>', "/login", ""):
      self.assertEqual("/", login.safe_next(path))
    self.assertEqual("/drive", login.safe_next("/drive"))
