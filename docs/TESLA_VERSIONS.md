# Tesla versions

The middle number goes up only when a build has been driven and works: the first one becomes 0.2. Until then only the last number moves, one per
build. The comma shows it as "Tesla 0.1.4" on its home screen and under Settings > Software, and each build has a git tag (`tesla-v0.1.4`).
When a build changes, raise the number in `openpilot/sunnypilot/common/TESLA_VERSION`, add a row here and tag it.

Install `mobilefoodexperts/tesla`: that name never changes and only moves when a version is released, so owners get each release by themselves.
`sunnypilot-dec-2026` moves along with it for people who installed it under that name. Everything newer stays on its own branch until it has driven
well. Today both are 0.1.3.

`mobilefoodexperts/tesla-test` is for testers. It gets a version earlier than `tesla`, but only after that version has run on our own car. Today it
is the same as `tesla`.

| Version | Date | Branch | What it is | Tried on the road |
|---|---|---|---|---|
| 0.1.41 | Dec 28, 2026 | `tesla-jetlink` | 0.1.39 plus Jetlink (0.1.40 is the blinker experiment on 0.1.39). Install only after 0.1.39 has driven well | No |
| 0.1.39 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | **Install this one first.** 0.1.38, and routes from the offline maps go without a U-turn when that takes at most 3 minutes longer | No |
| 0.1.38 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.37, and U-turns on a divided street are now called that. They were called a left turn, so with the blinker on the car was asked to turn left, and after the U-turn it was asked again. The driver makes U-turns; the comma only holds a lane change back there. Also driven on a PC: a wrong turn without internet, new route 3 seconds after leaving the old one | No |
| 0.1.37 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.36, and with a linked Tesla the comma now asks for the Tesla's own route as soon as an address is set there. Before, it often took only the address and made its own route. Driven on a PC with a pretend Tesla: address set, changed on the way, internet lost | No |
| 0.1.36 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.34 without the message to signal again right after a turn. Found on whole pretend drives on a PC: destination tapped on the Tesla view, then the real navigation, map lookup, speed planner and lane change logic, with a driver who signals by hand, early, late or not at all (0.1.35 is the blinker experiment on 0.1.34) | No |
| 0.1.34 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.28 after a third review: near a street the car only slows down for a left turn when the camera clearly sees it in the left lane, and never changes lanes there; a new destination no longer waits for the old one. The whole program, the panda's included, was built from a clean copy on a PC (0.1.29 to 0.1.33 are the Jetlink, turn and blinker builds) | No |
| 0.1.29 | Dec 28, 2026 | `tesla-jetlink` | **Do not install, use 0.1.41.** 0.1.28 plus Jetlink. Install only after 0.1.28 has driven well | No |
| 0.1.28 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.26, but everything on the Go to page also works while driving, so turns can be tested on the road (0.1.27 is the Jetlink build of 0.1.26) | No |
| 0.1.27 | Dec 28, 2026 | `tesla-jetlink` | **Do not install, use 0.1.41.** 0.1.26 plus Jetlink. Install only after 0.1.26 has driven well | No |
| 0.1.26 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.24 after a second review of the turns: the slow speed ends 15 m after a turn and gas ends it, the blinker to the left in the right lane never slows the car, a turn lane is only assumed on roads with more lanes our way, settings on the Go to page only change while standing, and navigation rests when neither online nor offline works. Plus a sound when it is time to signal, and a button that takes the address from the Tesla's own map | No |
| 0.1.24 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | **Do not install, use 0.1.26.** 0.1.22 plus: the camera tells which lane the car is in, so a blinker toward the edge of the road (a driveway on the right) or out of the left lane starts no lane change, and in the wrong lane for a turn the lane change comes first. The Go to page says what is missing before the car can make turns (0.1.23 is the Jetlink build of 0.1.22) | No |
| 0.1.23 | Dec 28, 2026 | `tesla-jetlink` | **Do not install, use 0.1.41.** 0.1.22 plus Jetlink. Install only after 0.1.22 has driven well | No |
| 0.1.22 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | **Do not install, use 0.1.26.** 0.1.20 after a review of the turns: holding a lane change back and slowing down are now two decisions, the first one lasts until the blinker goes off, and a wrong match on the map can no longer brake the car on a highway. Plus "Go to" on the Tesla view, routes from the maps on the comma when there is no internet, and offline routes that go on the way the car drives instead of turning around in the road (0.1.21 is the Jetlink build of 0.1.20) | No |
| 0.1.20 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | **Do not install, use 0.1.26.** 0.1.19 plus the same without a destination, from the offline map (`roadaheadd`): a street within about 105 m on the side of the blinker is a turn (below 35 mph, off the gas), and a road with one lane our way never gets a lane change without a nudge. Driveways and parking lots are not on the map: there the blinker is still a lane change above 20 mph | No |
| 0.1.19 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | **Do not install, use 0.1.26.** 0.1.18 plus turns on the route: with a destination set, the car eases down to 22 mph before a turn, and the blinker within about 120 m of it slows to 15 mph and makes the turn. Before, a blinker above 20 mph started a lane change there. Without a route nothing changes | No |
| 0.1.18 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.17 with the boxes on the Tesla view no longer touching when Details is open | No |
| 0.1.17 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.15 with clearer names: the Drive view is now the Tesla view, at `100.100.0.1/tesla`, and RiView is marked as a separate phone app (0.1.16 is the Jetlink build) | No |
| 0.1.16 | Dec 28, 2026 | `tesla-jetlink` | 0.1.15 plus Jetlink. Install only after 0.1.15 has driven well | No |
| 0.1.15 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.14 plus an alert when the car itself turns cruise off while steering stays on. Before, nothing said so. Installs download 765 MB less | No |
| 0.1.14 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.12 plus credits in PitStop for the people whose work this is. Nothing else changed (0.1.13 is the separate Jetlink build, `tesla-jetlink`) | No |
| 0.1.13 | Dec 28, 2026 | `tesla-jetlink` | 0.1.12 plus Jetlink, off by default: a computer on the USB-C port runs one of comma's big driving models ([how](JETLINK.md)). Install only after 0.1.12 has driven well | No |
| 0.1.12 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.11 after a third review, plus: a drive report page (`/report`), steering that joins by itself when a pull comes right after a firm wheel turn, an alert when only cruise is on, a sound when steering comes back after Park or Reverse (once the car rolls), wider turns and eyes for the comma four (both off by default) | No |
| 0.1.11 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.10 after a second review and a live test on a PC: the drive view says who is steering, PitStop can no longer be used to stop the steering, the maps can be stopped and deleted, and Set Speed Assist never speeds up while the model slows down | No |
| 0.1.10 | Dec 28, 2026 | `tesla-screen`, `tesla-maps` | 0.1.9 after a full review: 12 problems fixed, among them a way to reboot the comma over Wi-Fi while driving. With the driving switches off, its steering, speed and alert programs gave the same output as the original project's on a recorded drive | No |
| 0.1.9 | Dec 28, 2026 | `tesla-maps` | 0.1.8 plus a QR code on the comma four that opens the drive view on a phone | No |
| 0.1.8 | Dec 28, 2026 | `tesla-maps` | Everything so far: 0.1.7 plus Lane Guard, Set Speed Assist and the closer gap (all off by default), set speed always on the comma's screen, and maps around you | No |
| 0.1.7 | Dec 28, 2026 | `tesla-screen` | 0.1.4 with smoother video (up to 20 pictures a second) and a clear message for why it won't start. Without the driving features of 0.1.5 and the maps of 0.1.6, which come back once this one drives well | No |
| 0.1.6 | Dec 28, 2026 | `tesla-maps` | 0.1.5 plus your set speed always on the comma's screen, and offline maps for just the area around you | No |
| 0.1.5 | Dec 28, 2026 | `evpilot-features` | 0.1.4 plus Lane Guard, Set Speed Assist and a closer following gap, all off by default | No |
| 0.1.4 | Dec 28, 2026 | `tesla-screen` | Drive view for the Tesla's own screen, features page, RiView app support, one stalk pull for cruise and steering, PitStop fixes | No |
| 0.1.3 | Dec 27, 2026 | `sunnypilot-dec-2026` | Rebuilt on the original HW1 fork's Dec 24 version, plus our brake, radar and ignition fixes and parking-sensor blind spots on the Model X | No |
| 0.1.2 | Dec 15, 2026 | `archive/sunnypilot-dec-2026-before-dec27` | First build with comma's openpilot 1.0 changes. Never notices an open door: do not install | No |
| 0.1.1 | Nov 25, 2026 | `sunnypilot-nov-2026` | First build. Never notices an open door: do not install | No |

Versions 0.1.1 to 0.1.3 were numbered afterwards, so the comma does not show a Tesla number for them. On Dec 28, 2026 these builds were called 0.1 to 0.6
for a few hours: 0.4 was today's 0.1.4, and so on.
