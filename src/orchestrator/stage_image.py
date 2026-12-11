"""Stage motion as seen in the microscope image, for each calibrated objective.

A scale is a 2 x 2 matrix. Row 0 is the image shift of the sample for +1 rotation of stage X
(the Top motor), row 1 for +1 rotation of stage Y (the Bottom motor). Each row holds the
shift along the image x (right) and y (down) axes, in image widths, so the matrix does not
depend on the stream resolution. The image height in widths follows the frame aspect.

The 5x scale comes from 90 pairs of saved sample-search frames (2592 x 1944, no crop or
binning) with small encoder moves between them: 0.965 um per pixel, axes within 2 degrees
of the image axes. Objectives without a measured scale get no grid. A scale is measured
with 2 small stage moves (X, then Y) and image matching of the frames before and after.
"""

from __future__ import annotations

# The objective names of the microscope service (objective_id 0 to 3).
OBJECTIVE_NAMES = {0: "5x", 1: "10x", 2: "20x", 3: "50x"}

# The ball screw lead of both stage plates.
STAGE_MM_PER_ROTATION = 5.0

# objective id -> ((x along image x, x along image y), (y along image x, y along image y))
IMAGE_SCALES = {
    0: ((1.998425, -0.051739), (-0.060229, -1.991930)),
}


def image_scale(objective_id):
    """The scale of 1 objective as nested lists, or None when it has no measured scale."""
    scale = IMAGE_SCALES.get(objective_id) if type(objective_id) is int else None
    return [list(row) for row in scale] if scale else None
