import socket
import sys
import types

import pytest

from openpilot.common.local_network import SIOCGIFADDR, own_host, wifi_address


@pytest.mark.parametrize("address", ["192.168.68.71", "100.100.0.1", None])
def test_wifi_or_hotspot_address(monkeypatch, address):
  asked = []

  def ioctl(fd, request, arg):
    asked.append((request, arg[:5]))
    if address is None:
      raise OSError(99, "no address")
    return arg[:16] + b"\x02\x00\x00\x00" + socket.inet_aton(address) + arg[24:]
  monkeypatch.setitem(sys.modules, "fcntl", types.SimpleNamespace(ioctl=ioctl))
  assert wifi_address() == address
  assert asked == [(SIOCGIFADDR, b"wlan0")]


def test_own_host():
  for host in ("192.168.1.5", "100.100.0.1:80", "localhost:8080", "comma-abc.local", "comma.local.", "comma", "[::1]:8080", "comma.lan", "comma.fritz.box"):
    assert own_host(host), host
  for host in ("evil.com", "192.168.1.5.evil.com", "comma.local.evil.com", "fritz.box.evil.com", "", "[", "evil.com."):
    assert not own_host(host), host
