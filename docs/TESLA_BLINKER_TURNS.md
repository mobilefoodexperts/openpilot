# Blinker turns

With **blinker turns** on (Settings > Driving), your blinker tells the driving model to turn that way at the corner, below 19 mph. sunnypilot calls it Lane Turn Desire. It is off by default: without it, the blinker only changes lanes and the model guesses at corners. **The changes below are not driven yet: they have only passed software tests.**

## If the car doesn't take the turn

1. Is **blinker turns** on?
2. Are you below 19 mph? It does not slow down for the corner by itself. [Route turns](TESLA_ROUTE_TURNS.md) does.
3. Are your hands light? A steady push on the wheel (1.5 Nm for 0.6 s) gives you the wheel back, also in a turn.
4. Does it say **Something on Your Right** (or Left)? Look, then nudge the wheel toward the turn.
5. Is **Pause Lateral Control with Blinker** off? It switches the steering off when you signal.
6. Does it start the turn but go too wide or give up? Try **stronger turns (alpha)**.

## What changed in 0.1.12

- **Something beside the car no longer drops the turn silently.** The blind spots are the parking sensors, which see anything within 10 ft: at a corner also parked cars, poles and walls. Now the turn waits, says why, and goes on when you nudge the wheel. Once the wheel is in the turn, it finishes.
- **One turn command per turn.** The model forgets a command after about 5 seconds, so it is sent again while the car waits, but not once it is turning, and not for 5 seconds after a turn: that could take the next side street. From EVPilot.
- **Stronger turns (alpha), off by default.** Follows the model's planned path where its steering request lags behind it, with a tighter limit for right turns, which clipped curbs. From EVPilot, driven on Rivians only. All steering limits still apply.

## If the blind spot sensors are missing or fail

| What happens | What the car does |
|---|---|
| Sensors missing, unplugged, silent or off | It sees nothing beside the car. Lane changes: **Blind Spot Sensors Not Working** shows, and it always waits for you to nudge the wheel. Turns still work |
| A sensor covered in snow, ice or mud reads the same distance all the time | It blocks that side at first. After 20 seconds and a quarter mile without moving, that sensor is ignored |
| The Autopilot computer's own blind spot warning | Used too. It only adds a warning, never clears one |

Always look yourself: the sensors reach about 10 ft and do not see fast cars coming from behind.

## Also in 0.1.12

- **GPS:** without a fresh GPS fix, the map no longer slows the car for a curve or keeps an old speed limit. The age check compared two different clocks, so it never expired. From Nitrotito.
- **Stops:** below 2 mph a braking plan never turns into throttle, so the car no longer creeps toward a stopped car. From EVPilot. Needs alpha longitudinal.
