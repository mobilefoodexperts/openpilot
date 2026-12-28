"""What the RiView app may ask webrtcd for from the local network: watch the road and the car's position, and set the navigation
destination. Nothing else goes into openpilot."""
import ipaddress
from urllib.parse import urlsplit

from openpilot.system.webrtc.helpers import StreamRequestBody
from openpilot.system.webrtc.opview_slim import OPVIEW_FIELDS

VIEWER_HEADER = "X-RiView"  # set by opview_web.py on the requests it passes on
VIEWER_CAMERAS = ("road", "wideRoad")  # not the camera that faces the driver
VIEWER_SERVICES = {*OPVIEW_FIELDS, "navRoute"}
MAX_BODY = 256 * 1024


def own_host(host: str) -> bool:
  """An address or a local name, never a public domain (the same rule as PitStop's web_guard.py)."""
  name = urlsplit("//" + host).hostname or ""
  try:
    ipaddress.ip_address(name)
    return True
  except ValueError:
    return bool(name) and ("." not in name or name.endswith(".local"))


def check_viewer_request(body: StreamRequestBody) -> None:
  """Raises when a viewer asks for more than watching. The app leaves out a service refused with a KeyError and asks again."""
  if body.bridge_services_in or body.raw:
    raise PermissionError("a viewer can't send messages to openpilot")
  if not body.cameras or any(c not in VIEWER_CAMERAS for c in body.cameras):
    raise PermissionError(f"a viewer can only watch {', '.join(VIEWER_CAMERAS)}")
  for service in body.bridge_services_out:
    if service not in VIEWER_SERVICES:
      raise KeyError(service)
