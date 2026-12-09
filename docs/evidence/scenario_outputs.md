# Scenario outputs (generated)

Generated 2026-12-09 10:51 by replaying every run through the current pipeline with llm.cache_only() (no API calls). Summaries and recommendations are the cached LLM outputs in data/llm_cache.json; '[template]' marks a playbook fallback. This is what the deployed app serves.

Perception hash (sha256 of captions, detections, scene) 14:00 replay: 1595078eba9c0c5b52beda871d1cf38ef674d4511d2a4605b7b0f542ce0b0b4f
Perception hash 02:00 replay: 1595078eba9c0c5b52beda871d1cf38ef674d4511d2a4605b7b0f542ce0b0b4f  equal: True

## video: Real video · input.mp4  (source: video)

- frames: 34, alerts: 0, span: 2026-12-08T14:00:00 to 2026-12-08T14:00:33
- summary [llm]: A person got out of the allowlisted light blue sedan and opened the left garage door; the sedan then entered and is presumed inside the left garage, and no alert was raised.

Alerts:

- none

Log:

- 14:00:00 [arrival] Light blue sedan first seen at garage yard, 14:00 (already present when the video started); known vehicle on the allowlist, so logged with no alert.
- 14:00:01 [door] Left garage door closed (first observed), 14:00.
- 14:00:01 [door] Right garage door closed (first observed), 14:00.
- 14:00:05 [arrival] Person spotted at garage yard, 14:00:05, getting out of a vehicle.
- 14:00:11 [zone_change] Person in black clothing moved to left garage doorway, 14:00:11.
- 14:00:14 [door] Left garage door changed from closed to partially open, 14:00:13.
- 14:00:16 [zone_change] Person in black clothing moved to garage yard, 14:00:16.
- 14:00:16 [door] Left garage door changed from partially open to open, 14:00:15.
- 14:00:25 [action] Light blue sedan entering the left garage, 14:00:25.
- 14:00:27 [presumed] Light blue sedan out of view, presumed inside left garage (last seen 14:00:26 at left garage doorway); status inside_garage (presumed).

Tracked entities (fixtures excluded):

- V1 Light blue sedan: status inside_garage (presumed), visits 1, stays []
- P1 person in black clothing: status absent, visits 1, stays []

## full_day: Full day · simulated + real clip  (source: mixed)

- frames: 83, alerts: 4, span: 2026-12-08T00:00:00 to 2026-12-08T23:55:00
- summary [llm]: Over the day, a white Toyota, a van, and a light blue sedan came and went; the Toyota ended at the main gate exiting, the van at the main gate exiting, and the light blue sedan at the main gate exiting after being presumed inside the left garage; the key alert was an after-hours dark-clothed person at the main gate.

Alerts:

- 00:01:00 AFTER_HOURS_PERSON (security, high): Person in dark clothing detected at main gate after hours, 00:01.
  - recommendation [llm]: Review the recorded frames and logs, contact the owner to confirm whether anyone is expected, and if not, dispatch a guard to the main gate. The person is in a restricted zone after hours with only one sighting, so quick verification is needed.
- 00:04:00 LOITERING (security, high): Person loitering at main gate, 00:04 (3 min).
  - recommendation [llm]: Dispatch a guard to the main gate now and keep the drone on station overhead. The person has remained there for 3 minutes after hours and is looking at the keypad, so immediate visual verification and deterrence are warranted.
- 10:08:00 BATTERY_LOW (safety, medium): Drone battery low (24%), 10:08.
  - recommendation [llm]: Command the drone to return to dock after the current waypoint and skip low-priority zones; battery is down to 24% while it’s still on patrol. Review the recent frames and logs to confirm the delivery activity was captured before it lands.
- 21:40:00 GPS_LOSS (safety, critical): GPS signal lost near north perimeter fence, 21:40.
  - recommendation [llm]: Command the drone to hold position now, and if GPS does not recover within 30 seconds, return it to dock; GPS loss near the north perimeter creates an immediate safety risk.

Log:

