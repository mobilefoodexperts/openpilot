from types import SimpleNamespace as NS

import numpy as np

from openpilot.selfdrive.navigation import mapsd
from openpilot.selfdrive.navigation.offline_renderer import OfflineRenderer
from openpilot.selfdrive.navigation.renderer import EGO, ROUTE_INTENSITY

LAT, LON = 45., -100.
CROSS = [NS(cls=12, points=[(LAT - .01, LON), (LAT, LON), (LAT + .01, LON)]), NS(cls=5, points=[(LAT + .0005, LON - .01), (LAT + .0005, LON + .01)])]
ROUTE = np.array([(LON, LAT - .005), (LON, LAT + .005)])


class Store:
  def __init__(self, covered=True):
    self.yes = covered

  def covered(self, lat, lon):
    return self.yes

  def roads_near(self, points, margin=0.):
    return CROSS


def test_draws_the_roads_and_the_route():
  image, valid = OfflineRenderer(Store()).render(LON, LAT, 0., ROUTE)
  x, y = int(EGO[0]), int(EGO[1])
  assert valid and image[y - 25, x] == ROUTE_INTENSITY
  assert image[y - 55, x + 60] == 255  # the cross street, 55 m ahead
  assert image[y - 20, x + 60] == 0


def test_no_map_here():
  r = OfflineRenderer(Store(False))
  assert not r.covers(ROUTE) and not r.render(LON, LAT, 0., ROUTE)[1]


def test_used_when_the_hosted_map_does_not_answer(monkeypatch):
  tries = []

  def nothing():
    tries.append(1)
    raise OSError("Unable to fetch map tiles")
  monkeypatch.setattr(mapsd, "RemoteTiles", nothing)
  monkeypatch.setattr(mapsd, "OfflineRenderer", lambda: OfflineRenderer(Store()))
  position = NS(longitude=LON, latitude=LAT, bearing=0., log_mono_time=7)
  monkeypatch.setattr(mapsd, "latest_position", lambda sm: position)

  class SM(dict):
    updated = {"navRoute": True}
  sm = SM(navRoute=NS(coordinates=[NS(longitude=a, latitude=b) for a, b in ROUTE]))
  m = mapsd.MapsD()
  for _ in range(5):
    image, stamp = m.update(sm)
  assert stamp == 7 and image.any() and len(tries) == 1
