import math

from openpilot.pitstop.mapd_tiles import Road
from openpilot.pitstop.road_ahead import RoadAheadFinder, lanes_our_way

LAT, LON = 43.6, -96.8
KX = math.cos(math.radians(LAT))


def at(x, y):
  """(lat, lon) x m east and y m north."""
  return LAT + y / 111195., LON + x / 111195. / KX


def way(*points, name="", cls=12, oneway=False, lanes=0):
  return Road(name, "", cls, oneway, 0., 0., 0., [at(*p) for p in points], lanes)


class Tiles:
  def __init__(self, *roads):
    self.all = list(roads)

  def roads_near(self, points, margin):
    return self.all


def look(*roads, x=0., y=0., heading=0.):
  return RoadAheadFinder(Tiles(*roads)).look(*at(x, y), heading)


def near(found, expected):
  return len(found) == len(expected) and all(abs(a - b) < 2. for a, b in zip(found, expected, strict=True))


MAIN = way((0, -100), (0, 60), (0, 120), (0, 400), name="Main")


class TestRoadAhead:
  def test_crossing_and_side_street(self):
    ahead = look(MAIN, way((-100, 60), (0, 60), (100, 60)), way((0, 120), (80, 120)), x=3., y=10., heading=3.)
    assert ahead.name == "Main" and ahead.lanes == 1
    assert near(ahead.left, [50]) and near(ahead.right, [50, 110])

  def test_angles_of_the_side_streets(self):
    ahead = look(MAIN, way((-100, 60), (0, 60), (100, 60)), way((0, 120), (80, 200)), x=1., y=10.)
    assert [round(q) for q in ahead.left_angles] == [-90] and [round(q) for q in ahead.right_angles] == [90, 45]
    assert len(ahead.left_angles) == len(ahead.left) and len(ahead.right_angles) == len(ahead.right)

  def test_the_other_way(self):
    ahead = look(MAIN, way((0, 120), (80, 120)), y=200., heading=180.)
    assert near(ahead.left, [80]) and ahead.right == []

  def test_one_way_street_against_us_is_no_turn(self):
    assert look(MAIN, way((-80, 60), (0, 60), oneway=True)).left == []
    assert near(look(MAIN, way((0, 60), (-80, 60), oneway=True)).left, [60])

  def test_end_of_the_road_and_a_bend(self):
    end = way((0, -100), (0, 60))
    ahead = look(end, way((-90, 60), (0, 60), (90, 60)))
    assert near(ahead.left, [60]) and near(ahead.right, [60])
    ahead = look(end, way((0, 60), (-90, 60)))
    assert ahead.left == [] and ahead.right == []

  def test_divided_street_counts_once(self):
    ahead = look(MAIN, way((80, 60), (0, 60), (-80, 60), oneway=True), way((-80, 75), (0, 75), (80, 75), oneway=True),
                 way((0, 60), (0, 75)))
    assert near(ahead.left, [60])

  def test_ramps_do_not_count(self):
    assert look(MAIN, way((0, 60), (60, 60), cls=2)).right == []

  def test_off_the_road(self):
    assert look(MAIN, x=40.) is None
    assert look(MAIN, heading=90.) is None

  def test_lanes(self):
    for cls, oneway, lanes, expected in ((12, False, 0, 1), (7, False, 0, 0), (7, False, 2, 1), (7, False, 3, 1), (7, False, 4, 2),
                                         (7, False, 5, 2), (7, True, 2, 2), (7, True, 1, 0), (2, True, 1, 0), (12, True, 0, 0)):
      assert lanes_our_way(way((0, 0), (0, 9), cls=cls, oneway=oneway, lanes=lanes)) == expected

  def test_no_lane_on_that_side(self):
    def sides(**kwargs):
      ahead = look(way((0, -100), (0, 400), **kwargs))
      return ahead.no_lane_left, ahead.no_lane_right
    assert sides(cls=7, lanes=2) == (True, True)
    assert sides(cls=7) == (True, False)
    assert sides(cls=7, lanes=4) == (False, False)
    assert sides(cls=2, lanes=1, oneway=True) == (False, False)
    assert sides(cls=1, oneway=True) == (False, False)

  def test_stays_on_its_road(self):
    finder = RoadAheadFinder(Tiles(way((0, -100), (0, 900), name="Highway", cls=1, oneway=True, lanes=2),
                                   way((20, -100), (20, 900), name="Frontage", cls=11)))
    assert finder.look(*at(2, 0), 0.).name == "Highway"
    for i in range(20):
      assert finder.look(*at(13, 10 * i), 0.).name == "Highway"
    assert finder.look(*at(20, 250), 0.).name == "Frontage"

  def test_leaves_a_road_that_ended(self):
    finder = RoadAheadFinder(Tiles(way((0, -100), (0, 60), name="First", cls=7, lanes=4), way((0, 60), (8, 160), name="Second")))
    assert finder.look(*at(0, 50), 0.).name == "First"
    assert finder.look(*at(1, 64), 3.).name == "Second"


def shape(*roads, x=0., y=0., heading=0.):
  return RoadAheadFinder(Tiles(*roads)).shape(*at(x, y), heading)


class TestShape:
  def test_straight_and_seen_from_a_turned_car(self):
    off, points = shape(MAIN, x=2., heading=10.)
    assert abs(off - 2.) < .1 and all(abs(p + 10.) < 1. for p in points)

  def test_a_bend_ahead_also_in_the_next_piece(self):
    for roads in ([way((0, -50), (0, 15), (30, 45))], [way((0, -50), (0, 15), name="A"), way((0, 15), (30, 45), name="A")]):
      _, points = shape(*roads)
      assert abs(points[0]) < 1. and abs(points[1]) < 1. and abs(points[2] - 45.) < 1.

  def test_against_the_way_it_is_drawn(self):
    _, points = shape(way((30, 45), (0, 15), (0, -50)))
    assert abs(points[2] - 45.) < 1.

  def test_not_where_it_ends_or_only_goes_on_around_a_corner(self):
    assert shape(way((0, -50), (0, 15))) is None
    assert shape(way((0, -50), (0, 15)), way((-50, 15), (0, 15), (50, 15))) is None

  def test_not_off_the_street(self):
    assert shape(MAIN, x=30.) is None and shape(MAIN, heading=90.) is None
