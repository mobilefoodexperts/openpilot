import sys
import types

import numpy as np
import pytest

# long_mpc needs the compiled acados solver only to run the MPC, not for its constants
_SOLVER = "openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.acados_ocp_solver_pyx"
if _SOLVER not in sys.modules:
  try:
    __import__(_SOLVER)
  except ImportError:
    sys.modules[_SOLVER] = types.SimpleNamespace(AcadosOcpSolverCython=None)  # type: ignore[assignment]

from openpilot.common.constants import CV
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import STOP_DISTANCE
from openpilot.sunnypilot.selfdrive.controls.lib import follow_buffer
from openpilot.sunnypilot.selfdrive.controls.lib.follow_buffer import (FollowBuffer, REDUCED_BUFFER, RESTORE_FADE_T,
                                                                       RESTORE_HOLD_T)

HWY = 43 * CV.MPH_TO_MS
TOWN = 15 * CV.MPH_TO_MS


@pytest.fixture
def buffer(mocker):
  def make(enabled):
    params = mocker.patch.object(follow_buffer, "Params").return_value
    params.get_bool.return_value = enabled
    return FollowBuffer()
  return make


def lead(a, present=True):
  return types.SimpleNamespace(present=present, aLeadK=a)


def kept(fb, v_ego, ld=None, crash=False, v_plan=None):
  """The buffer the MPC ends up keeping."""
  v_plan = np.array([v_ego if v_plan is None else v_plan])
  return STOP_DISTANCE - fb.update(v_plan, v_ego, ld, crash)[0]


def run(fb, seconds, v_ego, ld=None, crash=False):
  out = None
  for _ in range(round(seconds / DT_MDL)):
    out = kept(fb, v_ego, ld, crash)
  return out


def test_off_keeps_the_full_buffer(buffer):
  fb = buffer(False)
  assert np.all(fb.update(np.linspace(0., 35., 33), HWY, lead(-4.), True) == 0.)


@pytest.mark.parametrize("mph", [0., 10., 25., 35., 45., 75.])
def test_on_keeps_3_m_at_every_speed(buffer, mph):
  fb = buffer(True)
  assert kept(fb, mph * CV.MPH_TO_MS) == pytest.approx(REDUCED_BUFFER)


def test_never_adds_distance(buffer):
  fb = buffer(True)
  removed = fb.update(np.linspace(0., 40., 81), HWY, lead(0.))
  assert np.all(removed >= 0.) and np.all(removed <= STOP_DISTANCE - REDUCED_BUFFER)


def test_hard_braking_lead_at_speed_restores_the_full_buffer(buffer):
  fb = buffer(True)
  assert kept(fb, HWY, lead(-1.9)) == pytest.approx(REDUCED_BUFFER)
  assert kept(fb, HWY, lead(-2.1)) == pytest.approx(STOP_DISTANCE)


def test_hard_braking_lead_in_town_keeps_the_closer_stop(buffer):
  fb = buffer(True)
  assert run(fb, 1., TOWN, lead(-3.)) == pytest.approx(REDUCED_BUFFER)


def test_no_lead_or_absent_lead_never_restores(buffer):
  fb = buffer(True)
  assert kept(fb, HWY, None) == pytest.approx(REDUCED_BUFFER)
  assert kept(fb, HWY, lead(-4., present=False)) == pytest.approx(REDUCED_BUFFER)


def test_crash_check_restores_at_any_speed(buffer):
  fb = buffer(True)
  assert kept(fb, TOWN, lead(0.), crash=True) == pytest.approx(STOP_DISTANCE)


def test_holds_then_fades_back_at_speed(buffer):
  fb = buffer(True)
  kept(fb, HWY, lead(-3.))
  assert run(fb, RESTORE_HOLD_T - 0.1, HWY, lead(0.)) == pytest.approx(STOP_DISTANCE)
  mid = run(fb, 0.1 + RESTORE_FADE_T / 2, HWY, lead(0.))
  assert REDUCED_BUFFER < mid < STOP_DISTANCE
  assert run(fb, RESTORE_FADE_T, HWY, lead(0.)) == pytest.approx(REDUCED_BUFFER)


def test_stays_full_after_a_stop_until_back_up_to_speed(buffer):
  fb = buffer(True)
  kept(fb, HWY, lead(-3.))
  # stopped behind the lead well past the hold: must not shrink, or the planner would creep closer
  assert run(fb, 20., 0., lead(0.)) == pytest.approx(STOP_DISTANCE)
  assert run(fb, 10., TOWN, lead(0.)) == pytest.approx(STOP_DISTANCE)
  assert run(fb, RESTORE_FADE_T + 0.1, HWY, lead(0.)) == pytest.approx(REDUCED_BUFFER)


def test_restore_tracks_even_while_the_toggle_is_off(buffer):
  fb = buffer(False)
  kept(fb, HWY, lead(-3.))
  fb.params.get_bool.return_value = True
  fb.frame = 0  # re-read the toggle on the next update
  assert kept(fb, HWY, lead(0.)) == pytest.approx(STOP_DISTANCE)
