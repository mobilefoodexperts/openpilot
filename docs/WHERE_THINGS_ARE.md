# Where things are

What each part of this build does, the file it is in, and the numbers that control it. Line numbers are for version 0.1.77 and move with every change:
search for the name if a line does not fit. Speeds in the code are in meters per second (1 m/s = 2.24 mph), distances in meters, angles in degrees.

## Driving: turns

| What | Now | Where |
|---|---|---|
| Smarter turns: nothing happens from this speed up | 20 mph | [route_turn.py:38](../openpilot/sunnypilot/selfdrive/controls/lib/route_turn.py#L38) |
| How slow it goes for a corner | 15 mph | [route_turn.py:55](../openpilot/sunnypilot/selfdrive/controls/lib/route_turn.py#L55) |
| How hard it slows down for it | 1.2, at most 2.0 m/s² | [route_turn.py:57](../openpilot/sunnypilot/selfdrive/controls/lib/route_turn.py#L57) |
| How long before the corner the model is told | 2.4 s, 19 m | [route_turn.py:68](../openpilot/sunnypilot/selfdrive/controls/lib/route_turn.py#L68) |
| Stronger turns: how much more it may steer | at most 30% | [lane_turn_gain.py](../openpilot/sunnypilot/selfdrive/controls/lib/lane_turn_gain.py) |
| After a corner: no second turn where the map has none | on | [corner_guard.py](../openpilot/sunnypilot/selfdrive/controls/lib/corner_guard.py) |
| A turn that starts too late gets more steering | off | `TIGHT`, `MOST`, `MORE` in [late_turn.py](../openpilot/sunnypilot/selfdrive/controls/lib/late_turn.py) |
| In a corner: no braking for what stands beside the way | on | `BESIDE_THE_WAY`, `ALWAYS_NEAR` in [radard.py](../openpilot/selfdrive/controls/radard.py) |
| Blinker from 20 to 35 mph: a turn when there is no lane to change into | on, with Smarter turns | `only_a_turn`, `SURE_SPEED`, `SURE_DECEL` in [route_turn.py](../openpilot/sunnypilot/selfdrive/controls/lib/route_turn.py) |
| The list of real stop signs, for Finish the stop | no list | [known_signs.py](../openpilot/pitstop/known_signs.py), `SIGN_BEFORE`, `SIGN_AFTER` in [finish_stop.py](../openpilot/sunnypilot/selfdrive/controls/lib/finish_stop.py) |
| When a blinker means a turn and when a lane change | 20 mph | [lane_turn_desire.py](../openpilot/sunnypilot/selfdrive/controls/lib/lane_turn_desire.py), setting `LaneTurnValue` |
| "Left Turn Ahead": how long before | 9 s, between 100 and 350 m | [turn_ahead.py:10](../openpilot/sunnypilot/selfdrive/controls/lib/turn_ahead.py#L10) |
| Wider turns, lane guard | off | [wide_turns.py](../openpilot/selfdrive/controls/lib/wide_turns.py), [lane_guard.py](../openpilot/selfdrive/controls/lib/lane_guard.py) |

## Driving: gas, brakes and stops

| What | Now | Where |
|---|---|---|
| Extra gas of each driving personality | relaxed 0, standard 0.15, aggressive 0.3 m/s² | [accel_boost.py:14](../openpilot/selfdrive/controls/lib/accel_boost.py#L14) |
| No extra gas while the model brakes, below | 10 to 15 mph | [accel_boost.py:11](../openpilot/selfdrive/controls/lib/accel_boost.py#L11) |
| Finish the stop | locked: it can not tell a sign from a light turning green | [finish_stop.py:15](../openpilot/sunnypilot/selfdrive/controls/lib/finish_stop.py#L15) |
| Set speed assist, closer following gap | off | [set_speed_assist.py](../openpilot/sunnypilot/selfdrive/controls/lib/set_speed_assist.py), [follow_buffer.py](../openpilot/sunnypilot/selfdrive/controls/lib/follow_buffer.py) |
| Where all of it comes together |  | [longitudinal_planner.py](../openpilot/selfdrive/controls/lib/longitudinal_planner.py) |

The driving model itself (what the car sees and where it wants to go) is comma's. It is a trained file, not code with numbers to change. Another one can be picked in Settings > Models.

## What the comma does

| What | Now | Where |
|---|---|---|
| Pause when parked | after 3 minutes in Park | [parked_pause.py:11](../openpilot/sunnypilot/system/parked_pause.py#L11) |
| Navigation: when a wrong turn is noticed | 25 m off, or 12 m off and pointing elsewhere | [navd.py:17](../openpilot/selfdrive/navigation/navd.py#L17) |
| The route map on the comma |  | [navigation.py](../openpilot/selfdrive/ui/mici/onroad/navigation.py) (looks), [offline_renderer.py](../openpilot/selfdrive/navigation/offline_renderer.py) (streets) |
| Confidence ball: colors | green over 50%, orange over 20%, red below | [confidence_ball.py:67](../openpilot/selfdrive/ui/mici/onroad/confidence_ball.py#L67) |
| Confidence ball: size | 16 | [confidence_ball.py:60](../openpilot/selfdrive/ui/mici/onroad/confidence_ball.py#L60) |
| The driving screen |  | [augmented_road_view.py](../openpilot/selfdrive/ui/mici/onroad/augmented_road_view.py), [hud_renderer.py](../openpilot/selfdrive/ui/mici/onroad/hud_renderer.py) |
| Warnings: words, colors, sounds |  | [events.py](../openpilot/selfdrive/selfdrived/events.py) |

## What goes to the owner's own page

| What | Now | Where |
|---|---|---|
| Live picture: how often, size, quality | 3 a second, 672 x 380, 50 | [hub_view.py:17](../openpilot/pitstop/hub_view.py#L17) |
| Drive logs over a phone: most in a day | 60 MB | [hub_logs.py:25](../openpilot/pitstop/hub_logs.py#L25) |
| Drive videos: most in a day | 500 MB | [hub_logs.py:28](../openpilot/pitstop/hub_logs.py#L28) |
| Drive report: what counts as a turn, as help, as a stop |  | [drive_moments.py:9](../openpilot/pitstop/drive_moments.py#L9) |
| Linking the page |  | [hub_link.py](../openpilot/sunnypilot/common/hub_link.py) |

## Switches: adding one or taking one out

A switch needs two places, and the code that asks for it:

1. Its name and what it is at first: [params_keys.h:285](../openpilot/common/params_keys.h#L285).
2. The button on the comma: [driving.py:38](../openpilot/selfdrive/ui/mici/layouts/settings/driving.py#L38) for driving, [developer.py:99](../openpilot/selfdrive/ui/mici/layouts/settings/developer.py#L99) for everything else. The order of the buttons is the list below them.

To take a switch out, remove the button and the feature stays as its first setting says.

| Switch | Name in the code | At first |
|---|---|---|
| Smarter turns | `RouteTurns` | on |
| Stronger turns | `TurnPlanFollow` | off |
| Check corners on the map | `CornerGuard` | on |
| Wider turns | `WideTurns` | off |
| Lane guard | `LaneGuardEnabled` | off |
| Set speed assist | `SetSpeedAssist` | off |
| Closer following gap | `FollowBufferReduced` | off |
| Navigation | `NavigationEnabled` | off |
| Pause when parked | `PauseWhenParked` | on |
| Eyes | `OnroadEyes` | off |

## Safety parts

These catch the mistakes of everything above. We have not changed their numbers.

| What | Now | Where |
|---|---|---|
| Driver monitoring: looking away | 5, 8 and 13 s | [policy.py:34](../openpilot/selfdrive/monitoring/policy.py#L34) |
| Driver monitoring: no face seen, hands on the wheel | 5, 15 and 25 s | [policy.py:31](../openpilot/selfdrive/monitoring/policy.py#L31) |
| Most steering, gas and brake the car accepts |  | `opendbc/car/tesla/values.py` and `opendbc/safety` in the opendbc part |

## From a change to the car

1. Change the file on the `tesla-next` branch and run the tests that belong to it (the `tests` folder next to it).
2. Raise `openpilot/sunnypilot/common/TESLA_VERSION`, add a row to [TESLA_VERSIONS.md](TESLA_VERSIONS.md) and tag it.
3. Try it on recorded drives. What we got wrong most often looked right until we saw the video.
4. `tesla-car` moves to it. The comma gets it under Settings > Software: check for update, download update, install now.
5. Owners get it on `tesla` only after it has driven well.
