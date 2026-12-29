<p align="center">
  <img src="../docs/assets/tesla-hw1/banner.jpg" alt="sunnypilot for Tesla Model S and Model X with Autopilot HW1" width="100%">
</p>

<p align="center">
  <b>sunnypilot with comma's openpilot 1.0 driving model, for the Tesla Model S / X with Autopilot 1 (2014-2016).</b>
</p>

> [!WARNING]
> **Alpha, for development and testing only.** The version you install below is 0.1.3 (Dec 27, 2026). It passed the Tesla safety tests. Our road miles are on the original project's version it is based on, and on newer test builds.

> [!CAUTION]
> This is driver assistance, not self-driving, and alpha quality software for research. Keep your hands on the wheel and your eyes on the road: you are responsible for the car at all times and for following local laws. No warranty.

## Install

On the comma: **Settings → Software → Uninstall**, then on the setup screen choose **Custom Software** and enter:

```
mobilefoodexperts/tesla
```

That name always gives you the released version. `mobilefoodexperts/sunnypilot-dec-2026` is the same version under its older name.

Keep the comma on car power while it builds the first time. After that it updates itself from this branch: it downloads new versions while the car is off and starts them at the next restart. **Disable Updates** in the Software settings turns that off.

You need a Model S or X with Autopilot HW1, a comma 4 or comma 3X, and the [xnor harness](https://xnor.shop). HW2 may work but is untested. Cars without Autopilot hardware are not supported. The Chestnut external GPU is optional.

<p align="center">
  <img src="../docs/assets/tesla-hw1/how-it-works.svg" alt="Tesla HW1 car, harness, comma running sunnypilot, optional Chestnut, sunnylink app" width="100%">
</p>

## Being tested now: 0.1.78 (Dec 28, 2026)

**Not for owners yet.** It is made for our own 2016 Model X, on the [`tesla-next`](https://github.com/mobilefoodexperts/openpilot/tree/tesla-next) branch, and has not been driven yet. The newest one we have driven is 0.1.71. The first build that drives well becomes 0.2 and moves to `mobilefoodexperts/tesla`.

- **Tesla view:** the comma's road picture on the Tesla's own screen, in its browser.
- **Go to:** pick a destination there. The comma says "Left Turn Ahead" before each corner, and uses offline maps when there is no internet.
- **One pull of the stalk** starts cruise and steering together.
- **Stops:** below 15 mph, the extra gas of the "aggressive" and "standard" personalities no longer works against the model's last bit of braking (0.1.71).
- **Check corners on the map** (0.1.78): right after a corner the car does not start another turn to the same side where the map has no street. Tried on recordings of 179 drives, not on the road yet.
- **Finish the stop** (off by default): **do not turn it on.** It can not tell a stop sign from a red light that turns green. From 0.1.77 on it is locked.
- **Pause when parked:** after 3 minutes in Park the comma stops recording, also with the car on. The brake starts it again (0.1.73).
- **Turns:** after a corner, the driving model is not told to turn a second time. On the original version that once steered our car toward a curb.
- **Smarter turns** (below 20 mph only) and **Stronger turns** (off by default) are still being worked on.

Some parts (picking a place over the internet, live pictures, drive reports, drive videos) use a small private web page of our own. The software does not come with it, and nothing is sent to one until the owner links it on the comma's own screen.

**How the turns went on our car on Dec 28:**

| Version | Corners | Finished by itself |
|---|---|---|
| Original project's version | 4 | 1 |
| 0.1.58 | the same 4 | 2, and it began two turns too early |
| 0.1.59 | the same 4 | 2, and it began three turns too late |
| 0.1.69 | 24, on three neighborhood drives | 12, and 2 more with help |

These are few corners and not all the same ones, so this does not prove one version better than another.

**Known problems, not fixed yet**
- After some right turns, at night on streets without lines, the model steers on toward the right curb and the driver has to pull left. 0.1.78 is made to stop that, not proven on the road yet.
- It sometimes brakes in a turn for something the radar reports and the camera does not see.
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
- **PitStop,** the web page on the comma: live cockpit, navigation, offline maps and a new models page. It has no password, so use it on your own Wi-Fi or the comma's hotspot.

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
