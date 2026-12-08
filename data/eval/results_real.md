# Real-clip evaluation: before and after pipeline fixes

Real clip `data/video/input.mp4`, 34 frames sampled at 1 fps, all hand-labelled (`data/eval/labels.csv`).
Model gpt-5.4-mini-2026-03-17. Runs: v1 = prompt v1; v2 = prompt v2 (frozen before labelling) without
previous-frame context; v2_ctx = prompt v2 with previous-frame context. Every run is a replay of frozen
VLM outputs through the pipeline, with no new VLM calls. Accuracy is over labelled frames; percentages
are truncated, never rounded up. Every UNATTENDED_OBJECT alert counts as a false alarm (the clip has
no real unattended object).

**The pipeline fixes below were made AFTER seeing the first evaluation**, on the same clip, so the
after-fix numbers are not an independent test. The prompt was not changed. There is no held-out set:
prompt, site file and fixture inventory were all developed on this clip.

## 1. Before fixes (frozen: `data/eval/eval_before_fixes/`)
Labels as they were at the time (right door frames 29 to 34 labelled `unknown`).

| metric | v1 (prompt v1, prev_context=False) | v2 (prompt v2, prev_context=False) | v2_ctx (prompt v2, prev_context=True) |
|---|---|---|---|
| car_present accuracy | 33/34 (97.0%) | 34/34 (100.0%) | 34/34 (100.0%) |
| car_location accuracy | n/a (not in this run's schema) | 34/34 (100.0%) | 34/34 (100.0%) |
| person_present accuracy | 33/34 (97.0%) | 33/34 (97.0%) | 34/34 (100.0%) |
| left_door_state accuracy | n/a (not in this run's schema) | 29/34 (85.2%) | 31/34 (91.1%) |
| right_door_state accuracy | n/a (not in this run's schema) | 30/34 (88.2%) | 30/34 (88.2%) |
| vehicle entities created | 1 (correct: 1) | 1 (correct: 1) | 1 (correct: 1) |
| person entities created | 3 (correct: 1) | 3 (correct: 1) | 2 (correct: 1) |
| fixture false alarms (UNATTENDED_OBJECT) | 1 | 0 | 1 |
| missing-fixture false logs | 5 | 5 | 1 |
| missing-fixture logs near a labelled change | 0 | 0 | 0 |
| UNATTENDED_OBJECT on a labelled change frame | 0 | 0 | 0 |

## 2. After fixes, same labels as table 1 (isolates the effect of the fixes)
Fixes: (a) people are tracked by continuity first (one person seen within PERSIST_SECONDS + one person
now = same person, whatever the colour; appearance only breaks ties), and an absence shorter than
PERSIST_SECONDS is not a departure; (b) fixtures learned in the patrol view stay valid when the drone
zooms into part of it, and box / package / equipment map to one fixture family.

| metric | v1 (prompt v1, prev_context=False) | v2 (prompt v2, prev_context=False) | v2_ctx (prompt v2, prev_context=True) |
|---|---|---|---|
| car_present accuracy | 33/34 (97.0%) | 34/34 (100.0%) | 34/34 (100.0%) |
| car_location accuracy | n/a (not in this run's schema) | 34/34 (100.0%) | 34/34 (100.0%) |
| person_present accuracy | 33/34 (97.0%) | 33/34 (97.0%) | 34/34 (100.0%) |
| left_door_state accuracy | n/a (not in this run's schema) | 29/34 (85.2%) | 31/34 (91.1%) |
| right_door_state accuracy | n/a (not in this run's schema) | 30/34 (88.2%) | 30/34 (88.2%) |
| vehicle entities created | 1 (correct: 1) | 1 (correct: 1) | 1 (correct: 1) |
| person entities created | 1 (correct: 1) | 1 (correct: 1) | 1 (correct: 1) |
| fixture false alarms (UNATTENDED_OBJECT) | 0 | 0 | 0 |
| missing-fixture false logs | 5 | 2 | 0 |
| missing-fixture logs near a labelled change | 0 | 0 | 0 |
| UNATTENDED_OBJECT on a labelled change frame | 0 | 0 | 0 |

## 3. After fixes, current labels (frozen: `data/eval/eval_after_fixes/`)
Differs from table 2 only by a label edit the developer made after table 1, on re-checking the frames:
the right door stays shut in every frame, so right door frames 29 to 34 changed from `unknown` to `closed`. Pipeline code is identical to table 2.

| metric | v1 (prompt v1, prev_context=False) | v2 (prompt v2, prev_context=False) | v2_ctx (prompt v2, prev_context=True) |
|---|---|---|---|
| car_present accuracy | 33/34 (97.0%) | 34/34 (100.0%) | 34/34 (100.0%) |
| car_location accuracy | n/a (not in this run's schema) | 34/34 (100.0%) | 34/34 (100.0%) |
| person_present accuracy | 33/34 (97.0%) | 33/34 (97.0%) | 34/34 (100.0%) |
| left_door_state accuracy | n/a (not in this run's schema) | 29/34 (85.2%) | 31/34 (91.1%) |
| right_door_state accuracy | n/a (not in this run's schema) | 32/34 (94.1%) | 32/34 (94.1%) |
| vehicle entities created | 1 (correct: 1) | 1 (correct: 1) | 1 (correct: 1) |
| person entities created | 1 (correct: 1) | 1 (correct: 1) | 1 (correct: 1) |
| fixture false alarms (UNATTENDED_OBJECT) | 0 | 0 | 0 |
| missing-fixture false logs | 5 | 2 | 0 |
| missing-fixture logs near a labelled change | 0 | 0 | 0 |
| UNATTENDED_OBJECT on a labelled change frame | 0 | 0 | 0 |
