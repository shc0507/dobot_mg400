"""Compare each sweep image while the stage travels to the next field."""

import threading

from .scan_survey import PENDING, complete_view

POLL = 0.02


class MatchAhead:
    """One image comparison at a time beside the sweep. It sends no device command.

    A field is saved as soon as its image is captured, with the match status
    ``comparing``. The comparison then completes that saved row. A sweep never uses a
    score to choose its next field, so the result can arrive during the next move.
    """

    def __init__(self, runtime):
        self.runtime = runtime
        self.abort = threading.Event()
        self.worker = self.error = None

    def __enter__(self):
        # A restart can leave captured images without a result. Compare them first.
        try:
            for row in list(self.runtime.run["tiles"]):
                if row["match_status"] == PENDING:
                    self.submit(row["index"], {"id": row["observation_id"], **row})
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, kind, error, traceback):
        try:
            if kind is None or getattr(error, "status", None) == "paused":
                self.wait()
        finally:
            self.close()
        return False

    def _guard(self):
        if self.abort.is_set():
            raise ValueError("The search ended before this image was compared.")
        self.runtime.guard()

    def _match(self, index, observation):
        try:
            result = self.runtime.compare(observation, self._guard)
            self._guard()
            complete_view(self.runtime, index, result)
        except Exception as error:  # The scan thread raises it at its next step.
            self.error = error

    def submit(self, index, observation):
        self.wait()
        self.worker = threading.Thread(target=self._match, args=(index, observation), daemon=True)
        self.worker.start()

    def check(self):
        if self.error is not None:
            raise self.error

    def wait(self):
        """Finish the current comparison. Its own time limit bounds this wait."""
        while self.worker is not None and self.worker.is_alive():
            self.runtime.guard()
            self.worker.join(POLL)
        self.check()

    def close(self):
        self.abort.set()
        if self.worker is not None:
            self.worker.join()
