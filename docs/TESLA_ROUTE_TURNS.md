# Route turns (alpha)

With a route set, the car slows for the next turn and makes it, after you confirm that turn with the blinker. Off by default. **Not driven yet: it has only passed software tests.**

## Set it up

1. Settings > Developer: **navigation (alpha)** and **alpha longitudinal** on. Alpha longitudinal may turn off the car's automatic emergency braking.
2. Settings > Driving: **route turns (alpha)** on.
3. Turn off **Pause Lateral Control with Blinker** and **Smart Cruise Control - Vision** if you use them. The first stops steering when you signal, the second can slow a turn to a crawl.
4. Set a destination in PitStop, or on the Tesla's screen if PitStop follows it. To take turns from the Tesla's own route, download the offline maps for your area in PitStop: without them it follows the route's line and makes no turns.

## Use it

- The comma says **Signal Left** or **Signal Right** when it is time: about 320 ft before the turn at 25 mph, 690 at 40. Signal within 3 seconds, from the lane you will turn from, and keep the blinker on. With no signal the car goes straight.
- The car already eases off to about 22 mph before the turn, also with no signal yet. In simulation a signal 130 ft before a tight corner is then enough, from 30, 40 and 50 mph. The gas or the other blinker calls it off for that turn. Drive straight past such a turn, and it stops easing off until you signal for one. It never eases off above 51 mph: there the route may be the frontage road's, so only your signal slows the car. Below that it still can, for a road up to 80 ft beside yours. Then press the gas.
- With no destination set, **Smarter turns** (on by default) tells a corner from a lane change with the offline map. On a route it leaves the turns to Route turns while that is on: the two never act on the same turn.
- PitStop > Navigate says what is in the way when route turns can't work. The route is only made once the car is on.
- Signaling by yourself, do it about 8 seconds before the turn. On roads faster than about 45 mph, signal about 15 seconds before.
- **Slowing for Turn** shows, then **Turning Left** or **Turning Right** about 3 seconds before the car steers.
- Before **Turning** shows, blinker off calls it off. After that, steer or brake.
- Signal late and it brakes harder, up to 2.5 m/s². Too late for that, it goes straight without braking for the turn and says **Too Late for This Turn**.

| Turn | Speed |
|---|---|
| Left or right | about 15 mph, less for a tight corner: about 11 mph at 29 ft of radius |
| Sharp | about 10 mph |

The speeds come from openpilot's cornering limit (3 m/s2): the tightest path is about 49 ft of radius at 15 mph, 32 ft at 12 and 87 ft at 20. Faster, the car would swing wide, not turn quicker. They are `NAV_TURN_FAR_SPEED`, `NAV_TURN_NEAR_SPEED` and `NAV_TURN_SPEED` in `nav_desire.py` (left and right swap where traffic keeps left).

## What it can't do

- It does not check for red lights or stop signs: you brake. Once stopped with the blinker on, it waits until you tap the gas.
- It does not see cross traffic, oncoming gaps, people or cyclists, and does not know whose turn it is.
- No U-turns or roundabouts, and no exits.
- The HW1 steering stops at one full turn of the wheel, about 23 ft of radius at best.
- It needs a fix from the comma's own GPS. The car's GPS may be 3 seconds old, so it only moves the map.

## First drives

1. Get 0.1.39 working and driven first, as [Tesla versions](TESLA_VERSIONS.md) says, so a problem can be told apart from route turns.
2. A quiet neighborhood by day, no traffic, one block at a time. Hands on the wheel, foot over the brake.
3. Easy right turns first, then left turns with nobody coming.
4. Save the drives: each turn command is in the log as `nav_turn_pulse`.

## Where it comes from

Ported from [SeanLouei/openpilot `nav`](https://github.com/SeanLouei/openpilot/tree/nav) (2f7f62e, Dec 23, 2026), which adapts [StarPilot's](https://github.com/firestar5683/StarPilot) navigation desires. MIT license, notices kept in the files.

Changed here: speeds by side (his is 10 mph for every turn), PitStop's routing and destinations kept, turns only on the comma's own GPS, an old route dropped as soon as the destination changes.
Left out: his phone web page (it uses PitStop's port 8082), iPhone GPS and the GPS chip reset at every start. His modes that turn, change lanes or exit without the blinker are still in the code, off, with no switch in the menus.
