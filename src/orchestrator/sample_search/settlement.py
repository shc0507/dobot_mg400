"""Read-only encoder settlement evidence for raw image acquisition."""

import copy
import time

from orchestrator.transfer_motion import AXES, coordinates, finite, fresh, idle, motors

from .acquisition import stage_binding
from .stage_checks import reached

STABLE_SECONDS = 0.5
SETTLE_TIMEOUT = 10.0
MIN_SAMPLES = 3
POLL_SECONDS = 0.05
# Both age fields are rounded to milliseconds at more than one service layer.
RECEIPT_MARGIN = 0.003


def _reports(stage):
    axes = motors(stage)
    if (
        set(axes) != set(AXES)
        or stage.get("locked")
        or stage.get("fault")
        or not all(fresh(stage, axis) for axis in axes.values())
    ):
        raise ValueError("Stage settlement needs fresh, healthy encoder readings on all axes.")
    seq, sampled_at = stage.get("seq"), stage.get("sampled_at")
    if type(seq) is not int or seq < 0 or not finite(sampled_at):
        raise ValueError("The stage has no report sequence or sample time for settlement.")
    receipts, counts, tolerances = {}, {}, {}
    for name, axis in axes.items():
        ages = [axis.get(key) for key in ("telemetry_age_ms", "limit_telemetry_age_ms")]
        if not all(finite(age) and age >= 0 for age in ages):
            raise ValueError("The stage has no encoder report ages for settlement.")
        tolerance = axis.get("tolerance")
        if not finite(tolerance) or tolerance <= 0:
            raise ValueError("The stage has no valid encoder tolerance for settlement.")
        # Counted position comes from LIM; status and encoder health come from TEL.
        receipts[name] = tuple(sampled_at - age / 1000 for age in ages)
        counts[name] = round(axis["position_rotations"] * 4096)
        tolerances[name] = max(round(tolerance * 4096), 1)
    return axes, seq, receipts, counts, tolerances


def settle_stage(read, check, *, progress=None, clock=None, sleep=None):
    """Wait for distinct idle reports within each native encoder tolerance."""
    clock, sleep = clock or time.monotonic, sleep or time.sleep
    started = clock()
    binding = insert = previous_seq = previous_receipts = None
    first = last = None
    samples = 0
    low, high = {}, {}
    reason = "Waiting for fresh encoder reports."
    while True:
        check()
        now = clock()
        if now - started >= SETTLE_TIMEOUT:
            raise ValueError(
                f"Stage settlement timed out after {SETTLE_TIMEOUT:g} s. {reason} "
                "Release the stage jog controls and check encoder feedback before capturing again."
            )
        stage = copy.deepcopy(read())
        current_binding = stage_binding(stage)
        axes, seq, receipts, counts, tolerances = _reports(stage)
        if binding is None:
            binding, insert = current_binding, coordinates(stage)["insert"]
        elif binding != current_binding:
            raise ValueError(
                "The stage identity, reference, or Stop revision changed during settlement."
            )
        if not reached(axes["insert"], insert):
            raise ValueError("Insert moved during settlement. Keep Insert fixed and capture again.")
        advanced = previous_seq is None or (
            seq > previous_seq
            and all(
                new > old + RECEIPT_MARGIN
                for name in AXES
                for new, old in zip(receipts[name], previous_receipts[name], strict=True)
            )
        )
        moving = stage.get("busy") or not all(idle(axis) for axis in axes.values())
        if moving:
            first = last = None
            samples = 0
            reason = "Waiting for stage motion or deceleration to finish."
        elif advanced:
            if first is None or any(
                max(high[name], counts[name]) - min(low[name], counts[name]) > tolerances[name]
                for name in AXES
            ):
                first = (now, stage, receipts)
                samples = 0
                low, high = dict(counts), dict(counts)
            for name in AXES:
                low[name] = min(low[name], counts[name])
                high[name] = max(high[name], counts[name])
            samples += 1
            last = (now, stage, receipts)
            reason = "Waiting for encoder positions to remain within their native tolerances."
        else:
            reason = "Waiting for distinct fresh encoder reports; repeated reports do not count."
        if advanced:
            previous_seq, previous_receipts = seq, receipts
        duration = (
            min(
                last[0] - first[0],
                min(
                    new - old
                    for name in AXES
                    for new, old in zip(last[2][name], first[2][name], strict=True)
                ),
            )
            if first is not None and last is not None
            else 0.0
        )
        report = {
            "status": "settled"
            if samples >= MIN_SAMPLES and duration >= STABLE_SECONDS
            else "waiting",
            "method": "encoder_stable_window",
            "samples": samples,
            "minimum_samples": MIN_SAMPLES,
            "stable_seconds": duration,
            "required_stable_seconds": STABLE_SECONDS,
            "elapsed_seconds": now - started,
            "timeout_seconds": SETTLE_TIMEOUT,
            "first_seq": first[1]["seq"] if first else None,
            "last_seq": last[1]["seq"] if last else None,
            "first_sampled_at": first[1]["sampled_at"] if first else None,
            "last_sampled_at": last[1]["sampled_at"] if last else None,
            "sample_clock": "stage_monotonic",
            "tolerance_counts": {AXES[name]: value for name, value in tolerances.items()},
            "range_counts": {AXES[name]: high[name] - low[name] for name in AXES}
            if samples
            else {},
        }
        if progress is not None:
            progress(
                {
                    "phase": "waiting" if moving else "settling",
                    "message": reason,
                    "settlement": report,
                }
            )
        check()
        if report["status"] == "settled":
            return stage, report
        sleep(min(POLL_SECONDS, max(0.0, SETTLE_TIMEOUT - (clock() - started))))
