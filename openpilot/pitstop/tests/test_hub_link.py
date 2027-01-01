import base64
import json
import os
import stat
import sys

import pytest

from openpilot.sunnypilot.common import hub_link as H

KEY = "k" * 43
GOOD = {"url": "https://car.example.workers.dev/", "key": KEY, "logs": False}


def line(data) -> str:
  return base64.b64encode(json.dumps(data).encode()).decode()


def test_nothing_is_linked_before_the_yes(tmp_path):
  folder = str(tmp_path)
  assert H.propose(line(GOOD), folder) == "car.example.workers.dev"
  assert H.linked(folder) == "" and not (tmp_path / "car_hub.json").exists()
  shown = H.pending(folder)
  H.propose(line(GOOD | {"url": "https://other.example.dev"}), folder)  # swapped after the screen showed it
  H.confirm(shown, folder)
  assert H.linked(folder) == "car.example.workers.dev" and H.pending(folder) is None
  assert json.loads((tmp_path / "car_hub.json").read_text()) == {"url": "https://car.example.workers.dev", "key": KEY, "logs": False}
  if sys.platform != "win32":
    assert stat.S_IMODE(os.stat(tmp_path / "car_hub.json").st_mode) == 0o600
  H.unlink(folder)
  assert H.linked(folder) == ""


@pytest.mark.parametrize("change", [
  {"url": "http://a.dev"}, {"url": "https://a.dev?x=1"}, {"url": "https://good.dev@bad.dev"}, {"url": "https://a.dev:8443"}, {"url": "https://xn--a-0ga.dev"},
  {"url": "https://localhost"}, {"url": 5}, {"key": "short"}, {"key": "k" * 40 + "\n"}, {"key": None}])
def test_what_is_refused(change, tmp_path):
  assert H.propose(line(GOOD | change), str(tmp_path)) is None and H.pending(str(tmp_path)) is None


def test_other_lines(tmp_path):
  for bad in ("", "hello", "{}", line([]), line({}), "A" * 3000, base64.b64encode(b"\xff\xfe").decode()):
    assert H.parse(bad) is None
  text = line(GOOD)
  assert H.parse(text[:20] + "\n " + text[20:].rstrip("=")) is not None
  assert H.parse(line({k: v for k, v in GOOD.items() if k != "logs"}))["logs"] is True


def test_waits_ten_minutes(tmp_path, monkeypatch):
  now = [1000.]
  monkeypatch.setattr(H.time, "monotonic", lambda: now[0])
  H.propose(line(GOOD), str(tmp_path))
  now[0] += H.VALID - 1
  assert H.pending(str(tmp_path))
  now[0] += 2
  assert H.pending(str(tmp_path)) is None
  now[0] = 5.  # a restart
  assert H.pending(str(tmp_path)) is None


def test_linked_file_works_for_the_car_hub(tmp_path):
  from openpilot.pitstop.car_hub import CarHub
  from openpilot.pitstop.tests.test_navigation import FakeParams, Server
  H.propose(line(GOOD), str(tmp_path))
  H.confirm(H.pending(str(tmp_path)), str(tmp_path))
  assert CarHub(Server(FakeParams({})), folder=str(tmp_path)).link() == ("https://car.example.workers.dev", KEY)


def test_over_the_wifi_it_can_only_be_proposed(tmp_path, monkeypatch):
  import asyncio

  from aiohttp import web
  from aiohttp.test_utils import TestClient, TestServer

  from openpilot.pitstop.drive_view import DriveViewMixin
  from openpilot.pitstop.tests.test_navigation import FakeParams
  monkeypatch.setattr(H, "PITSTOP_DATA_DIR", str(tmp_path))
  server = DriveViewMixin.__new__(DriveViewMixin)
  server.params = FakeParams({"IsOffroad": False})

  async def go():
    app = web.Application()
    app.router.add_get("/link", server.handle_link_page)
    app.router.add_get("/api/hub/link", server.handle_hub_link)
    app.router.add_post("/api/hub/link", server.handle_hub_propose)
    async with TestClient(TestServer(app)) as c:
      assert (await c.get("/link")).status == 200
      assert (await c.post("/api/hub/link", json={"line": line(GOOD)})).status == 409  # driving
      server.params.values["IsOffroad"] = True
      for bad in ({"line": "x"}, {}, [], "text"):
        assert (await c.post("/api/hub/link", json=bad)).status == 400
      assert (await c.post("/api/hub/link", json={"line": line(GOOD)})).status == 200
      assert await (await c.get("/api/hub/link")).json() == {"linked": "", "pending": "car.example.workers.dev"}
      H.confirm(H.pending())
      r = await c.get("/api/hub/link")
      assert KEY not in await r.text() and (await r.json())["linked"] == "car.example.workers.dev"
  asyncio.run(go())
