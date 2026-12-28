import socket
import sys
import types

import pytest


@pytest.fixture
def wifi(monkeypatch):
  asked = []

  def ioctl(fd, request, arg):
    asked.append((request, arg[:5]))
    if wifi.address is None:
      raise OSError(99, "no address")
    return arg[:16] + b"\x02\x00\x00\x00" + socket.inet_aton(wifi.address) + arg[24:]

  wifi = types.SimpleNamespace(address=None, asked=asked)
  monkeypatch.setitem(sys.modules, "fcntl", types.SimpleNamespace(ioctl=ioctl))
  return wifi


@pytest.mark.parametrize("address", ["192.168.68.71", "100.100.0.1", None])
def test_wifi_or_hotspot_address(wifi, address):
  from openpilot.selfdrive.ui.mici.layouts.settings.drive_view import SIOCGIFADDR, wifi_address
  wifi.address = address
  assert wifi_address() == address
  assert wifi.asked == [(SIOCGIFADDR, b"wlan0")]
