import fnmatch
import subprocess

from openpilot.common.basedir import BASEDIR
from openpilot.selfdrive.modeld.helpers import MODELS_DIR, chestnut_compiled, modeld_pkl_path


def test_the_big_model_nobody_loads_is_not_downloaded():
  exclude = subprocess.check_output(["git", "config", "-f", ".lfsconfig", "--get", "lfs.fetchexclude"], cwd=BASEDIR, text=True).strip().split(",")
  models = "openpilot/selfdrive/modeld/models"
  assert exclude == [f"{models}/{modeld_pkl_path(True).name}"]
  assert not chestnut_compiled()  # the day comma's own big model runs on a Chestnut here, it has to be downloaded again
  for needed in ("driving_supercombo.onnx", "dmonitoring_model.onnx"):
    assert (MODELS_DIR / needed).exists() and not any(fnmatch.fnmatchcase(f"{models}/{needed}", p) for p in exclude)
