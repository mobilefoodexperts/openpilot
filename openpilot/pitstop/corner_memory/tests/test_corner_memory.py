import math

import numpy as np
import pytest

from openpilot.pitstop.corner_memory import eyes, memory, place
from openpilot.pitstop.corner_memory.memory import CornerMemory


def picture(seed=0, shift=0):
  rng = np.random.default_rng(seed)
  g = np.full((eyes.HEIGHT, eyes.WIDTH + 40), 90.)
  for _ in range(160):
    x, y, w, h = rng.integers(0, eyes.WIDTH + 20), rng.integers(0, 250), rng.integers(6, 40), rng.integers(6, 40)
    g[y:y + h, x:x + w] = rng.integers(20, 230)
  return g[:, 20 + shift:20 + shift + eyes.WIDTH].astype(np.uint8)


def test_the_same_points_again():
  a, b = eyes.look(picture()), eyes.look(picture(shift=6))
  i, j = place.pairs(b[1], a[1])
  assert len(i) > 100
  assert np.median(np.abs(a[0][j] - b[0][i] - [6., 0.])) < .3
  assert len(place.pairs(eyes.look(picture(seed=5))[1], a[1])[0]) < len(i) / 4


def test_an_empty_picture():
  points, numbers = eyes.look(np.zeros((eyes.HEIGHT, eyes.WIDTH), np.uint8))
  assert points.shape == (0, 2) and numbers.shape == (0, 128)
  assert len(place.pairs(numbers, np.zeros((5, 128), np.float32))[0]) == 0


def street(n=300, seed=1):
  rng = np.random.default_rng(seed)
  return np.c_[rng.uniform(5, 50, n), rng.uniform(-15, 15, n), rng.uniform(-6, 1, n)]


@pytest.mark.parametrize("angle,x,y", [(0., 0., 0.), (.05, 3.2, -1.7), (-.09, -7., 5.)])
@pytest.mark.parametrize("wrong", [0., .5])
def test_finds_its_place(angle, x, y, wrong):
  marks, cams = street(), np.repeat([[q, 0., 0.] for q in range(0, 20, 4)], 60, 0).astype(float)
  c, s = math.cos(angle), math.sin(angle)
  there = np.c_[c * cams[:, 0] - s * cams[:, 1] + x, s * cams[:, 0] + c * cams[:, 1] + y, cams[:, 2]]
  r = marks - there
  r /= np.linalg.norm(r, axis=1, keepdims=True)
  r = np.c_[c * r[:, 0] + s * r[:, 1], -s * r[:, 0] + c * r[:, 1], r[:, 2]]
  rng = np.random.default_rng(3)
  bad = rng.random(len(r)) < wrong
  r[bad] = r[rng.permutation(np.flatnonzero(bad))] if bad.any() else r[bad]
  at, votes, clear = place.find(r, marks, cams)
  assert np.hypot(at[1] - x, at[2] - y) < .15 and abs(at[0] - angle) < .004
  assert votes > 100 and clear > 1.5


def rays_of(points):
  return np.c_[np.ones(len(points)), (points - [263., 130.]) / 445.]


def around(m, by_hand=True, blank=False):
  """a street, a right corner, the next street"""
  for i in range(2600):
    gone = i * .05
    m.drive(5., .1 if 60. < gone * 1. < 75.7 else 0., .01, by_hand)
    if i % 40 == 0:
      m.position(43.6 + m.x / memory.A_DEGREE, -96.7 + m.y / memory.A_DEGREE / math.cos(math.radians(43.6)), math.degrees(m.h))


def test_driven_way_and_no_lesson_without_pictures(tmp_path):
  notes = []
  m = CornerMemory(str(tmp_path), rays_of, notes.append)
  around(m)
  assert math.degrees(m.h) == pytest.approx(90., abs=1.) and m.gone == pytest.approx(130., abs=.2)
  assert notes == [] and m.lessons == []


def test_a_damaged_lesson_is_left_out(tmp_path):
  (tmp_path / "00000.npz").write_bytes(b"nothing")
  assert CornerMemory(str(tmp_path), rays_of).lessons == []


def test_wants_pictures_only_when_slow_and_moving(tmp_path):
  m = CornerMemory(str(tmp_path), rays_of)
  assert m.wants_picture(5.) and not m.wants_picture(0.) and not m.wants_picture(20.)
  m.picture(picture())
  assert not m.wants_picture(5.)
  m.drive(5., 0., 1., True)
  assert m.wants_picture(5.)


