"""
xtal.chemdraft
==============
Where ChemDraft is, which version it is, and handing it a file.

Two sends go to it from File, and they are not equally possible:
ChemDraft 1.2.4 opens ``.chemdraft``, ``.cdxml`` and ``.cdx`` and
nothing else, so the view as CDXML (:mod:`xtal.io.cdxml`) is the one
it reads today.  The ChemDraft CIF (:mod:`xtal.io.exchange`) is
written for the release that will read it, and **gated on a
version** -- :data:`READS_CIF` -- rather than left out: an entry
greyed with the reason says what is coming and what to install, where
a missing one says nothing.  The constant is ``None`` until ChemDraft
names that release, and ``None`` means no installed version is
enough.

No Qt: the window presents :func:`gate`'s sentence; the lookup, the
version and the launch are here, so a script or the agent can send
too.
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

#: ChemDraft's bundle identifier (``tauri.conf.json``).
BUNDLE_ID = "org.chemdraft.desktop"

#: The preference that names where ChemDraft is, when it is not where
#: an ordinary install puts it.
SETTING = "tools/chemdraft"

#: The first ChemDraft release that opens Crystal Builder's CIF.
#: ``None`` until it is named.
READS_CIF: str | None = None

#: What each send writes, and the gate it waits on (the name of the
#: constant above, read when asked so a test can set it).
KINDS = {"cdxml": None, "cif": "READS_CIF"}


@dataclass(frozen=True)
class ChemDraft:
    """An installed ChemDraft: the ``.app`` or the ``.exe``."""

    path: Path
    #: As the bundle or the version resource writes it; ``""`` when
    #: neither says.
    version: str = ""


def known_places(system: str | None = None) -> list[Path]:
    """Where an ordinary install puts it, in the order to look.

    Tauri's installers: the ``.app`` dragged to an Applications
    folder; per user under ``%LOCALAPPDATA%\\ChemDraft``, which is
    ChemDraft's own default, or NSIS's ``%LOCALAPPDATA%\\Programs``;
    per machine under Program Files.  Where ChemDraft's installer has
    registered itself (:func:`registered_place`), that comes first.
    """
    system = system or sys.platform
    if system == "darwin":
        return [Path("/Applications/ChemDraft.app"),
                Path.home() / "Applications" / "ChemDraft.app"]
    if system.startswith("win"):
        places = [p for p in (registered_place(),) if p is not None]
        for variable, below in (("LOCALAPPDATA", ()),
                                ("LOCALAPPDATA", ("Programs",)),
                                ("PROGRAMFILES", ())):
            root = os.environ.get(variable)
            if root:
                places.append(Path(root, *below, "ChemDraft",
                                   "ChemDraft.exe"))
        return places
    return [Path("/usr/bin/chemdraft"), Path("/usr/local/bin/chemdraft")]


#: Where Windows keeps the path an installer registers for an
#: executable, so any program can start it by name.
APP_PATHS = (r"Software\Microsoft\Windows\CurrentVersion"
             r"\App Paths\ChemDraft.exe")


def registered_place() -> Path | None:
    """The ``ChemDraft.exe`` ChemDraft's installer registered under
    App Paths, per user first, or ``None``: off Windows, or before an
    installer that registers itself."""
    try:
        import winreg
    except ImportError:
        return None
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, APP_PATHS) as key:
                value, _kind = winreg.QueryValueEx(key, "")
        except OSError:
            continue
        if value:
            return Path(os.path.expandvars(str(value).strip('"')))
    return None


def find_chemdraft(hint=None, system: str | None = None) \
        -> ChemDraft | None:
    """The ChemDraft to send to, or ``None``.

    A path named in Preferences first -- the ``.app`` or anything
    inside it, since a file chooser lands on the binary as often as
    the bundle -- then :func:`known_places`.
    """
    candidates = []
    if hint:
        candidates.append(_bundle_of(Path(str(hint)).expanduser()))
    candidates += known_places(system)
    for candidate in candidates:
        if candidate.exists():
            return ChemDraft(candidate, read_version(candidate))
    return None


def _bundle_of(path: Path) -> Path:
    for parent in (path, *path.parents):
        if parent.suffix == ".app":
            return parent
    return path


def read_version(path) -> str:
    """The version an installed ChemDraft says it is, or ``""``.

    ``CFBundleShortVersionString`` of a bundle's ``Info.plist``;
    the version resource of an ``.exe``.  Anything unreadable is no
    version rather than an error: the entry is then greyed saying it
    could not tell, which is true.
    """
    path = Path(path)
    plist = path / "Contents" / "Info.plist"
    if plist.is_file():
        try:
            with open(plist, "rb") as handle:
                info = plistlib.load(handle)
        except (OSError, plistlib.InvalidFileException, ValueError):
            return ""
        return str(info.get("CFBundleShortVersionString")
                   or info.get("CFBundleVersion") or "")
    if path.suffix.lower() == ".exe" and sys.platform.startswith("win"):
        return _exe_version(path)                   # pragma: no cover
    return _built_version(path)


def _built_version(path: Path) -> str:
    """A ChemDraft built from source -- ``src-tauri/target/debug/
    chemdraft``, no bundle -- is the version of the ``tauri.conf.json``
    it was built from, two folders up."""
    for parent in path.parents[:3]:
        conf = parent / "tauri.conf.json"
        if conf.is_file():
            try:
                conf = json.loads(conf.read_text(encoding="utf-8"))
                return str(conf.get("version") or "")
            except (OSError, ValueError):
                return ""
    return ""


def _exe_version(path: Path) -> str:
    """The fixed file version of a Windows executable, ``1.2.4``, or
    ``""`` when Windows cannot say.

    Asked on every refresh of the menus' greying, so a missing or
    malformed version resource, or a ``version.dll`` that is not
    there, is no version -- the entries greyed with that said --
    rather than an exception out of a menu.
    """
    try:
        return _read_exe_version(path)
    except (OSError, AttributeError, ValueError, TypeError):
        return ""


def _read_exe_version(path: Path) -> str:           # pragma: no cover
    import ctypes
    from ctypes import wintypes

    version = ctypes.windll.version
    size = version.GetFileVersionInfoSizeW(str(path), None)
    if not size:
        return ""
    data = ctypes.create_string_buffer(size)
    if not version.GetFileVersionInfoW(str(path), 0, size, data):
        return ""
    pointer, length = ctypes.c_void_p(), wintypes.UINT()
    if not version.VerQueryValueW(data, "\\", ctypes.byref(pointer),
                                  ctypes.byref(length)):
        return ""
    if length.value < ctypes.sizeof(wintypes.DWORD * 13):
        return ""
    words = ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD * 13))
    ms, ls = words.contents[2], words.contents[3]
    return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}"


def parse_version(text) -> tuple[int, ...]:
    """``"1.2.4"`` as ``(1, 2, 4)``; a suffix (``-beta``) is dropped
    and a missing number is ``()``, older than any release."""
    found = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(text or ""))
    if not found:
        return ()
    return tuple(int(part) for part in found.group(1).split("."))


def needed(kind: str) -> str | None:
    """The release ``kind`` waits on, ``None`` while unnamed, or
    ``""`` for a send any ChemDraft opens."""
    constant = KINDS[kind]
    if constant is None:
        return ""
    return globals()[constant]


def gate(kind: str, found: ChemDraft | None) -> str:
    """Why ``kind`` cannot be sent to ``found`` now, or ``""``."""
    if found is None:
        return ("ChemDraft was not found -- install it, or name it "
                "in Preferences > Engines")
    release = needed(kind)
    if release is None:
        return f"ChemDraft does not read .{kind} yet"
    if release and parse_version(found.version) \
            < parse_version(release):
        have = found.version or "a version it does not state"
        return (f"ChemDraft reads .{kind} from {release}; this one is "
                f"{have}")
    return ""


def launch(app: ChemDraft, file, system: str | None = None) -> None:
    """Open ``file`` with that ChemDraft, and do not wait for it.

    ``open -a`` with a bundle on macOS, so a running ChemDraft takes
    the file rather than a second copy starting; the executable with
    the file as its argument elsewhere, and for a build from source,
    which has no bundle -- ChemDraft hands a second launch's argument
    to the window already running.
    """
    system = system or sys.platform
    file = str(Path(file).resolve())
    if system == "darwin" and app.path.suffix == ".app":
        subprocess.Popen(["open", "-a", str(app.path), file])
    elif system.startswith("win"):                  # pragma: no cover
        os.startfile(str(app.path), arguments=f'"{file}"')
    else:
        subprocess.Popen([str(app.path), file],
                         start_new_session=True)

