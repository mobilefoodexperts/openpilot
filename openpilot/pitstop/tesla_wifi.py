"""
Tesla Wi-Fi: the comma stays on its Wi-Fi (a phone's hotspot in the car) and shares its own at the same time, so the Tesla's browser can open
http://100.100.0.1/tesla. The Tesla refuses addresses of a phone's hotspot. comma's own tethering is one or the other.

A second interface next to wlan0, with the password and address of the comma's tethering and its name plus -tesla (with the same name the device's
network menu would take one for the other). It lives in memory only, and steps back while comma's own tethering is on. Tried on a comma four on Dec 28, 2026.
"""
import logging
import os
import subprocess
import sys

from .constants import DEFAULT_GATEWAY
from .extra_settings import _nmcli
from .hotspot import CONNECTION, _unescape, connection_gateway, hotspot_active

logger = logging.getLogger("pitstop")

PARAM = "TeslaWifi"
INTERFACE = "ap0"
NAME = "TeslaWifi"
CHECK_EVERY = 5.  # s
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wifi_interface.py")


def interface_exists() -> bool:
  return os.path.exists(f"/sys/class/net/{INTERFACE}")


def interface(action: str) -> None:
  subprocess.run(["sudo", sys.executable, SCRIPT, action, INTERFACE], check=True, capture_output=True, timeout=10)


def running() -> bool:
  return NAME in _nmcli("-t", "-f", "NAME", "connection", "show", "--active").splitlines()


def known() -> bool:
  return NAME in _nmcli("-t", "-f", "NAME", "connection", "show").splitlines()


def start() -> None:
  lines = _nmcli("-s", "-g", "802-11-wireless.ssid,802-11-wireless-security.psk", "connection", "show", CONNECTION).splitlines()
  ssid, password = ([_unescape(line) for line in lines] + ["", ""])[:2]
  if not ssid or len(password) < 8:
    raise ValueError("the comma's tethering has no name or password yet")
  ssid = ssid[:26] + "-tesla"
  if not interface_exists():
    interface("add")
  if known():
    _nmcli("connection", "delete", NAME)
  _nmcli("device", "set", INTERFACE, "managed", "yes")
  _nmcli("connection", "add", "save", "no", "type", "wifi", "ifname", INTERFACE, "con-name", NAME, "autoconnect", "no", "ssid", ssid,
         "mode", "ap", "802-11-wireless.band", "bg", "ipv4.method", "shared", "ipv4.addresses", f"{connection_gateway() or DEFAULT_GATEWAY}/24",
         "ipv6.method", "disabled", "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password)
  _nmcli("connection", "up", NAME, timeout=30)
  logger.info("[WIFI] Tesla Wi-Fi on, next to the comma's own connection")


def stop() -> None:
  if known():
    _nmcli("connection", "delete", NAME)
  if interface_exists():
    interface("del")
  logger.info("[WIFI] Tesla Wi-Fi off")


class TeslaWifi:
  def __init__(self, params):
    self.params = params
    self.failures = 0
    self.wait = 0

  def step(self) -> None:
    """Every CHECK_EVERY s. After a failure it waits longer each time: Wi-Fi trouble must not become a loop."""
    if self.wait > 0:
      self.wait -= 1
      return
    try:
      if self.params.get_bool(PARAM) and not hotspot_active():
        if not running():
          start()
      elif interface_exists():
        stop()
      self.failures = 0
    except (OSError, subprocess.SubprocessError, ValueError) as e:
      self.failures += 1
      self.wait = min(2 ** self.failures, 60)
      logger.warning(f"[WIFI] Tesla Wi-Fi: {type(e).__name__}, next try in {self.wait * CHECK_EVERY:.0f} s")  # never the command: it has the password
      try:
        if interface_exists():
          stop()
      except (OSError, subprocess.SubprocessError):
        pass