def drive_a_block(m, rng, places, numbers, offset=(0., 0., 0.), wrong_place=False):
  """The same corner in another drive's frame: a real street of fixed points, seen from the car"""
  a, ox, oy = offset
  c, s = math.cos(a), math.sin(a)
  north = -a  # this drive's x axis against the street's
  for _ in range(1300):
    before = m.gone
    m.drive(5., -.1 if 50. < before < 65.7 else 0., .02, True)
    x, y, h, gone = m.here()
    sx, sy = c * x - s * y + ox, s * x + c * y + oy  # in the street
    if int(gone / 5.) != int(before / 5.):
      lon = -96.7 + (sy + (900. if wrong_place else 0.)) / memory.A_DEGREE / math.cos(math.radians(43.6))
      m.position(43.6 + sx / memory.A_DEGREE, lon, math.degrees(h - north) % 360.)
    if m.wants_picture(5.):
      d = places - [sx, sy, 0.]
      far = np.linalg.norm(d, axis=1)
      d = d / far[:, None]
      hh = h + a
      r = np.c_[math.cos(hh) * d[:, 0] + math.sin(hh) * d[:, 1], -math.sin(hh) * d[:, 0] + math.cos(hh) * d[:, 1], d[:, 2]]
      seen = (r[:, 0] > .8) & (far < 60.) & (far > 3.)
      noisy = numbers[seen] + rng.normal(0, .01, (seen.sum(), 128))
      m.show = r[seen], (noisy / np.linalg.norm(noisy, axis=1, keepdims=True)).astype(np.float32)
      m.picture(np.zeros(1), m.here())
    m.settle()


@pytest.fixture
def known_street(monkeypatch, tmp_path):
  rng = np.random.default_rng(0)
  places = np.c_[rng.uniform(5, 110, 900), rng.uniform(-40, 15, 900), rng.uniform(-6, 1, 900)]
  numbers = rng.normal(size=(900, 128))
  numbers /= np.linalg.norm(numbers, axis=1, keepdims=True)
  notes = []
  m = CornerMemory(str(tmp_path), lambda points: points, notes.append)
  monkeypatch.setattr(eyes, "look", lambda grey: m.show)
  drive_a_block(m, rng, places, numbers)
  assert [n["kind"] for n in notes] == ["learned"]
  notes.clear()
  return m, rng, places, numbers, notes


def test_learns_once_and_knows_the_corner_again(known_street):
  m, rng, places, numbers, notes = known_street
  m.reset()
  drive_a_block(m, rng, places, numbers, (.06, 1.5, 0.))
  looked = [n for n in notes if n["kind"] == "looked"]
  assert len(looked) == 1 and looked[0]["sure"]
  # 1.5 m on and 3.4 deg turned: the way driven really ends up beside the learned one, and the note says so
  compared = [n for n in notes if n["kind"] == "compared"]
  assert len(compared) == 1 and .5 < abs(compared[0]["most"]) < 9.


def test_the_same_way_is_no_distance(known_street):
  m, rng, places, numbers, notes = known_street
  m.reset()
  drive_a_block(m, rng, places, numbers)
  compared = [n for n in notes if n["kind"] == "compared"]
  assert len(compared) == 1 and abs(compared[0]["most"]) < .15


def test_never_sure_of_another_street(known_street):
  m, rng, places, numbers, notes = known_street
  other = np.random.default_rng(9).normal(size=numbers.shape)
  m.reset()
  drive_a_block(m, rng, places, other / np.linalg.norm(other, axis=1, keepdims=True))
  assert not any(n.get("sure") for n in notes) and not any(n["kind"] == "compared" for n in notes)


def test_does_not_look_far_away(known_street):
  m, rng, places, numbers, notes = known_street
  m.reset()
  drive_a_block(m, rng, places, numbers, wrong_place=True)
  assert not any(n["kind"] == "looked" for n in notes)


def test_a_corner_is_learned_three_times_at_most_and_kept(known_street):
  m, rng, places, numbers, _ = known_street
  for _ in range(4):
    m.reset()
    drive_a_block(m, rng, places, numbers)
  assert len(m.lessons) == memory.ENOUGH
  assert len(CornerMemory(m.folder, lambda points: points).lessons) == memory.ENOUGH


