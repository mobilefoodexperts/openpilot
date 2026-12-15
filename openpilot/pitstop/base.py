"""Attributes and helpers the PitStop mixins share, declared for the type checker.

PitStopServer (server.py) sets the attributes in __init__ and gets the helpers from the
other mixins; this class only names them so each mixin type-checks on its own.
"""
from collections.abc import Callable
from typing import Any

from openpilot.common.params import Params


class PitStopBase:
  params: Params
  _can_handler: Any
  _running: bool
  _model_state: Any
  _device_state: Any
  _chestnut_state: Any
  _chestnut_state_valid: Any
  _diag: Any
  _gps_location: Any
  _calibration: Any
  _speed_data: dict
  _cockpit_data: dict
  _is_engaged: bool
  _static_version: str

  # helpers from LogMixin and UtilMixin
  _read_swaglog: Callable[..., Any]
  _read_journal: Callable[..., Any]
  _read_pitstop: Callable[..., Any]
  _read_crashes: Callable[..., Any]
  _smart_put: Callable[..., Any]
  _param_to_str: Callable[..., str]
