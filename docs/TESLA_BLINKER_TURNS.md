# Blinker turns

With **blinker turns** on (Settings > Driving), your blinker tells the driving model to turn that way at the corner, at 20 mph or below. sunnypilot calls it Lane Turn Desire. It is off by default: without it, the blinker only changes lanes and the model guesses at corners. **The changes below are not driven yet: they have only passed software tests.**

## If the car doesn't take the turn

1. Is **blinker turns** on?
2. Are you at 20 mph or below when you signal? Above that the blinker is a lane change. 20 is still too fast for a normal corner: turn on **slow for turns (alpha)**, or slow to 12 to 15 mph yourself.
3. Are your hands light? A steady push on the wheel (1.5 Nm for 0.6 s) gives you the wheel back, also in a turn.
4. Does it say **Something on Your Right** (or Left)? Look, then nudge the wheel toward the turn.
5. Is **Pause Lateral Control with Blinker** off? It switches the steering off when you signal.
6. Does the steering switch off when you brake? Set **Steering Mode on Brake Pedal** to **Remain Active**, in PitStop under Settings > Steering. Only your foot on the pedal counts, not regen or the car's own braking.
7. Does it start the turn but go too wide or give up? Try **stronger turns (alpha)**.

## Red lights and stop signs: you brake

**The car does not check for red lights, stop signs, people or cross traffic.** The driving model stops for some of them, but not every time. Always be ready to brake.

- The turn starts with your blinker. That is you saying it is clear.
- With **Slow for turns** or **Route turns** on, a car that stopped with the blinker on stays stopped: **Waiting to Turn: When It's Clear, Tap the Gas**. Every stop needs its own tap, also in a queue. A car that only slows down and rolls on does not wait.

## What changed in 0.1.32

- **Turns work at 20 mph**, so also with cruise set to 20. The limit was below 19, which a car holding 20 never reached. At those speeds the same blinker no longer starts a lane change.
- **Slow for turns (alpha), off by default.** Once you signal at 20 mph or below, the car slows gently to 15 mph, and to less for a tight corner: about 14 mph at 51 ft of radius, 11 at 29 ft, never below 10. It reads the corner from the driving model's plan, and lets go as soon as the wheel unwinds. Signal about 100 ft before the corner. From 20 mph, 66 ft is about the least that works for a tight corner, with firmer braking (up to 2.5 m/s²); at 40 ft the car runs wide. Checked against the plans recorded in five turns on a Model X, never driven. Route turns read the corner the same way. Needs alpha longitudinal. The gas or blinker off ends it.
- **Something beside the car no longer drops the turn silently.** The blind spots are the parking sensors, which see anything within 10 ft: at a corner also parked cars, poles and walls. Now the turn waits, says why, and goes on when you nudge the wheel. Once the wheel is in the turn, it finishes.
- **One turn command per turn.** The model forgets a command after about 5 seconds, so it is sent again while the car waits, but not once it is turning, and not for 5 seconds after a turn: that could take the next side street. From EVPilot.
- **Stronger turns (alpha), off by default.** Follows the model's planned path where its steering request lags behind it, with a tighter limit for right turns, which clipped curbs. From EVPilot, driven on Rivians only. All steering limits still apply. It adds nothing below 4 mph, so the wheel stays put while the car waits to turn across traffic. Keep it off unless turns run wide: four of five recorded turns on a Model X were made without it.
- **Stronger turns also in slow corners.** On a drive of Dec 28 two right turns stalled at 2 to 5 mph: the car asked for 50 to 90 degrees of wheel while its own path needed 400 or more, and the driver took over. Once the car is in the corner, it now follows its path down to a walk, up to about 207 degrees or 1.3 times what the model asks (1.6 on the left). Waiting to turn, it still adds nothing. Played through that drive, not driven yet.

## If the blind spot sensors are missing or fail

| What happens | What the car does |
|---|---|
| Sensors missing, unplugged, silent or off | It sees nothing beside the car. Lane changes: **Blind Spot Sensors Not Working** shows, and it always waits for you to nudge the wheel. Turns still work |
| A sensor covered in snow, ice or mud reads the same distance all the time | It blocks that side at first. After 20 seconds and a quarter mile without moving, that sensor is ignored |
| The Autopilot computer's own blind spot warning | Used too. It only adds a warning, never clears one |

Always look yourself: the sensors reach about 10 ft and do not see fast cars coming from behind.

## Also in 0.1.32

- **GPS:** without a fresh GPS fix, the map no longer slows the car for a curve or keeps an old speed limit. The age check compared two different clocks, so it never expired. From Nitrotito.
- **Stops:** below 2 mph a braking plan never turns into throttle, so the car no longer creeps toward a stopped car. From EVPilot. Needs alpha longitudinal.

## See how the turns went

- **Drive report** (`100.100.0.1/report`): each signaled turn, made or not, the speed in the corner and why it wasn't made. At the top: how many turns it made on your last 5 drives with turns, against the 5 before, and the most common reason it didn't turn. Kept on the comma only. It says what happened, not whose mistake it was, and a blinker for pulling over counts as a turn not made.
- **Tesla view** (`100.100.0.1/tesla`): the next turn on your route with its distance, and what to do or what the car does: signal now, slowing, turning, or too late. It is a web page on the car's big screen and sends nothing to the car. The display behind the wheel has no message for it.
