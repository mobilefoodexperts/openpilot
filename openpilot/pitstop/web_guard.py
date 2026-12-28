"""Keeps other websites away from PitStop, and off-limits keys away from everybody.

PitStop is open to the Wi-Fi it is on. A page from anywhere else, opened in a browser on that Wi-Fi, must still not be able to
use it: neither by sending requests here (Origin) nor by pointing its own name at the comma's address (Host).
"""
import ipaddress
from urllib.parse import urlsplit

from aiohttp import web

TESLA_CHECK = "/online/status.html"  # the car asks for it under Tesla's name, see fathership.py
# the manager acts on these at once: stopping it takes the steering away, so they only work through their own offroad-only buttons
ACTION_KEYS = {"DoReboot", "DoShutdown", "DoUninstall"}
SECRET_KEYS = {"PitStopCode"}  # only shown on the comma's own screen


def own_host(host: str) -> bool:
  """An address or a local name, never a public domain."""
  name = urlsplit("//" + host).hostname or ""
  try:
    ipaddress.ip_address(name)
    return True
  except ValueError:
    return bool(name) and ("." not in name or name.endswith(".local"))


@web.middleware
async def web_guard_middleware(request, handler):
  if request.path != TESLA_CHECK:
    if not own_host(request.host):
      raise web.HTTPForbidden(text="open PitStop by the comma's address")
    origin = request.headers.get("Origin")
    changes = request.method not in ("GET", "HEAD") or request.headers.get("Upgrade", "").lower() == "websocket"
    if changes and origin is not None and urlsplit(origin).netloc.lower() != request.host.lower():
      raise web.HTTPForbidden(text="only PitStop's own pages may do this")
  return await handler(request)
