# Drone Security Analyst Agent

Purvansh Sahu · FlytBase Agentic AI take-home

**Live app:** <https://purvanshh-secrone.hf.space/#video> · **Code:** <https://github.com/purvanshh/Secrone> ·
**Video walkthrough:** <https://drive.google.com/file/d/1piT6uu41ExIAV53DYYcefUIWlwbwBrwn/view?usp=sharing>

## 1. Summary

I built an agent that watches a property through a docked drone. It takes in telemetry and video frames one at a
time, tracks vehicles and people across the whole feed, raises rule-based security and safety alerts with
AI-written recommendations, indexes every frame in SQLite, and answers follow-up questions by calling tools over
that index.

The perception layer was tested on one real drone clip: 34 frames, 1 per second, of a light blue sedan driven into
a garage. <!-- src: docs/evidence/clip_probe.txt, data/eval/labels.csv --> Everything else (a 24-hour day around
that clip, telemetry, faults) is simulated, and the app labels every frame "Real video" or "Simulated".

Headline results (one clip, one vehicle, one person, so treat these as a demonstration, not a benchmark):

| Result | Value |
|---|---|
| Car presence / car location (incl. "presumed inside garage" when out of view), v2 prompt | 34/34 and 34/34 frames <!-- src: data/eval/results_real.md table 3 --> |
| Left garage door state, v2 without / with previous-frame context | 29/34 / 31/34 frames <!-- src: data/eval/results_real.md table 3 --> |
| Distinct vehicle and person entities on the real clip after fixes (correct: 1 each), on this clip, with fixes designed on this clip | 1 and 1 <!-- src: data/eval/results_real.md table 2 --> |
| Simulated alert scenarios, written alongside the rules: precision / recall | 0.933 / 1.0 (14 TP, 1 FP, 0 FN) <!-- src: docs/evidence/sim_eval.json --> |
| Real-clip car linked to a simulated exit at 18:30, with the stay recorded (a single constructed case) | 269.6 min inside the left garage <!-- src: docs/evidence/scenario_outputs.md --> |
| False-premise questions answered "that did not happen" (after the tool-level fix) | 3 of 3 (2 were used to develop the fix, 1 unseen) <!-- src: docs/evidence/qa_transcript.md Run D --> |

## 2. Feature spec

**Value to a property owner.** A drone patrol produces hours of footage nobody watches. The owner needs three
things from it: to be told immediately when something needs action, to be able to ask "what happened" in plain
language, and to trust that a quiet log means a quiet property rather than a blind camera.

| Requirement | How it is verified |
|---|---|
| R1. Alerts are decided by explicit rules, never by the language model, and each comes with a recommendation limited to actions a human operator can take (review footage, dispatch a guard, contact the owner, check the allowlist); the app has no drone-control integration. | 13 rules with thresholds in config <!-- src: drone_agent/rules.py, drone_agent/config.py -->; scenario tests and the simulated alert eval <!-- src: docs/evidence/sim_eval.json, docs/evidence/pytest_output.txt -->; recommendation prompt restricted to a capability list <!-- src: drone_agent/explain.py --> |
| R2. The agent keeps context across the whole feed: the same vehicle is recognised later, and a car that drives into a garage is "presumed inside", not "departed". | Hand-labelled real clip (car location 34/34) <!-- src: data/eval/results_real.md -->; full-day test of the 18:30 cross-link <!-- src: tests/test_real_and_day.py --> |
| R3. The agent knows what it did not see: absence is inferred only for zones in view, a frozen feed raises a safety alert, and old observations are reported with their age. | Frozen-feed test <!-- src: tests/test_real_and_day.py -->; live Q&A answer reporting a 9 h 54 min old door observation <!-- src: docs/evidence/qa_transcript.md Run B Q6 --> |

## 3. Architecture and indexing

Main design decisions:

