<p align="center">
  <img src="../docs/assets/tesla-hw1/banner.jpg" alt="sunnypilot for Tesla Model S and Model X with Autopilot HW1" width="100%">
</p>

<p align="center">
  <b>sunnypilot with comma's openpilot 1.0 driving model, for the Tesla Model S / X with Autopilot 1 (2014-2016).</b>
</p>

> [!WARNING]
> **Alpha, for development and testing only.** One car has driven it so far, our own 2016 Model X. The numbers are below. Read the [known problems](#known-problems) before you install it.

> [!CAUTION]
> This is driver assistance, not self-driving, and alpha quality software for research. Keep your hands on the wheel and your eyes on the road: you are responsible for the car at all times and for following local laws. No warranty.

## Driven so far

| Drives | Miles | Hours of driving | Miles with the comma on |
|---|---|---|---|
| **129** | **595** | **21.4** | **198** |

All versions together, Nov 25 to Dec 29, 2026, one 2016 Model X with Autopilot 1, counted from the comma's own logs. 11 drives and 29 miles were on our own versions, one of them on 0.1.81: 12 of 23 corners by itself, the best one so far. The others were on the original project's software, which ours is made from. This is not a safety test.

## Key features

<p align="center">
  <img src="../docs/assets/tesla-hw1/browser-app.jpg" alt="Split screen: the live road picture with the planned path on the left, a 3D map with the route and a Model X on the right" width="85%">
  <br><sub>The real page with a made-up drive. The road and the map are from two different towns.</sub>
</p>

In the newest version, 0.1.81:

- **The road on your Tesla's screen.** The comma's live picture with its planned path, your speed, the speed limit and the car ahead, in the Tesla's own browser.
- **Road and map side by side.** A split screen, or only one of them.
- **A 3D map or satellite photos** (US), with your route, the next turn and a Model X that shows where you are.
- **Go to.** Pick a destination on the Tesla's screen. The comma says "Left Turn Ahead" before each corner, and has offline maps for when there is no internet.
- **A report after each drive:** how each corner and stop went. One tap on "That was bad" keeps the recording of that moment.
- **One pull of the stalk** starts cruise and steering together.

The live picture comes in two ways. The **Tesla view** comes with the software, straight from the comma over its own Wi-Fi. The **browser app**, in the picture above, works over the car's own internet and has the split screen and the 3D and satellite maps. Each owner runs their own copy in a free Cloudflare account, so nothing goes through us, and the comma sends nothing until you link it on the comma's own screen. The app is not published here yet. Both pictures are a little late: look when it is safe, never drive by them.

## Install

On the comma: **Settings → Software → Uninstall**, then on the setup screen choose **Custom Software** and enter:

```
mobilefoodexperts/tesla
```

That gives you **0.1.81**, with everything above. `mobilefoodexperts/tesla-test` and the older name `mobilefoodexperts/sunnypilot-dec-2026` give you the same version. **Already on one of these names?** Your comma gets 0.1.81 by itself. **One thing is different when you drive:** one pull of the stalk now starts cruise *and* steering. In 0.1.3 the first pull was cruise only. To go back to two pulls, open PitStop, then Features.

**Want to go back?** The version before, 0.1.3 (Dec 27, 2026), stays at `mobilefoodexperts/tesla-old`, without the new features.

Keep the comma on car power while it builds the first time. After that it updates itself from this branch: it downloads new versions while the car is off and starts them at the next restart. **Disable Updates** in the Software settings turns that off.

You need a Model S or X with Autopilot HW1, a comma 4 or comma 3X, and the [xnor harness](https://xnor.shop). HW2 may work but is untested. Cars without Autopilot hardware are not supported. The Chestnut external GPU is optional.

<p align="center">
  <img src="../docs/assets/tesla-hw1/how-it-works.svg" alt="Tesla HW1 car, harness, comma running sunnypilot, optional Chestnut, sunnylink app" width="100%">
</p>

## What is new in 0.1.81 (Dec 29, 2026)

It is made on and for our own 2016 Model X with Autopilot 1, and nobody has driven it on another car yet. The first build that drives well again and again becomes 0.2.

**First drive:** quiet streets, daylight, both hands on the wheel, and a foot near the brake in every corner.

**New in the car software**
- **Turns from faster streets** (0.1.81): between 20 and 35 mph, when you signal, a street is close on that side and there is no lane there to change into, the car takes it as a turn and slows down softly. In any doubt it is a lane change, as before. Gas ends it. On recorded drives it knew 22 of 25 turns, and took none of 15 lane changes for a turn.
- **No braking for things beside the way** (0.1.80): in a corner below 9 mph, something that stands more than 3 meters off your path and that only the radar sees no longer stops the car.
- **Right turns** (0.1.79): while the blinker is on, the driving model is told "turn" again every 5 seconds. In all three of our bad right turns that came in the middle of the corner, and the model took it for one more turn. Now it is not repeated while the car is turning in.
- **Check corners on the map** (0.1.78): right after a corner the car does not start another turn to the same side where the map has no street. Tried on recordings of 179 drives, not on the road yet.
- **Pause when parked** (0.1.73): after 3 minutes in Park the comma stops recording, also with the car on. The brake starts it again.
- **Stops** (0.1.71): below 15 mph, the extra gas of the "aggressive" and "standard" personalities no longer works against the model's last bit of braking.
- **Steering through a corner is off on a new install.** It is the switch Use Lane Turn Desires (comma 3X: Settings, Models. comma 4: search for "turn" in PitStop). Leave it off until you know the car. **Smarter turns** is on, but it only slows the car down, with your route or downloaded maps, when the software handles speed. **Stronger turns** is off.
- **Finish the stop** is locked since 0.1.77: it can not tell a stop sign from a red light that turns green. On 0.1.74 to 0.1.76, do not turn it on.

**How the turns went on our car on Dec 28 and 29:**

| Version | Corners | Finished by itself |
|---|---|---|
| Original project's version | 4 | 1 |
| 0.1.58 | the same 4 | 2, and it began two turns too early |
| 0.1.59 | the same 4 | 2, and it began three turns too late |
| 0.1.69 | 24, on three neighborhood drives | 12, and 2 more with help |
| 0.1.75 | one night drive of 4.7 miles | 1, and 1 more with help. The driver made the others. It came to three full stops by itself |
| 0.1.77 | 8, on one drive of 3.4 miles | 1. The driver made the other 7. It came to one full stop by itself |
| 0.1.81 | 23, on one night drive of 4.6 miles (Dec 29) | 12, and 1 more with help. The driver made the other 10. It came to five full stops by itself |

These are few corners and not all the same ones, so this does not prove one version better than another.

### Known problems

Not fixed yet.

Seen on the drive with 0.1.81, at night on dark streets:
- **It can turn too wide.** In three turns the car did not steer enough and went toward the far curb, or toward a driveway straight across. The driver had to steer.
- **It can turn too early.** On one left turn from a 30 mph road the car slowed down by itself, but then turned in too soon, toward the near corner. The driver took over.
- **It may not go again by itself.** At a yield sign it stood until the driver pressed the gas.
- **No highway drive yet** with this version.

Seen before:
- After some right turns, at night on streets without lines, the model steers on toward the right curb and the driver has to pull left. On the one drive with 0.1.81 it did not happen after any right corner.
- It sometimes brakes in a turn for something the radar reports and the camera does not see. 0.1.80 is made to stop that, not proven on the road yet.
- It does not stop at every stop sign. On 0.1.59 it rolled through one at 3 mph. **Always be ready to brake.** (We first also listed a missed stop on 0.1.71. On the video that was a red light that turned green, and the car was right.)

**The code:** [where each part is and which numbers control it](https://github.com/mobilefoodexperts/openpilot/blob/tesla-next/docs/WHERE_THINGS_ARE.md).

**All builds:** [what changed in each and how it drove](../docs/TESLA_VERSIONS.md), and [the code of each one](https://github.com/mobilefoodexperts/openpilot/tags) (tags `tesla-v0.1.4` and up).

## What changed on Dec 27, 2026 (0.1.3)

Now based on [P6g9YHK6's](https://github.com/P6g9YHK6/openpilot) Dec 24 version (sunnypilot `2026.12.24-226`).

**New from the original project**
- **Driving model:** comma's openpilot 1.0 model, Scarab, is the default. Others are in **Settings → Models**.
- **Steering:** it takes the wheel more softly and gives it back on a firm or steady push. This follows the Cooperative Steering setting.
- **Cruise stalk:** switches cruise and steering, and its dial sets the follow distance.
- **Set speed can follow the speed limit** (optional).
- **Blind spots on the Model S with HW1** are read from the parking sensors. We added the Model X with HW1, but do not trust it: on our own Model X the sensors showed something beside the car about 60% of the time, and the next version drops it. The newer cars have no blind-spot reading. Always look before a lane change.
- **The car's own Autopark** is let through.
- **Auto Height** for air suspension (optional).
- **PitStop,** the web page on the comma: live cockpit, navigation, offline maps and a new models page. Use it on your own Wi-Fi or the comma's hotspot. To keep others on that Wi-Fi out, turn on "lock pitstop" (Settings, Developer, from the new versions on).

**What we add**
- The brake is read by the same rule as the safety code.
- A radar that goes quiet gives an error instead of repeating old positions.
- The ignition signal is tracked separately on each of the car's networks.
- PitStop can't reboot the comma while the car is on.
- Cars without a blind-spot reading no longer count as having one.

**Fixed from our earlier builds:** open doors were not detected in `sunnypilot-nov-2026` and in `sunnypilot-dec-2026` before Dec 27. Don't use the November build.

How this is built, and what to check on the first drive: [docs/TESLA_HW1_FORK_BUILD.md](../docs/TESLA_HW1_FORK_BUILD.md).

## Credits

A fork of [P6g9YHK6/SunnyPilot-TeslaHW1](https://github.com/P6g9YHK6/SunnyPilot-TeslaHW1), which made the Tesla HW1 work and PitStop, building on [xnor](https://github.com/xnor-tech/openpilot) and following on from [Tinkla (Unity)](https://github.com/BogGyver/openpilot). Based on [sunnypilot](https://github.com/sunnypilot/sunnypilot) and comma.ai's [openpilot](https://github.com/commaai/openpilot). None of these projects supports this fork: report problems in this repository's issues.

Licenses: [LICENSE](../LICENSE) (openpilot) and [LICENSE.md](../LICENSE.md) (sunnypilot). Tesla, Model S, Model X and Autopilot are trademarks of Tesla, Inc. This project is not affiliated with Tesla, comma.ai or sunnypilot. The banner photo is the maintainer's own 2016 Model X (HW1).
