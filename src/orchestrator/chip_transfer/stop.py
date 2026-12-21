"""Stop reasons and exit codes shared by the bench entrypoints."""

# Exit codes, as labctl and the other scripts/bench entrypoints use them.
EXIT_OK = 0
EXIT_REFUSED = 1  # a precheck failed before any device change
EXIT_USAGE = 2
EXIT_STOPPED = 3  # stopped during the work; the safe state was read back
EXIT_UNSAFE = 4  # stopped, and the safe state is not verified: a person must look


class Stop(Exception):
    """End the run with no further move.

    code: a short upper-case reason. resume: True when the arm waits at a pose that the
    ``resume`` command can continue from. refused: True when nothing on the bench changed.
    """

    def __init__(self, code, message, *, resume=False, refused=False):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.resume, self.refused = code, message, resume, refused


def refuse(code, message):
    """A precheck failure: nothing was sent to a device."""
    return Stop(code, message, refused=True)
