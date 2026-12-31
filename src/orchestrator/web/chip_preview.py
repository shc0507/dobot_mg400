"""Local Chip Transfer rehearsal. All images and measurements are synthetic."""

import time
from io import BytesIO
from uuid import uuid4

from PIL import Image, ImageDraw, ImageFont

_POSITIONS = ((0.28, 0.39, -34, -275), (0.50, 0.62, 2, -293), (0.72, 0.39, 38, -275))


def _chip(number):
    x, y, tx, ty = _POSITIONS[number - 1]
    return dict(id=number, x=x, y=y, width_mm=3.4, height_mm=12.5, xy=[tx, ty])


def _draw_chip(image, x, y, angle=0, width=32):
    tile = Image.new("RGBA", (100, 240))
    draw = ImageDraw.Draw(tile)
    left, right = 50 - width // 2, 50 + width // 2
    top, bottom = 120 - round(width * 1.84), 120 + round(width * 1.84)
    draw.rounded_rectangle((left, top, right, bottom), 3, "#141C2C", "#020A1A", width=2)
    for pad in (left + 2, right - 7):
        for row in range(top + 7, bottom - 5, 17):
            draw.rectangle((pad, row, pad + 5, row + 6), "#DAC98E")
    tile = tile.rotate(angle, resample=Image.Resampling.BICUBIC)
    image.paste(tile, (x - 50, y - 120), tile)


def _frame(kind, trench, ambiguous=False):
    image = Image.new("RGB", (960, 540), "#262B30")
    draw = ImageDraw.Draw(image)
    chips = []
    if kind == "tray":
        draw.rounded_rectangle((112, 58, 848, 482), 10, "#BEBCB6", "#8D8B87", width=4)
        for x in (133, 787):
            for y in (79, 421):
                draw.rectangle((x, y, x + 40, y + 40), "#24262B")
                draw.line((x + 8, y + 20, x + 32, y + 20), "#FFFFFF", width=8)
                draw.line((x + 20, y + 8, x + 20, y + 32), "#FFFFFF", width=8)
        for number, angle in enumerate((28, -18, 9), 1):
            if number == trench:
                continue
            chip = _chip(number)
            x, y = round(960 * chip["x"]), round(540 * chip["y"])
            _draw_chip(image, x, y, angle)
            if ambiguous and number == 3:
                _draw_chip(image, x - 41, y + 6, angle)
            else:
                chips.append(chip)
    else:
        for radius, color in ((238, "#837E75"), (217, "#B1A793"), (196, "#DAD4C4")):
            draw.ellipse((480 - radius, 270 - radius, 480 + radius, 270 + radius), color)
        draw.rounded_rectangle((441, 125, 519, 415), 8, "#817E74", "#A19E92", width=5)
        if trench:
            _draw_chip(image, 480, 270, width=56)
    draw.text((15, 12), "SIMULATION", font=ImageFont.load_default(size=17), fill="white")
    stream = BytesIO()
    image.save(stream, format="JPEG", quality=91)
    return {"kind": kind, "image": stream.getvalue(), "chips": chips}


class _Cancelled(Exception):
    pass