def test_the_other_way_is_not_compared(known_street):
  m, rng, places, numbers, notes = known_street
  m.reset()
  way = m.drive
  m.drive = lambda v, c, dt, by_hand: way(v, -c, dt, by_hand)
  drive_a_block(m, rng, places, numbers)
  assert "other way" in [n["kind"] for n in notes] and "compared" not in [n["kind"] for n in notes]


def test_steered_by_the_car_is_marked(known_street):
  m, rng, places, numbers, _ = known_street
  assert bool(m.lessons[0]["by_hand"])
  m.reset()
  way = m.drive
  m.drive = lambda v, c, dt, by_hand: way(v, c, dt, False)
  drive_a_block(m, rng, places, numbers)
  assert [bool(q["by_hand"]) for q in m.lessons] == [True, False]


def test_few_matches_are_never_sure(known_street, monkeypatch):
  """Codex, Dec 30 2026: two halves without an answer once counted as the same answer"""
  m, rng, places, numbers, notes = known_street
  m.reset()
  true, seen = place.pairs, []

  def few(a, b, ratio=place.RATIO):
    k, i = true(a, b, ratio)
    if len(b) != len(a) and len(k) > 2:  # against the lesson, not between two pictures
      seen.append(1)
      n = 2 if len(seen) <= 8 else 0  # 16 perfect ones, 8 in each half
      return k[:n], i[:n]
    return k, i
  monkeypatch.setattr(place, "pairs", few)
  monkeypatch.setattr(memory, "VOTES", 5.)
  drive_a_block(m, rng, places, numbers)
  looked = [n for n in notes if n["kind"] == "looked"]
  assert len(seen) >= 8 and looked and looked[0]["votes"] > 5. and not any(n["sure"] for n in looked)


def test_day_and_night_are_learned_apart(known_street):
  m = known_street[0]
  night, count = m.lessons[0], len(m.lessons)
  begin = night["begin"]
  assert m._known(begin, True, float(night["light"])) == count
  assert m._known(begin, True, float(night["light"]) + 60.) == 0


def test_a_known_place_without_a_corner_is_forgotten(known_street):
  m, *_ = known_street
  m.waiting = [{"lesson": m.lessons[0], "at": None, "gone": -100.}]
  m._recognize()
  assert all(q["gone"] > -100. for q in m.waiting)


def test_notes_do_not_grow_forever(tmp_path, monkeypatch):
  monkeypatch.setattr(memory, "MOST_NOTES", 500)
  note = memory.note_to(str(tmp_path / "notes.jsonl"))
  for i in range(200):
    note({"kind": "looked", "n": i})
  assert sum(p.stat().st_size for p in tmp_path.iterdir()) < 1200 and len(list(tmp_path.iterdir())) == 2


def test_no_lesson_when_the_disk_is_full(known_street, monkeypatch):
  m, rng, places, numbers, _ = known_street
  monkeypatch.setattr(memory, "DISK", 1e18)
  m.reset()
  drive_a_block(m, rng, places, numbers)
  assert len(m.lessons) == 1


def test_reset_while_driving(tmp_path):
  import threading
  m = CornerMemory(str(tmp_path), rays_of)
  bad = []

  def way():
    try:
      for i in range(4000):
        m.drive(5., .01, .01, True, i * .01)
        m.position(43.6, -96.7, 10.)
    except Exception as e:
      bad.append(e)
  t = threading.Thread(target=way)
  t.start()
  while t.is_alive():
    m.reset()
    m.settle()
    m.where(1.)
  assert bad == []


def test_where_a_picture_was_taken(tmp_path):
  m = CornerMemory(str(tmp_path), rays_of)
  assert m.where(1.) is None
  for i in range(20):
    m.drive(10., 0., .05, True, 100. + i * .05)
  assert m.where(100.475)[3] == pytest.approx(5.25)
  assert m.where(101.5) is None and m.where(99.) is None


def test_shrink():
  big = np.tile(np.linspace(0, 250, 1344), (760, 1))
  small = eyes.shrink(big)
  assert small.shape == (eyes.HEIGHT, eyes.WIDTH)
  assert np.abs(small[:, 5:-5] - np.interp((np.arange(526) + .5) * 1344 / 526 - .5, np.arange(1344), big[0])[5:-5]).max() < .5


