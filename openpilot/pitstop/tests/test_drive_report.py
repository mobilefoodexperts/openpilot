import os

import pytest

from openpilot.cereal import messaging
from openpilot.pitstop import drive_report
from openpilot.pitstop.drive_report import MAX_EVENTS, MAX_FILES, DriveReport, sample

NOW = 1798000000.


@pytest.fixture
def report(tmp_path):
  r = DriveReport(str(tmp_path / "drives"), "0.1.12", lambda: "0000009b--c9a2ce2ff4", lambda: NOW)
  r.start(100.)
  return r


def drive(r, t, seconds, cruise=True, steering=True, v=20., **kw):
  for _ in range(round(seconds * 5)):
    t += .2
    r.add(t, v, cruise, steering, **kw)
  return t


def ended(r):
  return [(e["kind"], e["why"]) for e in r.data["ended"]]


def test_time_per_mode_and_file(report):
  t = drive(report, 100., 60)
  t = drive(report, t, 30, cruise=False)
  t = drive(report, t, 10, cruise=False, steering=False, v=0.)  # standing still counts for nothing
  report.stop(t)
  [d] = report.load()
  assert (d["both"], d["steering"], d["cruise"], d["moving"]) == pytest.approx((60, 30, 0, 90), abs=.5)
  assert d["meters"] == pytest.approx(1800, rel=.01)
  assert d["started"] == NOW - 100 and d["version"] == "0.1.12" and d["name"] == "0000009b--c9a2ce2ff4"
  assert report.data is None


@pytest.mark.parametrize("cruise, steering, kw, want", [
  (False, False, {"pressed": ("brake",)}, ("both", "Brake")),
  (False, True, {"pressed": ("brake",)}, ("cruise", "Brake")),
  (True, False, {"pressed": ("wheel",)}, ("steering", "Firm wheel turn")),
  (False, False, {}, ("both", "Stalk pushed away or cruise turned off")),
  (False, False, {"gear": "neutral"}, ("both", "Shifted out of Drive")),
  (False, False, {"alert": ("steerUnavailable/immediateDisable", "TAKE CONTROL: Steering fault", "critical")}, ("both", "TAKE CONTROL: Steering fault")),
])
def test_what_ended_it(report, cruise, steering, kw, want):
  t = drive(report, 100., 5)
  drive(report, t, 1, cruise=cruise, steering=steering, **kw)
  assert ended(report) == [want]


def test_a_brake_just_before_is_the_cause_an_old_one_is_not(report):
  t = drive(report, 100., 2, pressed=("brake",))
  t = drive(report, t, .6)
  t = drive(report, t, 1, cruise=False, steering=False)
  t = drive(report, t, 5)
  drive(report, t, 1, cruise=False, steering=False)
  assert [w for _, w in ended(report)] == ["Brake", "Stalk pushed away or cruise turned off"]


def test_cruise_and_steering_ending_together_is_one_event(report):
  t = drive(report, 100., 5)
  t = drive(report, t, .4, cruise=False)
  drive(report, t, 1, cruise=False, steering=False)
  assert [k for k, _ in ended(report)] == ["both"]


def test_alerts_count_once_each_time(report):
  t = drive(report, 100., 3, cruise=False, steering=False, alert=("seatbeltNotLatched/noEntry", "Seat belt", "normal"))
  t = drive(report, t, 1, cruise=False, steering=False)
  t = drive(report, t, 3, cruise=False, steering=False, alert=("seatbeltNotLatched/noEntry", "Seat belt", "normal"))
  drive(report, t, 3, alert=("driverUnresponsive3/warning", "DISENGAGE IMMEDIATELY", "critical"))
  assert [e["why"] for e in report.data["refused"]] == ["Seat belt"] * 2
  assert [e["why"] for e in report.data["takeovers"]] == ["DISENGAGE IMMEDIATELY"]


def test_bounded(report, tmp_path):
  t = 100.
  for _ in range(MAX_EVENTS + 20):
    t = drive(report, t, .4)
    t = drive(report, t, 1.4, cruise=False, steering=False)
  assert len(report.data["ended"]) == MAX_EVENTS
  folder = tmp_path / "drives"
  folder.mkdir(exist_ok=True)
  for i in range(MAX_FILES + 5):
    (folder / f"old{i}.json").write_text("{}")
    os.utime(folder / f"old{i}.json", (i, i))
  (folder / "notes.txt").write_text("not ours")
  report.stop(t)
  names = {p.name for p in folder.iterdir()}
  assert len(names) == MAX_FILES + 1 and "notes.txt" in names and "old0.json" not in names and "0000009b--c9a2ce2ff4.json" in names


