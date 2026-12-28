import math
from types import SimpleNamespace

from openpilot.cereal import custom
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.stop_warning import LIGHT, STOP, StopWarning
from openpilot.sunnypilot.selfdrive.selfdrived.events import ET, EVENTS_SP

EventNameSP = custom.OnroadEventSP.EventName


def drive(v=11., start=200., kind=STOP, brake_at=None, driving=True, lost_at=None, seconds=30.):
  """Toward a sign that the map sees once a second. [(m to it, warning)]"""
  w, out, d = StopWarning(sm=None), [], start
  for i in range(round(seconds / .05)):
    t = i * .05
    road = None
    if i % 20 == 0 and (lost_at is None or d > lost_at):
      road = SimpleNamespace(stopSign=max(d, 0.) if kind == STOP else 0., trafficLight=max(d, 0.) if kind == LIGHT else 0.)
    out.append((d, w.step(v, brake_at is not None and d < brake_at, driving, t, road)))
    d -= v * .05
  return out


class TestStopWarning(OpenpilotTestCase):
  def test_in_time_to_stop_gently(self):
    for v in (6., 11., 18., 25.):
      for kind in (STOP, LIGHT):
        need = v * 2. + v ** 2 / 3.
        told = [d for d, w in drive(v, need + 100., kind) if w == kind]
        assert need < told[0] < need + 2. * v, v  # early enough, not much earlier
        assert told[-1] < v and told[-1] > -1.  # until it is behind the car

  def test_quiet_once_the_driver_brakes(self):
    out = drive(brake_at=50.)
    assert any(w for d, w in out if d > 50.5) and not any(w for d, w in out if d < 49.)

  def test_not_while_the_driver_drives_or_far_away(self):
    assert not any(w for _, w in drive(driving=False))
    assert not any(w for _, w in drive(start=900.))

  def test_goes_on_for_a_moment_without_the_map(self):
    out = drive(lost_at=60.)
    assert any(w for d, w in out if 35. < d < 55.) and not any(w for d, w in out if d < 20.)

  def test_the_next_sign_warns_again(self):
    w = StopWarning(sm=None)
    road = lambda d: SimpleNamespace(stopSign=d, trafficLight=0.)  # noqa: E731
    assert w.step(11., False, True, 0., road(50.)) == STOP
    assert w.step(11., True, True, .05, road(49.)) is None
    assert w.step(11., False, True, .1, road(48.)) is None  # braked for already
    assert w.step(11., False, True, .15, road(200.)) is None
    assert w.step(11., False, True, .2, road(60.)) == STOP

  def test_off_by_default(self):
    assert Params().get_default_value("StopSignWarning") is False
    assert StopWarning(sm=SimpleNamespace(update=lambda _: 1 / 0)).update(11., False, True, 0.) is None

  def test_the_words(self):
    texts = {k: EVENTS_SP[k][ET.WARNING] for k in (EventNameSP.stopSignAhead, EventNameSP.trafficLightAhead)}
    assert all("You Brake" in a.alert_text_2 for a in texts.values())
    assert not any(word in a.alert_text_1 + a.alert_text_2 for a in texts.values() for word in ("Green", "Clear", "Go"))
    assert math.isinf(StopWarning(sm=None).distance[STOP])