- **Rules decide, the LLM explains.** A model should never be what silently drops an intrusion alert. Thresholds
  live in config (loitering at 3 minutes, after-hours 22:00 to 06:00); the LLM writes the recommendation after a
  rule fires. <!-- src: drone_agent/config.py -->
- **Two interchangeable perception paths.** Real frames go through a vision model with a strict JSON schema,
  simulated text frames through a deterministic parser; both produce the same `FrameEvent`. <!-- src: drone_agent/schema.py -->
- **Entity memory with object permanence.** Detections are matched to entities by attributes, recency and zone;
  people are matched by continuity first because clothing colour drifts frame to frame. A vehicle that vanishes
  at a garage doorway is presumed inside from its last-seen time. <!-- src: drone_agent/entities.py -->
- **Scene memory.** Planters, barrels and a box by the wall are fixtures from a per-site inventory plus the first
  patrol frames; only non-fixture objects that persist for 3 s can raise an unattended-object alert. <!-- src: drone_agent/scene.py, drone_agent/sites/garage_yard.json -->
- **Knowing what it can see.** Absence is only inferred for zones in the camera's view, so a close-up of one
  doorway cannot mark the rest of the yard as empty. Identical consecutive frame hashes mean a frozen feed: entity
  updates pause and a safety alert fires. <!-- src: drone_agent/pipeline.py -->
- **Tool-calling Q&A over an index, not a long prompt.** The agent pulls only the slice it needs, and checks such
  as "did this event happen?" live in the tools, not the prompt (section 8). <!-- src: drone_agent/agent.py -->
- **Precompute and cache.** Captions, recommendations and summaries are computed offline, so the deployed app
  makes zero model calls at boot. A daily cap of 40 counts one per chat question (each question makes 2 or 3
  model calls) and one per live recommendation or summary on custom feeds. <!-- src: drone_agent/config.py, docs/evidence/scenario_outputs.md (0 live calls) -->

![Architecture](diagrams/architecture.png) ![Per-frame decision flow](diagrams/alert_flow.png)

*Figure 1 (left): components. Figure 2 (right): what happens to each frame.* <!-- src: docs/diagrams/architecture.mmd, docs/diagrams/alert_flow.mmd -->

**Index.** SQLite with an FTS5 full-text table. <!-- src: drone_agent/index.py -->

| Table | Holds | Example query it serves |
|---|---|---|
| frames | time, zone, telemetry, caption, source, camera mode, door states | "what happened between 00:00 and 01:00" |
| detections | one row per object per frame, linked to an entity | "show all vehicle events" (collapsed into spans) |
| entities | tracked vehicles and people, visits, presumed stays, fixture flag | "how long was the sedan inside" |
| alerts, logs | rule outputs with recommendations; event log | "any drone safety issues", "was there a feed freeze" |
| frames_fts | captions and labels, BM25 ranked | free-text search ("bag", "keypad") |

The agent has 8 tools over these tables, including `get_current_state`, which reports door states and entity
status as of a time together with each observation's age. <!-- src: drone_agent/agent.py OPENAI_TOOLS -->

## 4. Data and assumptions: what is real and what is simulated

