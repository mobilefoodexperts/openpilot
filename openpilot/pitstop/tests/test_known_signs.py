import json
import os

from openpilot.pitstop.known_signs import KnownSigns

HERE = (45., -100.)
M = 1 / 111195.


def signs(tmp_path, data):
  (tmp_path / "stop_signs.json").write_text(data if isinstance(data, str) else json.dumps({"signs": data}))
  k = KnownSigns(str(tmp_path))
  k.load()
  return k


def test_the_next_one_our_way(tmp_path):
  k = signs(tmp_path, [[45. + 50 * M, -100., 0.], [45. + 70 * M, -100., 0.]])
  assert abs(k.ahead(*HERE, 5.) - 50.) < 2.
  assert k.ahead(*HERE, 180.) == -1.  # driving away
  assert k.ahead(45. + 55 * M, -100., 0.) < 16.  # past the first: the second


def test_not_the_cross_street_the_other_way_or_beside(tmp_path):
  assert signs(tmp_path, [[45. + 50 * M, -100., 90.], [45. + 50 * M, -100., 180.]]).ahead(*HERE, 0.) == -1.
  assert signs(tmp_path, [[45. + 50 * M, -100. + 30 * M, 0.]]).ahead(*HERE, 0.) == -1.
  assert signs(tmp_path, [[45. + 200 * M, -100., 0.]]).ahead(*HERE, 0.) == -1.


def test_no_file_and_bad_files(tmp_path):
  assert KnownSigns(str(tmp_path)).ahead(*HERE, 0.) == -1.
  for data in ("", "{", "[]", '{"signs": 5}', '{"signs": [[1, 2]]}', '{"signs": [["a", 2, 3]]}', '{"signs": [[NaN, 2, 3]]}'):
    assert signs(tmp_path, data).ahead(*HERE, 0.) == -1.


def test_a_new_file_is_read(tmp_path):
  k = signs(tmp_path, [])
  (tmp_path / "stop_signs.json").write_text(json.dumps({"signs": [[45. + 50 * M, -100., 0.]]}))
  os.utime(tmp_path / "stop_signs.json", (1e9, 1e9))
  k.load()
  assert k.ahead(*HERE, 0.) > 0.
