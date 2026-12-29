"""This fork's own version, shown on the comma next to sunnypilot's. One number per build, listed in docs/TESLA_VERSIONS.md."""
import os

from openpilot.common.basedir import BASEDIR

VERSION_FILE = os.path.join("openpilot", "sunnypilot", "common", "TESLA_VERSION")


def get_tesla_version(basedir: str = BASEDIR) -> str:
  """For example "0.1.4", or "" for a build without one."""
  try:
    with open(os.path.join(basedir, VERSION_FILE)) as f:
      return f.read().strip()
  except OSError:
    return ""


def with_tesla_version(version: str, basedir: str = BASEDIR) -> str:
  tesla = get_tesla_version(basedir)
  return f"Tesla {tesla}, {version}" if tesla else version
