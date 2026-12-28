"""Jetlink: comma's big driving models on a computer plugged into the comma's USB-C port (github.com/zoompilot/jetlink, MIT).

Off by default (JetlinkLink), and then nothing in jetlink_repo runs. The adapter shape is from its docs/porting.md. manager imports this to
build its process list and runs it as the owner of the port, so the top level imports the standard library only. When Jetlink fails, every
hook answers as if it were off: the comma drives on its own small model.
"""
import functools
import os

API = 4              # the jetlink.openpilot API this adapter is written to
OWNER = 'jetlinkd'   # manager's name for the process that owns the USB port


def _adapter_class():
  from jetlink.openpilot.stock import Stock

  class Adapter(Stock):
    """Stock openpilot plus MADS: steering without cruise counts as in control, so the model never switches then."""
    IN_CONTROL_SERVICES = Stock.IN_CONTROL_SERVICES + ('selfdriveStateSP',)

    def engaged(self, sm) -> bool:
      return super().engaged(sm) or sm['selfdriveStateSP'].mads.enabled

    def action_function(self):
      """modeld_v2 (a sunnypilot model) also passes Blendful's nudge, which goes on the curvature before smoothing."""
      def get_action_from_model(model_output, prev_action, lat_action_t, long_action_t, v_ego, blendful=None):
        from openpilot.selfdrive.controls.lib.drive_helpers import smooth_value
        from openpilot.selfdrive.modeld import modeld
        args = (model_output, prev_action, lat_action_t, long_action_t, v_ego)
        if blendful is None:
          return modeld.get_action_from_model(*args)
        action = modeld.get_action_from_model(*args, lat_smooth_seconds=0.)
        if v_ego > modeld.MIN_LAT_CONTROL_SPEED:
          raw = action.desiredCurvature
          action.desiredCurvature = float(smooth_value(raw + blendful(raw), prev_action.desiredCurvature, modeld.LAT_SMOOTH_SECONDS))
        return action
      return get_action_from_model

  return Adapter


def adapter():
  return _adapter_class()()


def owner_config():
  return _adapter_class().owner_config()


def main():
  _adapter_class().main()


def link_on() -> bool:
  """The switch, read as a file, so it works with no jetlink at all."""
  prefix = os.environ.get('OPENPILOT_PREFIX', '')
  root = os.environ.get('PARAMS_ROOT') or ('/data/params' if os.path.isfile('/AGNOS') else os.path.expanduser(f'~/.comma{prefix}/params'))
  try:
    with open(os.path.join(root, os.environ.get('OPENPILOT_PREFIX', 'd'), 'JetlinkLink')) as f:
      return f.read().strip() not in ('', '0')
  except OSError:
    return False


def _cloudlog():
  from openpilot.common.swaglog import cloudlog
  return cloudlog


class _NoJetlink:
  """The hooks without a usable jetlink: off on every one."""
  def __init__(self, why): self._why = why
  def should_run(self, started, params, CP): return False
  def status(self): return None
  def reason(self): return self._why if link_on() else None
  def prepare(self, chestnut): return False
  def handed_over(self, model): return False
  def state(self, model): return 'none'
  def shutdown_step(self, should_shutdown, reason=''): return should_shutdown
  def runtime(self): return None
  def swap_events(self, tick_s): return None


OFF = _NoJetlink("")


def hooks():
  """What every hook line calls. With the switch off nothing of jetlink is even imported. Never raises."""
  return _on_hooks() if link_on() else OFF


@functools.cache
def _on_hooks():
  """One per process."""
  try:
    from jetlink.openpilot.hooks import Hooks
    return Hooks(API, adapter, link_on=link_on, log=_cloudlog)
  except Exception as e:
    try:
      from jetlink.openpilot.hooks import Off
    except Exception:
      return _NoJetlink(f"jetlink is missing: {e}")
    return Off(str(e), link_on=link_on)


def should_run(started, params, CP) -> bool:
  return hooks().should_run(started, params, CP)


def status_text() -> str:
  """One line for the settings page."""
  if not link_on():
    return "off"
  reason = hooks().reason()
  if reason:
    return reason
  status = hooks().status()
  if status is None:
    return "not available"
  return str((status.progress or {}).get('msg') or status.phase)


if __name__ == "__main__":
  main()
