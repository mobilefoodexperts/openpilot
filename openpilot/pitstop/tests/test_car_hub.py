import json
import time
from types import SimpleNamespace

import pytest

from openpilot.pitstop import nav_loops, navigation
from openpilot.pitstop.car_hub import SLOWEST, CarHub
from openpilot.pitstop.tests.test_navigation import FakeParams, Server

KEY = "k" * 43
PLACE = {"id": "1", "at": 1000, "name": "Work", "address": "Main Street", "latitude": 45., "longitude": -100.}


class Box:
  def __init__(self):
    self.order, self.now, self.status, self.calls, self.broken, self.routes = None, 2000, None, [], False, []

  def __call__(self, url, key, body=None):
    self.calls.append((url, key))
    if self.broken:
      raise OSError("no internet")
    if url.endswith("/order"):
      return {"order": self.order, "now": self.now}
    if url.endswith("/route"):
      self.routes.append(body)
      return {"ok": True}
    self.status = body
    return {"ok": True}


@pytest.fixture
def hub(tmp_path, monkeypatch):
  monkeypatch.setattr(navigation, "PITSTOP_DATA_DIR", str(tmp_path))
  monkeypatch.setattr(nav_loops, "PITSTOP_DATA_DIR", str(tmp_path))
  (tmp_path / "nav_loops.json").write_text(json.dumps([{"name": "Four lefts", "points": [[45, -100], [45, -100.01], [45.01, -100.01], [45.01, -100]]}]))
  (tmp_path / "car_hub.json").write_text(json.dumps({"url": "https://hub.dev/", "key": KEY}))
  return CarHub(Server(FakeParams({"IsOffroad": False})), Box(), str(tmp_path))


def test_nothing_without_a_link(hub, tmp_path):
  for text in ("", "{", "[]", '{"url": "http://hub.dev", "key": "%s"}' % KEY, '{"url": "https://hub.dev", "key": "short"}'):
    (tmp_path / "car_hub.json").write_text(text)
    assert hub.step(0.) == SLOWEST
  assert hub.ask.calls == []


def test_a_place_once(hub, tmp_path):
  hub.ask.order = PLACE
  assert hub.step(0.) == 3.
  params = hub.server.params
  assert params.values["NavDestination"] == {"latitude": 45., "longitude": -100.}
  assert hub.ask.status["order"] == "1" and hub.ask.status["going"] == "Work" and hub.ask.status["driving"]
  assert hub.ask.status["map"] is None and hub.ask.routes == [{}]  # no position without a route
  params.remove("NavDestination")  # stopped on the comma
  hub.step(3.)
  CarHub(hub.server, hub.ask, str(tmp_path)).step(6.)  # and after a restart
  assert "NavDestination" not in params.values and hub.ask.status["going"] is None


def test_loop_and_stop(hub):
  hub.ask.order = {"id": "2", "at": 1000, "loop": "Four lefts"}
  hub.step(0.)
  assert hub.ask.status["going"] == "Four lefts" and hub.ask.status["loops"] == ["Four lefts"]
  hub.ask.order = {"id": "3", "at": 1000, "stop": True}
  hub.step(3.)
  assert hub.ask.status["going"] is None and hub.server._loop is None
  hub.ask.order = {"id": "4", "at": 1000, "loop": "Other"}
  hub.step(6.)
  assert "does not know" in hub.ask.status["message"]


def test_yesterdays_place_is_not_used(hub):
  hub.ask.order, hub.ask.now = PLACE, 1000 + 7 * 3600 * 1000
  hub.step(0.)
  assert "NavDestination" not in hub.server.params.values and hub.ask.status["order"] == "1"


def test_a_bad_place_is_tried_once(hub):
  hub.ask.order = {**PLACE, "latitude": 95.}
  assert hub.step(0.) == 3.
  assert "could not use" in hub.ask.status["message"] and "NavDestination" not in hub.server.params.values
  hub.ask.order = {**PLACE, "id": "9"}
  hub.step(3.)
  assert hub.ask.status["going"] == "Work" and hub.ask.status["message"] == ""


