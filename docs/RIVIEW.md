# Optional: the RiView phone app

**You don't need this for the Tesla's own screen.** For that, and for any phone's browser, use our own [Tesla view](DRIVE_VIEW.md).

[RiView](https://evpilotgo.com/riview/) shows the comma's road camera, planned path, lead car and speeds on another screen.
It is a separate app by the EVPilot project ([source](https://github.com/gerrylum/RiView), free for non-commercial use only). This build
does not include the app, only what it needs on the comma.

**Not tried on a comma or in a car yet.** Streaming adds work for the comma while driving: try it parked first.

1. On the comma, with the car off: Settings > Developer > phone app (riview).
2. Put the phone or tablet on the same Wi-Fi or hotspot as the comma, and turn the car on.
3. Android: install the APK from RiView's releases and pick the comma. iPhone (comma four): Settings > Developer > phone app setup, tap
   download, then scan the code.

It is off by default. A viewer can only watch the two road cameras and the driving data. It can't watch the driver camera or send anything
into openpilot, except a navigation destination. There is no password, so anyone on the same Wi-Fi can watch,
see where the car is and set that destination: use your own Wi-Fi. One device watches at a time: the newest one takes over.
If RiView's processes stop, driving carries on. comma connect's stream still works only with the car off.

The comma-side code is ported from [EVPilot](https://github.com/evpilotgo/openpilot) (MIT), without its Rivian parts and with the limits above.
