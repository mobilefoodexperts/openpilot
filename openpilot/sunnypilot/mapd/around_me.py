"""Offline maps for the area around the car's last position, instead of a whole state or country.

PitStop's Maps page sets OsmAroundKm. It stays set until every tile is in, so a restart or lost Wi-Fi only delays it.
The maps on the device are kept until the new ones are complete.
"""
import os
import shutil
import threading
import time
from collections.abc import Callable
from datetime import datetime

from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.mapd.tile_download import Tile, download_tiles, last_known_position, tiles_around

REQUEST_KEY = "OsmAroundKm"
MAX_KM = 800
RETRY_S = 300.
MIN_FREE_BYTES = 3 * 10 ** 9


def remove_other_tiles(root: str, keep: list[Tile]) -> None:
  """Tiles are stored in offline/<latitude>/<longitude>/. Anything not named like that is left alone."""
  offline, wanted = os.path.join(root, "offline"), set(keep)
  for lat in os.listdir(offline):
    for lon in os.listdir(os.path.join(offline, lat)) if os.path.isdir(os.path.join(offline, lat)) else ():
      try:
        tile = (int(lat), int(lon))
      except ValueError:
        continue
      if tile not in wanted:
        shutil.rmtree(os.path.join(offline, lat, lon), ignore_errors=True)


class AroundMe:
  def __init__(self, params, root: str, clock: Callable[[], float] = time.monotonic):
    self.params, self.root, self.clock = params, root, clock
    self.thread: threading.Thread | None = None
    self.next_try = float("-inf")

  @property
  def busy(self) -> bool:
    return self.thread is not None and self.thread.is_alive()

  def update(self) -> None:
    """Called once a second. Starts a waiting request when parked and on Wi-Fi."""
    km = self.params.get(REQUEST_KEY) or 0
    if km <= 0 or self.busy or self.clock() < self.next_try or not self.params.get_bool("IsOffroad") or self.params.get_bool("NetworkMetered"):
      return
    position = last_known_position(self.params)
    if position is None:
      cloudlog.warning("mapd: no saved position, can't download maps around it")
      self.params.remove(REQUEST_KEY)
      return
    self.next_try = self.clock() + RETRY_S
    tiles = tiles_around(position.latitude, position.longitude, min(km, MAX_KM))
    self.params.put_bool("OsmDownloadPending", False)  # this replaces a state or country download that was still waiting
    self.thread = threading.Thread(target=self._run, args=(km, tiles), daemon=True)
    self.thread.start()

  def _progress(self, done: int, failed: int, total: int) -> None:
    self.params.put("OSMDownloadProgress", {"total_files": total, "downloaded_files": done, "failed_files": failed,
                                            "locations_to_download": ["AROUND"], "location_details": {}})

  def _run(self, km: int, tiles: list[Tile]) -> None:
    try:
      if shutil.disk_usage(self.root).free < MIN_FREE_BYTES:
        cloudlog.warning("mapd: not enough free space for maps")
        self.params.remove(REQUEST_KEY)
        return
      done, failed = download_tiles(tiles, self.root, self._progress)
      if failed or not done:
        cloudlog.warning(f"mapd: {failed} of {len(tiles)} map tiles failed, trying again in {RETRY_S:.0f}s")
        return
      remove_other_tiles(self.root, tiles)
      with open(os.path.join(self.root, "offline_location"), "w") as f:
        f.write("around")  # so that choosing a state or country later replaces these
      self.params.put("OsmDownloadedDate", str(datetime.now().timestamp()))
      self.params.put_bool("OsmLocal", True)
      for key in ("OsmLocationName", "OsmLocationTitle", "OsmStateName", "OsmStateTitle"):
        self.params.remove(key)
      if self.params.get(REQUEST_KEY) == km:  # a new distance chosen meanwhile stays waiting
        self.params.remove(REQUEST_KEY)
      cloudlog.info(f"mapd: {done} map tiles around the last position are in")
    except Exception:
      cloudlog.exception("mapd: download around the last position failed")
