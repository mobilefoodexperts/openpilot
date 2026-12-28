import ast
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from jetlink.openpilot.testing import check_adapter, check_fallback, check_seam
from openpilot import jetlink_adapter
from openpilot.cereal import log

ROOT = Path(__file__).parents[4]
MODELDS = (ROOT / 'openpilot/selfdrive/modeld/modeld.py', ROOT / 'openpilot/sunnypilot/modeld_v2/modeld.py')
HOOKS = ('should_run', 'status', 'reason', 'prepare', 'handed_over', 'state', 'shutdown_step', 'runtime', 'swap_events')


@pytest.fixture
def switch(tmp_path, monkeypatch):
  (tmp_path / 'd').mkdir()
  monkeypatch.setenv('PARAMS_ROOT', str(tmp_path))
  monkeypatch.delenv('OPENPILOT_PREFIX', raising=False)
  jetlink_adapter._on_hooks.cache_clear()
  yield lambda v: (tmp_path / 'd' / 'JetlinkLink').write_text(v)
  jetlink_adapter._on_hooks.cache_clear()


def test_the_adapter(switch):
  switch('1')
  assert check_adapter(jetlink_adapter, heavy=('openpilot.common.params', 'openpilot.common.swaglog', 'openpilot.cereal')) == []


@pytest.mark.parametrize('path', MODELDS, ids=lambda p: p.parts[-2])
def test_both_modelds_have_every_hook(path):
  assert check_seam(path) == []


def test_the_fallback(switch):
  assert check_fallback(jetlink_adapter._NoJetlink('jetlink is missing'), HOOKS, link_on=jetlink_adapter.link_on) == []


@pytest.mark.parametrize('value, on', [('0', False), ('', False), ('1', True), ('2', True), ('1\n', True)])
def test_the_switch(switch, value, on):
  assert not jetlink_adapter.link_on()  # never set
  switch(value)
  assert jetlink_adapter.link_on() == on
  assert (jetlink_adapter.hooks() is jetlink_adapter.OFF) == (not on)


def test_off_changes_nothing(switch):
  h, model = jetlink_adapter.hooks(), object()
  assert not h.should_run(False, None, None) and not h.prepare(False) and not h.handed_over(model)
  assert h.reason() is None and h.shutdown_step(True) is True and h.shutdown_step(False) is False
  assert jetlink_adapter.status_text() == 'off'


def test_off_does_not_even_import_jetlink(switch):
  code = 'import sys; from openpilot import jetlink_adapter as j; h = j.hooks(); h.prepare(False); h.should_run(1, 2, 3); j.status_text(); ' + \
         'print([m for m in sys.modules if m.split(".")[0] in ("jetlink", "numpy")])'
  assert subprocess.check_output([sys.executable, '-c', code], cwd=ROOT, text=True).strip() == '[]'


def test_a_broken_jetlink_is_off_with_a_reason(switch, monkeypatch):
  switch('1')
  monkeypatch.setitem(sys.modules, 'jetlink.openpilot.hooks', None)
  h = jetlink_adapter.hooks()
  assert not h.prepare(False) and not h.should_run(False, None, None) and h.shutdown_step(True)
  assert 'jetlink is missing' in h.reason()


def test_steering_without_cruise_counts_as_in_control():
  sm = {'selfdriveStateSP': SimpleNamespace(mads=SimpleNamespace(enabled=False)),
        'carControl': SimpleNamespace(enabled=False, latActive=False, longActive=False), 'selfdriveState': SimpleNamespace(enabled=False, active=False)}
  a = jetlink_adapter.adapter()
  assert not a.engaged(sm)
  sm['selfdriveStateSP'].mads.enabled = True
  assert a.engaged(sm)


def test_action_with_and_without_blendful():
  from openpilot.selfdrive.controls.lib.drive_helpers import smooth_value
  from openpilot.selfdrive.modeld import modeld
  output, prev = {'action': np.array([[4., .5]], dtype=np.float32)}, log.ModelDataV2.Action(desiredCurvature=.001)
  f = jetlink_adapter.adapter().action_function()
  args = (output, prev, .2, .2, 20.)
  assert f(*args).desiredCurvature == modeld.get_action_from_model(*args).desiredCurvature
  assert f(*args, lambda raw: 0.).desiredCurvature == pytest.approx(f(*args).desiredCurvature)
  assert f(*args, lambda raw: .002).desiredCurvature == pytest.approx(smooth_value(.01 + .002, .001, modeld.LAT_SMOOTH_SECONDS), abs=1e-7)


def test_a_turn_does_not_need_what_the_big_model_lacks():
  # modeld_v2 clears each finished turn from the model's memory. A Jetlink big model has no such call, and the error would drop it
  checks = [n for n in ast.walk(ast.parse(MODELDS[1].read_text())) if isinstance(n, ast.If) and 'clear_turn_desire' in ast.unparse(n.test)]
  assert [ast.unparse(c.test) for c in checks] == ["hasattr(turn_model, 'clear_turn_desire')"]
