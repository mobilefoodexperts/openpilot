#!/usr/bin/env python3
import os
import time

import numpy as np
import requests

import openpilot.cereal.messaging as messaging
from openpilot.common.api import API_HOST, Api
from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.navigation.helpers import latest_position
from openpilot.selfdrive.navigation.osrm import OSRM_HOST, osrm_params, osrm_to_mapbox
from openpilot.selfdrive.navigation.route import along_path, cumulative_distance, local_meters

REROUTE_DISTANCE = 25
MANEUVER_TRANSITION_THRESHOLD = 10
REROUTE_COUNTER_MIN = 3
# already on another road: this far off and pointing elsewhere counts double, so the next turn is known in time
TURNED_OFF_DISTANCE = 12.  # m
TURNED_OFF_ANGLE = 50.  # degrees
TURN_ANGLE = 45.  # degrees, less is a ramp, a fork or a bend: there the roads run side by side at first
NEXT_ROAD_NEAR = 60.  # m from the maneuver
NEXT_ROAD_LATERAL = 10.  # m from the next road
NEXT_ROAD_HEADING = 30.  # degrees
NEXT_ROAD_SPEED = 2.  # m/s, slower the direction from GPS can be anything: waiting at a light is not having turned
ROUTE_RESEND_PERIOD = 10  # updates (seconds); a restarted mapsd gets the route within this
RECOMPUTE_HOLD = 10  # updates (seconds) between route requests
# a route made on the device (NavRouteOverride: PitStop's turns for the Tesla's own route) is used while it ends at
# the destination and the car is on it; off it, navd routes online as usual
OVERRIDE_END_DISTANCE = 200
OVERRIDE_NEAR_DISTANCE = 50
OVERRIDE_CHECK_PERIOD = 5  # updates (seconds) between looks for a new one
# routes made on the device come from PitStop: navd asks with NavRouteRequest and waits for NavRouteOverride.
# For the Tesla's own route (off it: a detour, a car park) the car reroutes by itself and PitStop fetches its new one;
# with the "offline" routing choice PitStop routes on the offline maps. Online routing only after this many tries.
DEVICE_ROUTE_TRIES = 3
ONLINE_RETRY = 300.  # s after a failed online request that routes come from the offline maps first
NOTHING_HOLD = 120  # updates (seconds) after neither online nor offline gave a route
DEVICE_ROUTE_WAIT = 15  # updates (seconds) to wait for each answer
# NavRouting picks who routes: auto (a saved Mapbox token, else comma, else OpenStreetMap), mapbox, comma, osm, or
# offline (PitStop, from the offline maps, with OpenStreetMap online when it finds nothing)
ROUTING_CHOICES = ("auto", "mapbox", "comma", "osm", "offline")


def set_banner(instruction, banners, distance_to_maneuver):
  """Fill the banner fields from the banner to show now: the last one still ahead of the ego, else the first."""
  if not banners:
    return
  banner = next((b for b in reversed(banners) if distance_to_maneuver < b['distanceAlongGeometry']), banners[0])
  instruction.showFull = distance_to_maneuver < banner['distanceAlongGeometry']
  primary = banner['primary']
  instruction.maneuverPrimaryText = primary.get('text') or ''
  instruction.maneuverType = primary.get('type') or ''
  instruction.maneuverModifier = primary.get('modifier') or ''
  if banner.get('secondary') is not None:
    instruction.maneuverSecondaryText = banner['secondary']['text']


def heading_along(path, start: float, end: float) -> float:
  """Degrees from north, between two distances along a (longitude, latitude) path."""
  distance = cumulative_distance(path)
  a, b = (np.array([np.interp(d, distance, path[:, axis]) for axis in (0, 1)]) for d in (start, end))
  east, north = local_meters(b, a)
  return float(np.degrees(np.arctan2(east, north)))


def angle_between(a: float, b: float) -> float:
  return (b - a + 180.) % 360. - 180.


