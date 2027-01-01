"""
Linking the comma to its owner's own page on the internet (car_hub.py) without SSH: one line pasted at /link, then a yes on the comma's own screen.
PitStop is open to the Wi-Fi it is on, and a wrong page could see where the car is and what the camera sees. So the paste only proposes. The screen
shows the page's name, only a slide there links it or takes the link away, and the key is never given out again.
"""
import base64
import binascii
import json
import os
import re
import time
from urllib.parse import urlsplit

PITSTOP_DATA_DIR = "/data/pitstop"  # not imported: loading that package changes where the screen's program finds its parts
LINK_FILE, PENDING_FILE = "car_hub.json", "car_hub_pending.json"
VALID = 600.  # s a proposal waits
MAX_LINE = 2000


def host_of(url) -> str:
  """The name to show, or "" when it is not an address to trust one's eyes with."""
  try:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or parts.username or parts.password or parts.query or parts.fragment or parts.port not in (None, 443):
      return ""
  except (ValueError, AttributeError, TypeError):
    return ""
  return host if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host) and "xn--" not in host else ""


def parse(line: str) -> dict | None:
  """base64 of {"url", "key", "logs"}, as the page's installer prints it."""
  text = "".join(str(line).split())
  if not text or len(text) > MAX_LINE:
    return None
  try:
    data = json.loads(base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_" if set("-_") & set(text) else None, validate=True))
    url, key = data["url"], data["key"]
  except (binascii.Error, ValueError, KeyError, TypeError):
    return None
  if not isinstance(key, str) or not re.fullmatch(r"[\x21-\x7e]{32,200}", key) or not host_of(url):
    return None
  return {"url": url.rstrip("/"), "key": key, "logs": data.get("logs", True) is not False}


def _path(name: str, folder: str | None) -> str:
  return os.path.join(folder or PITSTOP_DATA_DIR, name)


def _read(name: str, folder: str | None) -> dict | None:
  try:
    with open(_path(name, folder)) as f:
      data = json.load(f)
    return data if isinstance(data, dict) and host_of(data.get("url")) else None
  except (OSError, ValueError):
    return None


def _write(name: str, data: dict, folder: str | None) -> None:
  path = _path(name, folder)
  with open(os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
    json.dump(data, f)
    f.flush()
    os.fsync(f.fileno())
  os.replace(path + ".tmp", path)


def propose(line: str, folder: str | None = None) -> str | None:
  """Leaves it for the comma's screen. Returns the page's name."""
  link = parse(line)
  if link is None:
    return None
  _write(PENDING_FILE, link | {"boot": time.monotonic()}, folder)
  return host_of(link["url"])


def pending(folder: str | None = None) -> dict | None:
  link = _read(PENDING_FILE, folder)
  age = time.monotonic() - link.get("boot", 0.) if link else -1.
  return link if 0. <= age < VALID else None


def linked(folder: str | None = None) -> str:
  link = _read(LINK_FILE, folder)
  return host_of(link["url"]) if link else ""


def confirm(link: dict, folder: str | None = None) -> None:
  """From the comma's screen only. link: the very one it showed, not what the file says by now."""
  _write(LINK_FILE, {k: link[k] for k in ("url", "key", "logs")}, folder)
  drop(folder)


def drop(folder: str | None = None) -> None:
  if os.path.exists(_path(PENDING_FILE, folder)):
    os.unlink(_path(PENDING_FILE, folder))


def unlink(folder: str | None = None) -> None:
  """From the comma's screen only."""
  if os.path.exists(_path(LINK_FILE, folder)):
    os.unlink(_path(LINK_FILE, folder))