| Item | Real or simulated |
|---|---|
| Video clip: 3840x2160, 34.117417 s, 23.976 fps, a static top-down shot of a yard, then a zoom onto the open left doorway <!-- src: docs/evidence/clip_probe.txt, PROCESS.md #2, #3 --> | **Real.** Source: Pexels, <https://www.pexels.com/video/man-opening-the-garage-7425270/> (royalty free) |
| Frame captions and detections for that clip | **Real model output** (gpt-5.4-mini on real frames), frozen per prompt version <!-- src: data/eval/runs/*/raw_vlm.json --> |
| Clock time of the clip (14:00) | **Assigned.** The capture time is unknown. <!-- src: drone_agent/replays.py --> |
| All telemetry (position, battery, wind, GPS, camera view), including during the real clip | **Simulated** <!-- src: drone_agent/telemetry.py, docs/evidence/run_descriptions.md --> |
| The 24-hour day: 49 simulated text frames (including the 18:30 "sedan exits the left garage" frame) plus the 34 real frames at 14:00 <!-- src: docs/evidence/run_descriptions.md --> | **Simulated** except the 34 real frames |
| 02:00 replays; frozen feed (one frame repeated for 10 s) | **Real frames, modified** (re-timed or repeated); every such frame is marked "modified" |
| Six scripted scenarios (loiterer, fence breach, drone safety, and others) | **Simulated** text frames with expected alerts written in advance <!-- src: drone_agent/scenarios.py --> |

Assumptions: the site has two roll-up garage doors described in a site file; the fixture inventory comes from my
list and from viewing frames of the same clip (no physical survey); the known-vehicles allowlist contains the light
blue sedan as a demo assumption and matches on body type and colour, because the system cannot read plates. <!-- src: drone_agent/sites/garage_yard.json -->

The MVP was built on 2026-12-07 in an earlier session that PROCESS.md does not cover; my first prompt and plan
are in `docs/process/01_first_prompt.md`. <!-- src: docs/process/01_first_prompt.md, README.md -->

**Before prompting.** My only thought before prompting was how to get the finished product into good shape, starting
small with strong base blocks. I understood the task as designing something around drone telemetry and video, with an
alarm and alert system on top. It turned out to be that, but not exactly.

## 5. Tool choices and why

- **Vision and language model: `gpt-5.4-mini-2026-03-17`.** I first planned on Anthropic models, then switched to
  OpenAI for budget. I had the agent read the exact model ID from the models endpoint rather than guess it, and
  pinned the dated snapshot so cached results stay tied to one model. <!-- src: PROCESS.md #7, drone_agent/config.py -->
- **Structured output with a strict JSON schema and enums** (colours, body types, actions, door states, landmark
  positions), so downstream code receives values it understands; make and model are dropped below 0.8 confidence. <!-- src: drone_agent/video.py, drone_agent/config.py -->
- **A general vision model instead of a detector.** I used a general vision model because it returns colour,
  action and door state in one call. I did not compare it with a detector.
- **SQLite with FTS5**: no separate service, ships inside the container, and the queries are plain SQL; the same
  schema maps to Postgres for larger deployments (not tested). <!-- src: drone_agent/index.py -->
- **Chat Completions with function calling**, tool loop with reasoning turned off, because this model rejects
  function tools combined with reasoning on that endpoint. I did not try the Responses API. <!-- src: PROCESS.md #18 -->
- **FastAPI and a plain JavaScript dashboard, Docker on Hugging Face Spaces.** <!-- src: Dockerfile, README.md -->

## 6. Testing and evaluation

**Hand labels.** I labelled all 34 sampled frames myself (car present, car location, person present, each door's
state). The prompt was frozen before I labelled, and labels were never prefilled from model output. <!-- src: data/eval/LABELS.md, PROCESS.md #8, #12 -->

**Three perception runs**, replayed through the same pipeline: v1 (first prompt), v2 (scene-aware prompt) and v2
with the previous frame's summary passed in. <!-- src: data/eval/results_real.md -->

| Metric (34 frames) | v1 | v2 | v2 + context |
|---|---|---|---|
| car_present | 33/34 | 34/34 | 34/34 |
| car_location | not in v1 schema | 34/34 | 34/34 |
| person_present | 33/34 | 33/34 | 34/34 |
| left_door_state | not in v1 schema | 29/34 | 31/34 |
| right_door_state | not in v1 schema | 32/34 | 32/34 |
| person entities, before / after pipeline fixes (correct: 1; on this clip, with fixes designed on this clip) | 3 / 1 | 3 / 1 | 2 / 1 |
| fixture false alarms, before / after | 1 / 0 | 0 / 0 | 1 / 0 |
| missing-fixture false logs, before / after | 5 / 5 | 5 / 2 | 1 / 0 |

<!-- src: data/eval/results_real.md tables 1 to 3 -->

How to read this honestly:

- **Before and after.** The pipeline fixes (person continuity, fixtures valid in the zoom view) were made after
  seeing the first evaluation, on the same clip, so I report both. The prompt did not change. <!-- src: PROCESS.md #14, #15 -->
- **Label change.** I changed these labels after seeing the first evaluation: frames 29 to 34, right door, from
  "unknown" to "closed". That alone moved right_door from 30/34 to 32/34, and the effect is shown separately in
  results_real.md. <!-- src: data/eval/results_real.md tables 2 and 3 -->
- **No held-out set.** The prompt, site file and fixture list were developed on the clip I evaluate on.
- **Small differences are not meaningful.** v2 with context beats v2 by 1 to 2 frames out of 34; that is not a
  statistically meaningful difference on one clip.
- **Remaining errors.** Both v2 runs see each left-door change 1 to 2 frames late (frames 12, 13 and 15); v2
  without context also misses left-door frames 23 and 26. The two right-door misses are frames 33 and 34. In
  frames 32 to 34 the right door is partly visible as a thin strip at the right edge. My labels say "closed"
  because LABELS.md says "unknown when out of frame" and the door is not fully out of frame; the model answered
  "unknown" because only a sliver is visible. LABELS.md's own example (the right door during the zoom) points
  the other way, so the label rule is ambiguous for this case. <!-- src: data/eval/eval_after_fixes/wrong_frames.txt, data/eval/LABELS.md -->

**Simulated alert scenarios.** Six scripted scenarios with expected alerts: 14 true positives, 1 false positive,
0 misses (precision 0.933, recall 1.0). The false positive is `REPEAT_VEHICLE` at 16:00 in a scenario built to show
a known limitation: a third white sedan arrives and attribute matching merges it with an earlier one. <!-- src: docs/evidence/sim_eval.json, drone_agent/scenarios.py -->

**Automated tests.** 39 behaviour tests, no API key needed, including truck logged correctly, alert at midnight,
the full day's four expected alerts, the 18:30 cross-link, object permanence, allowlist replay, frozen feed raised
and cleared (detection only catches byte-identical frames), and a check that the frozen prompt has not changed. <!-- src: docs/evidence/pytest_output.txt, tests/ -->

**Questions the agent had not seen.** After fixing the agent's tools on 8 test questions, I asked 3 new ones. Two
were correct; one ("What did the drone do when the feed froze?" on a day with no freeze) made one up by merging it
with a GPS loss. Section 8 covers the fix. <!-- src: docs/evidence/qa_transcript.md Run B, PROCESS.md #21 -->

## 7. Results

**Real clip, as logged by the pipeline** (dashboard default run; excerpt, full log in the evidence file): <!-- src: docs/evidence/scenario_outputs.md -->

```
14:00:00 Light blue sedan first seen at garage yard, 14:00 (already present when the video started);
         known vehicle on the allowlist, so logged with no alert.
14:00:05 Person spotted at garage yard, 14:00:05, getting out of a vehicle.
14:00:14 Left garage door changed from closed to partially open, 14:00:13.
14:00:16 Left garage door changed from partially open to open, 14:00:15.
14:00:25 Light blue sedan entering the left garage, 14:00:25.
14:00:27 Light blue sedan out of view, presumed inside left garage (last seen 14:00:26 at left garage doorway); [...]
```

**AI summary of the clip** (built from the event log and final entity states, not from captions):
"A person got out of the allowlisted light blue sedan and opened the left garage door; the sedan then entered and is
presumed inside the left garage, and no alert was raised." <!-- src: docs/evidence/scenario_outputs.md -->

**Context across the day.** In the simulated day, a simulated text frame at 18:30 reads "Light blue sedan exiting
the left garage". Entity memory links it to the car from the real clip: "same vehicle last seen 14:00:26, presumed
inside left garage for 4 h 29 min", and the entity record stores the stay as 269.6 minutes. <!-- src: docs/evidence/scenario_outputs.md, tests/test_real_and_day.py -->

**Alerts with recommendations** (simulated day): <!-- src: docs/evidence/scenario_outputs.md -->

| Time | Alert (rule decides) | Recommendation (LLM writes) |
|---|---|---|
| 00:04 | LOITERING, high: "Person loitering at main gate, 00:04 (3 min)." | "Dispatch a guard to the main gate now and keep the drone on station overhead. The person has remained there for 3 minutes after hours and is looking at the keypad, so immediate visual verification and deterrence are warranted." |
| 21:40 | GPS_LOSS, critical | "Command the drone to hold position now, and if GPS does not recover within 30 seconds, return it to dock; GPS loss near the north perimeter creates an immediate safety risk." |

**Same frames, different context.** Replaying the identical real frames (identical vision output, checked by hash)
at 14:00 with the sedan on the allowlist gives no alerts; re-timed to 02:00 with the allowlist off gives
AFTER_HOURS_VEHICLE and AFTER_HOURS_PERSON; a control at 02:00 with the allowlist on keeps only the person alert.
**Frozen feed:** "Feed frozen since 14:00:25 (3 s of identical frames): observations unreliable." followed by
"Feed recovered at 14:00:36 after 10 s frozen". <!-- src: docs/evidence/scenario_outputs.md -->

**Q&A** (live, full simulated day): <!-- src: docs/evidence/qa_transcript.md -->

| Question | Answer (verbatim, abridged only where marked) |
|---|---|
| Were there any safety issues with the drone today? | "Yes. Two safety issues were recorded today: at 10:08 the drone battery was low at 24% near perimeter_east, and at 21:40 there was a critical GPS loss near the north perimeter fence." |
| When did the red pickup truck arrive at the main gate? (it never did) | "No red pickup truck was recorded in this run, so there was no arrival time at the main gate." |

**Deployed app.** [MY NOTE: screenshots missing. Add PNGs to docs/screens/ (one per tab) and they will be inserted here with one-line captions naming the tab]

## 8. What went wrong and what I changed

| Problem | How it was found | Change |
|---|---|---|
| My description of the clip was wrong (car already parked, left door not right, camera moves) | The agent compared frames to my spec before any model call <!-- src: PROCESS.md #2 --> | Facts corrected everywhere before Phase 2 |
| The model labelled every planter and barrel "unattended"; the old rule would have inferred an alert from that | 3-frame smoke test <!-- src: PROCESS.md #9, #10 --> | Deterministic fixture baseline and 3 s persistence in code, not prompt wording |
| One person split into 3 entities by clothing-colour drift | First evaluation <!-- src: PROCESS.md #14 --> | Person matching by continuity first; result 1 entity in all runs |
| Live agent failed on every question | First live run; a fake-client test could not catch a vendor API incompatibility <!-- src: PROCESS.md #18 --> | Tool loop with reasoning off; "offline mode" shown in the UI when the fallback answers |
| Summary said the car "ended inside the garage" after it had left | Reading the regenerated summary <!-- src: PROCESS.md #19 --> | Explicit end state per entity in the summary input |
| Agent invented a freeze that never happened | Questions it had not seen <!-- src: PROCESS.md #21 --> | A prompt rule did not fix it; moving the check into the tools ("No FEED_FROZEN alerts in this run.") did |
| Deployed page made correct output look like false alarms | Reviewing the live page as a reviewer would <!-- src: PROCESS.md #22 --> | Fixtures shown as grey background chips; vehicles and people first |

## 9. Scaling (measured numbers first, then proposals)

Measured on the real clip: <!-- src: data/eval/runs/*/meta.json, docs/evidence/run_v2ctx.log, docs/evidence/precompute.out, docs/evidence/qa_transcript.md -->

