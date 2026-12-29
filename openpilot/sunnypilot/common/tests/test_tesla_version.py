import os
import re

from openpilot.common.basedir import BASEDIR
from openpilot.sunnypilot.common.tesla_version import get_tesla_version, with_tesla_version


def test_this_build_has_a_version_and_is_listed():
  version = get_tesla_version()
  assert re.fullmatch(r"\d+\.\d+(\.\d+)?", version)
  with open(os.path.join(BASEDIR, "docs", "TESLA_VERSIONS.md"), encoding="utf-8") as f:
    assert f"| {version} |" in f.read()


def test_shown_next_to_sunnypilots(tmp_path):
  assert with_tesla_version("2026.003.000") == f"Tesla {get_tesla_version()}, 2026.003.000"
  assert with_tesla_version("2026.003.000", str(tmp_path)) == "2026.003.000"