class ChipPreview:
    """Chip 1 loads normally, 2 permits one resume, and 3 has an ambiguous match."""

    def __init__(self, *, delay=0.45, insert_rotations=0.0):
        self.delay = delay
        self.insert_rotations = insert_rotations
        self.arm = "Tray view"
        self.stage = "In"
        self.trench = self.cup = self.token = None

    def available(self):
        return True

    def manual_recovery(self):
        """Simulate an operator returning the held chip to the tray after Stop."""
        self.cup = self.token = None
        self.arm, self.stage = "Tray view", "In"
        return self._state()

    def _state(self):
        return dict(
            held=self.cup is not None,
            chip_at="cup" if self.cup else "trench" if self.trench else "tray",
            arm=self.arm,
            stage=self.stage,
        )

    def _reply(self, message, kind=None, *, code="", result=None, token=None):
        return dict(
            status="stopped" if code else "done",
            code=code,
            message=message,
            frame=_frame(kind, self.trench, code == "CHIP_CHANGED") if kind else None,
            result=result or {},
            resume_allowed=bool(token),
            auto_resume_allowed=bool(token),
            token=token,
            **self._state(),
        )

    def run(self, action, payload, emit, cancelled):
        def step(phase, message, arm, stage, **extra):
            if cancelled():
                raise _Cancelled
            self.arm, self.stage = arm, stage
            emit(dict(phase=phase, message=message, **self._state(), **extra))
            for _ in range(10 if self.delay else 0):
                if cancelled():
                    raise _Cancelled
                time.sleep(self.delay / 10)
            if cancelled():
                raise _Cancelled

        try:
            if cancelled():
                raise _Cancelled
            if action == "inspect":
                text = "Chip visible." if self.trench else "No chip visible in the crucible."
                return self._reply(text, "crucible")
            if action == "resume":
                if not (
                    self.token
                    and payload.get("token") == self.token
                    and payload.get("direction") == "in"
                    and self.cup == 2
                ):
                    return self._reply("Resume unavailable.", code="RESUME_NOT_SAFE")
                self.token = None
                return self._place(step)
            if self.cup:
                return self._reply("A chip is still on the cup.", code="PRECHECK_HELD")
            if action in ("prepare", "tray"):
                if action == "prepare":
                    step("park_to_look", "Moving to the tray view.", "Moving", "In")
                    self.arm = "Tray view"
                return self._reply("Select a chip on the tray.", "tray")
            if action in ("in", "out") and self.insert_rotations >= 0.05:
                incident = dict(
                    code="PRECHECK_INSERT",
                    message="Crucible inside the furnace.",
                    action="extract_insert",
                    solution="Move Insert to 0 rotations.",
                    snapshot={"insert_rot": self.insert_rotations},
                )
                step(
                    "extract_insert",
                    "Extracting the crucible to 0 rotations. Waiting for the stage.",
                    self.arm,
                    "Extracting",
                    incident=dict(incident, outcome="pending"),
                )
                self.insert_rotations = 0.0
                step(
                    "precheck",
                    "Crucible extracted.",
                    self.arm,
                    "Extracted",
                    incident=dict(incident, outcome="resolved", detail="Insert at 0 rotations."),
                )
            if action == "out":
                return self._unload(step)
            if action != "in":
                raise ValueError("Unknown preview action.")
            if self.trench:
                return self._reply("Crucible occupied.", "crucible", code="PRECHECK_TRENCH_FULL")
            number = payload["chip"]["id"]
            step("tray_pick", "Checking the selected chip.", "Tray view", "In")
            if number == 3:
                return self._reply(
                    "Two possible matches. Refresh and select again.",
                    "tray",
                    code="CHIP_CHANGED",
                )
            if type(number) is not int or number not in (1, 2):
                return self._reply("Selected chip missing.", "tray", code="NO_CHIP")
            self.cup = number
            step("carry_stage_out", "Carrying the chip.", "Carrying", "Moving out")
            step("trench_reference", "Checking the groove.", "Park", "Out")
            if number == 2:
                step("place", "Checking the alignment.", "Above groove", "Out")
                self.token = uuid4().hex
                return self._reply(
                    "Check alignment before resuming.", "crucible", code="SERVO", token=self.token
                )
            return self._place(step)
        except _Cancelled:
            self.arm = self.stage = "Stopped"
            self.token = None
            return self._reply("Preview stopped.", code="CANCELLED")

    def _place(self, step):
        step("place", "Placing the chip.", "Above groove", "Out")
        self.trench, self.cup = self.cup, None
        step("stage_in_home", "Checking the placement.", "Returning", "Moving in")
        self.arm, self.stage = "Tray view", "In"
        placed = {
            "gap_to_rims_mm": {"-Y": 0.68, "+Y": 0.72},
            "yaw_to_arm_x_deg": 0.0,
            "offset_from_trench_centre": [0.0, -0.02],
        }
        return self._reply("Chip visible in the crucible.", "placement", result={"placed": placed})

    def _unload(self, step):
        step("to_park_stage_out", "Moving to inspection.", "Moving", "Moving out")
        step("trench_reference", "Checking the groove.", "Park", "Out")
        if not self.trench:
            return self._reply(
                "No chip visible. No pickup attempted.", "crucible", code="NO_TRENCH_CHIP"
            )
        step("recover", "Lifting the chip.", "Above groove", "Out")
        self.cup, self.trench = self.trench, None
        step("empty_reference_stage_in", "Carrying the chip.", "Carrying", "Moving in")
        step("drop", "Returning to a free spot.", "Above tray", "In")
        place = _chip(self.cup)["xy"]
        self.cup, self.arm = None, "Tray view"
        return self._reply("Released at tray.", result={"tray_place": place})