class RouteEngine:
  def __init__(self, sm, pm, params=None):
    self.sm = sm
    self.pm = pm
    self.params = params if params is not None else Params()

    self.last_position = None  # (longitude, latitude)
    self.last_bearing = None
    self.last_speed = None

    self.nav_destination = None
    self.step_idx = None
    self.route = None
    self.route_geometry = None  # an (n, 2) array of (longitude, latitude) per step

    self.recompute_hold = 0
    self.reroute_counter = 0
    self.override_version = None
    self.device_route_tries = 0
    self.asked_destination = None  # the last one a route was asked for
    self.offline_until = 0.  # no internet: the time until which to ask the offline maps first

    self.mapbox_token = os.environ.get("MAPBOX_TOKEN") or self.params.get("NavMapboxToken") or None
    self.api = Api(self.params.get("DongleId"))
    # comma's routing is a comma prime feature; without it (a 403) route with OpenStreetMap instead
    self.comma_refused = False

  def update(self):
    self.sm.update(0)

    position = latest_position(self.sm)
    if position is not None:
      self.last_position, self.last_bearing, self.last_speed = (position.longitude, position.latitude), position.bearing, position.speed
    route = self.route
    try:
      self.recompute_route(gps_ok=position is not None)
      self.send_instruction()
    except Exception:
      cloudlog.exception("navd.failed_to_compute")
    # mapsd dedupes repeats, so a periodic resend is how a restarted mapsd gets the route
    if self.route is not route or self.sm.frame % ROUTE_RESEND_PERIOD == 0:
      self.send_route()

  def recompute_route(self, gps_ok: bool):
    if self.last_position is None:
      return

    destination = self.params.get("NavDestination")
    if destination is None:
      self.clear_route()
      self.recompute_hold = 0
      return
    new_destination = (destination['longitude'], destination['latitude'])

    # Don't recompute when GPS drifts in tunnels
    if not gps_ok and self.step_idx is not None:
      return

    self.recompute_hold -= 1
    waiting = self.step_idx is None and self.device_route_tries > 0  # the car drives on, so take the answer at once
    if (waiting or self.sm.frame % OVERRIDE_CHECK_PERIOD == 0) and self.override_changed():
      self.recompute_hold = 0
      self.step_idx = None
    if new_destination != self.asked_destination:
      self.recompute_hold = 0  # a new place does not wait for the old one
    if new_destination != self.nav_destination:
      self.device_route_tries = 0
      self.offline_until = 0.
    if (self.should_recompute() or new_destination != self.nav_destination) and self.recompute_hold <= 0:
      self.recompute_hold = RECOMPUTE_HOLD
      self.calculate_route(new_destination)
      self.reroute_counter = 0

  def routing(self) -> str:
    """Who routes the next request: mapbox, comma or osm, from the NavRouting choice."""
    choice = self.params.get("NavRouting") or "auto"
    if choice not in ROUTING_CHOICES:
      choice = "auto"
    if choice in ("osm", "offline"):
      return choice
    if choice in ("auto", "mapbox") and self.mapbox_token:
      return "mapbox"
    return "osm" if self.comma_refused else "comma"

  def calculate_route(self, destination):
    assert self.last_position is not None
    cloudlog.warning(f"Calculating route {self.last_position} -> {destination}")
    self.nav_destination = self.asked_destination = destination
    if self.use_override(destination):
      self.device_route_tries = 0
      return
    if self.wait_for_device_route(destination):
      return

    lang = self.params.get('LanguageSetting')
    if lang is not None:
      lang = lang.replace('main_', '')

    coords_str = ';'.join(f'{lon},{lat}' for lon, lat in (self.last_position, destination))
    routing = self.routing()
    if routing == "offline":  # nothing from the device: online after all
      routing = "osm"
    try:
      if routing == "osm":
        resp = requests.get(f"{OSRM_HOST}/route/v1/driving/{coords_str}", params=osrm_params(self.last_bearing), timeout=10)
      else:
        try:
          token = self.mapbox_token if routing == "mapbox" else self.api.get_token()
        except Exception:  # a comma that was never registered has no key to sign in with
          cloudlog.exception("no comma token, routing with OpenStreetMap")
          self.comma_refused = True
          return self.calculate_route(destination)
        host = "https://api.mapbox.com" if routing == "mapbox" else API_HOST.rstrip('/') + '/v1/nav'

        params = {
          'access_token': token,
          'geometries': 'geojson',
          'overview': 'full',
          'steps': 'true',
          'banner_instructions': 'true',
          'alternatives': 'false',
          'language': lang,
        }
        if self.last_bearing is not None:
          params['bearings'] = f"{(self.last_bearing + 360) % 360:.0f},90;"

        url = host + '/directions/v5/mapbox/driving-traffic/' + coords_str
        resp = requests.get(url, params=params, timeout=10)
        if resp.status_code == 403 and routing == "comma":
          cloudlog.warning("comma navigation is not available on this device, routing with OpenStreetMap")
          self.comma_refused = True
          self.recompute_hold = 0
          return self.calculate_route(destination)
      if resp.status_code != 200:
        cloudlog.event("API request failed", status_code=resp.status_code, text=resp.text, error=True)
      resp.raise_for_status()

      r = osrm_to_mapbox(resp.json()) if routing == "osm" else resp.json()
      if len(r['routes']):
        self.route = r['routes'][0]['legs'][0]['steps']
        self.route_geometry = [np.array(step['geometry']['coordinates'], dtype=np.float64).reshape((-1, 2)) for step in self.route]
        self.step_idx = 0
        self.offline_until = 0.
      else:
        cloudlog.warning("Got empty route response")
        self.clear_route()

    except requests.exceptions.RequestException:
      cloudlog.exception("failed to get route")
      nothing_offline = time.monotonic() < self.offline_until and self.device_route_tries >= DEVICE_ROUTE_TRIES
      self.clear_route()
      if self.routing() == "offline":
        return
      if nothing_offline:  # neither way works here: don't keep the comma busy with it
        self.nav_destination = destination
        self.device_route_tries = 0
        self.recompute_hold = NOTHING_HOLD
        return
      # most cars have no internet on the road: a route on the offline maps instead
      self.nav_destination = destination
      self.offline_until = time.monotonic() + ONLINE_RETRY
      self.device_route_tries = 0
      self.wait_for_device_route(destination)

  def override_changed(self) -> bool:
    override = self.params.get("NavRouteOverride")
    return (override.get("version") if isinstance(override, dict) else None) != self.override_version

  def use_override(self, destination) -> bool:
    override = self.params.get("NavRouteOverride")
    self.override_version = override.get("version") if isinstance(override, dict) else None
    if not override:
      return False
    try:
      end = override["destination"]
      if np.linalg.norm(local_meters((end["longitude"], end["latitude"]), destination)) > OVERRIDE_END_DISTANCE:
        return False
      r = osrm_to_mapbox(override)
      steps = r["routes"][0]["legs"][0]["steps"]
      geometry = [np.array(step["geometry"]["coordinates"], dtype=np.float64).reshape((-1, 2)) for step in steps]
    except (KeyError, IndexError, TypeError, ValueError):
      cloudlog.exception("navd.bad_route_override")
      return False
    # start at the step the car is on, it may be part way along
    off = [along_path(g, self.last_position)[1] if len(g) > 1 else np.inf for g in geometry]
    nearest = int(np.argmin(off))
    if off[nearest] > OVERRIDE_NEAR_DISTANCE:
      return False
    cloudlog.warning(f"Using the route made on the device ({override.get('source', 'unknown')}), {len(steps)} steps")
    self.route, self.route_geometry, self.step_idx = steps, geometry, nearest
    return True

  def wait_for_device_route(self, destination) -> bool:
    """Ask PitStop for a route made on the device and wait for it: the car's new route when the destination came
    with one and the car is off it, or a route on the offline maps: with that routing choice, or without internet."""
    if self.device_route_tries >= DEVICE_ROUTE_TRIES:
      return False
    override = self.params.get("NavRouteOverride")
    kind = "offline" if time.monotonic() < self.offline_until else None  # no internet: the car can't be asked either
    if kind is None and isinstance(override, dict) and override.get("source") == "tesla":
      try:
        end = override["destination"]
        if np.linalg.norm(local_meters((end["longitude"], end["latitude"]), destination)) <= OVERRIDE_END_DISTANCE:
          kind = "car"
      except (KeyError, TypeError):
        pass
    if kind is None and self.routing() == "offline":
      kind = "offline"
    if kind is None:
      return False
    self.device_route_tries += 1
    assert self.last_position is not None
    self.params.put("NavRouteRequest", {
      "time": time.monotonic(), "kind": kind, "try": self.device_route_tries,
      "from": {"latitude": self.last_position[1], "longitude": self.last_position[0], "bearing": self.last_bearing},
      "to": {"latitude": destination[1], "longitude": destination[0]},
    })
    self.recompute_hold = DEVICE_ROUTE_WAIT
    cloudlog.warning(f"Asking PitStop for a {kind} route ({self.device_route_tries}/{DEVICE_ROUTE_TRIES})")
    return True

  def send_instruction(self):
    msg = messaging.new_message('navInstruction', valid=True)

    if self.step_idx is None:
      msg.valid = False
      self.pm.send('navInstruction', msg)
      return

    assert self.route is not None and self.route_geometry is not None and self.last_position is not None
    step = self.route[self.step_idx]
    along_geometry, _ = along_path(self.route_geometry[self.step_idx], self.last_position)
    distance_to_maneuver_along_geometry = step['distance'] - along_geometry

    # Banner instructions are for the following maneuver step, don't use empty last step
    banner_step = step
    if not len(banner_step['bannerInstructions']) and self.step_idx == len(self.route) - 1:
      banner_step = self.route[max(self.step_idx - 1, 0)]

    # Current instruction
    msg.navInstruction.maneuverDistance = distance_to_maneuver_along_geometry
    set_banner(msg.navInstruction, banner_step['bannerInstructions'], distance_to_maneuver_along_geometry)

    # Total remaining distance and time: the rest of this step, then every step after it
    remaining = 1.0 - along_geometry / max(step['distance'], 1)
    future = self.route[self.step_idx + 1:]
    msg.navInstruction.distanceRemaining = step['distance'] * remaining + sum(s['distance'] for s in future)
    msg.navInstruction.timeRemaining = step['duration'] * remaining + sum(s['duration'] for s in future)

    self.pm.send('navInstruction', msg)

    # Transition to next route segment
    if distance_to_maneuver_along_geometry < -MANEUVER_TRANSITION_THRESHOLD or self.on_next_road(distance_to_maneuver_along_geometry):
      if self.step_idx + 1 < len(self.route):
        self.step_idx += 1
        self.recompute_hold = 0
      else:
        cloudlog.warning("Destination reached")

        # Clear route if driving away from destination
        if np.linalg.norm(local_meters(self.last_position, self.nav_destination)) > REROUTE_DISTANCE:
          self.params.remove("NavDestination")
          self.clear_route()

  def on_next_road(self, distance: float) -> bool:
    """The car made the turn and drives along the next road. The distance along the road it was on hardly changes there, after a U-turn
    it even grows again: without this the next maneuver only came with a new route, seconds later."""
    if self.step_idx + 2 >= len(self.route) or self.last_bearing is None or distance > NEXT_ROAD_NEAR:
      return False
    if self.last_speed is not None and self.last_speed < NEXT_ROAD_SPEED:
      return False
    before, after = self.route_geometry[self.step_idx], self.route_geometry[self.step_idx + 1]
    if min(cumulative_distance(before)[-1], cumulative_distance(after)[-1]) < 2 * MANEUVER_TRANSITION_THRESHOLD:
      return False
    # past a median and the rounding of the corner
    if abs(angle_between(heading_along(before[::-1], 20., 50.) + 180., heading_along(after, 20., 50.))) < TURN_ANGLE:
      return False
    along, lateral = along_path(after, self.last_position)
    return along > MANEUVER_TRANSITION_THRESHOLD and lateral < NEXT_ROAD_LATERAL and \
      abs(angle_between(self.last_bearing, heading_along(after, along - 5., along + 15.))) < NEXT_ROAD_HEADING

  def send_route(self):
    coords = np.concatenate(self.route_geometry) if self.route_geometry is not None else np.empty((0, 2))
    msg = messaging.new_message('navRoute', valid=True)
    msg.navRoute.coordinates = [{'longitude': lon, 'latitude': lat} for lon, lat in coords.tolist()]
    self.pm.send('navRoute', msg)

  def clear_route(self):
    self.route = None
    self.route_geometry = None
    self.step_idx = None
    self.nav_destination = None

  def should_recompute(self):
    if self.step_idx is None:
      return True

    assert self.route is not None and self.route_geometry is not None and self.last_position is not None
    # Don't recompute in last segment, assume destination is reached
    if self.step_idx == len(self.route) - 1:
      return False

    # TODO: Check for going wrong way in segment
    path = self.route_geometry[self.step_idx]
    along, off = along_path(path, self.last_position)
    if off > TURNED_OFF_DISTANCE and self.last_bearing is not None and self.last_speed is not None and self.last_speed > NEXT_ROAD_SPEED and \
       abs(angle_between(heading_along(path, max(along - 10., 0.), along + 10.), self.last_bearing)) > TURNED_OFF_ANGLE:
      self.reroute_counter += 2
    elif off > REROUTE_DISTANCE:
      self.reroute_counter += 1
    else:
      self.reroute_counter = 0
    return self.reroute_counter > REROUTE_COUNTER_MIN


def main():
  pm = messaging.PubMaster(['navInstruction', 'navRoute'])
  sm = messaging.SubMaster(['gpsLocation', 'gpsLocationExternal', 'carStateSP'])

  rk = Ratekeeper(1.0)
  route_engine = RouteEngine(sm, pm)
  while True:
    route_engine.update()
    rk.keep_time()


if __name__ == "__main__":
  main()
