# Stop sign warning (alpha)

While the comma drives, it says **Stop Sign Ahead: You Brake** or **Traffic Light Ahead: Look. You Brake If It's Red**. Off by default. **Not driven yet.**

- **It only warns.** It never brakes, and it never says that you can go.
- **It does not know if a light is red.** It only knows where lights are.
- **Many signs are missing on the map.** No warning does not mean no sign.

## Set it up

1. PitStop: download the offline map for your area.
2. Turn on **Stop sign warning (alpha)**, on the comma under Settings > Driving, or in PitStop under Features.
3. Park with the comma on Wi-Fi. PitStop asks OpenStreetMap (overpass-api.de) for the signs in the map squares you downloaded, up to 60 squares, the nearest first, and again after 90 days. That tells the service which squares, about 17 by 12 miles each, nothing else.

## How it works

`openpilot/pitstop/stop_points.py` gets the signs and finds the next one on the road ahead: one that stands up to 45 m before a crossing is for the cars driving toward it. One on the crossing itself counts for all-way stops, lights, and the smaller of two roads. `stop_warning.py` warns in time for a gentle stop (3 s plus 1.5 m/s2), and is quiet once you brake.

Signs and lights: OpenStreetMap contributors, Open Database License.
