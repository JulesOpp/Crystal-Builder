"""``xtal.io.atomic``: a write that fails leaves the file that was
there, on every platform the application ships to."""

import os
import sys
from types import SimpleNamespace

import pytest

from xtal.io import atomic


def _windows_fsync(fd) -> None:
    """``os.fsync`` as Windows has it: ``_commit``, which refuses a
    handle not open for writing.  A zero-byte write is refused on a
    read-only descriptor here too, so the rule holds on macOS."""
    os.write(fd, b"")


def test_the_flush_is_made_through_a_handle_windows_accepts(
        tmp_path, monkeypatch):
    """The partial file was fsynced through a read-only handle: macOS
    took it, and on Windows every save failed with EBADF."""
    monkeypatch.setattr(os, "fsync", _windows_fsync)
    target = tmp_path / "rutile.cif"
    target.write_text("old", encoding="utf-8")

    atomic.write_text(target, "new")

    assert target.read_text(encoding="utf-8") == "new"
    assert not atomic.partial_path(target).exists()


def test_a_write_that_raises_leaves_the_old_file(tmp_path):
    target = tmp_path / "rutile.cif"
    target.write_text("old", encoding="utf-8")
    try:
        with atomic.replacing(target) as partial:
            partial.write_text("half", encoding="utf-8")
            raise RuntimeError("disk full")
    except RuntimeError:
        pass
    assert target.read_text(encoding="utf-8") == "old"
    assert not atomic.partial_path(target).exists()


def _locked(monkeypatch, times, windows=True):
    """``os.replace`` refused ``times`` times as Windows refuses it
    while something else has the file open, then let through.  Returns
    the calls made and the waits between them, none of them slept."""
    real, calls, waits = os.replace, [], []

    def replace(source, target):
        calls.append(target)
        if len(calls) <= times:
            raise PermissionError(13, "Access is denied", str(source))
        real(source, target)

    monkeypatch.setattr(atomic, "WINDOWS", windows)
    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(atomic, "time",
                        SimpleNamespace(sleep=waits.append))
    return calls, waits


def test_a_file_held_for_a_moment_on_windows_is_still_saved(
        tmp_path, monkeypatch):
    """A scanner opens a new file as it appears and lets go a moment
    later; giving up at once ended an export part way through."""
    calls, waits = _locked(monkeypatch, 2)
    target = tmp_path / "rutile.cif"
    target.write_text("old", encoding="utf-8")

    atomic.write_text(target, "new")

    assert target.read_text(encoding="utf-8") == "new"
    assert not atomic.partial_path(target).exists()
    assert len(calls) == 3 and len(waits) == 2


def test_a_reopening_for_the_flush_that_is_refused_is_tried_again(
        tmp_path, monkeypatch):
    """The partial is opened once more to be flushed, and whoever
    holds it can refuse that as well as the rename."""
    _calls, waits = _locked(monkeypatch, 0)
    real, refused = atomic._flush, []

    def flush(partial):
        if not refused:
            refused.append(partial)
            raise PermissionError(13, "Access is denied", str(partial))
        real(partial)
    monkeypatch.setattr(atomic, "_flush", flush)

    atomic.write_text(tmp_path / "rutile.cif", "new")

    assert (tmp_path / "rutile.cif").read_text(encoding="utf-8") == "new"
    assert refused and len(waits) == 1


def test_a_file_held_for_good_is_an_error_that_leaves_the_old_one(
        tmp_path, monkeypatch):
    """A target that is read-only or open elsewhere never comes free:
    the save must say so soon, not wait on the window's thread."""
    calls, waits = _locked(monkeypatch, 10 ** 6)
    target = tmp_path / "rutile.cif"
    target.write_text("old", encoding="utf-8")

    with pytest.raises(PermissionError, match="Access is denied"):
        atomic.write_text(target, "new")

    assert target.read_text(encoding="utf-8") == "old"
    assert not atomic.partial_path(target).exists()
    assert len(calls) == len(waits) + 1
    assert 0 < sum(waits) <= 2


def test_a_partial_that_cannot_be_removed_does_not_hide_the_error(
        tmp_path, monkeypatch):
    """Whatever holds the partial refuses its removal too, and that
    refusal was raised in place of the reason the save failed."""
    def unlink(self, missing_ok=False):
        raise PermissionError(13, "in use", str(self))
    monkeypatch.setattr(type(tmp_path), "unlink", unlink)

    with pytest.raises(RuntimeError, match="disk full"):
        with atomic.replacing(tmp_path / "rutile.cif") as partial:
            partial.write_text("half", encoding="utf-8")
            raise RuntimeError("disk full")


@pytest.mark.parametrize("windows, error", [
    (False, PermissionError(13, "Permission denied")),
    (True, OSError(28, "No space left on device"))])
def test_only_a_refusal_on_windows_is_tried_again(
        tmp_path, monkeypatch, windows, error):
    """Elsewhere a refusal is a permission, and nothing but a refusal
    passes by waiting."""
    _calls, waits = _locked(monkeypatch, 0, windows)
    calls = []

    def replace(source, target):
        calls.append(target)
        raise error
    monkeypatch.setattr(os, "replace", replace)

    with pytest.raises(type(error)):
        atomic.write_text(tmp_path / "rutile.cif", "new")
    assert len(calls) == 1 and not waits


@pytest.mark.skipif(sys.platform != "win32",
                    reason="only Windows refuses to rename an open file")
def test_a_partial_really_open_elsewhere_is_waited_for(
        tmp_path, monkeypatch):
    """The refusal itself, not a stand-in for it: Python opens a file
    without sharing its deletion, so the rename fails until it is
    closed, which happens here at the first wait."""
    target = tmp_path / "rutile.cif"
    held, waits = [], []

    def sleep(seconds):
        waits.append(seconds)
        held[0].close()
    monkeypatch.setattr(atomic, "time", SimpleNamespace(sleep=sleep))

    with atomic.replacing(target) as partial:
        partial.write_text("new", encoding="utf-8")
        held.append(open(partial, "rb"))

    assert len(waits) == 1
    assert target.read_text(encoding="utf-8") == "new"
