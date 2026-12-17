"""
xtalapp.settings
================
Persistent application preferences, on top of QSettings.

Kept to one small class so nothing else in the app has to know the
setting keys, and so tests can point it at a scratch organisation
instead of the user's real preferences.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import QRect, QSettings
from PySide6.QtGui import QGuiApplication

from xtalapp.viewport.view_settings import DEFAULT_STYLE

ORGANISATION = "CrystalBuilder"
APPLICATION = "CrystalBuilder"
MAX_RECENT = 10

#: Points the preferences at a directory of the caller's own, as an
#: INI file, instead of at the platform's own preferences system.  For
#: the test suite, and for the same reason ``XTAL_LOG_DIR`` exists.
SETTINGS_DIR_ENV = "XTAL_SETTINGS_DIR"

# How much of the screen a fresh window takes, and the size beyond
# which taking more of it stops helping.  A fixed pixel size is a guess
# about somebody else's monitor: 1280x820 is taller than a 1280x800
# laptop screen before a single dock has asked for room.
DEFAULT_FRACTION = 0.85
MAX_DEFAULT_SIZE = (1600, 1000)

#: Points the default workspace somewhere other than the home folder.
#: For the test suite, and for the same reason
#: :data:`SETTINGS_DIR_ENV` exists -- the application now *makes* this
#: folder on a first run rather than only suggesting it, so a suite
#: that let it answer with the real one would put a workspace in the
#: developer's home directory on every run.
WORKSPACE_ROOT_ENV = "XTAL_WORKSPACE_ROOT"


def built_in_workspace_root() -> Path:
    """Where a workspace goes when Preferences has not said.

    A function and not the constant it used to be, because the
    environment gets a say and a constant reads the environment once,
    at import, which is before a test has set anything.
    """
    return Path(os.environ.get(WORKSPACE_ROOT_ENV)
                or Path.home() / "Crystal Builder")


def _as_bool(value) -> bool:
    """QSettings hands booleans back as the strings it wrote them as on
    some platforms, and ``bool("false")`` is True."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return bool(value)


def screen_area(window=None) -> QRect | None:
    """The usable rectangle of the screen ``window`` is on.

    Falls back to the primary screen, and to ``None`` where there is no
    screen at all -- an offscreen test platform, or a headless CI box.
    """
    screen = None
    if window is not None:
        handle = window.windowHandle()
        if handle is not None:
            screen = handle.screen()
        if screen is None:
            screen = QGuiApplication.screenAt(window.pos())
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    return None if screen is None else screen.availableGeometry()


def default_size(window=None) -> tuple[int, int]:
    """A starting size that fits the screen it will open on."""
    area = screen_area(window)
    if area is None or area.isEmpty():
        return MAX_DEFAULT_SIZE
    return (min(MAX_DEFAULT_SIZE[0], int(area.width() * DEFAULT_FRACTION)),
            min(MAX_DEFAULT_SIZE[1], int(area.height() * DEFAULT_FRACTION)))


def fit_to_screen(window) -> None:
    """Bring a window back onto the display, shrinking it if it must.

    This matters most for a *restored* geometry.  A layout saved on an
    external monitor comes back off-screen on the laptop, and because
    it is saved again on quit there is no way out of it short of
    deleting the preferences by hand.  Clamping on the way in is the
    only place that can be fixed.
    """
    area = screen_area(window)
    if area is None or area.isEmpty():
        return
    frame = window.frameGeometry()
    inner = window.geometry()
    # The frame includes the title bar; setGeometry does not.  Keep the
    # difference so clamping the frame does not walk the window down
    # the screen by one title bar every time it runs.
    margins = (inner.left() - frame.left(), inner.top() - frame.top(),
               frame.right() - inner.right(),
               frame.bottom() - inner.bottom())
    if area.contains(frame):
        return
    frame.setSize(frame.size().boundedTo(area.size()))
    if frame.right() > area.right():
        frame.moveRight(area.right())
    if frame.bottom() > area.bottom():
        frame.moveBottom(area.bottom())
    if frame.left() < area.left():
        frame.moveLeft(area.left())
    if frame.top() < area.top():
        frame.moveTop(area.top())
    window.setGeometry(frame.adjusted(margins[0], margins[1],
                                      -margins[2], -margins[3]))


