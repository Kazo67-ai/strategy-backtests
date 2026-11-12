"""One bot per journal: a second copy on the same account cancels the first one's orders."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import IO


class AlreadyRunning(RuntimeError):
    pass


def run_lock(journal_path: str) -> IO[str] | None:
    """Lock ``<journal>.lock`` for this process; close the returned handle to release it.

    Two bots on one account fight: each starts by cancelling every open order, then cancels
    the orders it didn't place, and their heartbeats take turns. The operating system frees
    the lock when the process ends, crashes included, so it never goes stale.
    """
    if journal_path == ":memory:":
        return None
    path = Path(journal_path).with_name(Path(journal_path).name + ".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")  # noqa: SIM115 - held open for the whole run
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        handle.close()
        raise AlreadyRunning(
            f"Another pmm is already running with the journal {journal_path}. Stop that one first "
            "(Ctrl+C in its window, or the STOP file): two bots on one account cancel each other's orders."
        ) from error
    return handle
