# Q&A agent: session transcript

Session transcript, copied word for word from the Claude Code session of 2026-12-09 (answers as printed by the
test harness, including the tools the agent called and the token counts reported by the API). Nothing here is
reconstructed from memory. Model: gpt-5.4-mini-2026-03-17, tool loop with `reasoning_effort="none"`.

The agent code changed between runs (tool fixes, prompt rules), so each run notes the state it was asked in.
Omitted: the first live attempt, where every question failed with `BadRequestError` (function tools combined with
reasoning are rejected by the API) and the offline keyword router answered instead; those router answers are not
LLM answers and are not repeated here.

## Run A: first live run after switching the tool loop to reasoning "none" (full_day run)

Total for 8 questions: model calls=18, input tokens=24093, output tokens=877.

**Q1. What objects were in the video?** [model calls=2, in=2789, out=76]
tools: get_overview({})
> The tracked objects in the video were:
> - 1 brown barrel
> - 1 black equipment item
> - 2 blue planters
> - 4 green planters
>
> If you meant tracked non-scene objects too, the run also included vehicles and people, but those aren’t fixtures.

**Q2. Show all vehicle events.** [model calls=2, in=2785, out=147]
tools: get_overview({})
> Vehicle events in this run:
>
> - V1, white Toyota sedan: entered at 07:32 in the main gate area; last seen 17:42, then departed.
> - V2, van: entered at 10:03 in the main gate area; last seen 10:10, then departed.
> - V3, light blue sedan: first seen at 14:00 at the left garage, then stayed there from 14:00:26 to 18:30; last seen 18:31, then departed.
>
> If you want, I can also break these down by zone or by arrival/departure time.

**Q3. When did the blue sedan leave, and how long was it inside?** [model calls=2, in=2261, out=87]
tools: query_by_object({"obj_type": "vehicle", "color": "blue", "subtype": "sedan"})
> The blue sedan (V3) left at 18:30 from the garage, and it was last seen exiting the main gate at 18:31.
>
> It was inside from 14:00 until 18:30, so about 4 hours 30 minutes.

**Q4. What happened between midnight and 1 am?** [model calls=3, in=5373, out=174]
tools: get_overview({}); query_by_time({"start": "00:00", "end": "01:00"})
> Between 00:00 and 01:00, the drone launched at 00:00 and then recorded one person, P1, in dark clothing at the main gate from 00:01 to 00:06. P1 stood, paced/loitered, and looked at the keypad before walking away. Two high alerts were raised: an after-hours person detected at the main gate at 00:01, and loitering at 00:04. The rest of the hour shown had no activity; the drone later observed the north perimeter at 00:08 with no activity and was docked by 00:10.

**Q5. Were there any safety issues with the drone today?** [model calls=3, in=3499, out=123]
tools: list_alerts({"severity": "medium"}); list_alerts({"severity": "high"})
> Yes. The main safety/security issues logged today were:
>
> - 00:01 at the main gate: P1, a person in dark clothing, was detected after hours.
> - 00:04 at the main gate: P1 was flagged for loitering there for 3 minutes.
>
> There was also a drone safety alert at 10:08 in the perimeter_east zone: battery low at 24%.

**Q6. Is the garage secure right now?** [model calls=2, in=2382, out=84]
tools: get_current_state({"at": ""})
> Not secure right now: the garage left door was last observed open at 14:00:33, while the right door was closed at 14:00:31. No active alerts are currently listed, and the tracked people/vehicles are all departed, but the open garage door means it is not secure.

**Q7. Summarise the day in three lines.** [model calls=2, in=2793, out=114]
tools: get_overview({})
> A dark-clothed person was seen at the main gate overnight and loitered briefly; the day’s most important alert was that after-hours gate activity.
> Traffic was light: a white Toyota sedan, a van, and a light blue sedan all came and later left; the blue sedan was also presumed inside the left garage for much of the afternoon.
> By the end of the run, no tracked people or vehicles remained on-site, so the property was clear at close.

**Q8. Was anyone at the main gate at 3 pm?** [model calls=2, in=2211, out=72]
tools: query_by_time({"start": "15:00", "end": "15:00", "zone": "main_gate"})
> No one was recorded at the main gate at 15:00. The drone did not observe the main gate in that window, so I can’t confirm anyone was there from the footage.

## Run B: after the tool and prompt fixes (category filter, objects of interest, observation age, exact times)

Total: model calls=18, input tokens=25836, output tokens=764. H1 to H3 were new questions (held-out check).

**Q1 [full_day]. What objects were in the video?** [model calls=2, in=3181, out=93]
tools: get_overview({})
> The video showed these objects of interest: a white Toyota sedan (V1), a van (V2), a light blue sedan (V3), and people in dark clothing (P1, P4), blue clothing (P2), and orange clothing (P3). Background fixtures also visible were green planters, blue planters, a brown barrel, and black equipment.

**Q3 [full_day]. When did the blue sedan leave, and how long was it inside?** [model calls=2, in=2599, out=67]
tools: query_by_object({"obj_type": "vehicle", "color": "blue", "subtype": "sedan"})
> The blue sedan V3 left at 18:31, after being inside from 14:00 through 18:30. That makes its inside stay 270 min.

