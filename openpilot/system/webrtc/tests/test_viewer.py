import json
import os
import socket
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

import pytest

from openpilot.common.basedir import BASEDIR
from openpilot.system.webrtc import opview_web, webrtcd
from openpilot.system.webrtc.helpers import StreamRequestBody
from openpilot.system.webrtc.viewer import VIEWER_HEADER, check_viewer_request


def body(**kw):
  return StreamRequestBody(**({"sdp": "", "cameras": ["road"], "enabled": True, "bridge_services_out": ["carState", "modelV2"]} | kw))


def test_watching_is_allowed():
  check_viewer_request(body())
  check_viewer_request(body(cameras=["wideRoad"]))


@pytest.mark.parametrize("kw", [{"bridge_services_in": ["testJoystick"]}, {"bridge_services_in": ["carState"]}, {"raw": True},
                                {"cameras": ["driver"]}, {"cameras": ["road", "driver"]}, {"cameras": []}])
def test_anything_else_is_refused(kw):
  with pytest.raises(PermissionError):
    check_viewer_request(body(**kw))


def test_unknown_service_is_named_for_the_app():
  with pytest.raises(KeyError, match="'can'"):
    check_viewer_request(body(bridge_services_out=["carState", "can"]))


class FakeParams:
  on: set[str] = set()

  def get_bool(self, key):
    with open(os.path.join(BASEDIR, "openpilot", "common", "params_keys.h")) as f:
      assert f'{{"{key}",' in f.read(), key  # the real one raises for a key it doesn't know
    return key in self.on


async def _stream(state, raw_body, content_type, remote=False):
  return webrtcd._json_response({"remote": remote})


@pytest.fixture
def server(monkeypatch):
  monkeypatch.setattr(webrtcd, "Params", FakeParams)
  monkeypatch.setattr(webrtcd, "handle_get_stream", _stream)
  monkeypatch.setattr(webrtcd.WebrtcdHandler, "_run", lambda self, coro: _finish(coro))
  s = webrtcd.WebrtcdHTTPServer(("127.0.0.1", 0), webrtcd.WebrtcdHandler)
  s.state = None
  threading.Thread(target=s.serve_forever, daemon=True).start()
  yield f"http://127.0.0.1:{s.server_address[1]}"
  s.shutdown()


def _finish(coro):
  try:
    coro.send(None)
  except StopIteration as e:
    return e.value
  raise AssertionError("still running")


def post(url, headers=None, data=b"{}", method="POST"):
  req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} | (headers or {}), method=method)
  try:
    with urllib.request.urlopen(req, timeout=5) as r:
      return r.status, json.loads(r.read()), r.headers
  except urllib.error.HTTPError as e:
    return e.code, e.read(), e.headers


def test_proxied_requests_count_as_remote(server):
  assert post(f"{server}/stream")[1] == {"remote": False}
  assert post(f"{server}/stream", {VIEWER_HEADER: "1"})[1] == {"remote": True}


def test_viewer_only_gets_stream(server, monkeypatch):
  assert post(f"{server}/notify", {VIEWER_HEADER: "1"})[0] == 403
  assert post(f"{server}/notify", {VIEWER_HEADER: "1"}, data=b"")[0] == 403


def test_a_website_with_its_own_name_is_refused(server):
  assert post(f"{server}/stream", {VIEWER_HEADER: "1", "Host": "evil.com"})[0] == 403
  assert post(f"{server}/stream", {VIEWER_HEADER: "1", "Host": "192.168.1.5:5001"})[0] == 200


def test_a_huge_body_is_not_read(server):
  host, port = server.removeprefix("http://").split(":")
  for length in (str(10 ** 12), "-1"):
    with socket.create_connection((host, int(port)), timeout=5) as s:
      s.sendall(f"POST /stream HTTP/1.1\r\nHost: {host}\r\nContent-Type: application/json\r\nContent-Length: {length}\r\n\r\n".encode())
      answer = b""
      while chunk := s.recv(4096):  # ends: the connection is closed, so the rest is never read as another request
        answer += chunk
      assert b" 500 " in answer


def test_other_websites_get_no_permission(server):
  status, _, headers = post(f"{server}/stream", {"Origin": "https://example.com"}, method="OPTIONS")
  assert status == 405 and "Access-Control-Allow-Origin" not in headers


@pytest.mark.parametrize("on,remote,kw,refused", [
  ({"OpviewEnabled"}, True, {"bridge_services_in": ["testJoystick"]}, PermissionError),
  ({"OpviewEnabled", "BridgeEnabled"}, True, {"bridge_services_in": ["testJoystick"]}, PermissionError),
  ({"OpviewEnabled"}, True, {"raw": True}, PermissionError),
  ({"OpviewEnabled"}, True, {}, None),
  ({"OpviewEnabled"}, False, {}, "onroad"),  # comma connect while driving
  ({"OpviewEnabled", "IsOffroad"}, False, {}, None),  # comma connect while parked
  (set(), False, {}, None),
])
def test_who_may_start_a_stream(monkeypatch, on, remote, kw, refused):
  import asyncio
  monkeypatch.setattr(FakeParams, "on", on)
  monkeypatch.setattr(webrtcd, "Params", FakeParams)

  class Started(Exception):
    pass

  def session(_body, viewer):
    assert viewer is remote
    raise Started

  monkeypatch.setattr(webrtcd, "StreamSession", session)
  raw = json.dumps({"sdp": "", "cameras": ["road"], "enabled": True, "bridge_services_out": ["carState"]} | kw).encode()

  async def run():
    return await webrtcd.handle_get_stream(webrtcd.ServerState(), raw, "application/json", remote)

  if refused == "onroad":
    assert json.loads(asyncio.run(run())[1])["error"] == "onroad"
  else:
    with pytest.raises(refused or Started):
      asyncio.run(run())


def test_web_app_marks_and_checks_what_it_passes_on(tmp_path, monkeypatch):
  seen = []

  class Upstream(BaseHTTPRequestHandler):
    def do_POST(self):
      seen.append((self.headers.get(VIEWER_HEADER), self.rfile.read(int(self.headers["Content-Length"]))))
      self.send_response(200)
      self.send_header("Content-Length", "2")
      self.end_headers()
      self.wfile.write(b"{}")

    def log_message(self, *args):
      pass

  up = HTTPServer(("127.0.0.1", 0), Upstream)
  threading.Thread(target=up.serve_forever, daemon=True).start()
  monkeypatch.setattr(opview_web, "WEBRTCD", f"http://127.0.0.1:{up.server_address[1]}/stream")
  web = ThreadingHTTPServer(("127.0.0.1", 0), lambda *a: opview_web.Handler(*a, directory=str(tmp_path)))
  threading.Thread(target=web.serve_forever, daemon=True).start()
  try:
    url = f"http://127.0.0.1:{web.server_address[1]}/stream"
    assert post(url)[0] == 200 and seen == [("1", b"{}")]
    assert post(url, {"Content-Type": "text/plain"})[0] == 415  # what another website could send
    assert len(seen) == 1
  finally:
    web.shutdown()
    up.shutdown()
