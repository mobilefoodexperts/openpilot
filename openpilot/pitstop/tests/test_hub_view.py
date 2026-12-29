import json
from types import SimpleNamespace

import pytest

from openpilot.pitstop.hub_view import EVERY, IDLE, WATCHED, HubView, pack
from openpilot.pitstop.tests.test_navigation import FakeParams, Server

TEXT = json.dumps({"v": 5., "sure": .6, "more": {"x": 1}, "draw": {"path": [[[.12345, .5]] * 5, []],
                                                            "lanes": [[.1, [[0., 0.]]], [.9, [[.5, .5]] * 4]], "edges": []}})


def unpack(data):
  n = int.from_bytes(data[:4], "big")
  return json.loads(data[4:4 + n]), data[4 + n:]


@pytest.fixture
def view(tmp_path):
  (tmp_path / "car_hub.json").write_text(json.dumps({"url": "https://hub.dev/", "key": "k" * 43}))
  calls = []

  def line(url, key, method, data=None):
    calls.append((method, data))
    if view.broken:
      raise OSError("no internet")
    return {"ok": True, "view": view.open}
  view = HubView(Server(FakeParams({"IsOffroad": False})), SimpleNamespace(take=lambda cam: (TEXT, b"jpg"), cost=.01), line, str(tmp_path))
  view.calls, view.open, view.broken = calls, True, False
  return view


def test_only_while_the_page_is_open(view):
  assert view.step(100.) == IDLE and view.calls == []
  view.server.hub_watched = 100.
  for t in (100., 109., 118.):  # every answer says it is still open
    assert 0. < view.step(t) <= EVERY
  view.open = False
  view.step(119.)
  view.step(120.)
  view.step(121.)
  assert [m for m, _ in view.calls] == ["POST"] * 4 + ["DELETE"]


def test_the_car_off_or_no_news_ends_it(view):
  view.server.hub_watched = 100.
  view.step(100.)
  view.server.params.values["IsOffroad"] = True
  view.step(101.)
  assert view.calls[-1][0] == "DELETE"
  view.server.params.values["IsOffroad"] = False
  n = len(view.calls)
  view.server.hub_watched = 100.
  assert view.step(100. + WATCHED) == IDLE and len(view.calls) == n


def test_slower_without_internet_or_when_busy(view):
  view.server.hub_watched = 100.
  view.broken = True
  waits = [view.step(100.) for _ in range(6)]
  assert waits == sorted(waits) and waits[0] > EVERY and waits[-1] <= 8.
  view.broken, view.feed.cost = False, .2
  assert view.step(100.) >= 2.


def test_pack():
  head, jpg = unpack(pack(TEXT, b"jpg"))
  assert jpg == b"jpg" and "more" not in head and head["sure"] == .6
  assert head["draw"]["path"][0] == [[.123, .5]] * 3 and [p for p, _ in head["draw"]["lanes"]] == [.9]


def test_a_clean_picture_of_a_noisy_night():
  import io

  import numpy as np
  from PIL import Image

  from openpilot.pitstop.drive_view import frame_to_clean_jpeg, frame_to_jpeg
  from openpilot.pitstop.tests.test_cameras import nv12
  buf = nv12(1344, 760, 1408, 40, 120, 135)
  data = np.array(buf.data, dtype=np.uint8)
  noise = np.random.default_rng(0).normal(0, 12, buf.uv_offset)
  data[:buf.uv_offset] = (data[:buf.uv_offset] + noise).clip(0, 255)
  noisy = SimpleNamespace(width=buf.width, height=buf.height, stride=buf.stride, uv_offset=buf.uv_offset, data=data)

  def spread(jpg):
    img = Image.open(io.BytesIO(jpg))
    assert img.size == (672, 380)
    y, u, v = (np.asarray(p, dtype=float) for p in img.convert("YCbCr").split())
    assert abs(y.mean() - 40) < 3 and abs(u.mean() - 120) < 3 and abs(v.mean() - 135) < 3
    return y.std()
  clean, skipped = frame_to_clean_jpeg(noisy, 2, 50), frame_to_jpeg(noisy, 2, 50)
  assert spread(clean) < .7 * spread(skipped) and len(clean) < len(skipped)