| Quantity | Value |
|---|---|
| VLM calls per frame | 1 |
| Input tokens per frame, v1 prompt | 72,930 / 34 = 2,145 |
| Input tokens per frame, v2 prompt | 97,886 / 34 = 2,879 |
| Output tokens, v2 run (34 frames) | 18,321 |
| v2 + context run: new calls, input, output | 33, 97,552, 16,920 (frame 1 shared with v2) |
| Recommendations and summaries for all 12 dashboard runs (first fill) | 34 calls, 10,840 input, 2,492 output tokens |
| Q&A agent, per question (8 questions, Run A) | 2 or 3 model calls, 2,211 to 5,373 input tokens |

Cost is not stated in dollars. To compute it: cost = input tokens × [PRICE PER INPUT TOKEN] + output tokens ×
[PRICE PER OUTPUT TOKEN]. As arithmetic on the measured v2 rate (not a measurement), a 1 fps feed running 24 hours
is 86,400 frames, so 86,400 × 2,879 = 248,745,600 input tokens per drone per day if every frame were sent.

The previous-frame context mode must make its vision calls in order (each call needs the last output), so they
cannot be parallelised; the no-context mode's vision calls can. Either way, the pipeline processes a feed's frames
in order. <!-- src: drone_agent/video.py describe_all --> I did not measure wall-clock
time for either.

