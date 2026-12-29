import struct
import subprocess
from types import SimpleNamespace

import pytest

from openpilot.pitstop import tesla_wifi, wifi_interface
from openpilot.pitstop.tesla_wifi import NAME, TeslaWifi


class Comma:
  """nmcli, and the interfaces."""
  def __init__(self, tethering=False, broken=False):
    self.tethering, self.broken, self.up, self.saved, self.ap0, self.calls = tethering, broken, False, False, False, []

  def nmcli(self, *args, timeout=5):
    self.calls.append(args)
    if args[0] == "-s":
      return "weedle-abcd\npass\\:word1\n"
    if args[:4] == ("-t", "-f", "NAME", "connection"):
      return "Home\n" + (NAME + "\n" if (self.up if "--active" in args else self.saved) else "")
    if args[:2] == ("connection", "add"):
      self.saved = True
    elif args[:2] == ("connection", "up"):
      if self.broken:
        raise subprocess.CalledProcessError(4, ["nmcli", *args])
      self.up = True
    elif args[:2] == ("connection", "delete"):
      self.up = self.saved = False
    return ""

  def interface(self, action):
    self.ap0 = action == "add"


@pytest.fixture
def comma(monkeypatch):
  c = Comma()
  monkeypatch.setattr(tesla_wifi, "_nmcli", c.nmcli)
  monkeypatch.setattr(tesla_wifi, "interface", c.interface)
  monkeypatch.setattr(tesla_wifi, "interface_exists", lambda: c.ap0)
  monkeypatch.setattr(tesla_wifi, "hotspot_active", lambda: c.tethering)
  monkeypatch.setattr(tesla_wifi, "connection_gateway", lambda: "100.100.0.1")
  return c


def switch(on):
  return SimpleNamespace(get_bool=lambda key: on and key == "TeslaWifi")


def test_on_beside_the_own_connection(comma):
  TeslaWifi(switch(True)).step()
  assert comma.up and comma.ap0
  add = next(c for c in comma.calls if c[:2] == ("connection", "add"))
  values = dict(zip(add[2::2], add[3::2], strict=True))
  assert values["ifname"] == "ap0" and values["ssid"] == "weedle-abcd-tesla" and values["wifi-sec.psk"] == "pass:word1"
  assert values["save"] == "no" and values["ipv4.addresses"] == "100.100.0.1/24"
  assert not any("wlan0" in c or "Home" in c for c in comma.calls)  # the connection it is on stays alone


def test_does_nothing_when_off_or_already_on(comma):
  TeslaWifi(switch(False)).step()
  assert comma.calls == [] and not comma.ap0
  t = TeslaWifi(switch(True))
  t.step()
  n = len(comma.calls)
  t.step()
  assert len(comma.calls) == n + 1  # only a look


def test_goes_away_with_the_switch_and_for_tethering(comma):
  TeslaWifi(switch(True)).step()
  TeslaWifi(switch(False)).step()
  assert not comma.up and not comma.saved and not comma.ap0
  TeslaWifi(switch(True)).step()
  comma.tethering = True
  t = TeslaWifi(switch(True))
  t.step()
  assert not comma.up and not comma.ap0
  comma.tethering = False
  t.step()
  assert comma.up


def test_a_failure_cleans_up_and_waits(comma, caplog):
  comma.broken = True
  t = TeslaWifi(switch(True))
  tries = []
  for i in range(200):
    n = len(comma.calls)
    t.step()
    if len(comma.calls) > n:
      tries.append(i)
      assert not comma.ap0 and not comma.saved
  assert len(tries) < 9 and tries[1] - tries[0] == 3 and tries[-1] - tries[-2] == 61
  assert "pass:word1" not in caplog.text


def test_message_layout():
  m = wifi_interface.message(26, 7, 5, wifi_interface.attr(4, b"ap0\0"))
  assert struct.unpack_from("IHHII", m) == (len(m), 26, 5, 1, 0) and m[16:20] == bytes([7, 1, 0, 0]) and len(m) % 4 == 0
  assert wifi_interface.attrs(m[20:]) == {4: b"ap0\0"}
