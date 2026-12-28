import json
import math
from types import SimpleNamespace

import pytest

from openpilot.pitstop import nav_loops
from openpilot.pitstop.nav_loops import evenly, lap_from, meters
from openpilot.pitstop.tests.test_navigation import FakeParams, Server, request, run

LAT, LON = 45., -100.
E = math.cos(math.radians(LAT))
SQUARE = [[LAT, LON], [LAT, LON - 600 / 111195 / E], [LAT - 300 / 111195, LON - 600 / 111195 / E], [LAT - 300 / 111195, LON]]  # west first, all lefts


def at(north, east):
  return LAT + north / 111195, LON + east / 111195 / E


def place(north, east, bearing):
  lat, lon = at(north, east)
  return {"latitude": lat, "longitude": lon, "bearing": bearing}


@pytest.fixture
def server(tmp_path, monkeypatch):
  monkeypatch.setattr(nav_loops, "PITSTOP_DATA_DIR", str(tmp_path))
  monkeypatch.setattr(nav_loops, "build_route", lambda points, tiles: {"routes": [{"points": points}]})
  (tmp_path / "nav_loops.json").write_text(json.dumps([{"name": "Four lefts", "points": SQUARE}]))
  s = Server(FakeParams({"NavDestination": {"latitude": 1., "longitude": 2.}}))
  s._tiles = SimpleNamespace()
  return s


def test_lap_goes_once_around_from_the_car():
  for north, east, bearing in ((3, -200, 270), (-150, -604, 180), (-303, -300, 90), (-150, 4, 0)):
    lap = lap_from(SQUARE, at(north, east), bearing)
    assert meters(lap[0], at(north, east)) < 12
    length = sum(meters(a, b) for a, b in zip(lap, lap[1:], strict=False))
    assert 1740 < length < 1775 and 39 < meters(lap[-1], lap[0]) < 60
  assert len(evenly(SQUARE)) == pytest.approx(180, abs=4)


def test_not_beside_it_and_not_the_other_way():
  assert lap_from(SQUARE, at(3, -200), 90) is None
  assert lap_from(SQUARE, at(60, -200), 270) is None
  assert lap_from(SQUARE, at(3, -200), None) is None


def test_waits_starts_and_goes_around_again(server):
  assert run(server.handle_nav_loop(request("POST", "/api/nav/loops/0", match_info={"number": "0"})))["name"] == "Four lefts"
  assert "NavDestination" not in server.params.values
  assert not server.loop_step(place(500, 0, 180), None) and server.loop_status() == {"names": ["Four lefts"], "active": "Four lefts", "lap": 0}
  assert not server.loop_step(None, None)
  assert server.loop_step(place(2, -100, 270), None)
  first = server.params.values["NavRouteOverride"]
  assert first["destination"] == server.params.values["NavDestination"] and first["source"] == "loop"
  assert not server.loop_step(place(2, -120, 270), 1700.) and not server.loop_step(place(2, -120, 270), None)
  assert server.loop_step(place(2, -30, 270), 80.)
  assert server.loop_status()["lap"] == 2 and server.params.values["NavDestination"] != first["destination"]


def test_ends_with_the_route(server):
  start = request("POST", "/api/nav/loops/0", match_info={"number": "0"})
  for end in (lambda: server._nav_clear_destination(), lambda: server.params.put("NavDestination", {"latitude": 3., "longitude": 4.}),
              lambda: server.params.remove("NavDestination")):
    run(server.handle_nav_loop(start))
    assert server.loop_step(place(2, -100, 270), None)
    end()
    assert not server.loop_step(place(2, -30, 270), 10.) and server.loop_status()["active"] is None


def test_no_file_no_button(server, tmp_path):
  for text in ("", "{", "[1]", "{}", "[{}]"):
    (tmp_path / "nav_loops.json").write_text(text)
    assert server.loop_status()["names"] == []
