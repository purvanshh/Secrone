Prompts in this session were drafted or adapted in a separate Claude chat; entries record who made each call.

# Process log: how this build was directed

Moments where a judgment call shaped the build. Each entry says who did what: "I" is the
developer directing the build, "Claude" is the coding agent.

Scope note: this log starts on 2026-12-08 with the phased plan for the real clip. The MVP itself
was built on 2026-12-07 in an earlier Claude session that is not in the agent's context, so none of
those moments are listed here. My first prompt from that day is saved in
`docs/process/01_first_prompt.md`.

---

### 1. A phased plan with mandatory stop points instead of one big handoff
- **What happened:** I wrote the real-video work as six phases (process the clip, scene state,
  simulated day, context replay, eval scaffolding, tests). Claude has to stop after each phase and wait
  for my go-ahead. Before any changes, Claude had to read seven core files and summarise the data flow
  back to me for confirmation.
- **Decision:** Mine. I also set rules for the whole build: rules decide alerts and the LLM only writes
  recommendations, all API results are cached so the deployed app makes zero VLM calls at boot, and
  Claude must tell me when something in the clip makes a phase impossible instead of working around it.
- **Why it mattered:** Each stop is a checkpoint where a wrong assumption gets caught before code is
  built on it. Entry 2 came out of the very first one.