- 00:01:00 [arrival] Person in dark clothing spotted at main gate, 00:01.
- 00:02:00 [action] Person in dark clothing loitering at main gate, 00:02.
- 07:32:00 [arrival] White Toyota sedan spotted at main gate, 07:32, entering.
- 07:34:00 [zone_change] White Toyota sedan moved to parking lot, 07:34.
- 07:34:00 [arrival] Person in blue clothing spotted at parking lot, 07:34.
- 07:37:00 [arrival] Person in orange clothing spotted at warehouse, 07:37.
- 10:03:00 [arrival] Van spotted at main gate, 10:03, entering.
- 10:06:00 [zone_change] Van moved to warehouse, 10:06.
- 10:10:00 [zone_change] Van moved to main gate, 10:10.
- 14:00:00 [arrival] Light blue sedan first seen at garage yard, 14:00 (already present when the video started); known vehicle on the allowlist, so logged with no alert.
- 14:00:01 [door] Left garage door closed (first observed), 14:00.
- 14:00:01 [door] Right garage door closed (first observed), 14:00.
- 14:00:05 [arrival] Person spotted at garage yard, 14:00:05, getting out of a vehicle.
- 14:00:11 [zone_change] Person in black clothing moved to left garage doorway, 14:00:11.
- 14:00:14 [door] Left garage door changed from closed to partially open, 14:00:13.
- 14:00:16 [zone_change] Person in black clothing moved to garage yard, 14:00:16.
- 14:00:16 [door] Left garage door changed from partially open to open, 14:00:15.
- 14:00:25 [action] Light blue sedan entering the left garage, 14:00:25.
- 14:00:27 [presumed] Light blue sedan out of view, presumed inside left garage (last seen 14:00:26 at left garage doorway); status inside_garage (presumed).
- 17:40:00 [action] White Toyota sedan exiting at parking lot, 17:40.
- 17:42:00 [zone_change] White Toyota sedan moved to main gate, 17:42.
- 18:30:00 [return] Light blue sedan seen again exiting at garage yard, 18:30: same vehicle last seen 14:00:26, presumed inside left garage for 4 h 29 min; known vehicle on the allowlist, so logged with no alert.
- 18:31:00 [zone_change] Light blue sedan moved to main gate, 18:31.

Tracked entities (fixtures excluded):

- P1 person in dark clothing: status absent, visits 1, stays []
- V1 White Toyota sedan: status absent, visits 1, stays []
- P2 person in blue clothing: status absent, visits 1, stays []
- P3 person in orange clothing: status absent, visits 1, stays []
- V2 Van: status absent, visits 1, stays []
- V3 Light blue sedan: status absent, visits 1, stays [{'zone': 'left_garage', 'from': '2026-12-08T14:00:26', 'to': '2026-12-08T18:30:00', 'minutes': 269.6}]
- P4 person in black clothing: status absent, visits 1, stays []

## replay_1400_known: Replay · 14:00, sedan known  (source: video)

- frames: 34, alerts: 0, span: 2026-12-08T14:00:00 to 2026-12-08T14:00:33
- summary [llm]: A person got out of the allowlisted light blue sedan and opened the left garage door; the sedan then entered and is presumed inside the left garage, and no alert was raised.

Alerts:

- none

## replay_0200_unknown: Replay · 02:00, allowlist off  (source: video)

- frames: 34, alerts: 2, span: 2026-12-08T02:00:00 to 2026-12-08T02:00:33
- summary [llm]: After-hours, a person got out of the light blue sedan, opened the left garage door, and the sedan entered the left garage and is now presumed inside; the main alert was the sedan and person detected at the garage yard after hours.

Alerts:

- 02:00:00 AFTER_HOURS_VEHICLE (security, medium): Light blue sedan arrived at garage yard after hours, 02:00.
  - recommendation [llm]: Check the light blue sedan against the known-vehicles allowlist and contact the owner; review the recorded frames and logs. If it is not expected, dispatch a guard to the garage yard and keep the drone on station there.
- 02:00:05 AFTER_HOURS_PERSON (security, medium): Person detected at garage yard after hours, 02:00.
  - recommendation [llm]: Review the recorded frames and logs, then contact the owner to confirm the person and sedan are expected. If not, dispatch a guard to the garage yard now, since it’s after hours and this is the first sighting in the area.

## replay_0200_known: Replay · 02:00, sedan known  (source: video)

- frames: 34, alerts: 1, span: 2026-12-08T02:00:00 to 2026-12-08T02:00:33
- summary [llm]: A person in black clothing got out of a vehicle, opened the left garage door, and the light blue allowlisted sedan entered and is presumed inside the left garage; the main alert was a person detected at the garage yard after hours.

Alerts:

- 02:00:05 AFTER_HOURS_PERSON (security, medium): Person detected at garage yard after hours, 02:00.
  - recommendation [llm]: Review the recorded frames and logs, then contact the owner to confirm the person and sedan are expected. If not, dispatch a guard to the garage yard now, since it’s after hours and this is the first sighting in the area.

## frozen_feed: Frozen feed · simulated fault  (source: video)

- frames: 44, alerts: 2, span: 2026-12-08T14:00:00 to 2026-12-08T14:00:43
- summary [llm]: A light blue allowlisted sedan arrived already present, a person got out and opened the left garage door before the sedan entered and ended presumed inside the left garage; the main alert was a feed freeze from 14:00:25 to 14:00:36.

