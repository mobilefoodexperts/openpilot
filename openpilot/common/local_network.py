"""The comma's own address, and which names in a request can only mean the comma itself."""
import ipaddress
import socket
import struct
from urllib.parse import urlsplit

SIOCGIFADDR = 0x8915
# what routers put behind a device's name; none of these can be bought as a domain
LOCAL_SUFFIXES = (".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".fritz.box")


def wifi_address(interface: str = "wlan0") -> str | None:
  """The comma's address on its Wi-Fi, or on its own hotspot, which uses the same radio. None when it has neither."""
  try:
    import fcntl
  except ImportError:  # not Linux
    return None
  with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
    try:
      answer = fcntl.ioctl(s.fileno(), SIOCGIFADDR, struct.pack("256s", interface.encode()))
    except OSError:
      return None
  return socket.inet_ntoa(answer[20:24])


def own_host(host: str) -> bool:
  """An address or a local name, never a public domain: a website can point its own name at the comma, but not these."""
  try:
    name = (urlsplit("//" + host).hostname or "").rstrip(".")
  except ValueError:
    return False
  try:
    ipaddress.ip_address(name)
    return True
  except ValueError:
    return bool(name) and ("." not in name or name.endswith(LOCAL_SUFFIXES))
