"""Shared SIGALRM watchdog and monotonic deadline helpers for Lucid Lab hooks.

Kept Python 3.6-parseable and stdlib-only so `gate_run.py` and `antigravity.py`
can import it before their Python 3.12 re-exec check.
"""

import math
import os
import signal
import time

DEFAULT_LIMITS = {
    "prompt": 8,
    "tool": 8,
    "post": 17,
    "stop": 27,
    "start": 8,
    "end": 8,
}
WATCHDOG_DEADLINE = None


class Overrun(BaseException):  # not Exception: best-effort handlers must not swallow it
    """The hook used its time; main reports it through error_output so the host sees a reply, not a timeout."""


def limit(event_name, limits=None, default=15):
    """Watchdog seconds for this hook. The test runner sets LUCID_LAB_TEST_HOOK_SCALE (a number of at
    least 1) so a loaded test machine does not trip the limit; a real host session never sets it."""
    table = DEFAULT_LIMITS if limits is None else limits
    try:
        scale = max(1.0, float(os.environ.get("LUCID_LAB_TEST_HOOK_SCALE", "1")))
    except ValueError:
        scale = 1.0
    base = table[event_name] if limits is None else table.get(event_name, default)
    return int(math.ceil(base * scale))


def arm_watchdog(event_name, limits=None):
    """Raise Overrun in the main thread shortly before the host would kill the hook.

    Returns the monotonic deadline float (`time.monotonic() + seconds`), or None if not armed.
    """
    global WATCHDOG_DEADLINE
    table = DEFAULT_LIMITS if limits is None else limits
    if not hasattr(signal, "SIGALRM") or event_name not in table:
        WATCHDOG_DEADLINE = None
        return None

    seconds = limit(event_name, limits=table)
    WATCHDOG_DEADLINE = time.monotonic() + seconds

    def expire(signum, frame):
        raise Overrun("the {} hook ran past {} s and was stopped".format(event_name, seconds))

    signal.signal(signal.SIGALRM, expire)
    signal.alarm(seconds)
    return WATCHDOG_DEADLINE


def disarm_watchdog():
    """Cancel any active SIGALRM watchdog and clear its deadline."""
    global WATCHDOG_DEADLINE
    WATCHDOG_DEADLINE = None
    try:
        if hasattr(signal, "SIGALRM"):
            return signal.alarm(0)
    except Exception:
        pass
    return 0


def remaining_seconds():
    """Whole seconds remaining before the armed watchdog expires, or 0 if unarmed."""
    if WATCHDOG_DEADLINE is None:
        return 0
    return max(1, int(math.ceil(WATCHDOG_DEADLINE - time.monotonic())))


def remaining(deadline, cap, *, reserve=0.5, floor=0.5):
    """Remaining budget in seconds clamped to [floor, cap], or `cap` when `deadline is None`."""
    if deadline is None:
        return cap
    left = float(deadline) - time.monotonic() - float(reserve)
    return min(float(cap), max(float(floor), left))


def expired(deadline, reserve=0.5):
    """True when `deadline` has at most `reserve` seconds remaining; False when `deadline is None`."""
    if deadline is None:
        return False
    return (float(deadline) - time.monotonic()) <= float(reserve)