Alerts:

- 14:00:28 FEED_FROZEN (safety, high): Feed frozen since 14:00:25 (3 s of identical frames): observations unreliable.
  - recommendation [llm]: Review the recorded frames and logs, and keep the drone on station over the garage until live frames resume; the feed is frozen, so current observations are unreliable. If the garage area still looks active, dispatch a guard to the yard.
- 14:00:36 FEED_RECOVERED (safety, info): Feed recovered at 14:00:36 after 10 s frozen; observations resumed.
  - recommendation [llm]: Review the frames and logs from just before and after the freeze, then send a guard to the garage yard if anything changed; keep the drone on station over the garage until the scene is confirmed stable.

Log:

- 14:00:00 [arrival] Light blue sedan first seen at garage yard, 14:00 (already present when the video started); known vehicle on the allowlist, so logged with no alert.
- 14:00:01 [door] Left garage door closed (first observed), 14:00.
- 14:00:01 [door] Right garage door closed (first observed), 14:00.
- 14:00:05 [arrival] Person spotted at garage yard, 14:00:05, getting out of a vehicle.
- 14:00:11 [zone_change] Person in black clothing moved to left garage doorway, 14:00:11.
- 14:00:14 [door] Left garage door changed from closed to partially open, 14:00:13.
- 14:00:16 [zone_change] Person in black clothing moved to garage yard, 14:00:16.
- 14:00:16 [door] Left garage door changed from partially open to open, 14:00:15.
- 14:00:25 [action] Light blue sedan entering the left garage, 14:00:25.
- 14:00:28 [telemetry] Feed frozen: identical frames since 14:00:25; absence and presence inference paused.
- 14:00:36 [telemetry] Feed recovered at 14:00:36 after 10 s frozen.
- 14:00:37 [presumed] Light blue sedan out of view, presumed inside left garage (last seen 14:00:36 at left garage doorway); status inside_garage (presumed).

Tracked entities (fixtures excluded):

- V1 Light blue sedan: status inside_garage (presumed), visits 1, stays []
- P1 person in black clothing: status absent, visits 1, stays []

## day_patrol: Business day · repeat vehicle  (source: sim)

- frames: 13, alerts: 1, span: 2026-12-07T08:55:00 to 2026-12-07T17:45:00
- summary [llm]: White Toyota sedan ended exiting at the parking lot, the van ended exiting at the main gate, and the Blue Ford F150 ended parked in the garage yard; the key alert was that the Blue Ford F150 entered twice today.

Alerts:

- 14:30:00 REPEAT_VEHICLE (notice, low): Blue Ford F150 entered twice today (12:00, 14:30).
  - recommendation [llm]: Check the Blue Ford F150 against the known-vehicles allowlist and review the recorded frames/logs for both visits today. If it is not allowed, contact the property owner, since repeated entries suggest ongoing access.

## midnight_loiter: Midnight loiterer at main gate  (source: sim)

- frames: 8, alerts: 2, span: 2026-12-07T23:50:00 to 2026-12-08T00:09:00
- summary [llm]: A person in dark clothing was spotted at the main gate after hours, loitered there, then moved to the parking lot and was last seen walking there; the key alert was after-hours detection at the main gate.

Alerts:

- 00:01:00 AFTER_HOURS_PERSON (security, high): Person in dark clothing detected at main gate after hours, 00:01.
  - recommendation [llm]: Review the recorded frames and logs, then contact the owner to confirm whether someone is expected; if not, dispatch a guard to the main gate now. It’s after hours in a restricted zone, with a new lone person detected and no prior activity.
- 00:04:00 LOITERING (security, high): Person loitering at main gate, 00:04 (3 min).
  - recommendation [llm]: Dispatch a guard to the main gate and keep the drone on station overhead. The person has lingered for 3 minutes after hours, with repeated sightings and attention to the keypad, so quick on-site verification is warranted.

## perimeter_breach: Perimeter breach + unattended bag  (source: sim)

- frames: 6, alerts: 2, span: 2026-12-07T02:05:00 to 2026-12-07T02:17:00
- summary [llm]: Two people climbed the north perimeter fence at 02:10, moved to the warehouse, and were last seen tampering there at 02:13; a black bag was left unattended at the warehouse at 02:15 and remained in view, with alerts for fence climbing and the unattended bag.

Alerts:

- 02:10:00 PERIMETER_BREACH (security, critical): Person climbing the fence at north perimeter fence, 02:10.
  - recommendation [llm]: Dispatch a guard to the north perimeter fence immediately, keep the drone on station overhead, and review the recorded frames and logs. Notify the property owner because two people are actively climbing the fence at 02:10.
