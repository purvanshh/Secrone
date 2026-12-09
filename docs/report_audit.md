# Audit of docs/report.md

Audited 2026-12-09 against the repo, `docs/evidence/`, PROCESS.md and this Claude Code session. Section numbers refer
to docs/report.md. "Session" means the Claude Code session that built Phases 1 to 6; it does not cover the MVP session
of 2026-12-07 or the separate Claude planning chat.

## 1. Every number and factual claim, with its source

| # | Section | Claim | Source | Status |
|---|---|---|---|---|
| 1 | Header | Live app at https://purvanshh-secrone.hf.space | Session (push and live checks) | Marked [VERIFY] in report; developer to confirm |
| 2 | 1 | One real clip, 34 frames, 1 per second | docs/evidence/clip_probe.txt, data/eval/labels.csv (34 rows) | OK |
| 3 | 1 | App labels every frame "Real video" or "Simulated" | app/static/app.js (SOURCE_LABEL, srcbadge) | OK |
| 4 | 1 | Car presence 34/34 and car location 34/34, v2 prompt | data/eval/results_real.md table 3 | OK (true for v2 and v2_ctx) |
| 5 | 1 | Left door 29/34 (v2) and 31/34 (v2_ctx) | data/eval/results_real.md table 3 | OK |
| 6 | 1 | 1 vehicle and 1 person entity after fixes | data/eval/results_real.md tables 2 and 3 | OK; see list 4 |
| 7 | 1 | Precision 0.933, recall 1.0, 14 TP, 1 FP, 0 FN | docs/evidence/sim_eval.json | OK; 0.933 is rounded to 3 decimals by drone_agent/evaluate.py (14/15) |
| 8 | 1 | Real-clip car linked to simulated 18:30 exit, 269.6 min | docs/evidence/scenario_outputs.md (full_day, V3 stays) | OK; see list 4 |
| 9 | 1 | False-premise questions: 3 of 3 (2 used to develop the fix, 1 unseen) | docs/evidence/qa_transcript.md Run D; PROCESS.md #21 | OK after edit |
| 10 | 2 | 13 rules with thresholds in config | drone_agent/rules.py (RULES list has 13 entries), drone_agent/config.py | OK |
| 11 | 2 | Recommendation prompt restricted to a capability list | drone_agent/explain.py (CAPABILITIES, SYSTEM) | OK; see list 3 |
| 12 | 2 | Car location 34/34 | data/eval/results_real.md | OK |
| 13 | 2 | Live Q&A answer reporting a 9 h 54 min old observation | docs/evidence/qa_transcript.md Run B Q6 | OK (one answer) |
| 14 | 3 | Loitering at 3 minutes; after-hours 22:00 to 06:00 | drone_agent/config.py (LOITER_MINUTES, AFTER_HOURS_START/END) | OK |
| 15 | 3 | Both perception paths produce the same FrameEvent | drone_agent/schema.py, drone_agent/video.py, drone_agent/scenarios.py | OK |
| 16 | 3 | People matched by continuity first | drone_agent/entities.py (_person_continuity) | OK |
| 17 | 3 | Vehicle vanishing at a garage doorway presumed inside from last-seen time | drone_agent/entities.py (observe_absence) | OK |
| 18 | 3 | Fixtures from a per-site inventory plus first patrol frames; persistence 3 s | drone_agent/scene.py, drone_agent/sites/garage_yard.json, drone_agent/config.py (PERSIST_SECONDS) | OK; the unattended rule also requires action "unattended" (rules.py) |
| 19 | 3 | Absence inferred only for zones in view | drone_agent/entities.py, drone_agent/config.py (CAMERA_VIEWS) | OK; views are configured by hand, see list 3 |
| 20 | 3 | Identical consecutive frame hashes mean a frozen feed | drone_agent/pipeline.py (_feed_state) | OK; see list 3 |
| 21 | 3 | Zero model calls at boot | app/main.py, drone_agent/build.py (cache_only); docs/evidence/scenario_outputs.md ("0" live calls); session Docker test | OK locally; the deployed Space's boot log was not inspected |
| 22 | 3 | Capped at 40 live calls per day | drone_agent/config.py (MAX_LIVE_LLM_CALLS_PER_DAY) | Wording inaccurate: one agent question counts as 1 although it makes 2 or 3 model calls (agent.py count_call); see list 3 |
| 23 | 3 | Index tables: frames, detections, entities, alerts, logs, frames_fts | drone_agent/index.py (SCHEMA) | OK (runs table not listed) |
| 24 | 3 | The agent has 8 tools including get_current_state | drone_agent/agent.py (OPENAI_TOOLS has 8) | OK for the OpenAI path; the Anthropic path has 7 (no get_current_state) |
| 25 | 4 | 3840x2160, 34.117417 s, 23.976 fps | docs/evidence/clip_probe.txt (r_frame_rate 24000/1001) | OK; 24000/1001 = 23.976... (truncated) |
| 26 | 4 | Static top-down shot, then a zoom onto the left doorway | PROCESS.md #2, #3 | OK |
| 27 | 4 | Source: Pexels, [CLIP URL], [CREATOR], licence [VERIFY] | Developer | Placeholders; "Pexels" came from the developer's Step 1 brief, not from a file |
| 28 | 4 | Captions frozen per prompt version | data/eval/runs/*/raw_vlm.json, meta.json | OK |
| 29 | 4 | Clock time 14:00 assigned; capture time unknown | drone_agent/replays.py docstring | OK |
| 30 | 4 | All telemetry simulated | drone_agent/telemetry.py; docs/evidence/run_descriptions.md | OK |
| 31 | 4 | 24-hour day: 49 simulated + 34 real frames | docs/evidence/run_descriptions.md | OK |
| 32 | 4 | 02:00 replays and frozen feed are modified real frames, marked "modified" | drone_agent/replays.py (synthetic_note), app/static/app.js | OK |
| 33 | 4 | Six scripted scenarios with expected alerts | drone_agent/scenarios.py; docs/evidence/sim_eval.json (6 per_scenario) | OK |
| 34 | 4 | Fixture inventory from the developer's list plus viewing frames; no physical survey | drone_agent/sites/garage_yard.json (_comment); PROCESS.md #13 | OK |
| 35 | 4 | Allowlist matches body type and colour; cannot read plates | drone_agent/rules.py (is_known_vehicle), garage_yard.json | OK |
| 36 | 4 | MVP built 2026-12-07 in an earlier session not covered by PROCESS.md | docs/process/01_first_prompt.md; PROCESS.md scope note | OK |
| 37 | 5 | Model gpt-5.4-mini-2026-03-17; ID read from the API; snapshot pinned | drone_agent/config.py; PROCESS.md #7 | OK |
| 38 | 5 | Planned on Anthropic, switched to OpenAI for budget | PROCESS.md #7; session | OK |
| 39 | 5 | Strict JSON schema with enums; make/model dropped below 0.8 | drone_agent/video.py; drone_agent/config.py (MAKE_MODEL_MIN_CONFIDENCE) | OK |
| 40 | 5 | No comparison against CLIP, BLIP, YOLO or other vision models | Session (none run) | OK |
| 41 | 5 | Postgres mapping not tested | drone_agent/index.py docstring | OK |
| 42 | 5 | Model rejects function tools with reasoning on Chat Completions; Responses API not tried | PROCESS.md #18; session error text | OK |
| 43 | 6 | All 34 frames hand-labelled; prompt frozen before labelling; no prefill | data/eval/LABELS.md; PROCESS.md #8, #12; tests/test_prompt_frozen.py | OK |
| 44 | 6 | Accuracy table (all cells) | data/eval/results_real.md tables 1 to 3 | OK |
| 45 | 6 | Right door 30/34 to 32/34 caused by the label change | data/eval/results_real.md tables 2 and 3 | OK |
| 46 | 6 | Both v2 runs see each left-door change 1 to 2 frames late (frames 12, 13, 15) | data/eval/eval_after_fixes/wrong_frames.txt | Incomplete: v2 (no context) also misses frames 23 and 26 |
| 47 | 6 | Right-door misses are frames 33 and 34 "because the door is out of frame" | data/eval/eval_after_fixes/wrong_frames.txt; frames f_00033.jpg, f_00034.jpg | Frame numbers OK; the reason is wrong, see section 3 of this audit |
| 48 | 6 | 39 behaviour tests, named examples | docs/evidence/pytest_output.txt | OK |
| 49 | 6 | 3 unseen questions, 2 correct, 1 fabricated | docs/evidence/qa_transcript.md Run B (H1, H2, H3) | OK |
| 50 | 7 | Real-clip log lines (excerpt) | docs/evidence/scenario_outputs.md (video) | OK, marked as excerpt |
| 51 | 7 | AI summary sentence | docs/evidence/scenario_outputs.md; data/llm_cache.json | OK |
| 52 | 7 | 18:30 log text "same vehicle last seen 14:00:26 ... 4 h 29 min", stay 269.6 min | docs/evidence/scenario_outputs.md; tests/test_real_and_day.py | OK |
| 53 | 7 | LOITERING and GPS_LOSS recommendations (verbatim) | docs/evidence/scenario_outputs.md | OK |
| 54 | 7 | Replays: identical vision output by hash; 14:00 none, 02:00 two alerts, control keeps person alert | docs/evidence/scenario_outputs.md | OK |
| 55 | 7 | Frozen-feed alert texts | docs/evidence/scenario_outputs.md | OK |
| 56 | 7 | Three Q&A answers (verbatim) | docs/evidence/qa_transcript.md Run B Q5, Run A Q8, Run D H5 | OK; the 3 pm answer is from Run A (before the later fixes) |
| 57 | 8 | All seven rows | PROCESS.md #2, #9, #10, #14, #18, #19, #21, #22 | OK; see list 2 on "flagged" |
| 58 | 9 | 1 VLM call per frame | drone_agent/video.py | OK |
| 59 | 9 | 72,930 / 34 = 2,145 and 97,886 / 34 = 2,879 input tokens per frame | data/eval/runs/v1/meta.json, v2/meta.json | OK (exact divisions) |
| 60 | 9 | v2 output 18,321 tokens | data/eval/runs/v2/meta.json | OK |
| 61 | 9 | v2_ctx: 33 new calls, 97,552 in, 16,920 out | docs/evidence/run_v2ctx.log | OK |
| 62 | 9 | First precompute: 34 calls, 10,840 in, 2,492 out | docs/evidence/precompute.out | OK (it covered 12 runs) |
| 63 | 9 | Q&A: 2 or 3 model calls, 2,211 to 5,373 input tokens per question | docs/evidence/qa_transcript.md Run A | OK |
| 64 | 9 | 86,400 × 2,879 = 248,745,600 | arithmetic on #59 | OK, labelled as arithmetic |
| 65 | 9 | Context mode runs sequentially | drone_agent/video.py (describe_all) | OK; no timing recorded ([VERIFY] left) |
| 66 | 10 | PROCESS.md records 22 moments | PROCESS.md (### 1 to ### 22) | OK |
| 67 | 10 | Separate Claude planning chat; three decisions reached there | Developer's instruction | Not verifiable from the repo or this session; see list 6 |
| 68 | 12 | Agent rounds 269.6 min to 270 | docs/evidence/qa_transcript.md Run B Q3 | OK |

## 2. Claims that would be hard to defend in an interview

1. **"I reasoned that a detector gives boxes but not the colour, action and door state..." (Section 5).** This
   reasoning is in the `drone_agent/video.py` docstring, written in the MVP session. It is not in
   `docs/process/01_first_prompt.md` or PROCESS.md. Rephrase as a design rationale, or confirm it was your reasoning.
2. **"the two right-door misses are frames 33 and 34, where the model answers 'unknown' because the door is out of
   frame" (Section 6).** In both frames a narrow strip of the right roll-up door is visible at the right edge (checked on
   `f_00033.jpg` and `f_00034.jpg`). The model said "unknown", and you labelled "closed". The door is partly visible,
   not out of frame. See section 3 below.
3. **"Both v2 runs see each left-door change 1 to 2 frames late (frames 12, 13 and 15)" (Section 6).** True for those
   frames, but v2 without context also gets frames 23 and 26 wrong (single-frame flickers). That's where v2 + context
   gains its 2 frames. An interviewer comparing to the table would notice.
4. **"capped at 40 live calls per day" (Section 3).** The counter adds 1 per agent question and 1 per live
   recommendation or summary. One question makes 2 or 3 model calls. "40 counted requests (one per question)" is
   accurate; "40 live calls" is not.
5. **Precision 0.933 / recall 1.0 (Section 1 headline).** The six scenarios and their expected alerts were written
   alongside the rules in the MVP session, by the same process that built the rules. It's a regression check,
   not an independent measurement. The report says "scripted scenarios with expected alerts written in advance",
   but the headline table presents it without that context.
6. **"Every planter and barrel flagged 'unattended'" (Section 8).** The smoke test showed the VLM *labelling* fixtures
   with action "unattended". The alerts were my inference from reading the old rule, not alerts observed in a run.
   "Labelled 'unattended' by the VLM, which the old rule would have alerted on" is accurate.
7. **"Zero model calls at boot" (Section 3).** Verified locally (Docker, including uid 1000) and by the cache-only
   build. The deployed Space's own boot log was never checked in this session.
8. **"the app labels every frame 'Real video' or 'Simulated'" (Section 1).** True for the timeline. Q&A answers and
   summaries don't carry per-frame labels. The 02:00 replays and the frozen feed carry a "modified" badge as well.

## 3. Overstatements of what the system does

1. **"recommendation limited to actions this system supports" (R1, Section 2).** The limit is a prompt instruction
   plus a check of the 24 cached outputs. Live outputs (custom feeds) aren't guaranteed. Also, several listed
   actions are not system capabilities but human ones: dispatching a guard, contacting the owner, and commanding
   the drone (the app has no drone-control integration). "Recommendations restricted to actions an operator can take
   with this system's outputs" is accurate.
2. **"The agent knows what it did not see" (R3) and "Knowing what it can see" (Section 3).** Which zones are in view is
   configured by hand per zone (`CAMERA_VIEWS`, with nominal zoom values), and the camera-move time on the real clip
   was measured by hand. The system doesn't perceive its own field of view.
3. **Frozen-feed detection (Sections 2, 3, 7).** It detects byte-identical consecutive frames. It was tested only on a
   simulated repeat of one JPEG. A real link freeze that re-encodes the same image, or a near-static scene with noise,
   would behave differently. Not tested.
4. **"tracks vehicles and people across the whole feed" (Section 1).** Attribute-based. Look-alike vehicles merge (the
   one simulated false positive), and people are tracked by continuity only within 3 s. The limitation is stated in
   Section 12 but not next to the claim.
5. **"It takes in telemetry" (Section 1).** All telemetry is simulated. Section 1's next paragraph says so, but the first
   sentence on its own reads as live telemetry.
6. No claim of plate reading, face recognition, other cameras or drone control was found in the report. Plates are
   explicitly disclaimed in Sections 4 and 12.

## Additional checks requested

### A. Em dashes
Searched `docs/report.md`, `docs/report.html`, `README.md` and `PROCESS.md` for the em dash character (U+2014): **0 hits in each file.**
(En dashes "–" appear in verbatim quotes of model output, such as "14:00:31–14:00:33"; they aren't em dashes.)

### B. Agent tool count
- `drone_agent/agent.py`, OpenAI path (`OPENAI_TOOLS`, the default provider): **8 tools**: get_overview,
  get_current_state, query_by_time, query_by_object, get_entity_history, list_entities, list_alerts, search_frames.
- Anthropic path (`_llm_tools`, behind `LLM_PROVIDER=anthropic`): 7 tools (no get_current_state).
- `README.md` architecture text said "LLM + 7 tools". **Corrected to 8.** No other tool count in the README.
- `docs/report.md`: "The agent has 8 tools" (Section 3). Matches the default path. The diagram also says "8 tools".

### C. Right-door labels, frames 29 to 34
- **Definition** (`data/eval/LABELS.md`): "Use `unknown` when the door is out of frame (for example, the right door
  during the zoom on the left doorway)."
- **Labels** (`data/eval/labels.csv`): frames 29 to 34 right_door_state = `closed` (changed from `unknown` after the first
  eval, on re-checking the frames).
- **What the frames show:** in frames 32, 33 and 34 a strip of the grey right roll-up door is visible at the right edge.
  It's narrow in 33 and narrower still in 34, but present and closed.
- **What the definition implies:** the rule is "out of frame → unknown". Since the door is partly in frame, `closed`
  is defensible for 33 and 34. But the example given in the definition ("the right door during the zoom on the left
  doorway") points the other way, so the written definition and its example conflict for these frames.
- **Consistency:** the labels follow the rule but not the example. The **report text is inconsistent with both the
  frames and the labels**. It says the model answers "unknown" because the door is out of frame, when the door is
  partly visible. An accurate wording would be: "frames 33 and 34, where only a thin strip of the right door is
  visible and the model answers 'unknown'." Also consider fixing the example in LABELS.md so it matches your
  decision. **No labels changed.**

### D. Headline or summary claims whose evidence is narrower than the wording
1. "False-premise questions 3 of 3": 2 of the 3 were used to develop the fix (now stated in the headline after the edit).
2. "1 vehicle and 1 person entity after fixes": the fixes were designed on this clip after seeing the first eval;
   one clip with one person.
3. "Car presence / car location 34/34": one clip, prompt and site file developed on it; the location label includes
   presumption, which the pipeline was built to produce for exactly this clip.
4. "Precision 0.933 / recall 1.0": 15 expected alerts across 6 scenarios authored with the rules; the full simulated
   day is not part of this eval.
5. "Real-clip car linked to a simulated exit at 18:30": a single constructed case. The 18:30 frame was written to
   match the real car's attributes ("Light blue sedan ... left garage").
6. R3 "old observations are reported with their age": verified by one live answer (Run B Q6).
7. "zero model calls at boot": verified locally, not on the deployed Space's log.
8. "capped at 40 live calls per day": counts questions, not model calls.
9. "a frozen feed raises a safety alert": exact-duplicate frames only, one simulated case.
10. Section 6 "Questions the agent had not seen ... Two were correct": H2b (the same question on the frozen-feed run) was
    also mostly correct but said "froze at 14:00:28", the alert time, not the start (14:00:25). It isn't counted
    either way in the report.

### E. First-person claims about your reasoning or actions not supported by PROCESS.md or the session
1. "I reasoned that a detector gives boxes but not the colour, action and door state..." (Section 5): see list 2, item 1.
2. "Separately, I used a Claude chat for planning and for reviewing each of the agent's reports ... Several decisions
   ... were reached in that discussion" (Section 10): stated by you in your Step 2 instructions; not visible in the repo
   or this session. Fine to keep as your statement, but it can't be evidenced from files.
3. "these are the ones I would point to" (Section 10): the selection of moments was drafted by me (the agent), from the
   candidate list you gave in your PROCESS.md brief. Review it as yours.
4. "Value to a property owner" (Section 2): written by me as spec content; it isn't attributed to your reasoning, but you
   should confirm it matches your view.
5. All other first-person actions (labelling, freezing the prompt, re-checking frames 29 to 34, switching providers,
   timeboxing, reviewing the deployed page) are supported by your messages in this session and by PROCESS.md.

### F. Section 10 moments: where each originated, as far as this session shows
| # | Moment | Origin visible in this session |
|---|---|---|
| 1 | Six-phase plan with mandatory stops | Your Claude Code prompt (the phased brief at the start of this session). Whether it was drafted in the planning chat is not visible. |
| 2 | Clip errors caught before any model call | Your prompt asked for the length, resolution and first/last-frame check; the three errors were found by me (agent) during that check. |
| 7 | Model ID verified; snapshot pinned | "Verify the exact model ID" was your Claude Code prompt; choosing the dated snapshot was my proposal, which you accepted. |
| 10 | Fixture alarms solved in code; no rule may branch on source | The finding was mine (smoke-test review). "Solve with a deterministic baseline" was in your prompt. The video-only scoping was my proposal; its rejection and the time-based/inventory replacement were in your next prompt, and you told me that decision came from the planning chat. |
| 12 | Prompt frozen before labelling | Your Claude Code prompt. |
| 13 | False provenance note caught | Me (agent), unprompted. |
| 15 | Before and after; label edit separated | Reporting before and after was your prompt. Noticing the label change and adding the middle table was mine. |
| 21 | Premise check moved into the tools | After the prompt-only fix failed, **I proposed** the tool-level check in my report; your next prompt approved it with a timebox. You told me it was reached in the planning chat; the session shows the proposal first appearing in my report. |
| (16) | fixture_census framing (named in Section 10 text) | I proposed the flag; your next prompt approved it and supplied the framing "whether the observation claims to enumerate fixtures". You told me this came from the planning chat. |

## PDF
`docs/report.pdf` is printed from `docs/report.html` (A4, Brave headless via Puppeteer). The page count is given in the
session report.
