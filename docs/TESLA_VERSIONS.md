# Tesla versions

One number per build. The comma shows it as "Tesla 0.4" on its home screen and under Settings > Software. Each build also has a git tag
(`tesla-v0.4`). When a build changes, raise the number in `openpilot/sunnypilot/common/TESLA_VERSION`, add a row here and tag it.

| Version | Date | Branch | What it is | Tried on the road |
|---|---|---|---|---|
| 0.6 | Dec 28, 2026 | `tesla-0.6` | 0.5 plus your set speed always on the comma's screen, and offline maps for just the area around you | No |
| 0.5 | Dec 28, 2026 | `evpilot-features` | 0.4 plus Lane Guard, Set Speed Assist and a closer following gap, all off by default | No |
| 0.4 | Dec 28, 2026 | `tesla-screen` | Drive view for the Tesla's own screen, features page, RiView app support, one stalk pull for cruise and steering, PitStop fixes | No |
| 0.3 | Dec 27, 2026 | `sunnypilot-dec-2026` | Rebuilt on the original HW1 fork's Dec 24 version, plus our brake, radar and ignition fixes and parking-sensor blind spots on the Model X | No |
| 0.2 | Dec 15, 2026 | `archive/sunnypilot-dec-2026-before-dec27` | First build with comma's openpilot 1.0 changes. Never notices an open door: do not install | No |
| 0.1 | Nov 25, 2026 | `sunnypilot-nov-2026` | First build. Never notices an open door: do not install | No |

Versions 0.1 to 0.3 were numbered afterwards, so the comma does not show a Tesla number for them.
