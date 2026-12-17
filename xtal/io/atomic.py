"""Writing a file so that a failure leaves the one that was there.

Every writer used to open its target for writing and fill it, which
truncates first: a project whose CIF part raised was left a 22-byte
empty zip, and a crash, a kill or a full disk half way through left
half a file -- in each case over the user's last good copy, which Save
writes over silently by design.  So the bytes go to a sibling first,
are flushed to the disk, and only then take the target's name, which
``os.replace`` does in one step on both platforms.  The sibling is in
the same folder because a rename across file systems is a copy.

On Windows a file that something else has open may be refused its new
name, and new files are opened by others as they appear: a virus
scanner, the search index, a file browser watching the folder.  They
let go in moments, so that refusal is waited out, briefly, before it
is an error (:data:`WAITS`).
"""

from __future__ import annotations

import os
import sys
import time
from contextlib import contextmanager, suppress
from pathlib import Path

WINDOWS = sys.platform == "win32"

#: Seconds between tries at a file Windows refuses, a second and a half
#: in all: a save runs on the window's thread, and a target that is
#: read-only or open in another program never comes free.
WAITS = (0.05, 0.1, 0.2, 0.4, 0.75)


def partial_path(path) -> Path:
    """Where ``path`` is written before it is renamed into place.

    ``.partial`` goes before the extension rather than after it, so a
    writer that puts its own suffix on whatever it is handed -- the
    project writer does -- still writes exactly here.
    """
    path = Path(path)
    return path.with_name(f"{path.stem}.partial{path.suffix}")


def _flush(partial: Path) -> None:
    # Opened for writing, though nothing is written: on Windows
    # fsync is _commit, which refuses a read-only handle with
    # EBADF -- every save there failed while macOS took it.
    with open(partial, "r+b") as written:
        os.fsync(written.fileno())


def _patiently(step, *args) -> None:
    """``step(*args)``, tried again on Windows while it is refused.

    Only a ``PermissionError``, and only there: elsewhere a refusal is
    a permission, and nothing else passes by waiting.
    """
    for wait in WAITS if WINDOWS else ():
        try:
            return step(*args)
        except PermissionError:
            time.sleep(wait)
    return step(*args)


@contextmanager
def replacing(path):
    """Yield the path to write instead of ``path``; on a clean exit it
    replaces ``path``, and on an exception it is removed and ``path``
    is untouched."""
    path = Path(path)
    partial = partial_path(path)
    try:
        yield partial
        _patiently(_flush, partial)
        _patiently(os.replace, partial, path)
    except BaseException:
        # What refused the rename may refuse this too, and the error
        # worth raising is the first: a partial left behind is written
        # over by the next save.
        with suppress(OSError):
            partial.unlink(missing_ok=True)
        raise


def write_text(path, text: str, encoding: str = "utf-8") -> Path:
    """``Path.write_text``, through :func:`replacing`."""
    path = Path(path)
    with replacing(path) as partial:
        partial.write_text(text, encoding=encoding)
    return path


__all__ = ["partial_path", "replacing", "write_text"]