def test_rays_and_way_of_the_program(tmp_path):
  from types import SimpleNamespace

  from openpilot.common.transformations.camera import DEVICE_CAMERAS, get_view_frame_from_calib_frame
  from openpilot.pitstop.corner_memory import watcher
  camera, rpy = DEVICE_CAMERAS[("mici", "os04c10")].narrow_road, (.01, .03, -.02)
  want = np.array([[20., 2., -1.], [30., -5., 1.]])
  p = (camera.intrinsics @ get_view_frame_from_calib_frame(*rpy, 0.)[:, :3] @ want.T).T
  p = p[:, :2] / p[:, 2:]
  rays = watcher.Rays()
  rays.set(camera, rpy)
  got = rays((p + .5) * [eyes.WIDTH / camera.width, eyes.HEIGHT / camera.height] - .5)
  assert np.allclose(got, want / np.linalg.norm(want, axis=1, keepdims=True), atol=1e-6)

  way = watcher.Way(CornerMemory(str(tmp_path), rays))
  way.step(5., 0., 0., True)
  way.step(5., 0., .01, True)
  assert way.memory.gone == pytest.approx(.05) and not way.broken
  way.step(5., 0., 2., True)
  assert way.broken
  way.broken = False
  way.step(0., 0., 2., True)  # a gap that ends standing still
  assert way.broken

  data = np.arange(6 * 8, dtype=np.uint8)
  assert watcher.grey(SimpleNamespace(data=data, uv_offset=32, stride=8, height=4, width=6)).shape == (4, 6)


def test_the_program_sends_nothing():
  import inspect

  from openpilot.pitstop.corner_memory import watcher
  assert "PubMaster" not in inspect.getsource(watcher) + inspect.getsource(memory)


def test_a_crash_of_it_never_ends_the_steering():
  """selfdrived ends the steering when a program is missing that is not on its list"""
  import inspect

  from openpilot.selfdrive.selfdrived import selfdrived
  from openpilot.system.manager.process_config import managed_processes
  assert "cornermemoryd" in managed_processes
  line = next(q for q in inspect.getsource(selfdrived).splitlines() if "self.ignored_processes = {" in q)
  assert "'cornermemoryd'" in line


def test_two_lessons_give_the_way_in_this_drives_frame(known_street):
  m, rng, places, numbers, _ = known_street
  m.reset()
  drive_a_block(m, rng, places, numbers)
  assert len(m.lessons) == 2 and m.known_way(-1) is None
  got = []
  real = m._compare
  m._compare = lambda *a: (got.append((m.known_way(-1), m.known_way(1), m.known_way(-1, False))), real(*a))
  m.reset()
  drive_a_block(m, rng, places, numbers, (.05, 1., .5))
  (way, n), other, _ = got[0]
  assert n == 2 and other is None
  # the same street seen from a frame that is turned by .05 and moved: there the learned way starts 1 m behind and .5 m beside
  x, y = way[0, 0], way[0, 1]
  back = np.array([math.cos(.05) * x - math.sin(.05) * y + 1., math.sin(.05) * x + math.cos(.05) * y + .5])
  assert abs(back[1]) < .3


def test_a_lesson_is_long_enough_to_agree_with(known_street):
  """14 m after the corner were not enough: nothing ever agreed, Dec 30 2026"""
  from openpilot.pitstop.corner_memory import agree
  m = known_street[0]
  assert agree.cut(m.lessons[0]["way"][:, 1:3], -1) is not None


def test_short_old_lessons_do_not_block_new_ones(known_street):
  m = known_street[0]
  q = m.lessons[0]
  begin, light = q["begin"], float(q["light"])
  assert m._known(begin, True, light) == 1
  q["way"] = q["way"][q["way"][:, 0] < begin[0] + 30.]
  assert m._known(begin, True, light) == 0


def test_the_fast_votes_are_the_plain_ones():
  rng = np.random.default_rng(1)
  rays = rng.normal(size=(200, 3))
  rays /= np.linalg.norm(rays, axis=1, keepdims=True)
  cams = np.c_[rng.uniform(-3, 3, (200, 2)), np.zeros(200)]
  marks = cams + rays * rng.uniform(3, 90, (200, 1)) + rng.normal(0, .2, (200, 3))
  tx, ty = rng.uniform(-2, 2, (2, 130))
  got = place._votes(rays, marks, cams, 0., tx, ty, .03)
  d = marks[None] - cams[None] - np.stack([tx, ty, 0 * tx], -1)[:, None]
  far = np.linalg.norm(d, axis=2)
  cos = (d * rays[None]).sum(2) / far
  want = np.maximum(1 - np.maximum(2 - 2 * cos, 0.) / .03 ** 2, 0.) ** 2 * (far < place.FAR)
  assert want.max() > .5 and np.abs(got - want).max() < 1e-3
