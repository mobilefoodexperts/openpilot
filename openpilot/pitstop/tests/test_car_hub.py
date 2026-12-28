import json

import pytest

from openpilot.pitstop import nav_loops, navigation
from openpilot.pitstop.car_hub import SLOWEST, CarHub
from openpilot.pitstop.tests.test_navigation import FakeParams, Server

KEY = "k" * 43
PLACE = {"id": "1", "at": 1000, "name": "Work", "address": "Main Street", "latitude": 45., "longitude": -100.}


class Box:
  def __init__(self):
    self.order, self.now, self.status, self.calls, self.broken = None, 2000, None, [], False

  def __call__(self, url, key, body=None):
    self.calls.append((url, key))
    if self.broken:
      raise OSError("no internet")
    if url.endswith("/order"):
      return {"order": self.order, "now": self.now}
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
  assert "45" not in json.dumps(hub.ask.status) and "100" not in json.dumps(hub.ask.status)  # no position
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
  assert len(hub.ask.calls) == 3
  hub.step(21.)
  assert len(hub.ask.calls) == 5


def test_no_internet_waits_longer_and_comes_back(hub):
  hub.ask.broken = True
  assert [hub.step(0.) for _ in range(6)] == [6., 12., 24., 48., 60., 60.]
  hub.ask.broken = False
  assert hub.step(0.) == 3.