### 2. Checking the clip against my spec before spending anything
- **What happened:** Before making any VLM call, Claude extracted the first and last frames and a contact sheet
  with ffmpeg. It caught three differences from my description: the sedan is already parked at 0 s
  (it doesn't drive in), the person opens the LEFT roll-up door (I had said right), and the camera is
  not static. Claude later measured the move: frame 27 (t=26 s) is the last static view, and the camera
  moves from frame 28 (t=27 s).
- **Decision:** I watched the clip and confirmed all three, then had the facts used everywhere. The log
  says "first seen" at 0 s instead of "arrives", and the simulated 18:30 exit frame uses the left garage.
- **Why it mattered:** Without this check, the expected log, the simulated cross-link frame and the
  eval labels would all have encoded a door that was never opened.

### 3. Keeping the camera-move frames as an inspection zoom
- **What happened:** Claude flagged that the last ~8 s are close-ups of the doorway with the car out of
  view, and that these frames would confuse a "the drone is looking at this zone" absence check. It
  also pointed out that frame 28 still shows the yard with no car in it, which is the exact frame where
  object permanence has to work.
- **Decision:** Mine. Keep every frame and don't trim. Model 0 to ~26 s as the static patrol view and
  the rest as the drone zooming in on the open left doorway, with a zoom/gimbal field and
  zone = left_garage_doorway in telemetry. Absence checks only count zones that are actually in view.
  Scheduled for Phase 2 and not built yet.
- **Why it mattered:** Trimming would have hidden the hard case. Modelling it turns a camera artefact
  into evidence that the agent knows what it can and can't see.

### 4. Keeping the `"sim"`/`"video"` Literal instead of a schema-wide rename
- **What happened:** My plan asked for source values `"real_video"`/`"simulated"`. Claude flagged that
  this means changing the `Literal` in `schema.py` and every caller that writes the old values.
- **Decision:** Mine. Keep `"sim"` and `"video"` internally and map them to "Simulated" and
  "Real video" display labels in the dashboard.
- **Why it mattered:** The requirement is that nothing synthetic is ever shown as real. A display
  mapping meets it without touching the shared schema that both input paths depend on.

### 5. API key handling
- **What happened:** I put the key in a `.env` file at the repo root. My rule is that it is never printed or echoed in
  logs. Claude confirmed `.env` was already gitignored and loaded it with python-dotenv. During the
  OpenAI port, Claude also changed the error logging on its own to print only the exception type,
  because OpenAI auth errors include part of the key in the message, and told me it had done so.
- **Decision:** `.env` and the no-printing rule were mine. Stripping the error messages was Claude's
  catch.
- **Why it mattered:** The build and the demo video are recorded on screen. A key fragment in a
  traceback would leak there. [verify: the screen-recording reason is mine to confirm; it was not
  stated in the session]

### 6. Controlling VLM spend before running
- **What happened:** I required frames to be downscaled to a 1568 px long edge and the total number of
  VLM calls to be reported before any run. Claude added a dry-run mode (34 frames, 34 calls). It
  confirmed that frame extraction gives byte-identical frames, so cached results are reused on
  re-runs.
- **Decision:** The downscale and the call count up front were mine. The determinism check was
  Claude's.
- **Why it mattered:** Cost is known and bounded before anything is spent.

### 7. Switching to GPT-5.4 mini, verifying the ID and pinning the snapshot
- **What happened:** With no Anthropic budget, I switched every LLM call to OpenAI GPT-5.4 mini behind
  one provider layer. I told Claude to check the exact model ID against the models list endpoint with my key
  rather than guess it. The endpoint returned both `gpt-5.4-mini` (an alias) and
  `gpt-5.4-mini-2026-03-17` (a dated snapshot).
- **Decision:** The provider switch and the verify-first rule were mine. Claude chose the dated
  snapshot as the default and I accepted it. Claude also put the provider and model ID into every cache
  key, which I had asked for.
- **Why it mattered:** Captions and eval numbers stay tied to one fixed model, so cached results
  can be reproduced and won't change silently if the alias moves.

### 8. Eval labels filled by hand, never from model output
- **What happened:** The Phase 5 spec has Claude generate an empty labels CSV (car present/location,
  person present, door states) for me to fill in by hand from the video. Claude writes only the
  comparison script, and numbers are reported exactly as computed.
- **Decision:** Mine. Prefilling from model output is explicitly forbidden because that would make the
  eval circular.
- **Why it mattered:** It's the only way the accuracy numbers mean anything. Phase 5 is not built yet;
  this records the decision as specified.

### 9. A 3-frame smoke test before the full run
- **What happened:** After the provider switch, I had Claude run only frames 1, 14 and 28 (start,
  middle, first frame after the camera move). It showed me the raw JSON and token counts, then stopped.
  The 3 calls used 6,435 input and 620 output tokens.
- **Decision:** Mine. I picked the frames and made the full run wait for my go-ahead.
- **Why it mattered:** A broken prompt, schema or provider port would have cost 3 calls instead of 34.
  The smoke test also surfaced the fixture problem in entry 10 before the full run.

### 10. Fixture false alarms: solved with a deterministic baseline, not prompt wording
- **What happened:** Reviewing the smoke test, Claude caught that the VLM marks planters, barrels and a
  small black box as `object` + `unattended`. With the existing rule that would have raised an
  unattended-object security alert on almost every frame. Claude also checked frame 14 against the
  image and found the half-open left door missing from the caption.
- **Decision:** Mine. Solve it in code, not by rewording the prompt. Objects seen in the first frames of
  a camera view are registered as fixtures. `UNATTENDED_OBJECT` fires only for a non-fixture object
  that persists. Fixtures that disappear are logged as changes.
- **Revision (also mine):** Claude first scoped the baseline and the persistence rule to video frames
  only, because the sim bag alert comes from a single frame. I rejected that: rules must never check
  where a frame came from. Instead, persistence is time-based (`PERSIST_SECONDS` = 3), converted to frames
  with each feed's sampling interval, so 1 fps video needs 3 frames and sparse sim frames need 1. The
  baseline is seeded from a per-zone fixture inventory in a site config file, and continuous video
  also learns fixtures from the first static patrol frames of each view. The sim bag still alerts
  because it isn't in the inventory. A fixture is logged as missing only if it is absent for
  `PERSIST_SECONDS`, the camera is in patrol mode and its zone is in view.
- **Why it mattered:** Prompt wording is probabilistic and can't be audited. A baseline in code is
  deterministic, testable, and keeps alert decisions out of the model, matching the rule that the rule
  engine decides alerts.

### 11. Freezing the first full run as a write-once v1 baseline
- **What happened:** After the full Phase 1 run (34 frames, 72,930 input and 6,541 output tokens in
  total), I had Claude keep those outputs as the v1 baseline and tag them so later versions can be
  compared against them. Claude wrote `scripts/freeze_run.py`, which snapshots the raw VLM output,
  token usage, prompt and model into `data/eval/runs/v1/` and tags each cache entry `v1`. It refuses
  to overwrite an existing tag.
- **Decision:** Keeping v1 was mine. The write-once guard was Claude's implementation choice.
- **Why it mattered:** The Phase 2 prompt and schema will change the outputs. Without a frozen
  baseline there would be no honest before/after comparison, only the latest numbers.

### 12. Freezing the v2 prompt before labelling, and stating the bias
- **What happened:** Before running v2, I had the site-specific landmark descriptions (which door is
  left or right, the landmark list, the fixture inventory) moved out of the prompt code into a site
  config file, so the prompt template stays generic. Then I froze the v2 prompt. Claude recorded its
  hash and the output-schema hash, and added a test that fails if either changes. v2 (34 calls,
  97,886 input and 18,321 output tokens) and v2 with previous-frame context (33 new calls, 97,552
  input and 16,920 output tokens; frame 1 was shared with v2) were run and frozen before I started
  labelling.
- **Decision:** Mine. No more prompt changes tuned against my labels.
- **Limitation, stated plainly:** The prompt, the site file and the fixture inventory were all
  developed on the same clip they are evaluated on. There is no held-out set, so the reported
  accuracy is optimistic. Freezing before labelling limits the bias, but it doesn't remove it.
- **Why it mattered:** It keeps the eval honest about what it can claim, and makes it impossible to
  quietly tune the prompt until the numbers look good.

### 13. Claude caught and corrected its own false provenance note
- **What happened:** When Claude moved the fixture inventory into the site file, it wrote a comment saying
  the inventory came "from a walk-through of the site". No walk-through happened. The inventory came
  from my list (planters, barrels, the small black box, wall fixtures), placed by Claude looking at frames
  of the same clip. Claude caught this when it re-read the file, corrected the comment before the v2
  prompt and site file were frozen and run, and told me in its report.
- **Decision:** The catch and the fix were Claude's, applying my rule for the whole build that nothing
  is invented: no fabricated history, metrics or sources.
- **Why it mattered:** A provenance claim like that would have made the fixture inventory look like
  independent ground truth when it was derived from the evaluation clip itself. That is exactly the
  bias entry 12 states.

### 14. Person fragmentation: found by the eval, fixed with continuity tracking
- **What happened:** The first real-clip eval showed one person split into 3 entities (v1, v2) or 2
  (v2_ctx), because the VLM's clothing colour drifted (black, dark blue, brown, grey) and colour was a
  hard match key. Claude flagged this in its report as a problem the table didn't measure. It also
  found the remaining fixture false alarms: the small black box was called "package" or "equipment",
  and a fixture learned in the wide shot stopped counting once the drone zoomed in.
- **Decision:** Mine, with no prompt change. People are matched by continuity first: one person seen
  within `PERSIST_SECONDS` plus one person detected now is the same person, whatever the colour, and
  appearance only breaks ties. Fixtures learned in the patrol view stay valid in a zoom on part of it,
  and box, package and equipment go through one normalisation table. Claude added one supporting rule:
  an absence shorter than `PERSIST_SECONDS` is a missed frame, not a departure, so a one-frame miss no
  longer logs "seen again (visit #2)".
- **Result (same labels as before):** person entities 3/3/2 became 1/1/1, fixture false alarms 1/0/1
  became 0/0/0, missing-fixture false logs 5/5/1 became 5/2/0. Accuracy fields were unchanged, and the
  sim alert eval was unchanged (precision 0.933, recall 1.0).
- **Why it mattered:** "Who was here and how many times" is the core question for a security agent. A
  tracker that turns one visitor into three would make every count in the report wrong.

### 15. Reporting before and after, not just the improved numbers
- **What happened:** Before touching the code, the first eval was frozen as `eval_before_fixes`
  (table, wrong-frame lists, logs and the labels used). After the fixes, Claude noticed the right-door
  accuracy had changed, which the fixes couldn't cause, since door states come straight from the VLM.
  I had edited the labels after the snapshot: on re-checking the frames, the right door stays shut in
  every frame, so I changed frames 29 to 34 from `unknown` to `closed`. Claude left the labels alone and added a middle table: the fixed code scored on the
  original labels, so the effect of the fixes and the effect of the label edit are shown separately.
- **Decision:** Reporting before and after, and noting that the fixes were made after seeing the
  first eval on the same clip, was mine. Catching the label change and separating its effect was
  Claude's.
- **Why it mattered:** Fixes tuned on the evaluation clip inflate the numbers. Showing the before
  table, and which changes came from code and which from labels, lets a reader judge how much of the
  improvement to trust.

### 16. Silence is only evidence when the observation claims to enumerate fixtures
- **What happened:** In the Phase 3 full day, simulated patrol frames like "No activity at the garage"
  would have logged every planter and barrel as missing. Claude caught this before running the day.
  It added a `fixture_census` flag to `FrameEvent`: whether the observation claims to enumerate the
  fixtures in view. The v2 VLM output does (its prompt asks for every planter and barrel each frame).
  A one-line text description doesn't. The scene tracker only treats an unlisted fixture as missing
  when the observation claimed to list them all.
- **Decision:** Claude proposed it and I approved it. I defined it as a property of the observation
  (does it claim a complete fixture list?), not of where the frame came from, so no rule branches on
  source.
- **Why it mattered:** Without it, the mixed day would have buried the real events under dozens of
  false "fixture missing" logs, which is the same class of false alarm entry 10 fixed for objects.

### 17. Allowlist replay: a control run, and labelling every modified real frame
- **What happened:** My Phase 4 spec compared the real clip at 14:00 with the sedan allowlisted against
  02:00 without it. Claude pointed out that this changes two things at once (clock and allowlist), and
  at 14:00 nothing alerts anyway. It added a third replay, 02:00 with the allowlist on, to isolate the
  allowlist: the vehicle alert disappears and the person alert stays, because the allowlist covers
  vehicles only. Claude also verified that the vision output is byte-identical across all replays
  (same sha256 over captions, detections and scene state). It records every change to a real frame
  (re-timed to 02:00, repeated to simulate a frozen feed) in a `synthetic_note` that the dashboard
  shows as a "modified" badge.
- **Decision:** The replay design and the "nothing synthetic shown as real" rule were mine. The
  control run and the per-frame modification note were Claude's.
- **Why it mattered:** Without the control, the demo would credit the allowlist for silence that the
  daytime clock actually caused. Without the note, a daylight clip re-stamped 02:00 would read as
  real night footage.

### 18. A fake-client test can't catch a vendor API incompatibility
- **What happened:** The agent's OpenAI tool loop passed an offline test with a fake client, but the first live
  run failed on every question. GPT-5.4 mini rejects function tools combined with `reasoning_effort` in
  `/v1/chat/completions`. The fallback router answered silently, so the failure was only visible because the
  check printed each answer's mode.
- **Decision:** Mine. Use `reasoning_effort="none"` for the tool loop (quickest fix, judged on the live answers)
  rather than porting to the Responses API. Show "offline mode" in the UI whenever the router answers.
- **Why it mattered:** Mocks test my code, not the vendor's contract. A live smoke test was the only way to find
  this, and without the mode label a reviewer would have seen simpler answers with no explanation.

### 19. A summary is only as good as the state it is given
- **What happened:** After I asked for summaries built from the event log and final entity states, the first
  regenerated full-day summary claimed the light blue sedan "ended presumed inside the left garage", although it
  left at 18:30. Claude caught this reading the output. Its own input format passed bare statuses ("absent")
  while the log still held the old "presumed inside" line. It changed the input to an explicit end state per
  entity ("last seen 18:31 at main gate, exiting; earlier presumed inside left garage 14:00:26 to 18:30:00"),
  which fixed it. The real-clip summary still says the person "entered the garage", because the yard zone is
  labelled "garage". That one is reported, not yet fixed.
- **Decision:** The log-based summary was mine. Catching and fixing the input format was Claude's.
- **Why it mattered:** The summary is what a property owner reads first. A fluent sentence that gets the final
  state wrong is worse than a template.

### 20. Fixing the agent through its tools and prompt, not by tuning answers
- **What happened:** After the first live Q&A run, I approved one round of fixes aimed at the causes, not the
  wording of specific answers. Colour matching by family ("blue" finds the light blue sedan). Identical
  sightings collapsed into spans. Overview fields renamed so vehicles and people read as the objects of
  interest and fixtures as background. A `get_current_state` tool that reports each observation's age. A
  category filter for safety alerts. Prompt rules to report times exactly and to say how old an observation
  is. Claude implemented them.
- **Result on the reruns:** Q1 (objects) and Q5 (safety: now finds battery low and GPS loss via
  category="safety") went from wrong to correct. Q6 now says the door observation is 9 h 54 min old. Q3 still
  rounds the stay (269.6 min reported as 270), even with the exact-times rule.
- **Why it mattered:** Each fix targets the tool or prompt behind a failure, so it should carry over to
  questions we didn't test. Entry 21 checks that.

### 21. Held-out questions to check the fixes generalise
- **What happened:** I wrote three questions that had never been used during development, asked them live,
  and Claude reported the answers as they came back. "Did any vehicle visit more than once?" was correct
  (no). "First thing after 18:00?" was correct (drone launch 18:26, then the sedan leaving the left garage
  18:30). "What did the drone do when the feed froze?" was correct on the frozen-feed run, but on the full-day
  run, which has no freeze, the agent invented one at 21:40 by merging it with the GPS loss.
- **Decision:** Mine. Report the held-out results as they are, including the fabrication, rather than fix
  them and present only clean answers.
- **Fix, made after the held-out check found the problem:** I had Claude add a system-prompt rule: check the
  question's premise against the tools, and if the event didn't happen, say so plainly instead of answering as
  if it did. Rerun live on the full day:
  - New false-premise question "Why did the alarm go off at 15:00?" Correct: "No alarm was recorded at 15:00
    in this run", plus the two real security alerts and the fact that the drone wasn't observing the site then.
  - H2 "What did the drone do when the feed froze?" **Still not correct:** "The feed did freeze: no
    feed-freeze alert was recorded", then the 21:40 GPS loss. It now finds the missing alert but contradicts
    itself in the same sentence. The prompt rule alone did not fix it (tool loop runs with reasoning off).
  - Because the fix was made after seeing these questions, the H2 and alarm results are no longer held out.
- **Second fix: the premise check moves from the prompt into the tools.** I timeboxed it to one attempt (20
  minutes), with the fallback of deploying with H2 as a known limitation. `list_alerts` gained a `rule` filter
  that returns an explicit negative ("No FEED_FROZEN alerts in this run.", plus the alert types that did fire).
  `query_by_object` returns "No <object> events recorded in this run." The prompt now says to query the specific
  event type first. One test covers the explicit negatives. Rerun live on the full day, all three correct:
  - H2 "What did the drone do when the feed froze?" called `list_alerts(rule=FEED_FROZEN)`: "No feed freeze was
    recorded in this run, so the drone did not do anything when the feed froze."
  - "Why did the alarm go off at 15:00?": "No alarm was recorded at 15:00", plus the two real alerts.
  - New false-premise question "When did the red pickup truck arrive at the main gate?" called
    `query_by_object(vehicle, red, pickup)`: "No red pickup truck was recorded in this run."
  - The lesson: with reasoning off, a model repeats an explicit negative reliably but doesn't infer one from
    an absent row. Deterministic checks belong in the tool layer, the same principle as rules deciding alerts.
    Only the red-truck question was unseen when the fix was made; that is one question, not a test set.
- **Why it mattered:** Questions written by the person who fixed the system flatter it. Three unseen
  questions found a false-premise failure mode (the agent accepts an event the question assumes, even when
  the data doesn't support it) that none of the tuned questions exposed.

### 22. Reviewing the deployed page as a reviewer would
- **What happened:** I opened the live Space and reviewed it the way a FlytBase reviewer would, then shared a
  screenshot. The review found the fixture presentation problem. Every frame showed yellow "Green planter ·
  unattended" chips that read like alerts, and the Tracked Entities panel was mostly planters, with "ambiguous
  match" warnings, ahead of the sedan and the person. The pipeline was correct (the unattended-object rule
  never fired on fixtures); the page made it look wrong. The 34-second clip also showed "14:00–14:00".
- **Decision:** Mine. Fix presentation only, timeboxed to 20 minutes, with the pipeline, eval numbers and frozen
  VLM prompt untouched. Fixtures are tagged on the index read path and shown as grey "background" chips.
  Vehicles and people come first, fixtures sit under a collapsed "Background fixtures (N)" line, the time span
  shows seconds for sub-minute runs, and one agent-prompt line separates what was observed from what is
  presumed. Claude confirmed the eval outputs are byte-identical before and after, and 39 tests pass.
- **Why it mattered:** Reviewers judge the deployed link, not the code. A correct system that looks like it's
  raising false alarms gets scored as one that is.