def open_settings(organisation=ORGANISATION,
                  application=APPLICATION) -> QSettings:
    """The store this application's preferences live in.

    The platform's own -- a plist on macOS, the registry on Windows --
    unless :data:`SETTINGS_DIR_ENV` names a directory, in which case
    an INI file inside it.

    **The format has to be passed in explicitly** and that is the
    whole reason this function exists.  ``QSettings.setDefaultFormat``
    is the documented way to ask for INI, and on macOS the
    organisation/application constructors ignore it: they hand back a
    ``NativeFormat`` object talking to CFPreferences whatever the
    default says.  So a test suite that set the default and believed
    it was redirected went on writing a permanent plist per window
    into the developer's ~/Library/Preferences -- 374 of them, on the
    machine this was found on, after the redirection was written
    specifically to stop that.
    """
    directory = os.environ.get(SETTINGS_DIR_ENV, "").strip()
    if not directory:
        return QSettings(organisation, application)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope,
                      directory)
    return QSettings(QSettings.IniFormat, QSettings.UserScope,
                     organisation, application)


#: The layout of the keys below.  1.x reads it before migrating.
SETTINGS_VERSION = 1


class AppSettings:
    """Window layout, recent files, and view defaults."""

    def __init__(self, organisation=ORGANISATION,
                 application=APPLICATION):
        self._q = open_settings(organisation, application)
        # Written so that a later version can tell which layout of
        # keys it is reading and migrate it, rather than guess.
        if self._q.value("settings/version") is None:
            self._q.setValue("settings/version", SETTINGS_VERSION)

    # -- recent files --------------------------------------------------

    def recent_files(self) -> list[str]:
        stored = self._q.value("recent_files", [])
        if isinstance(stored, str):
            stored = [stored]
        return [p for p in (stored or []) if Path(p).exists()]

    def add_recent_file(self, path) -> None:
        path = str(Path(path).resolve())
        files = [p for p in self.recent_files() if p != path]
        files.insert(0, path)
        self._q.setValue("recent_files", files[:MAX_RECENT])

    def clear_recent_files(self) -> None:
        self._q.setValue("recent_files", [])

    # -- directories ---------------------------------------------------

    @property
    def last_directory(self) -> str:
        return str(self._q.value("last_directory", str(Path.home())))

    @last_directory.setter
    def last_directory(self, value) -> None:
        self._q.setValue("last_directory", str(value))

    @property
    def refine_export_directory(self) -> str:
        """Where the refinement workbench's Export... last wrote, ``""``
        before it has: a fit is exported to the same place each time,
        not wherever a structure was last opened from."""
        return str(self._q.value("refine/export_directory", ""))

    @refine_export_directory.setter
    def refine_export_directory(self, value) -> None:
        self._q.setValue("refine/export_directory", str(value))

    # -- the MOF builder's own folders ---------------------------------
    #
    # PORMAKE's database is a folder of ``.cgd`` nets and a folder of
    # ``.xyz`` building blocks, so "a user's own building block" is a
    # file they drop in a folder rather than a change to this
    # application.  These two are remembered exactly as the last
    # directory is, and for the same reason: a folder found once
    # should not have to be found again next session.

    @property
    def mof_topology_dir(self) -> str:
        return str(self._q.value("mof/topology_dir", "") or "")

    @mof_topology_dir.setter
    def mof_topology_dir(self, value) -> None:
        self._set_or_clear("mof/topology_dir", value)

    @property
    def mof_bb_dir(self) -> str:
        return str(self._q.value("mof/bb_dir", "") or "")

    @mof_bb_dir.setter
    def mof_bb_dir(self, value) -> None:
        self._set_or_clear("mof/bb_dir", value)

    # -- external tools -------------------------------------------------
    #
    # Where somebody else's program is.  One pair of accessors keyed by
    # the setting's own name rather than a property each, because the
    # name is already written down where it is needed: ``Program`` has
    # carried a ``setting`` field since the module machinery was built
    # (``tools/zeopp``, ``tools/dftb``), and a plugin's program can
    # name one this class has never heard of.

    def path_setting(self, key: str) -> str:
        """A stored path, or ``""``."""
        return str(self._q.value(key, "") or "")

    def set_path_setting(self, key: str, value) -> None:
        self._set_or_clear(key, value)

    def _set_or_clear(self, key: str, value) -> None:
        """Store a setting, or forget it when it is emptied.

        An empty string stored is not the same as nothing stored: the
        first would have to be told apart from a default every time it
        is read.
        """
        if str(value or "").strip():
            self._q.setValue(key, str(value))
        else:
            self._q.remove(key)

    # -- workspaces ----------------------------------------------------
    #
    # The workspace is remembered and reopened exactly as the last
    # directory is.  What is *not* done is guessing one: a scratch
    # folder cleaned on exit will one day throw away a six-hour run,
    # and a folder chosen under ~/Library/Application Support is one
    # nobody can find in Finder.  So the application asks once and
    # remembers the answer.

    @property
    def last_workspace(self) -> str:
        return str(self._q.value("workspace/last", "") or "")

    @last_workspace.setter
    def last_workspace(self, value) -> None:
        if value:
            self._q.setValue("workspace/last", str(value))
        else:
            self._q.remove("workspace/last")

    def recent_workspaces(self) -> list[str]:
        stored = self._q.value("workspace/recent", [])
        if isinstance(stored, str):
            stored = [stored]
        return [p for p in (stored or []) if Path(p).is_dir()]

    def add_recent_workspace(self, path) -> None:
        path = str(Path(path).resolve())
        paths = [p for p in self.recent_workspaces() if p != path]
        paths.insert(0, path)
        self._q.setValue("workspace/recent", paths[:MAX_RECENT])

    # -- saving ---------------------------------------------------------

    @property
    def confirm_overwrite(self) -> bool:
        """Ask before Save File writes over the file it is saving.

        Off.  The point of Save File is that it does not stop to ask
        anything, and a confirmation on every ``Ctrl+S`` is one nobody
        reads by the third time -- it trains the reflex it was added
        to interrupt.  On for anybody who wants the pause, and even
        then only for a file that already exists: a first save is
        creating something and has nothing to confirm.
        """
        return _as_bool(self._q.value("save/confirm_overwrite", False))

    @confirm_overwrite.setter
    def confirm_overwrite(self, value) -> None:
        self._q.setValue("save/confirm_overwrite", bool(value))

    @property
    def explained_conversion(self) -> bool:
        """Whether the first-save conversion has been explained.

        Every other program somebody has pressed Ctrl+S in updated
        the file they opened; this one leaves the CIF where it is and
        writes the project beside it.  The design is right and the
        status line said only ``saved MOF-5.xtalproj`` -- so the first
        conversion says what happened, until it is told not to.
        """
        return _as_bool(self._q.value("save/explained_conversion",
                                      False))

    @explained_conversion.setter
    def explained_conversion(self, value) -> None:
        self._q.setValue("save/explained_conversion", bool(value))

    @property
    def autosave_interval(self) -> int:
        """Seconds between autosaves of the modified tabs; 0 is off.

        Two minutes: a structure is often twenty minutes of fiddly
        hand editing, and a project write is milliseconds.
        """
        try:
            return max(0, int(self._q.value("autosave/interval", 120)))
        except (TypeError, ValueError):
            return 120

    @autosave_interval.setter
    def autosave_interval(self, value) -> None:
        self._q.setValue("autosave/interval", max(0, int(value)))

    @property
    def size_profile(self) -> str:
        """How big a structure may get before it is asked about or
        refused: one of :data:`xtal.core.limits.PROFILES`.  Anything
        else stored reads as Standard."""
        from xtal.core import limits
        return limits.profile_of(str(self._q.value(
            "limits/profile", limits.STANDARD)))

    @size_profile.setter
    def size_profile(self, value) -> None:
        from xtal.core import limits
        self._q.setValue("limits/profile", limits.profile_of(value))

    @property
    def default_workspace_root(self) -> Path:
        """What the New Workspace dialog suggests.

        Under the home folder, because a workspace is the user's own
        directory of runs and belongs somewhere they can find it.
        Settable from Preferences for the person who keeps their work
        on another disk, and stored rather than guessed so that answer
        survives the session it was given in.
        """
        stored = str(self._q.value("workspace/root", "") or "")
        return (Path(stored) if stored
                else built_in_workspace_root())

    @default_workspace_root.setter
    def default_workspace_root(self, value) -> None:
        # Emptied means "back to the built-in one", which is why this
        # forgets the key rather than storing the path it would have
        # answered with -- a stored copy of the default would not
        # follow a home folder that moved.
        self._set_or_clear("workspace/root", value)

    # -- window state --------------------------------------------------

    def save_window(self, window) -> None:
        self._q.setValue("geometry", window.saveGeometry())
        self._q.setValue("window_state", window.saveState())

    def restore_window(self, window) -> None:
        """Put back the saved layout, then make sure it is on screen."""
        geometry = self._q.value("geometry")
        state = self._q.value("window_state")
        if geometry:
            window.restoreGeometry(geometry)
        if state:
            window.restoreState(state)
        fit_to_screen(window)

    def clear_window(self) -> None:
        """Forget the saved layout, for ``Window > Reset layout``.

        Without this a layout that went wrong once is permanent: the
        bad state is what gets saved on quit, and restored on start.
        """
        self._q.remove("geometry")
        self._q.remove("window_state")

    # -- how often a running calculation redraws ------------------------

    @property
    def preview_interval(self) -> int:
        """Milliseconds between redraws while a calculation runs.

        0 draws every step, -1 draws none of them.
        """
        try:
            return int(self._q.value("preview_interval", 50))
        except (TypeError, ValueError):
            return 50

    @preview_interval.setter
    def preview_interval(self, value) -> None:
        self._q.setValue("preview_interval", int(value))

    # -- bonding -------------------------------------------------------

    @property
    def bonds_follow_geometry(self) -> bool:
        """Re-perceive the bonds after every edit that moves an atom.

        Off, which is the behaviour that was asked for: bonds appearing
        and disappearing under a hand that is dragging one atom, or
        under a relaxation, is what ``Structure > Recalculate bonds``
        exists to be the deliberate alternative to.  It is a preference
        rather than a rule because the opposite is what someone
        building a molecule by hand wants -- drag two atoms together
        and see the bond form.

        It follows *committed* edits only.  A preview -- the geometry a
        running optimisation is drawing -- is not an edit, and
        re-perceiving two hundred times a run would cost more than the
        run.
        """
        return _as_bool(self._q.value("bonds/follow_geometry", False))

    @bonds_follow_geometry.setter
    def bonds_follow_geometry(self, value) -> None:
        self._q.setValue("bonds/follow_geometry", bool(value))

    # -- the AI assistant ----------------------------------------------

    @property
    def agent_serve(self) -> bool:
        """Serve the agent's tools from this window, on loopback.

        Off until somebody turns it on: a port that drives the window
        is not something to open on a person's behalf.
        """
        return _as_bool(self._q.value("agent/serve", False))

    @agent_serve.setter
    def agent_serve(self, value) -> None:
        self._q.setValue("agent/serve", bool(value))

    @property
    def agent_port(self) -> int:
        """The port asked for first; a busy one falls back to any."""
        try:
            return int(self._q.value("agent/port", 7781))
        except (TypeError, ValueError):
            return 7781

    @agent_port.setter
    def agent_port(self, value) -> None:
        self._q.setValue("agent/port", int(value))

    def default_bond_rules(self) -> dict:
        """Perception criteria for a newly opened structure.

        A structure carries its own rules and they travel with the
        project; this is only what a document that has never had them
        set starts from.
        """
        stored = self._q.value("bonds/default_rules", "")
        if not stored:
            return {}
        try:
            return dict(json.loads(str(stored)))
        except (json.JSONDecodeError, TypeError, ValueError):
            return {}

    def set_default_bond_rules(self, rules: dict | None) -> None:
        if not rules:
            self._q.remove("bonds/default_rules")
        else:
            self._q.setValue("bonds/default_rules", json.dumps(rules))

    # -- exports -------------------------------------------------------

    @property
    def chemdraw_options(self):
        """How Export to ChemDraw last drew, as ``cdxml.DrawOptions``.

        Send to ChemDraft and Export Image's CDXML draw the same way
        without asking, so the one place the choice is made is the
        dialog.  Read leniently (``cdxml.options_from_dict``): a value
        a later version wrote, or a hand-edited one, is the default
        rather than an export that will not start.  The default --
        before the dialog has ever been answered -- is the file as it
        always was.
        """
        from xtal.io import cdxml
        stored = self._q.value("export/chemdraw_options", "")
        if not stored:
            return cdxml.DrawOptions()
        try:
            data = json.loads(str(stored))
        except (json.JSONDecodeError, TypeError, ValueError):
            return cdxml.DrawOptions()
        return cdxml.options_from_dict(data)

    @chemdraw_options.setter
    def chemdraw_options(self, options) -> None:
        from xtal.io import cdxml
        self._q.setValue("export/chemdraw_options",
                         json.dumps(cdxml.options_to_dict(options)))

    # -- view defaults -------------------------------------------------

    def default_view(self) -> dict:
        """What a structure opened with no view of its own starts as.

        The background follows the system theme unless somebody has
        chosen a colour: a white rectangle in the middle of a dark
        application is what this program looked like in every
        screenshot of it.
        """
        return {
            "style": str(self._q.value("view/style", DEFAULT_STYLE)),
            "background": self._background(),
            "background_follows_theme": _as_bool(
                self._q.value("view/background_follows_theme", True)),
        }

    def _background(self) -> tuple:
        """The stored background, or white when the stored value is
        not three numbers -- a settings file edited by hand must not
        stop the window from opening."""
        try:
            colour = tuple(int(v) for v in self._q.value(
                "view/background", (255, 255, 255)))
        except (TypeError, ValueError):
            return (255, 255, 255)
        return colour if len(colour) == 3 else (255, 255, 255)

    def set_default_view(self, style=None, background=None,
                         background_follows_theme=None) -> None:
        if style is not None:
            self._q.setValue("view/style", style)
        if background is not None:
            self._q.setValue("view/background", tuple(background))
            if background_follows_theme is None:
                # Naming a colour is choosing one, and a choice is not
                # a thing to overwrite when the theme changes.
                background_follows_theme = False
        if background_follows_theme is not None:
            self._q.setValue("view/background_follows_theme",
                             bool(background_follows_theme))

    def sync(self) -> None:
        self._q.sync()
