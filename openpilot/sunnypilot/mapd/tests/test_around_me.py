import io
import json
import os
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openpilot.common.basedir import BASEDIR
from openpilot.sunnypilot.mapd import around_me, tile_download
from openpilot.sunnypilot.mapd.around_me import AroundMe, remove_other_tiles

HOME = {"latitude": 43.5, "longitude": -96.7}


KNOWN = ("OsmAroundKm", "IsOffroad", "NetworkMetered", "LastGPSPositionFused", "OsmDownloadPending", "OSMDownloadProgress", "OsmDownloadedDate",
         "OsmLocal", "OsmLocationName", "OsmLocationTitle", "OsmStateName", "OsmStateTitle")


class FakeParams(dict):
  def get(self, key, default=None):
    assert key in KNOWN  # each one is checked against params_keys.h below
    return super().get(key, default)

  def get_bool(self, key):
    return bool(self.get(key))

  def put(self, key, value, block=False):
    assert key in KNOWN
    self[key] = value

  put_bool = put

  def remove(self, key):
    self.pop(key, None)


@pytest.fixture
def server(monkeypatch):
  """A stand-in map server: every tile is a small archive, except the ones in bad."""
  bad: set[str] = set()

  class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
      lat, lon = self.path.strip("/").removesuffix(".tar.gz").split("/")
      if f"{lat}/{lon}" in bad:
        self.send_error(500)
        return
      buf = io.BytesIO()
      with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name in (f"offline/{lat}/{lon}/roads", "../evil"):
          info = tarfile.TarInfo(name)
          info.size = 4
          tar.addfile(info, io.BytesIO(b"road"))
      self.send_response(200)
      self.send_header("Content-Length", str(buf.tell()))
      self.end_headers()
      self.wfile.write(buf.getvalue())

    def log_message(self, *args):
      pass

  s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
  threading.Thread(target=s.serve_forever, daemon=True).start()
  monkeypatch.setattr(tile_download, "TILE_URL", f"http://127.0.0.1:{s.server_address[1]}/{{lat}}/{{lon}}.tar.gz")
  monkeypatch.setattr(tile_download.time, "sleep", lambda s: None)
  monkeypatch.setattr(around_me, "MIN_FREE_BYTES", 0)
  monkeypatch.setattr(around_me, "MIN_FREE_PART", 0)
  yield bad
  s.shutdown()


def setup(tmp_path, km=160, **kw):
  params = FakeParams({"OsmAroundKm": km, "IsOffroad": True, "LastGPSPositionFused": json.dumps(HOME), "OsmStateName": "SD"} | kw)
  old = tmp_path / "offline" / "30" / "-100"
  old.mkdir(parents=True)
  (old / "roads").write_text("old")
  now = [0.]
  return params, AroundMe(params, str(tmp_path), clock=lambda: now[0]), now


def finish(a):
  a.update()
  a.thread.join(20)


def test_the_keys_are_real():
  with open(os.path.join(BASEDIR, "openpilot", "common", "params_keys.h")) as f:
    keys = f.read()
  assert all(f'{{"{key}",' in keys for key in KNOWN)


@pytest.mark.parametrize("change", [{"IsOffroad": False}, {"NetworkMetered": True}, {"OsmAroundKm": 0}])
def test_stops_when_you_drive_off_or_cancel(tmp_path, server, monkeypatch, change):
  params, a, _ = setup(tmp_path)
  progress = a._progress

  def after_the_first(done, failed, total):
    progress(done, failed, total)
    if done == 1:
      params.update(change)
  monkeypatch.setattr(a, "_progress", after_the_first)
  finish(a)
  assert (tmp_path / "offline" / "30" / "-100" / "roads").read_text() == "old"  # nothing replaced
  assert params["OsmStateName"] == "SD" and len(a.have) == 1
  if "OsmAroundKm" in change:
    return
  params.update({"IsOffroad": True, "NetworkMetered": False})
  seen = []
  monkeypatch.setattr(a, "_progress", lambda *p: seen.append(p[0]))
  finish(a)
  assert seen[0] == 1 and "OsmAroundKm" not in params  # goes on where it was


