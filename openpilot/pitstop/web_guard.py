"""Keeps other websites away from PitStop, and off-limits keys away from everybody.

PitStop is open to the Wi-Fi it is on. A page from anywhere else, opened in a browser on that Wi-Fi, must still not be able to
use it: neither by sending requests here (Origin) nor by pointing its own name at the comma's address (Host).
"""
from urllib.parse import urlsplit

from aiohttp import web

from openpilot.common.local_network import own_host

TESLA_CHECK = "/online/status.html"  # the car asks for it under Tesla's name, see fathership.py
# These stop or fool the driving software, or hand over the device. They only change through their own guarded buttons or on the comma:
# DoReboot, DoShutdown, DoUninstall and OnroadCycleRequested take the steering away, IsOffroad and the rest are how the others tell
# whether the car is on.
SYSTEM_KEYS = {"DoReboot", "DoShutdown", "DoUninstall", "OnroadCycleRequested", "IsOffroad", "IsEngaged", "IsLiveStreaming", "GithubSshKeys"}
SECRET_KEYS = {"PitStopCode"}  # only shown on the comma's own screen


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
