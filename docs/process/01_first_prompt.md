# First prompt (2026-12-07, ~23:15) — Claude Code session

> I have given you the assignment doc I want you to build the mvp first right now and then will fix
> things later on and will give you the video tomorrow for processing on that and also tell me what
> specific format do you want it in? and also follow all these things
>
> [pasted: my own planning notes — what the assignment is really testing, the 7-part build plan
> (two input paths / telemetry fusion / entity memory / rules-decide-LLM-explains / SQLite index /
> tool-calling Q&A agent / dashboard), risks (precompute video, free-tier sleep, measure something real,
> capture process), 48-hour schedule, and report outline]

## What I did before prompting
- Read the assignment PDF and worked out that grading = deployed link + report + video (code is not read).
- Wrote the planning notes above (pasted into the prompt) before any code existed.
- Key bets decided up front: entity resolution across time is the real problem; rules decide alerts,
  the LLM only explains; the Q&A agent uses tools over an index rather than context-stuffing.