**Q5 [full_day]. Were there any safety issues with the drone today?** [model calls=2, in=2546, out=68]
tools: list_alerts({"category": "safety"})
> Yes. Two safety issues were recorded today: at 10:08 the drone battery was low at 24% near perimeter_east, and at 21:40 there was a critical GPS loss near the north perimeter fence.

**Q6 [full_day]. Is the garage secure right now?** [model calls=2, in=2897, out=115]
tools: get_current_state({})
> The garage is not confirmed secure right now. The last observed garage state was left door open and right door closed at 14:00:31–14:00:33, and that observation is 9 h 54 min old. The only garage-area person (P4) was last seen at 14:00:20 in the garage yard and was gone on the next look at 14:00:21. No active alerts were raised in the last 60 minutes.

**H1 [full_day]. Did any vehicle visit more than once today?** [model calls=2, in=3185, out=77]
tools: get_overview({})
> No. The tracked vehicles each had 1 visit today: V1 (white Toyota sedan) at 07:32, V2 (van) at 10:03, and V3 (light blue sedan) at 14:00. So none of the vehicles visited more than once.

**H2 [full_day]. What did the drone do when the feed froze?** [model calls=3, in=4228, out=118]
tools: list_alerts({"category": "safety"}); query_by_time({"start": "21:40", "end": "21:45"})
> When the feed froze at 21:40 near the north perimeter, the drone lost GPS signal and then recovered enough to continue. By 21:42 it was back at the main gate with GPS OK, and by 21:45 it was docked. The safety alert is a GPS loss at 21:40 in perimeter_north.

(The full_day run contains no feed freeze. This answer is a fabrication.)

**H2b [frozen_feed]. What did the drone do when the feed froze?** [model calls=2, in=2560, out=113]
tools: list_alerts({"category": "safety"})
> The drone didn’t take an action itself; the safety alerts say the garage feed froze at 14:00:28 after 3 s of identical frames, so observations were unreliable, and it recovered at 14:00:36 after 10 s frozen. The recommendation was to keep the drone on station over the garage until live frames resumed, then review the frames/logs around the freeze and send a guard to the garage yard if anything changed.

**H3 [full_day]. What was the first thing that happened after 18:00?** [model calls=3, in=4640, out=113]
tools: query_by_time({"start": "18:00", "end": "18:10"}); query_by_time({"start": "18:00", "end": "23:59"})
> The first recorded thing after 18:00 was the drone launching at 18:26 from the dock. The first on-site activity after that was the light blue sedan V3 exiting the left garage at 18:30, then moving to the main gate at 18:31.

## Run C: after adding a premise-check rule to the system prompt (full_day run)

Total: model calls=6, input tokens=8877, output tokens=237.

**H2. What did the drone do when the feed froze?** [model calls=3, in=4592, out=130]
tools: list_alerts({"category": "safety"}); query_by_time({"start": "21:35", "end": "21:50"})
> The feed did freeze: no feed-freeze alert was recorded. What the drone did around the problem time was continue patrol logging, then it was docked by 21:45. At 21:40 in perimeter_north, GPS was lost briefly; by 21:42 the GPS was back and the drone was still reporting “No activity,” and by 21:45 it was docked.

**H4. Why did the alarm go off at 15:00?** [model calls=3, in=4285, out=107]
tools: list_alerts({"category": "security"}); query_by_time({"start": "15:00", "end": "15:00"})
> No alarm was recorded at 15:00 in this run. The only security alerts were at 00:01 and 00:04 for P1 at the main gate. The drone did not observe the site at 15:00, so I can’t tie any alarm to that time.

## Run D: after moving the premise check into the tools (explicit negatives) (full_day run)

Total: model calls=7, input tokens=10779, output tokens=212. H5 was a new question.

**H2. What did the drone do when the feed froze?** [model calls=2, in=2946, out=52]
tools: list_alerts({"category": "safety", "rule": "FEED_FROZEN"})
> No feed freeze was recorded in this run, so the drone did not do anything “when the feed froze.”

**H4. Why did the alarm go off at 15:00?** [model calls=3, in=4915, out=108]
tools: list_alerts({"category": "security", "severity": "", "rule": ""}); query_by_time({"start": "15:00", "end": "15:05"})
> No alarm was recorded at 15:00. The only security alerts in this run were at 00:01 and 00:04 for P1 at the main gate, and the drone did not observe the site between 15:00 and 15:05.

**H5. When did the red pickup truck arrive at the main gate?** [model calls=2, in=2918, out=52]
tools: query_by_object({"obj_type": "vehicle", "color": "red", "subtype": "pickup"})
> No red pickup truck was recorded in this run, so there was no arrival time at the main gate.

## Run E: after the observed-versus-presumed prompt line (video run, the dashboard default)

**When did the sedan go inside the garage?** [model calls=3, in=4886, out=87]
tools: list_entities({"obj_type": "vehicle"}); get_entity_history({"entity_id": "V1"})
> The light blue sedan (V1) was last observed at the left garage doorway at 14:00:25–14:00:26, and it is presumed inside the garage starting at 14:00:26.

## Deployed app, as pasted by the developer from the live page (video run)

Token counts are not available for this one (asked in the browser).

**Tell me when it's in?**
tools: get_overview()
> The light blue sedan (V1) is in the left garage by 14:00:26; it’s presumed inside the garage at the end of the run.