- 02:15:00 UNATTENDED_OBJECT (security, medium): Unattended bag at warehouse, 02:15.
  - recommendation [llm]: Review the recorded frames and logs, then dispatch a guard to the warehouse and keep the drone on station overhead. The bag appeared after tampering activity and is a single first sighting, so a quick inspection and containment are needed.

## drone_safety: Drone safety: battery, wind, GPS  (source: sim)

- frames: 9, alerts: 4, span: 2026-12-07T15:00:00 to 2026-12-07T15:18:00
- summary [llm]: A dog was running in the parking lot and a person in orange was loading at the warehouse; the dog stayed at the parking lot, the person stayed at the warehouse, and the main alert was GPS signal lost near the north perimeter fence.

Alerts:

- 15:10:00 BATTERY_LOW (safety, medium): Drone battery low (24%), 15:10.
  - recommendation [llm]: Command the drone to return to dock after the current waypoint and shorten the patrol, since battery is low at 24% and the alert is medium severity.
- 15:12:00 WIND_HIGH (safety, medium): High wind 12 m/s at east perimeter fence, 15:12.
  - recommendation [llm]: Lower the drone altitude and shorten the patrol loop now, and be ready to return to dock if the wind persists. The east perimeter is quiet, so prioritize drone safety over continued wide coverage.
- 15:14:00 GPS_LOSS (safety, critical): GPS signal lost near north perimeter fence, 15:14.
  - recommendation [llm]: Command the drone to hold position now; if GPS does not recover within 30 seconds, return it to dock. Low battery and strong wind make continued flight risky, and the north perimeter is already unobserved.
- 15:16:00 BATTERY_CRITICAL (safety, critical): Drone battery critical (14%) at main gate, 15:16.
  - recommendation [llm]: Return the drone to dock now due to critical battery, and have a guard cover the main gate and other priority zones during the coverage gap. Review the recent frames and logs afterward.

## after_hours_vehicle: After-hours van + group at gate  (source: sim)

- frames: 7, alerts: 5, span: 2026-12-07T21:50:00 to 2026-12-07T23:53:00
- summary [llm]: After hours, a white van arrived at the main gate, went to the warehouse, then exited via the main gate; two people were loading at the warehouse and four people were standing at the main gate, with the key alert being the after-hours van arrival.

Alerts:

- 23:15:00 AFTER_HOURS_VEHICLE (security, medium): White van arrived at main gate after hours, 23:15.
  - recommendation [llm]: Review the recorded frames and check the white van against the known-vehicles allowlist, then contact the property owner. If it isn’t expected, dispatch a guard to the main gate now.
- 23:17:00 AFTER_HOURS_PERSON (security, high): Group of 2 people detected at warehouse after hours, 23:17.
  - recommendation [llm]: Review the recorded frames and logs, contact the owner to confirm the white van and loading activity, and dispatch a guard to the warehouse if unconfirmed. The group is in a restricted zone after hours and is actively moving boxes, so immediate verification is warranted.
- 23:50:00 AFTER_HOURS_PERSON (security, high): Group of 4 people detected at main gate after hours, 23:50.
  - recommendation [llm]: Review the recorded frames and logs, then contact the owner to confirm whether the group is expected; if not, dispatch a guard to the main gate now. The after-hours repeat activity around the gate and warehouse makes this a high-priority check.
- 23:50:00 GROUP_AFTER_HOURS (security, high): Group of 4 people at main gate after hours, 23:50.
  - recommendation [llm]: Dispatch a guard to the main gate now and keep the drone on station over the group to record. The after-hours gathering follows the white van activity, so review the recent frames and logs immediately for suspicious coordination.
- 23:53:00 LOITERING (security, high): Person loitering at main gate, 23:53 (3 min).
  - recommendation [llm]: Dispatch a guard to the main gate and keep the drone on station there, since a group has remained after-hours for 3 minutes with repeated sightings. Review the recorded frames and logs to confirm whether the group is leaving or needs intervention.

## lookalike_vehicles: Known limitation: look-alike sedans  (source: sim)

- frames: 4, alerts: 1, span: 2026-12-07T11:00:00 to 2026-12-07T16:00:00
- summary [llm]: White sedan V1 was seen at the parking lot and then reappeared at the main gate, still entering there at 16:00, while white sedan V2 was last seen parked at the parking lot and left view; most important alert: the sedan entered twice today.

Alerts:

- 16:00:00 REPEAT_VEHICLE (notice, low): White sedan entered twice today (11:00, 16:00).
  - recommendation [llm]: Check the white sedan against the known-vehicles allowlist, then review the recorded frames and logs for both visits. If it is not allowed, contact the property owner and keep the drone on station over the gate/parking area for a short follow-up.


Live LLM calls made while generating this file: 0
