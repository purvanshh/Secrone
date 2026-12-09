# Run descriptions (as shown on the dashboard)

- video (video, 34 frames): 34 frames sampled every 1.0s, captioned by gpt-5.4-mini-2026-03-17 (run v2_ctx: prompt v2, previous-frame context on).
- full_day (mixed, 83 frames): 24 h on 2026-12-08: 49 simulated text frames plus 34 real video frames inserted at 14:00. Each frame is labelled Simulated or Real video. Telemetry is simulated for every frame.
- replay_1400_known (video, 34 frames): Light blue sedan on the allowlist at the assigned 14:00 clock: logged, no alert. Same 34 real frames and identical vision output in all three replays; only the clock and the allowlist differ.
- replay_0200_unknown (video, 34 frames): Clock re-timed to 02:00 (the clip was filmed in daylight) and allowlist off: after-hours alerts with recommendations. Same 34 real frames and identical vision output in all three replays; only the clock and the allowlist differ.
- replay_0200_known (video, 34 frames): Control: 02:00 with the sedan on the allowlist. The vehicle alert disappears; the person alert stays (the allowlist covers vehicles only). Same 34 real frames and identical vision output in all three replays; only the clock and the allowlist differ.
- frozen_feed (video, 44 frames): Real clip with a simulated camera-link fault: frame 26 (sedan entering the left doorway) repeats for 10 s. Detected by identical frame hashes: a safety alert is raised, absence and presence inference pause, and the alert clears when frames change.
- day_patrol (sim, 13 frames): Normal daytime traffic. A blue Ford F150 visits twice; a parked sedan is seen on several passes but never leaves (must NOT count as repeat visits). No security alerts expected.
- midnight_loiter (sim, 8 frames): One person arrives at the main gate just after midnight and stays for several minutes.
- perimeter_breach (sim, 6 frames): Two people climb the north fence at 02:10, move to the warehouse and leave a bag behind.
- drone_safety (sim, 9 frames): Afternoon patrol on an ageing battery with a wind gust and a GPS dropout.
- after_hours_vehicle (sim, 7 frames): A white van makes an unscheduled late-night pickup at the warehouse; later a group gathers at the gate.
- lookalike_vehicles (sim, 4 frames): Two identical white sedans park together and leave; hours later a THIRD white sedan arrives. Without plates, attribute matching can't tell them apart. Kept in the eval on purpose.