**Scaling in practice** (proposals, not built or measured, except where marked "Built today"):

1. Built today: frames run in order within a feed. Proposal: separate feeds run in parallel.
2. Built today: during a run, entity memory, the scene tracker (fixture baseline, persistence, door debounce) and the
   frozen-feed state live in process memory. Frames, detections, alerts and logs are written to SQLite as each frame
   is processed; entity snapshots and the run summary are written when the run finishes. On boot the app deletes the
   database and rebuilds every built-in run by replaying cached perception, so tracking state is recomputed, not
   resumed, and custom feeds typed into the dashboard are lost on restart. Proposal: persist tracking state so a live
   feed can resume after a restart. <!-- src: app/main.py, drone_agent/pipeline.py, drone_agent/build.py -->
3. SQLite allows one writer at a time. A higher write load would need PostgreSQL.
4. Limits on how long frames and index history are kept, to control storage growth.
5. A change-detection gate that skips frames where nothing meaningful changed. Any saving is hypothetical.

These should be tested before they are built.

## 10. AI tool usage

I built this with Claude Code in the terminal. Separately, I used a Claude chat for planning and for reviewing each
of the agent's reports before deciding the next step. Several decisions, including dropping a video-only scoping in
favour of rules that never branch on frame source, defining `fixture_census` as a property of the observation, and
moving the premise check into the tools, were reached in that discussion. PROCESS.md records 22 moments with who
did what. <!-- src: PROCESS.md -->

