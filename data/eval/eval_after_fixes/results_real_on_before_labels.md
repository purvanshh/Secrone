Real clip, 34 sampled frames (1 fps), 34 with at least one label. Model gpt-5.4-mini-2026-03-17. Raw VLM outputs replayed through the current pipeline.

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

Caveat: prompt, site file and fixture inventory were developed on this same clip; there is no held-out set. The v2 prompt was frozen before labelling.
