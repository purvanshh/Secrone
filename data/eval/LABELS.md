# Hand labels for the real clip

`labels.csv` has one row per sampled frame (1 fps, `data/video/frames/f_000NN.jpg`, frame N is at
t = N-1 s). Only `frame`, `t_sec` and `image` are filled in; they identify the frame. Every label
column is empty and must be filled by hand from the video, never from model output.

| column | allowed values |
|---|---|
| car_present | yes, no |
| car_location | yard, entering_garage, inside_garage, unknown |
| person_present | yes, no |
| left_door_state | closed, partially_open, open, unknown |
| right_door_state | closed, partially_open, open, unknown |
| fixture_change | none, or a short note (e.g. "planter moved", "black box gone") |
| notes | free text |

Use `unknown` when the door is out of frame (for example, the right door during the zoom on the
left doorway). `car_present` is whether the car is visible in that frame; `car_location` is where
the car actually is, which you know from watching the clip even when it is out of view. That
difference is what scores object permanence.
