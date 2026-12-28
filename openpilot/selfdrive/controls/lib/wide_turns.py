# The idea is EVPilot's (github.com/evpilotgo/openpilot, MIT)
import math

GAIN = 1.  # 1: the rear wheels run where the planned path is


def wide_turn_curvature(curvature: float, wheelbase: float) -> float:
  """In a turn the rear wheels run inside the front ones, by r - sqrt(r^2 - wheelbase^2). Widen the turn by that much: 9 in at a radius
  of 19 m, nothing you would notice from 50 m. Never tightens a turn, never changes its direction."""
  x = wheelbase * curvature
  if not math.isfinite(x) or abs(x) >= 1.:
    return curvature
  return curvature / (1. + GAIN * (1. - math.sqrt(1. - x * x)))
