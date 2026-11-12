"""Keep the computer from sleeping while the bot trades.

A sleeping laptop stops sending Polymarket's heartbeat, so its orders are cancelled
within ~10 s (safe) and it earns nothing until it wakes. Best effort and harmless:
Windows asks the system to stay awake, macOS runs `caffeinate` for this process,
anything else (servers, Linux desktops) is left alone.
"""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import sys
from collections.abc import Iterator

log = logging.getLogger(__name__)
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


@contextlib.contextmanager
def keep_awake(enabled: bool = True) -> Iterator[str]:
    """Yields how the computer is kept awake ("windows", "caffeinate" or "off")."""
    if not enabled:
        yield "off"
        return
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)  # type: ignore[attr-defined]
        try:
            yield "windows"
        finally:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)  # type: ignore[attr-defined]
        return
    if sys.platform == "darwin":
        try:
            proc = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
        except OSError as error:
            log.warning("could not keep the Mac awake (%s): set it not to sleep while the bot runs", error)
            yield "off"
            return
        try:
            yield "caffeinate"
        finally:
            proc.terminate()
        return
    yield "off"
