import json
import os
import urllib.error
from types import SimpleNamespace

import pytest

from openpilot.pitstop.hub_logs import A_DAY, EVERY, FULL, MAX_BYTES, HubLogs
from openpilot.pitstop.tests.test_navigation import FakeParams, Server

KEY = "k" * 43
OLD, NEW = "000000ab--0123456789", "000000ac--0123456789"
NOW = 1_800_000_000.


@pytest.fixture
def logs(tmp_path):
  (tmp_path / "car_hub.json").write_text(json.dumps({"url": "https://hub.dev/", "key": KEY}))
  for name in (f"{OLD}--0", f"{NEW}--10", f"{NEW}--2", f"{NEW}--0"):
    add(tmp_path, name)
  out = []
  server = Server(FakeParams({"IsOffroad": True}))
  server._drive_report = SimpleNamespace(load=lambda n: reports)
  reports, told = [], []
  h = HubLogs(server, lambda *a: out.append(a), str(tmp_path), str(tmp_path / "logs"),
              lambda url, key, body: told.append((url, body)))
  h.out, h.reports, h.told = out, reports, told
  return h


def add(tmp_path, name, size=10, age=60., file="qlog.zst"):
  folder = tmp_path / "logs" / name
  folder.mkdir(parents=True, exist_ok=True)
  (folder / file).write_bytes(b"x" * size)
  os.utime(folder / file, (NOW - age, NOW - age))


def test_the_last_drive_first_and_each_once(logs, tmp_path):
  for _ in range(6):
    logs.step(NOW)
  assert [o[2] for o in logs.out] == [f"{NEW}--0", f"{NEW}--2", f"{NEW}--10", f"{OLD}--0"]
  assert logs.out[0][:2] == ("https://hub.dev", KEY)
  again = HubLogs(logs.server, logs.send, str(tmp_path), logs.logs)
  assert again.step(NOW) == EVERY and len(logs.out) == 4


def test_reports_go_first_and_again_when_they_grew(logs):
  logs.reports += [{"name": "b", "minutes": 3.}, {"name": "a", "minutes": 9.}]
  for _ in range(3):
    logs.step(NOW)
  assert [b["name"] for _, b in logs.told] == ["a", "b"] and logs.told[0][0] == "https://hub.dev/report" and len(logs.out) == 1
  logs.reports[0] = {"name": "b", "minutes": 4.}
  logs.step(NOW)
  assert len(logs.told) == 3


def test_never_while_the_car_is_on_or_without_a_link(logs, tmp_path):
  logs.server.params.values["IsOffroad"] = False
  assert logs.step(NOW) == EVERY
  logs.server.params.values["IsOffroad"] = True
  (tmp_path / "car_hub.json").unlink()
  assert logs.step(NOW) == EVERY and logs.out == []


def test_the_video_of_a_drive_only_when_asked(logs, tmp_path):
  logs.sent = logs.waiting(NOW)
  for n in (0, 2, 10):
    add(tmp_path, f"{NEW}--{n}", file="qcamera.ts")
  add(tmp_path, f"{OLD}--0", file="qcamera.ts")
  assert logs.step(NOW) == EVERY and logs.out == []
  have = {f"{NEW}--2"}
  logs.tell = lambda url, key, body: {"have": url.rpartition("=")[2] in have}
  logs.server.hub_want = {"route": NEW, "at": 1}
  for _ in range(5):
    logs.step(NOW)
  assert [o[2:] for o in logs.out] == [(f"{NEW}--0", b"x" * 10, "video"), (f"{NEW}--10", b"x" * 10, "video")]
  logs.server.hub_want = {"route": "../../etc", "at": 2}
  assert logs.video() is None
  logs.server.hub_want = {"route": NEW, "at": 3}
  logs.server.params.values["IsOffroad"] = False
  assert logs.step(NOW) == EVERY and len(logs.out) == 2


def test_a_mailbox_only_for_reports(logs, tmp_path):
  (tmp_path / "car_hub.json").write_text(json.dumps({"url": "https://hub.dev/", "key": KEY, "logs": False}))
  logs.reports.append({"name": "a", "minutes": 9.})
  assert [logs.step(NOW), logs.step(NOW)] == [0.5, EVERY]
  assert len(logs.told) == 1 and logs.out == []


def test_what_stays_home(logs, tmp_path):
  logs.sent = logs.waiting(NOW)
  add(tmp_path, "000000ad--0123456789--0", age=13 * 3600.)
  add(tmp_path, "000000ad--0123456789--1", size=MAX_BYTES + 1)
  add(tmp_path, "000000ad--0123456789--2", size=0)
  add(tmp_path, "000000ad--0123456789--3")
  add(tmp_path, "000000ad--0123456789--3", file="rlog.lock")
  add(tmp_path, "000000ad--0123456789--4", file="fcamera.hevc")
  add(tmp_path, "boot")
  assert logs.waiting(NOW) == []


def test_tries_again_and_keeps_to_the_day(logs):
  good = logs.send

  def broken(*a):
    raise urllib.error.URLError("no internet")
  logs.send = broken
  assert logs.step(NOW) > EVERY and logs.sent == []
  logs.send = good
  logs.spent = [(NOW, A_DAY)]
  assert logs.step(NOW) == FULL and logs.out == []
  assert logs.step(NOW + 25 * 3600.) == EVERY  # by then the logs are old
  logs.spent = []
  logs.step(NOW)
  assert len(logs.sent) == 1