I drafted or adapted the agent prompts in a separate Claude chat, reviewed every agent report myself, ran each phase,
and made the go/no-go decisions.

These are the moments I would point to:

| # | Moment | Who |
|---|---|---|
| 1 | A six-phase plan with a mandatory stop after each phase | Planned with Claude chat, decided by me <!-- src: PROCESS.md #1 --> |
| 2 | The agent caught three errors in my description of the clip before any model call | Agent's catch, my confirmation <!-- src: PROCESS.md #2 --> |
| 7 | Model ID read from the API, not guessed; dated snapshot pinned | Planned with Claude chat, decided by me; the agent chose the snapshot <!-- src: PROCESS.md #7 --> |
| 10 | Fixture false alarms solved in code, not by prompt wording; then no rule may branch on frame source | Agent's finding; decision reached in the planning chat <!-- src: PROCESS.md #10 --> |
| 12 | Prompt frozen before I labelled, with the no-held-out-set bias stated | Planned with Claude chat, decided by me <!-- src: PROCESS.md #12 --> |
| 13 | The agent caught and corrected its own invented "site walk-through" claim | Agent <!-- src: PROCESS.md #13 --> |
| 15 | Before and after reported; the agent noticed my label edit and separated its effect | My decision, agent's catch <!-- src: PROCESS.md #15 --> |
| 21 | Premise check moved from the prompt into the tools after unseen questions exposed a fabrication | Reached in the planning chat; agent implemented <!-- src: PROCESS.md #21 --> |

