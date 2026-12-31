"""Focus for labctl search: go to the known height of a lens, then scan a short range.

The native autofocus searches the full saved range at each lens. The focus height changes by
almost the same amount at each change between 2 lenses. This module moves by the difference that
an earlier search measured, and scores a few pictures around that height. When they show no clear
peak, or when no difference is known, the native autofocus runs from the starting height.

Every move stays inside the native search range of the lens, measured from the starting height.
"""

import json
import os
import statistics
import tempfile
import urllib.parse
from pathlib import Path

LENSES = ("5x", "20x", "50x")
# Pulses to search on each side of the known height, and pulses between 2 pictures. The step is
# less than half of the distance in which the sharpness falls to half of its peak.
SCANS = {"5x": (750, 250), "20x": (300, 60), "50x": (250, 50)}
# The scan goes down. The return passes the peak by this distance and also ends downward.
BACKLASH = 200
SETTLE_S = 0.2
PICTURES = 3
# Both ends of the scan must be below this part of the peak, and the sharpness after the return
# must reach the other part.
CLEAR, REPRODUCED = 0.85, 0.9
PICTURE_PATH = "api/camera/microscope/frame.jpg"
STATE_DIR = "MG400_AGENT_STATE_DIR"


class Heights:
    """The measured focus differences: pulses from each lens to the next higher lens."""

    def __init__(self, path=None):
        folder = os.environ.get(STATE_DIR) or Path.home() / ".local/state/labctl"
        self.path = Path(path) if path else Path(folder) / "focus-heights.json"

    def read(self):
        """Return {higher lens: pulses}. A missing or damaged file has no differences."""
        try:
            values = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(values, dict):
            return {}
        return {lens: values[lens] for lens in LENSES[1:] if type(values.get(lens)) is int}

    def difference(self, start, end):
        """Return the pulses from the focus of 1 lens to the focus of another, or None."""
        if start not in LENSES or end not in LENSES:
            return None
        low, high = sorted((LENSES.index(start), LENSES.index(end)))
        values = self.read()
        steps = [values.get(lens) for lens in LENSES[low + 1 : high + 1]]
        if None in steps:
            return None
        return sum(steps) if end == LENSES[high] else -sum(steps)

    def save(self, start, end, pulses):
        """Keep the newest difference between 2 neighboring lenses."""
        if start not in LENSES or LENSES.index(start) + 1 != LENSES.index(end):
            return
        values = {**self.read(), end: pulses}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".focus-", dir=self.path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(values, output)
            os.replace(temporary, self.path)
        finally:
            Path(temporary).unlink(missing_ok=True)


def peak(samples):
    """Return the position of a clear sharpness peak in evenly spaced samples, or None.

    A peak needs lower scores on both sides. A curve that still rises at an end has its peak
    outside the scan.
    """
    scores = [score for _, score in samples]
    best = max(range(len(scores)), key=scores.__getitem__)
    if best in (0, len(scores) - 1) or max(scores[0], scores[-1]) > CLEAR * scores[best]:
        return None
    before, top, after = scores[best - 1 : best + 2]
    spacing = samples[best + 1][0] - samples[best][0]
    # The top of the parabola through the best sample and its 2 neighbors.
    return round(samples[best][0] + spacing * 0.5 * (before - after) / (before - 2 * top + after))


def sharpness(picture):
    """Score 1 JPEG picture as the native autofocus does. A damaged picture has no score."""
    import cv2
    import numpy as np

    from microscope.autofocus import focus_score

    image = cv2.imdecode(np.frombuffer(picture, np.uint8), cv2.IMREAD_COLOR)
    return None if image is None else focus_score(image)


class Focus:
    """Focus the selected lens. `send(action, params)` runs 1 microscope command or raises."""

    def __init__(self, agent, send, heights):
        self.agent, self.send, self.heights = agent, send, heights
        self.position = 0

    def run(self, lens, start, limit):
        """Return the facts of 1 focus. `start` is the lens that the current height suits.

        `limit` is the native half-range of the lens in pulses, or None when it is unknown.
        """
        self.position, samples = 0, []
        expected = self.heights.difference(start, lens)
        if expected is not None and limit and abs(expected) < limit:
            score = self._scan(lens, expected, limit, samples)
            if score is not None:
                return {
                    "focused_by": "known_height",
                    "expected_pulses": expected,
                    "pulses": self.position,
                    "score": round(score, 2),
                    "samples": samples,
                }
            self._go(0)
        result = self.send("autofocus", {"mode": "local"})
        found = (result.get("state") or {}).get("last_result") or {}
        pulses = found.get("focus_position_pulses")
        self.position = pulses if type(pulses) is int else None
        report = {"focused_by": "autofocus", "pulses": self.position}
        if score := (found.get("measurement") or {}).get("score"):
            report["score"] = round(score, 2)
        if samples:
            report.update(known_height="no clear peak", expected_pulses=expected, samples=samples)
        return report

    def _go(self, target):
        if target != self.position:
            self.send("focus_move", {"steps": target - self.position})
            self.position = target

    def _scan(self, lens, expected, limit, samples):
        """Scan down past the peak, then return to it. Return its score, or None."""
        reach, step = SCANS[lens]
        top, bottom = min(expected + reach, limit), max(expected - reach, -limit)
        for position in range(top, bottom - 1, -step):
            self._go(position)
            score = self._score()
            if score is None:
                return None
            samples.append([position, round(score, 2)])
            best = max(samples, key=lambda item: item[1])
            if len(samples) - samples.index(best) > 2 and score <= CLEAR * best[1]:
                break
        target = peak(samples) if len(samples) > 2 else None
        if target is None:
            return None
        self._go(min(target + BACKLASH, limit))
        self._go(target)
        score = self._score()
        return score if score is not None and score >= REPRODUCED * best[1] else None

    def _score(self):
        """Return the median score of pictures taken after the last move, or None."""
        self.agent.sleep(SETTLE_S)
        url = urllib.parse.urljoin(self.agent.urls["microscope"], PICTURE_PATH)
        # The newest picture only marks the start. Each later picture has a higher number.
        number, _ = self.agent.http.picture(url)
        scores = []
        while number is not None and len(scores) < PICTURES:
            number, data = self.agent.http.picture(f"{url}?after_id={number}")
            score = sharpness(data) if data else None
            if score is None:
                return None
            scores.append(score)
        return statistics.median(scores) if scores else None
