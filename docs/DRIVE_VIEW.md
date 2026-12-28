# Tesla view: the comma's picture on the Tesla's own screen

A full-screen page with the road camera, planned path, lane lines, car ahead, speeds, blinkers, alerts and next turn. It opens in the car's
browser, so nothing is installed in the car. It works in any phone or tablet browser too.

**Not tried on a comma or in a car yet. Try it parked first.**

1. On the comma: turn on PitStop (Settings > Developer) and the hotspot (Settings > Network).
2. In the Tesla: join the comma's hotspot under Wi-Fi.
3. In the Tesla's browser open `http://100.100.0.1/tesla` and save it as a bookmark.

Buttons: **Details** (steering, speeding up and braking, gap, driver attention over the last 30 seconds), **Record** and **Clips** (kept in that
browser, up to 10 minutes each, nothing is stored on the comma; the Tesla's browser may not support recording), **Wide**, **Map** (PitStop's
navigation page) and **PitStop**.

You need no app for this. People who use the RiView app on a phone can connect it too, see [RIVIEW.md](RIVIEW.md).

On a phone: Settings > Developer > tesla view on your phone (comma four) shows a QR code with the address.

Why the hotspot: the Tesla's browser won't open home-network addresses such as `192.168.x.x`. The comma's hotspot uses `100.100.0.1`, which is
not one of those, and PitStop answers the car's online check so it stays connected (`openpilot/pitstop/fathership.py`). While its hotspot
is on, the comma is not on your home Wi-Fi.

- Up to 20 pictures a second. Making them may use a quarter of one processor core at most, so the rate drops when the comma is busy. Nothing runs while it is closed.
- If openpilot reports that it is falling behind, the picture stops for 30 seconds. The speeds keep coming.
- The page can only watch and pick the normal or wide camera. Anyone on the same Wi-Fi can open PitStop, so change the
  hotspot's default password. Settings > Developer > lock pitstop makes each browser give a 6-digit code once.