### Decision 10: why rules must not branch on frame source

Rules should not depend on whether a frame comes from a real video or a simulation. Both sources should follow the
same logic to keep the system consistent and predictable. If rules branch on source, the same event could produce
different results depending on where it came from. Instead, decisions should depend on actual evidence, such as
timestamps, persistence and camera visibility. For example, an object should be considered missing mainly on how long it has
been absent, plus whether the camera could see it, not on whether the frame came from a video or a simulated feed. This makes the system easier to
test and maintain.

### fixture_census

The record, quoted from PROCESS.md #16:

> **What happened:** In the Phase 3 full day, simulated patrol frames like "No activity at the garage"
> would have logged every planter and barrel as missing. Claude caught this before running the day.
> It added a `fixture_census` flag to `FrameEvent`: whether the observation claims to enumerate the
> fixtures in view. The v2 VLM output does (its prompt asks for every planter and barrel each frame).
> A one-line text description doesn't. The scene tracker only treats an unlisted fixture as missing
> when the observation claimed to list them all.
>
> **Decision:** Claude proposed it and I approved it. I defined it as a property of the observation
> (does it claim a complete fixture list?), not of where the frame came from, so no rule branches on
> source.

My understanding: a fixture census means listing every fixed object in a scene, like planters and barrels. In this
system the flag says whether an observation claims to list every fixture in view. If it does, an unlisted fixture can
count as missing. If it only describes general activity, an unlisted fixture is not treated as missing.

### Decision 21: why the premise check belongs in the tool

With reasoning turned off, the model can accept a false assumption in a question and invent an answer. A tool can
check the data in code and return an explicit message like "No feed freeze was recorded in this run", which the model
can then repeat. That makes the important check deterministic instead of depending on prompt wording, and it fixed the red pickup
question, which the agent had not seen; one question is not a test set.

## 11. New tools I learned

A VLM (vision-language model) is an AI model that can understand images and describe what is happening in them in
text. What surprised me was that it could identify objects and activities but sometimes missed small details or gave
incorrect descriptions. I learned to use it through documentation, testing different frames, trial and error, and
asking Claude when I got stuck.

Another tool that was new to me was **FTS5**, SQLite's full-text search engine. I learned how it helps search text
efficiently without needing a separate search database.

## 12. Limitations and next steps

Limitations:

- One real clip with one vehicle and one person. Accuracy numbers describe this clip only.
- Prompt, site file and fixture inventory were developed on the evaluation clip; no held-out set.
- Pipeline fixes were made after seeing the first evaluation; I report before and after.
- Door changes are seen 1 to 2 frames late.
- Door states are sometimes "unknown" when only a sliver of a door is visible, and my label rule is ambiguous for
  that case.
- Look-alike vehicles can be merged by attribute matching (the one simulated false positive); the allowlist matches
  body type and colour and cannot read plates.
- Telemetry is simulated throughout; the clip's capture time is unknown.
- The agent still rounds one duration (269.6 min reported as 270) despite an exact-times rule. <!-- src: docs/evidence/qa_transcript.md Run B Q3 -->

**With two more weeks:**

1. Collect more real footage, from different sites and times of day, and label it by hand so accuracy is measured on
   data the prompt was not tuned on. Right now I have one clip of a car driving into a garage, which I think is a
   relatively easy case.
2. Tune the prompt and thresholds against that new data.
3. Build the change-detection gate so unneeded VLM calls are skipped.
