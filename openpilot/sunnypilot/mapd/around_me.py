"""Offline maps for the area around the car's last position, instead of a whole state or country.

PitStop's Maps page sets OsmAroundKm. It stays set until every tile is in, so a restart or lost Wi-Fi only delays it.
The maps on the device are kept until the new ones are complete.
"""
import json
import os
import shutil
import threading
import time
from collections.abc import Callable
from datetime import datetime

from openpilot.common.realtime import drop_realtime
from openpilot.common.swaglog import cloudlog
from openpilot.common.utils import atomic_write
from openpilot.sunnypilot.mapd.tile_download import Stopped, Tile, download_tiles, last_known_position, tiles_around

REQUEST_KEY = "OsmAroundKm"
MAX_KM = 800
RETRY_S = 300.
MIN_FREE_BYTES = 3 * 10 ** 9
MIN_FREE_PART = .08  # below 7% the comma refuses to drive


def low_space(root: str) -> bool:
  disk = shutil.disk_usage(root if os.path.isdir(root) else "/data" if os.path.isdir("/data") else "/")
  return disk.free < max(MIN_FREE_BYTES, MIN_FREE_PART * disk.total)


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
  def __init__(self, params, root: str, mapd_downloading: Callable[[], bool] = lambda: False, clock: Callable[[], float] = time.monotonic):
    self.params, self.root, self.mapd_downloading, self.clock = params, root, mapd_downloading, clock
    self.have_file = os.path.join(root, "around_tiles")
    self.have: set[Tile] = self._load_have()  # already in, so a retry, a drive or a restart in between does not start over
    self.thread: threading.Thread | None = None
    self.next_try = float("-inf")

  @property
  def busy(self) -> bool:
    return self.thread is not None and self.thread.is_alive()

  def _wanted(self, km: int) -> bool:
    """Still asked for, parked, and on Wi-Fi."""
    return self.params.get(REQUEST_KEY) == km and self.params.get_bool("IsOffroad") and not self.params.get_bool("NetworkMetered")

  def _load_have(self) -> set[Tile]:
    try:
      with open(self.have_file) as f:
        return {(int(lat), int(lon)) for lat, lon in json.load(f)}
    except (OSError, ValueError, TypeError):
      return set()

  def _save_have(self) -> None:
    with atomic_write(self.have_file, overwrite=True) as f:
      json.dump(sorted(self.have), f)

  def update(self) -> None:
    """Called once a second. Starts a waiting request when parked and on Wi-Fi."""
    km = self.params.get(REQUEST_KEY) or 0
    if km <= 0 or self.busy or self.clock() < self.next_try or not self._wanted(km) or self.mapd_downloading():
      return
    if low_space(self.root):  # stays asked for: PitStop says why it waits, and it goes on once there is room
      self.next_try = self.clock() + RETRY_S
      return
    position = last_known_position(self.params)
    if position is None:
      cloudlog.warning("mapd: no saved position, can't download maps around it")
      self.params.remove(REQUEST_KEY)
      return
    self.next_try = self.clock() + RETRY_S
    self.have = {t for t in self.have if os.path.isdir(os.path.join(self.root, "offline", str(t[0]), str(t[1])))}  # maps can be deleted meanwhile
    tiles = tiles_around(position.latitude, position.longitude, min(km, MAX_KM))
    self.params.put_bool("OsmDownloadPending", False)  # this replaces a state or country download that was still waiting
    self.thread = threading.Thread(target=self._run, args=(km, tiles), daemon=True)
    self.thread.start()

  def _progress(self, done: int, failed: int, total: int) -> None:
    self._save_have()
    self.params.put("OSMDownloadProgress", {"total_files": total, "downloaded_files": done, "failed_files": failed,
                                            "locations_to_download": ["AROUND"], "location_details": {}})

  def _run(self, km: int, tiles: list[Tile]) -> None:
    drop_realtime()  # mapd_manager runs with real-time priority, and a new thread gets the same
    try:
      done, failed = download_tiles(tiles, self.root, self._progress, lambda: self._wanted(km) and not low_space(self.root), self.have)
      if failed or not done:
        cloudlog.warning(f"mapd: {failed} of {len(tiles)} map tiles failed, trying again in {RETRY_S:.0f}s")
        return
      if not self._wanted(km):
        raise Stopped
      self.have.clear()
      self._save_have()
      remove_other_tiles(self.root, tiles)
      with open(os.path.join(self.root, "offline_location"), "w") as f:
        f.write("around")  # so that choosing a state or country later replaces these
      self.params.put("OsmDownloadedDate", str(datetime.now().timestamp()))
      self.params.put_bool("OsmLocal", True)
      for key in ("OsmLocationName", "OsmLocationTitle", "OsmStateName", "OsmStateTitle"):
        self.params.remove(key)
      self.params.remove(REQUEST_KEY)
      cloudlog.info(f"mapd: {done} map tiles around the last position are in")
    except Stopped:
      cloudlog.info("mapd: download around the last position stopped")
      self.next_try = float("-inf")  # goes on as soon as it is wanted again
    except Exception:
      cloudlog.exception("mapd: download around the last position failed")
