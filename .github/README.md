<p align="center">
  <img src="../docs/assets/tesla-hw1/banner.jpg" alt="sunnypilot for Tesla Model S and Model X with Autopilot HW1" width="100%">
</p>

<p align="center">
  <b>sunnypilot with comma's openpilot 1.0 driving model, for the Tesla Model S / X with Autopilot 1 (2014-2016).</b>
</p>

> [!WARNING]
> **Not road-tested yet.** It passed the tests on a PC, but it has not been installed on a comma or driven. The original project's version it is based on has been.

> [!CAUTION]
> This is driver assistance, not self-driving, and alpha quality software for research. Keep your hands on the wheel and your eyes on the road: you are responsible for the car at all times and for following local laws. No warranty.

## Install

On the comma: **Settings → Software → Uninstall**, then on the setup screen choose **Custom Software** and enter:

```
mobilefoodexperts/tesla
```

Keep the comma on car power while it builds the first time. After that it updates itself from this branch: it downloads new versions while the car is off and starts them at the next restart. **Disable Updates** in the Software settings turns that off.

You need a Model S or X with Autopilot HW1, a comma 4 or comma 3X, and the [xnor harness](https://xnor.shop). HW2 may work but is untested. Cars without Autopilot hardware are not supported. The Chestnut external GPU is optional.

<p align="center">
  <img src="../docs/assets/tesla-hw1/how-it-works.svg" alt="Tesla HW1 car, harness, comma running sunnypilot, optional Chestnut, sunnylink app" width="100%">
</p>

Every build has a number, see [Tesla versions](../docs/TESLA_VERSIONS.md).

## What changed on Dec 27, 2026

Now based on [P6g9YHK6's](https://github.com/P6g9YHK6/openpilot) Dec 24 version (sunnypilot `2026.12.24-226`).

**New from the original project**
- **Driving model:** comma's openpilot 1.0 model, Scarab, is the default. Others are in **Settings → Models**.
- **Steering:** it takes the wheel more softly and gives it back on a firm or steady push. This follows the Cooperative Steering setting.
- **Cruise stalk:** switches cruise and steering, and its dial sets the follow distance.
- **Set speed can follow the speed limit** (optional).
- **Blind spots on the Model S with HW1** are read from the parking sensors. We added the Model X with HW1, not yet checked against real traffic. The newer cars have no blind-spot reading. Always look before a lane change.
- **The car's own Autopark** is let through.
- **Auto Height** for air suspension (optional).
- **PitStop,** the web page on the comma: live cockpit, navigation, offline maps and a new models page. Use it on your own Wi-Fi or the comma's hotspot; an optional lock (Settings > Developer) asks each browser for a code.

**What we add**
- **Tesla view:** the comma's road picture on the Tesla's own screen, in its browser ([how](../docs/DRIVE_VIEW.md)).
- **One pull of the stalk** starts cruise and steering together. Turn Unified Engagement Mode off for two separate pulls.
- **It says who is driving:** alerts for cruise only, and for the car turning cruise off by itself.
- **Drive report:** how each drive went, what ended it and why it would not start (`/report` in PitStop).
- **Offline maps** for just the area around you, and your set speed always on the comma four.
- **Off until you turn them on:** Lane Guard, Set Speed Assist, a closer following gap, wider turns, eyes on the comma four, and support for the [RiView](../docs/RIVIEW.md) phone app.
- The brake is read by the same rule as the safety code.
- A radar that goes quiet gives an error instead of repeating old positions.
- The ignition signal is tracked separately on each of the car's networks.
- PitStop can't reboot the comma, restore a backup or change system settings while the car is on.
- Cars without a blind-spot reading no longer count as having one.

**Fixed from our earlier builds:** open doors were not detected in `sunnypilot-nov-2026` and in `sunnypilot-dec-2026` before Dec 27. Don't use the November build.

How this is built, and what to check on the first drive: [docs/TESLA_HW1_FORK_BUILD.md](../docs/TESLA_HW1_FORK_BUILD.md).

## Credits

A fork of [P6g9YHK6/SunnyPilot-TeslaHW1](https://github.com/P6g9YHK6/SunnyPilot-TeslaHW1), which made the Tesla HW1 work and PitStop, building on [xnor](https://github.com/xnor-tech/openpilot) and following on from [Tinkla (Unity)](https://github.com/BogGyver/openpilot). Lane Guard, Set Speed Assist, the closer following gap, maps around you, the RiView support and the ideas for wider turns and the eyes come from [EVPilot](https://github.com/evpilotgo/openpilot). Based on [sunnypilot](https://github.com/sunnypilot/sunnypilot) and comma.ai's [openpilot](https://github.com/commaai/openpilot). None of these projects supports this fork: report problems in this repository's issues.

Licenses: [LICENSE](../LICENSE) (openpilot) and [LICENSE.md](../LICENSE.md) (sunnypilot). Tesla, Model S, Model X and Autopilot are trademarks of Tesla, Inc. This project is not affiliated with Tesla, comma.ai or sunnypilot. The banner photo is the maintainer's own 2016 Model X (HW1).