def test_tells_only_what_is_new(hub):
  hub.step(0.)
  hub.step(3.)
  assert len(hub.ask.calls) == 4  # and once that there is no route
  hub.step(21.)
  assert len(hub.ask.calls) == 6


def test_no_internet_waits_longer_and_comes_back(hub):
  hub.ask.broken = True
  assert [hub.step(0.) for _ in range(6)] == [6., 12., 24., 48., 60., 60.]
  hub.ask.broken = False
  assert hub.step(0.) == 3.


def drive(hub, line, lat, distance):
  hub.server._nav_route = line
  hub.server._nav_position = {"latitude": lat, "longitude": -100., "bearing": 1.2}
  hub.server._nav_instruction = {"maneuverModifier": "left", "maneuverType": "turn", "maneuverPrimaryText": "Main Street", "maneuverDistance": distance,
                                 "distanceRemaining": 900., "timeRemaining": 60.}


def test_the_map_of_a_route(hub):
  line = [[45., -100.], [45.005, -100.], [45.005, -100.01]]
  roads = [SimpleNamespace(points=p, cls=5, label=n) for p, n in (([[45.005, -100.02], [45.005, -99.98]], "Main Street"), ([[45.1, -100.], [45.1, -100.1]], "Far"),
                                                                  ([[45.005, -100.02], [45.005, -99.98]], "Main Street"), ([[45.0025, -99.999], [45.0025, -99.99]], ""))]
  hub.server._tiles = SimpleNamespace(roads_near=lambda points: roads)
  drive(hub, line, 45.001, 440.)
  assert hub.step(0.) == 1.5
  sent, m = hub.ask.routes[-1], hub.ask.status["map"]
  assert sent["id"] == m["id"] and sent["line"] == line and [x[1] for x in sent["streets"]] == ["Main Street", ""]
  assert (m["at"], m["distance"], m["side"], m["street"], m["left"]) == ([45.001, -100.], 440, "left", "Main Street", 900)
  drive(hub, line, 45.002, 330.)
  hub.step(1.5)
  assert len(hub.ask.routes) == 1 and hub.ask.status["map"]["distance"] == 330  # the streets only once
  hub.server._nav_instruction, hub.server._nav_route = None, []
  hub.step(3.)
  assert hub.ask.routes[-1] == {} and hub.ask.status["map"] is None  # and gone with the route


def test_where_the_car_is_only_for_its_own_page(hub, tmp_path):
  assert hub.here() is None  # no position yet
  hub.server._nav_position = {"latitude": 45.123456, "longitude": -100.1, "bearing": 89.6, "speed": 3.}
  hub.step(0.)
  assert hub.ask.status["here"] == [45.12346, -100.1, 90]
  link = json.loads((tmp_path / "car_hub.json").read_text())
  for more, want in (({"logs": False}, None), ({"logs": False, "here": True}, [45.12346, -100.1, 90]), ({"here": False}, None)):
    (tmp_path / "car_hub.json").write_text(json.dumps(link | more))
    assert hub.here() == want


def test_a_big_route_stays_small(hub):
  line = [[45. + i * .002, -100.] for i in range(400)]
  roads = [SimpleNamespace(points=[[45. + i * .0005, -100.001 + j * .0001 * (j % 2)] for j in range(30)], cls=5, label="Street") for i in range(1600)]
  hub.server._tiles = SimpleNamespace(roads_near=lambda points: roads)
  drive(hub, line, 45.001, 440.)
  t = time.monotonic()
  hub.step(0.)
  assert time.monotonic() - t < 4. and len(json.dumps(hub.ask.routes[-1])) < 290000 and hub.ask.routes[-1]["streets"]


def test_without_maps_the_line_is_enough(hub):
  drive(hub, [[45., -100.], [45.005, -100.]], 45.001, 440.)
  hub.step(0.)
  assert hub.ask.routes[-1]["streets"] == [] and len(hub.ask.routes[-1]["line"]) == 2