def test_maps_deleted_in_between_are_fetched_again(tmp_path, server):
  params, a, _ = setup(tmp_path)
  a.have = {(42, -98)}  # from a download that was stopped, and then the maps were deleted
  finish(a)
  assert (tmp_path / "offline" / "42" / "-98" / "roads").exists() and "OsmAroundKm" not in params


def test_full_disk_waits_and_goes_on(tmp_path, server, monkeypatch):
  params, a, _ = setup(tmp_path)
  monkeypatch.setattr(around_me, "MIN_FREE_PART", 2)  # more than there is
  a.update()
  assert not a.busy and params["OsmAroundKm"] == 160  # still asked for
  monkeypatch.setattr(around_me, "MIN_FREE_PART", 0)
  a.next_try = float("-inf")
  finish(a)
  assert "OsmAroundKm" not in params


def test_a_restart_does_not_start_over(tmp_path, server):
  params, a, _ = setup(tmp_path)
  a.have = {(42, -98)}
  a._save_have()
  assert AroundMe(params, str(tmp_path)).have == {(42, -98)}
  finish(a)
  assert AroundMe(params, str(tmp_path)).have == set()
  (tmp_path / "around_tiles").write_text("{broken")
  assert AroundMe(params, str(tmp_path)).have == set()


def test_waits_for_mapds_own_download(tmp_path):
  _, a, _ = setup(tmp_path)
  a.mapd_downloading = lambda: True
  a.update()
  assert a.thread is None


def test_tiles_cover_the_circle():
  tiles = tile_download.tiles_around(HOME["latitude"], HOME["longitude"], 160)
  assert tiles[0] == (42, -98) and 4 <= len(tiles) <= 9


def test_downloads_then_replaces_the_old_maps(tmp_path, server):
  params, a, _ = setup(tmp_path)
  finish(a)
  assert (tmp_path / "offline" / "42" / "-98" / "roads").read_bytes() == b"road"
  assert not (tmp_path / "offline" / "30" / "-100").exists()
  assert not (tmp_path.parent / "evil").exists()
  assert "OsmAroundKm" not in params and "OsmStateName" not in params and params["OsmLocal"]
  assert params["OSMDownloadProgress"]["downloaded_files"] == params["OSMDownloadProgress"]["total_files"] > 0


def test_a_failure_keeps_the_old_maps_and_tries_again(tmp_path, server):
  params, a, now = setup(tmp_path)
  server.add("42/-98")
  finish(a)
  assert (tmp_path / "offline" / "30" / "-100" / "roads").read_text() == "old"
  assert params["OsmAroundKm"] == 160 and params["OsmStateName"] == "SD"
  server.clear()
  first = a.thread
  a.update()
  assert a.thread is first  # not yet
  now[0] = around_me.RETRY_S + 1
  finish(a)
  assert "OsmAroundKm" not in params


@pytest.mark.parametrize("kw", [{"IsOffroad": False}, {"NetworkMetered": True}, {"km": 0}])
def test_waits_until_parked_on_wifi(tmp_path, kw):
  _, a, _ = setup(tmp_path, **kw)
  a.update()
  assert a.thread is None


def test_without_a_position_it_gives_up(tmp_path):
  params, a, _ = setup(tmp_path)
  del params["LastGPSPositionFused"]
  a.update()
  assert a.thread is None and "OsmAroundKm" not in params


def test_other_folders_are_left_alone(tmp_path):
  for p in ("42/-98", "42/-96", "notes/x"):
    os.makedirs(tmp_path / "offline" / p)
  remove_other_tiles(str(tmp_path), [(42, -98)])
  assert sorted(os.listdir(tmp_path / "offline")) == ["42", "notes"] and os.listdir(tmp_path / "offline" / "42") == ["-98"]
