# Trench camera fixtures

Grayscale crops of trench camera (camera4) frames in the base view and of wrist camera frames at the
registration pose (330, -95, 110, -90). `fixtures.json` gives the crop origins in the full
3840x2160 frames and the crucible shift of the search bands. The tests paste each crop into a black
full-size frame.

| File | Content |
| --- | --- |
| `ref_empty.jpg` | Reference with an empty trench |
| `held.jpg` | Held chip over the trench at the hover height (reference: `ref_empty.jpg`) |
| `landed.jpg` | Chip in the trench after a release |
| `ref_chip.jpg` | Reference with a chip in the trench |
| `cup.jpg` | Cup over the trench chip (reference: `ref_chip.jpg`) |
| `lift.jpg` | Trench after the chip was lifted (reference: `ref_chip.jpg`) |
| `wrist_0.jpg` to `wrist_7.jpg` | Ambient wrist frames for the trench registration |

`expected.json` holds the values that the earlier bench measurement code gave on the same full-size
frames. `wrist.json` is the wrist camera model that the registration values were made with.
