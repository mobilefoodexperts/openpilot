# Big driving model on a computer (Jetlink)

**Experimental, off by default, not tried on our car.** The comma four is too small for comma's biggest driving models. With
[Jetlink](https://github.com/zoompilot/jetlink) a computer on the comma's USB-C port runs one. comma's Chestnut does the same job without a
computer: with a Chestnut fitted, Jetlink stays out of the way.

The comma always drives with its own small model first. The big one takes over only while steering and cruise are both off, so after "Big
Model Ready" push the stalk away and pull again. If the cable comes out or the computer gets too slow, the comma says TAKE CONTROL and the
small model drives on.

## What you need

- A PC with an NVIDIA RTX 20 series card or newer and Ubuntu 22.04 or 24.04, or a Jetson Orin Nano Super, or an Apple silicon Mac.
- A USB 3 cable, USB-A on the computer to USB-C on the comma.
- Separate power for both. The comma must run off the car harness, never off the computer.

## Setup, parked

1. On the computer install Jetlink by its own guide ([Linux PC](https://github.com/zoompilot/jetlink/blob/main/docs/linux-pc.md)).
   Our copy is 0.11.2: use that version or a newer one that still says API 4.
2. On the comma four: Settings > Developer > big model on a computer.
3. Connect the cable. "jetlink" under the switch says what it is doing. The first time it downloads and prepares the model.
4. First run it parked with the car on, then a short drive on an empty road.

Keep the computer awake, plugged in and cool. Every picture has 50 ms, cable included.

## In the code

`jetlink_repo/` is a copy of the comma side of Jetlink 0.11.2 (MIT), without its server and apps. `openpilot/jetlink_adapter.py` is the only
file that imports it, and only when the switch is on. To update it, copy `jetlink/`, `LICENSE`, `README.md` and `pyproject.toml` from a release
tag and run `openpilot/selfdrive/modeld/tests/test_jetlink.py`.
