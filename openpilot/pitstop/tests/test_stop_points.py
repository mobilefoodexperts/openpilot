import io
import json
import os
import tempfile
import time
from unittest import mock

import pytest

from openpilot.pitstop import stop_points
from openpilot.pitstop.road_ahead import RoadAheadFinder
from openpilot.pitstop.mapd_tiles import TileStore, tile_key
from openpilot.pitstop.stop_points import LIGHT, STOP, StopsMixin, StopStore, parse, query, stops_ahead
from openpilot.pitstop.tests.test_mapd_tiles import write_tile
from openpilot.pitstop.tests.test_tile_route import RES, SEC, at, line

SQUARE = (46.5, 6.5)
# a residential street east over a bigger road at 300 m, and a small one at 600 m
STREET = ("Quiet Street", "", RES, False, 11., line((0, 0), (0, 300), (0, 600), (0, 900)))
BIG = ("Big Road", "", SEC, False, 13., line((-400, 300), (0, 300), (400, 300)))
SMALL = ("Small Lane", "", RES, False, 11., line((-400, 600), (0, 600), (400, 600)))


@pytest.fixture
def finder():
  with tempfile.TemporaryDirectory() as folder:
    write_tile(folder, SQUARE, [STREET, BIG, SMALL])
    yield RoadAheadFinder(TileStore(folder))


def ahead(finder, east, stops, heading=90., north=0):
  assert finder.look(*at(north, east), heading) is not None
  return stops_ahead(finder.path, finder.crossings, [[*at(n, e), kind, everyone] for n, e, kind, everyone in stops], finder.minor)


def test_the_sign_on_our_side_counts_the_other_way_not(finder):
  signs = [(2, 290, STOP, False), (-2, 310, STOP, False)]  # one before the big road for each way
  assert ahead(finder, 200, signs) == {STOP: pytest.approx(90, abs=2)}
  assert ahead(finder, 400, signs, heading=270.) == {STOP: pytest.approx(90, abs=2)}
  assert ahead(finder, 295, signs) == {}  # past ours, the other one is not for us


def test_a_sign_on_the_crossing_road_is_not_ours(finder):
  assert ahead(finder, 200, [(12, 300, STOP, False), (-12, 300, STOP, False)]) == {}
  assert ahead(finder, 300, [(0, 290, STOP, False), (-12, 300, STOP, False)], heading=0., north=-100) == {STOP: pytest.approx(88, abs=2)}


def test_a_sign_on_the_crossing_itself(finder):
  node = [(0, 300, STOP, False)]
  assert ahead(finder, 200, node) == {STOP: pytest.approx(100, abs=2)}  # ours is the smaller road
  assert ahead(finder, 300, node, heading=0., north=-100) == {}  # theirs is not
  assert ahead(finder, 300, [(0, 300, STOP, True)], heading=0., north=-100) == {STOP: pytest.approx(100, abs=2)}  # all way stop
  assert ahead(finder, 500, [(0, 600, STOP, False)]) == {}  # two equal streets, nobody knows for whom


def test_lights(finder):
  assert ahead(finder, 200, [(0, 300, LIGHT, True)]) == {LIGHT: pytest.approx(100, abs=2)}
  assert ahead(finder, 200, [(0, 288, LIGHT, True), (0, 312, LIGHT, True), (0, 290, STOP, False)]) == {LIGHT: pytest.approx(88, abs=2)}


def test_a_sign_in_the_middle_of_nowhere_is_left_out(finder):
  assert ahead(finder, 350, [(0, 450, STOP, False)]) == {}


def test_parse_and_query():
  data = {"elements": [{"lat": 46.6, "lon": 6.6, "tags": {"highway": "stop"}}, {"lat": 46.5, "lon": 6.7, "tags": {"highway": "traffic_signals"}},
                       {"lat": 46.7, "lon": 6.6, "tags": {"highway": "stop", "stop": "all"}}, {"lat": 1, "lon": 1, "tags": {"highway": "bus_stop"}}]}
  assert parse(data) == [[46.5, 6.7, LIGHT, True], [46.6, 6.6, STOP, False], [46.7, 6.6, STOP, True]]
  with pytest.raises(ValueError):
    parse({"elements": [], "remark": "runtime error: Query timed out"})
  assert "(46.50,6.50,46.75,6.75)" in query(SQUARE)


class Server(StopsMixin):
  def __init__(self, folder, keys, **params):
    self.params = mock.Mock(get_bool=lambda k: params.get(k, True))
    self._tiles = mock.Mock(coverage=lambda: set(keys))
    self._nav_position = {"latitude": 46.6, "longitude": 6.6}
    self._tesla_metered = lambda: False
    self.stops_setup(StopStore(folder), pause=lambda s: None)


def answer(*elements):
  return mock.patch.object(stop_points.urllib.request, "urlopen", side_effect=lambda *a, **k: io.BytesIO(json.dumps({"elements": list(elements)}).encode()))


def test_gets_each_square_once_nearest_first(tmp_path):
  server = Server(str(tmp_path), [(47., 7.), SQUARE])
  with answer({"lat": 46.6, "lon": 6.6, "tags": {"highway": "stop"}}) as get:
    assert server.stops_step() and server.stops_step() and not server.stops_step()
    assert get.call_count == 2 and b"46.50%2C6.50" in get.call_args_list[0].args[0].data
  assert len(server._stops.near((46.6001, 6.6))) == 1
  old = time.time() - 100 * 86400
  os.utime(server._stops.path(SQUARE), (old, old))
  assert server.stops_wanted() == [SQUARE]


@pytest.mark.parametrize("params", [{"StopSignWarning": False}, {"IsOffroad": False}])
def test_only_when_wanted_and_parked(tmp_path, params):
  with answer() as get:
    assert not Server(str(tmp_path), [SQUARE], **params).stops_step()
    assert not get.called


def test_no_internet_waits_and_keeps_the_old_list(tmp_path):
  server = Server(str(tmp_path), [SQUARE])
  server._stops.save(SQUARE, [[46.6, 6.6, STOP, False]])
  os.utime(server._stops.path(SQUARE), (0, 0))
  with mock.patch.object(stop_points.urllib.request, "urlopen", side_effect=OSError) as get:
    assert not server.stops_step() and not server.stops_step()
    assert get.call_count == 1
  assert server._stops.near((46.6, 6.6))


def test_near_the_edge_of_a_square_and_a_damaged_file(tmp_path):
  store = StopStore(str(tmp_path))
  store.save(tile_key(46.6, 6.76), [[46.6, 6.7501, STOP, False]])
  assert len(store.near((46.6, 6.7499))) == 1
  with open(store.path(SQUARE), "w") as f:
    f.write("[[46")
  assert StopStore(str(tmp_path)).near((46.6, 6.6)) == []