def test_short_or_parked_is_not_a_drive(report):
  report.stop(drive(report, 100., 300, v=0.))
  assert report.load() == []


def test_a_wrong_clock_a_full_disk_and_a_broken_file(report, tmp_path, monkeypatch):
  report.wall = lambda: 1000.
  t = drive(report, 100., 61)
  [d] = report.load()
  assert d["started"] is None
  (tmp_path / "drives" / "bad.json").write_text("{")
  assert len(report.load()) == 1

  def full(*a, **kw):
    raise OSError(28, "No space left on device")
  monkeypatch.setattr(drive_report, "atomic_write", full)
  report.stop(drive(report, t, 61))  # no exception


def test_sample_from_messages():
  def msg(service, **fields):
    m = messaging.new_message(service)
    for k, v in fields.items():
      setattr(getattr(m, service), k, v)
    return m
  sp = msg("selfdriveStateSP")
  sp.selfdriveStateSP.mads.available, sp.selfdriveStateSP.mads.active = True, True
  data = {"carState": msg("carState", vEgo=10., brakePressed=True, gearShifter="drive").carState,
          "selfdriveState": msg("selfdriveState", enabled=False, alertText1="Seat belt", alertType="x/noEntry").selfdriveState,
          "selfdriveStateSP": sp.selfdriveStateSP,
          "modelDataV2SP": msg("modelDataV2SP", laneTurnDirection="turnLeft", navTurnTooLate=True, turnHeld="turnRight").modelDataV2SP}

  class SM(dict):
    alive = {"selfdriveState": True, "selfdriveStateSP": True, "modelDataV2SP": True}
  s = sample(SM(data))
  assert (s["cruise"], s["steering"], s["gear"], s["pressed"], s["alert"]) == (False, True, "drive", ("brake",), ("x/noEntry", "Seat belt", "normal"))
  assert s["turn"] == {"angle": 0., "left": False, "right": False, "pressed": False, "command": "left", "too_late": True, "held": True}
  SM.alive = {"selfdriveState": False, "selfdriveStateSP": True, "modelDataV2SP": False}
  s = sample(SM(data))
  assert not s["steering"] and s["alert"] == ("", "", "") and "command" not in s["turn"]


def one_turn(r, side="left", blinker=8., angle=300., v=4.5, lost=False, **kw):
  """A corner: 3 s straight with the turn command out, the wheel turned for 3 s, then straight for 6 s."""
  sign, t = 1 if side == "left" else -1, r.last_t
  start = t
  while t < start + 12.:
    t += .2
    s = t - start
    turning = 3. < s < 6.
    on = s < blinker
    turn = {"angle": sign * angle if turning else 0., "left": on and side == "left", "right": on and side == "right", "command": side if on else None}
    r.add(t, v, True, not (lost and s > 3.5), turn=turn | {k: x and on for k, x in kw.items()})


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("kw,result,why", [
  ({}, "made", ""), ({"pressed": True}, "made", "With your hands helping"), ({"lost": True}, "driver", "You steered"),
  ({"angle": 20.}, "missed", "It drove straight on"), ({"angle": 20., "blinker": 3.}, "missed", "The blinker was on for only 3 s"),
  ({"angle": 20., "too_late": True}, "missed", "Signaled too late for the speed"), ({"angle": 20., "held": True}, "missed", "Something was beside the car"),
  ({"angle": 20., "lost": True}, "missed", "Steering ended before the corner")])
def test_turns(report, side, kw, result, why):
  one_turn(report, side, **kw)
  [turn] = report.data["turns"]
  assert (turn["side"], turn["result"], turn["why"], turn["v"]) == (side, result, why, 4.5)
  assert turn["t"] < 1.


def test_one_blinker_is_one_turn_and_a_lane_change_is_none(report):
  one_turn(report, blinker=11.)  # still on well after the corner
  assert len(report.data["turns"]) == 1
  one_turn(report, "right")
  assert [t["side"] for t in report.data["turns"]] == ["left", "right"]
  t = report.last_t
  for _ in range(40):  # a blinker with no turn command
    t += .2
    report.add(t, 25., True, True, turn={"angle": 3., "left": True, "right": False, "command": None})
  assert len(report.data["turns"]) == 2


def test_turns_are_saved(report):
  one_turn(report)
  t = drive(report, report.last_t, 60)
  report.stop(t)
  assert report.load()[0]["turns"][0]["result"] == "made"
