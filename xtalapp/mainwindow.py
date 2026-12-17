"""
xtalapp.mainwindow
==================
The application shell: menus, toolbar, docks, document tabs, status bar.

The window owns documents and wires them to widgets; it holds no
crystallography of its own.  Anything it needs to know about a
structure it asks the Document, and anything it wants to change it asks
the Document to change -- which is what will let the whole menu bar
become undoable in phase 4 without touching this file's structure.

The viewport is injected (``viewport_factory``) so the shell can be
tested headless with a stub in place of the VTK widget.

Refreshing is split three ways on purpose.  ``_update_ui`` binds the
panels to a document and is for when the current document changes;
``_on_structure_changed`` refreshes what they show; ``_on_view_changed``
touches only the shell's own widgets.  Rebuilding a site table because
a display-range spinbox moved is where a large structure loses its
responsiveness.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QFile, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from xtal.commands.clipboard import Fragment
from xtal.core import atom_groups, limits
from xtal.workspace import resolved
from xtalapp import (
    chemdraft,
    docks,
    external,
    layout,
    menus,
    windows,
    workers,
)
from xtalapp.actions import ActionRegistry
from xtalapp.autosave import Autosaver
from xtalapp.dialogs.display_range import DisplayRangeDialog
from xtalapp.dialogs.help import HelpWindow
from xtalapp.dialogs.plane_view import PlaneViewDialog
from xtalapp.docks.workspace import ask_new_name
from xtalapp.document import Document
from xtalapp.documents import (
    NO_CONFIRM_CLOSE_ENV,  # noqa: F401 -- the tests import it here
    DocumentSet,
    no_confirm_close,
)
from xtalapp.edit_actions import EditActions
from xtalapp.module_runner import ModuleRunner
from xtalapp.settings import AppSettings, default_size
from xtalapp.shell_state import ShellRefresh
from xtalapp.symmetry_actions import SymmetryActions
from xtalapp.viewport import modes
from xtalapp.viewport.view_settings import (
    BACKGROUNDS,
    FOLLOW_THE_SYSTEM,
    theme_background,
)
from xtalapp.widgets.agent_strip import AgentStrip
from xtalapp.widgets.notice import NoticeBar
from xtalapp.widgets.start_pane import StartPane
from xtalapp.widgets.tone import is_dark, retone
from xtalapp.workspace_shell import WorkspaceShell

APP_NAME = "Crystal Builder"
#: ``AgentPage.TITLE``: Preferences is imported when it opens.
AGENT_PAGE = "AI assistant"


def _default_viewport_factory(document, parent=None):
    from xtalapp.viewport.widget import ViewportWidget
    return ViewportWidget(document, parent)


def _dismiss_modals() -> None:
    """Close whatever modal dialogs are open, the top one first.

    A modal holds the keyboard, so a question raised behind one cannot
    be answered and reads as no question at all.  Each is asked once
    and the loop stops the moment one stays where it is, rather than
    spinning against a dialog that declines to close.
    """
    asked: set[int] = set()
    while True:
        modal = QApplication.activeModalWidget()
        if modal is None or id(modal) in asked:
            return
        asked.add(id(modal))
        modal.close()


class MainWindow(ShellRefresh, SymmetryActions, EditActions,
                 QMainWindow):
    """The one window: file tree on the left, structures in the middle,
    information on the right."""

    def __init__(self, paths=None, viewport_factory=None,
                 settings=None, workspace=None):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        # Sized against the screen rather than to a fixed number of
        # pixels: 1280x820 is taller than a 1280x800 laptop display
        # before a single dock has asked for room.
        self.resize(*default_size(self))
        self.setAcceptDrops(True)

        self.settings = settings or AppSettings()
        # Every size check in the core reads the profile Preferences
        # set; the General page changes it there and here at once.
        limits.use(self.settings.size_profile)
        self._viewport_factory = (viewport_factory
                                  or _default_viewport_factory)
        self.clipboard_fragment = Fragment()
        # What Insert molecule was last asked for.  Remembered
        # for the session and not in QSettings, the same rule
        # ModuleRunner keeps its parameters by: a SMILES string
        # is worth offering again while the work it belongs to is
        # open, and not six weeks later.
        self._insert_values: dict = {}
        # The workspace calculations land in.
        self.workspace_shell = WorkspaceShell(self)
        # What runs a module, and the run that may be going.  Built
        # before the docks it reports into, because _refresh_shell
        # asks it whether anything is running.
        self.module_runner = ModuleRunner(self)
        self._module_actions: list[tuple] = []
        self._module_submenus: dict = {}

        # Whether the viewport tooltip carries the force field's
        # reading of an atom.  Set before the docks are built, because
        # the Force Field dock reports its own visibility on the way
        # up and a new tab reads this to catch up.
        self._show_atom_types = False

        # Built by Help > Help on demand and kept, so the pages are
        # generated once and the window comes back where it was left.
        self._help_window = None
        # View > Along (hkl)..., likewise built once and kept.
        self.plane_view_dialog = None

        # Whether the unsaved-work question has been asked and
        # answered yes.  One quit is several events and they all read
        # it, so it is set once and never cleared -- see
        # ``confirm_quit``.
        self._quit_confirmed = False
        # The same, for "a calculation is running -- stop it?".
        self._stop_confirmed = False
        # An AI assistant's calculations while they run, counted by
        # has_running_calculation like the panel's; and the host its
        # tools act through, made when first asked for.
        self.agent_calculations: set = set()
        self._agent_host = None
        # The server those tools are served by, made when first asked
        # for (``ensure_agent_server``): by the Agent changes strip on
        # its first refresh with a tab open, unstarted.  Nothing listens
        # until Preferences or the setting starts it.
        self.agent_server = None

        self.document_set = DocumentSet(self)
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setDocumentMode(True)
        # Scroll arrows, for the same reason the dock tab bars have
        # them (``layout._ScrollingDockTabs``) and measured the same
        # way.  A tab bar without them is as wide as all of its tabs:
        # twenty-four open structures came to 1824 px on a 1512 px
        # screen, so the last ones simply could not be reached.  With
        # arrows the bar asks for 127 px and elides the rest.  Off by
        # default on macOS, which is why this is set rather than left
        # alone.
        self.tabs.tabBar().setUsesScrollButtons(True)
        self.tabs.tabBar().setElideMode(Qt.ElideRight)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_document)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self.actions_ = ActionRegistry(self)
        menus.build_actions(self)
        # The start pane is built from the actions, so after them; it
        # and the tabs share the middle, one at a time.
        self.start_pane = StartPane(self)
        # Scrolling, because a stack is as tall as its tallest page
        # whether that page is showing or not: forty sample buttons
        # made the start pane 950 px, and the window could not be
        # shorter than 1047 px with tabs open in front of it -- the
        # bottom of it off a laptop's screen.
        self.start_page = docks.scrolling(self.start_pane)
        self.central = QStackedWidget()
        self.central.addWidget(self.start_page)
        self.central.addWidget(self.tabs)
        # And a bar above both, for what a status line is too brief
        # for and a modal too much.
        self.notice = NoticeBar()
        # The assistant's last change, under the notice bar and never in
        # it: a recovery offer and a Revert must not hide each other.
        self.agent_strip = AgentStrip(self)
        middle = QWidget()
        column = QVBoxLayout(middle)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.notice)
        column.addWidget(self.agent_strip)
        column.addWidget(self.central, 1)
        self.setCentralWidget(middle)
        # After the notice bar, which is where it offers work back.
        self.autosaver = Autosaver(self)
        menus.build_menus(self)
        menus.build_toolbar(self)
        layout.build_docks(self)

        self.status_label = QLabel("")
        self.statusBar().addWidget(self.status_label, 1)
        # Qt hides a status-bar widget under a passing message only if
        # the widget is visible when the message arrives.  A file's
        # import warnings are said before the window is shown, so the
        # label came up afterwards painted under the message -- two
        # sentences over each other, neither readable.  The label is
        # hidden by the message itself, whenever it is said.
        self.statusBar().messageChanged.connect(
            lambda text: self.status_label.setVisible(not text))
        self.selection_label = QLabel("")
        self.statusBar().addPermanentWidget(self.selection_label)

        self.settings.restore_window(self)
        # The chooser has already asked, on the one path that has one:
        # `xtalapp.main`.  Everything else -- a test, a window built by
        # hand -- reopens the last workspace as it always did, which is
        # also why the chooser is not in here.  See
        # :mod:`xtalapp.dialogs.workspace_chooser`.
        self.workspace_shell.enter_workspace(workspace)
        self._update_ui()

        for path in paths or []:
            self.open_path(path)
        # Left on when the application last quit: on again, now that
        # the tabs it serves are here.
        if self.settings.agent_serve:
            self.set_agent_serving(True)

    # ==================================================================
    #  CONSTRUCTION
    # ==================================================================

    def _build_modules_menu(self) -> None:
        """Rebuild the Modules menu from the registry.

        A name of its own because a module registered after the window
        was built has to get into the menu somehow, which is what two
        tests do.
        """
        menus.build_modules_menu(self)

    def apply_default_layout(self) -> None:
        """Put every dock back where it starts.

        Kept as a name on the window because that is what
        [docs/TODO.md](TODO.md) points at and what Reset layout is a
        way back to; the arrangement itself is
        :func:`xtalapp.layout.apply_default_layout`.
        """
        layout.apply_default_layout(self)

    def reset_layout(self) -> None:
        """Forget the saved layout and start again.

        An action slot, so it stays a bound method of this window.
        """
        layout.reset_layout(self)

    # ==================================================================
    #  DOCUMENTS
    # ==================================================================
    #
    # The documents and their tabs are :mod:`xtalapp.documents`.  What
    # is left here is the names the rest of the application reaches
    # them by: every one is an action slot, a signal receiver, or
    # something the tests and the run-app driver call on the window --
    # ``open_path`` alone in eighty places.

    @property
    def documents(self) -> list:
        """The open documents, in tab order.

        Read-only, and read from the document set rather than mirrored
        here: tab *i* shows document *i*, and two lists would be one
        too many.
        """
        return self.document_set.documents

    @property
    def _last_export(self):
        return self.document_set._last_export

    def current_document(self) -> Document | None:
        return self.document_set.current_document()

    def current_viewport(self):
        return self.document_set.current_viewport()

    def add_document(self, document: Document) -> int:
        return self.document_set.add_document(document)

    def new_document(self) -> Document:
        return self.document_set.new_document()

    def open_dialog(self) -> None:
        self.document_set.open_dialog()

    def open_path(self, path, report: bool = True) -> Document | None:
        return self.document_set.open_path(path, report=report)

    def document_for(self, path) -> Document | None:
        return self.document_set.document_for(path)

    def open_sample(self, name: str) -> Document | None:
        """Open a structure that ships with the application.

        An action slot -- one per entry in ``File > Open Sample`` --
        and the one route in that produces a document with no file
        behind it: see :meth:`xtalapp.documents.DocumentSet.open_sample`.
        """
        return self.document_set.open_sample(name)

    def open_fresh_copy(self, source, name=None) -> Document | None:
        return self.document_set.open_fresh_copy(source, name=name)

    def open_from_desktop(self, path) -> Document | None:
        """A file handed over by the file manager.

        The same open as any other, and then the window comes
        forward: somebody who double-clicked a file in the file
        manager is asking to look at it, and leaving the structure
        open behind whatever they clicked from is indistinguishable
        from nothing having happened.
        """
        document = self.open_path(path)
        windows.present(self)
        return document

    # ==================================================================
    #  THE WORKSPACE
    # ==================================================================
    #
    # The workspace itself is :mod:`xtalapp.workspace_shell`.  These
    # eleven names stay because something outside uses them: four are
    # connected to dock signals in :mod:`xtalapp.layout`, two are menu
    # actions, and ``refresh_workspace`` is reached by the module
    # runner, the document set and both force field docks whenever a
    # run leaves something on disk.

    @property
    def workspace(self):
        """The open workspace, or ``None``.

        Read-only, over the workspace shell's: one copy of which
        folder is open, not two.
        """
        return self.workspace_shell.workspace

    def place_in_workspace(self, document, path) -> None:
        self.workspace_shell.place_in_workspace(document, path)

    def set_workspace(self, root, create: bool = False):
        return self.workspace_shell.set_workspace(root, create)

    def refresh_workspace(self) -> None:
        self.workspace_shell.refresh_workspace()

    def open_workspace_dialog(self) -> None:
        self.workspace_shell.open_workspace_dialog()

    def new_workspace_dialog(self) -> None:
        self.workspace_shell.new_workspace_dialog()

    def _on_workspace_requested(self, what: str) -> None:
        self.workspace_shell._on_workspace_requested(what)

    def _on_run_started(self, path: str) -> None:
        self.workspace_shell._on_run_started(path)

    def _on_run_finished(self, path: str) -> None:
        self.workspace_shell._on_run_finished(path)

    def _on_trajectory_history(self, history) -> None:
        self.workspace_shell._on_trajectory_history(history)

    def open_artifact(self, kind: str, path: str) -> None:
        self.workspace_shell.open_artifact(kind, path)

    # -- the Workspace panel's own menu ---------------------------------

    def selected_artifact(self):
        """``(kind, path)`` of the row selected in the tree, or None."""
        return self.file_dock.tree.selected_artifact()

    def show_workspace_menu(self, position) -> None:
        """Right-click in the Workspace panel."""
        self._refresh_workspace_actions()
        menu = self.build_context_menu("workspace")
        if menu is not None:
            menus.popup(menu, position)

    def _refresh_workspace_actions(self) -> None:
        """What may be done to the row that is selected.

        Asked when the menu is raised rather than on every selection:
        these five are reachable from nowhere else, so between two
        right-clicks nobody can see them.
        """
        selected = self.selected_artifact()
        kind = selected[0] if selected else ""
        self.actions_.set_enabled(
            ["workspace_reveal", "workspace_copy_path"], bool(selected))
        self.actions_.set_enabled(
            ["workspace_open", "workspace_rename"], bool(selected)
            and kind not in ("entry", "run"))
        # A run alone.  An entry is the structure and every run under
        # it, and a file inside a run is part of the record of what
        # happened -- neither is a thing to throw away one piece of.
        self.actions_.set_enabled(["workspace_trash"], kind == "run")

    def open_selected_artifact(self) -> None:
        selected = self.selected_artifact()
        if selected is not None:
            self.open_artifact(selected[0], str(selected[1]))

    def reveal_selected_artifact(self) -> None:
        """Show it where the desktop shows files.

        The containing folder for a file and the folder itself for a
        run, which is what "reveal" means in both: opening a run.log
        in whatever has claimed ``.log`` is not what was asked for.
        """
        selected = self.selected_artifact()
        if selected is None:
            return
        _kind, path = selected
        target = path if path.is_dir() else path.parent
        if not QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(target))):
            self.show_message(f"could not show {target}")

    def copy_selected_artifact_path(self) -> None:
        selected = self.selected_artifact()
        if selected is None:
            return
        QApplication.clipboard().setText(str(selected[1]))
        self.show_message(f"copied the path of {selected[1].name}")

    def rename_selected_artifact(self) -> None:
        """Rename a file in the tree, and take its tab along.

        A file and never a folder: the entry's folder is the
        structure's name and a run's is how the run is read back.  A
        tab open on the file adopts the new path rather than being
        left pointing at nothing, where its next Save would quietly
        write the old name back beside the new one.
        """
        selected = self.selected_artifact()
        if selected is None or selected[0] in ("entry", "run"):
            return
        workspace = self.workspace_shell.workspace
        _kind, path = selected
        name = ask_new_name(self, path.name)
        if name is None or workspace is None:
            return
        open_on = [d for d in self.documents
                   if d.path is not None
                   and resolved(d.path) == resolved(path)]
        try:
            renamed = workspace.rename(path, name)
        except (ValueError, OSError) as error:
            self.show_message(f"could not rename {path.name}: {error}")
            return
        for document in open_on:
            document.adopt(renamed)
        self.workspace_shell.save_session()
        self.refresh_workspace()
        self.file_dock.tree.select_path(renamed)
        self.show_message(f"renamed {path.name} to {renamed.name}")

    def trash_selected_run(self) -> None:
        """Put a run's folder in the wastebasket.

        The wastebasket and never an unlink: a run is hours of
        somebody's machine and the only record of what was computed,
        so the way back has to be the one the desktop already has.
        """
        selected = self.selected_artifact()
        if selected is None or selected[0] != "run":
            return
        folder = selected[1]
        if not QFile.moveToTrash(str(folder)):
            self.show_message(f"could not move {folder.name} to the "
                              f"trash")
            return
        self.show_message(f"moved {folder.name} to the trash")
        self.refresh_workspace()

    def save_document(self) -> None:
        self.document_set.save_document()

    def save_document_as(self) -> None:
        self.document_set.save_document_as()

    def _suggested_project(self, document) -> Path:
        return self.document_set._suggested_project(document)

    def export_dialog(self) -> None:
        self.document_set.export_dialog()

    def export_image(self) -> None:
        self.document_set.export_image()

    def export_net(self) -> None:
        self.document_set.export_net()

    def export_chemdraft(self) -> None:
        self.document_set.export_chemdraft()

    def export_chemdraw(self) -> None:
        self.document_set.export_chemdraw()

    def send_chemdraft(self) -> None:
        chemdraft.send(self, "cdxml")

    def send_chemdraft_cif(self) -> None:
        chemdraft.send(self, "cif")

    def _refresh_chemdraft(self) -> None:
        chemdraft.refresh_actions(self)

    def send_to_topcryst(self) -> None:
        self.document_set.send_to_topcryst()

    def show_only_selected(self) -> None:
        document = self.current_document()
        if document is not None:
            self.show_status(document.show_only_selected())

    def show_all(self) -> None:
        document = self.current_document()
        if document is not None:
            self.show_status(document.show_all())

    def group_selected(self) -> None:
        document = self.current_document()
        if document is None or not document.selection.atoms:
            return
        name, ok = QInputDialog.getText(
            self, "Group selected atoms", "Name:",
            text=atom_groups.next_name(document.atom_groups))
        if ok and name.strip():
            self.show_status(document.make_atom_group(name=name.strip()))

    def color_selected(self) -> None:
        document = self.current_document()
        if document is None or not document.selection.atoms:
            return
        chosen = QColorDialog.getColor(
            QColor(255, 0, 0), self, "Colour selected atoms")
        if chosen.isValid():
            self.show_status(document.make_atom_group(
                color=(chosen.red(), chosen.green(), chosen.blue())))

    def hide_selected(self) -> None:
        document = self.current_document()
        if document is not None:
            self.show_status(document.make_atom_group(shown=False))

    def clear_overlays(self) -> None:
        document = self.current_document()
        if document is not None:
            document.clear_overlays()

    def export_stl(self) -> None:
        """A module run, reached from File because that is where an
        export is looked for: one color through Blender or two of our
        own, from one form.  See :mod:`xtal.modules.print3d`."""
        self.run_module_action("print3d", "export")

    def render_in_blender(self) -> None:
        """A module run from File, beside Export as STL.  See
        :mod:`xtal.modules.blender`."""
        self.run_module_action("blender", "render")

    def close_current(self) -> None:
        self.document_set.close_current()

    def close_document(self, index: int) -> None:
        self.document_set.close_document(index)

    def close_all_documents(self, force: bool = False) -> bool:
        return self.document_set.close_all(force=force)

    def refresh_title(self) -> None:
        """The document, the workspace, and the application.

        The workspace is in the title because it is otherwise only
        legible from the header of one dock: it decides where a run is
        filed and what Save offers, and "which one am I in" is a
        question a title bar should not make anybody go looking for.
        """
        document = self.current_document()
        workspace = self.workspace
        parts = [document.title if document is not None else "",
                 workspace.root.name if workspace is not None else "",
                 APP_NAME]
        self.setWindowTitle(" — ".join(p for p in parts if p))

    # ==================================================================
    #  VIEW COMMANDS
    # ==================================================================

    def set_style(self, name: str) -> None:
        document = self.current_document()
        if document is not None:
            document.update_view(style=name)
            self._report_ellipsoids(document, name)

    def _report_ellipsoids(self, document, style: str) -> None:
        """Say what the ellipsoids are made of when ORTEP is chosen.

        A drawing whose atoms are half of them fallbacks looks exactly
        like one whose atoms were all measured, and the difference is
        the whole value of the picture -- so it is said once, when the
        style is picked, rather than left to be discovered.
        """
        from xtalapp.viewport import styles
        if not styles.get(style).ellipsoids:
            return
        viewport = self.current_viewport()
        model = getattr(viewport, "model", None)
        report = model.thermal_report() if model is not None else ""
        if report:
            self.show_status(f"displacement ellipsoids: {report}")

    def set_view(self, **kwargs) -> None:
        document = self.current_document()
        if document is not None:
            document.update_view(**kwargs)

    def set_background(self, name: str) -> None:
        """Paint this document's background, and only this one's.

        The View menu used to write the *default* as well, so choosing
        a style or a colour here silently decided what the next
        structure would open as.  That default is now Preferences >
        View defaults, which says which of the two it is.

        ``system`` is the one that is not a colour: it follows the
        light or dark theme from here on, which is what stops a white
        rectangle sitting in the middle of a dark application.
        """
        if name == FOLLOW_THE_SYSTEM:
            self.set_view(background=theme_background(is_dark()),
                          background_follows_theme=True)
            return
        self.set_view(background=BACKGROUNDS[name],
                      background_follows_theme=False)

    def _follow_theme(self) -> None:
        """Restyle what was coloured from the palette, for all of it.

        The Qt chrome follows the system by itself; the hint and
        warning tones and a viewport told to follow are worked out
        from the palette and have to be worked out again.
        """
        retone(self)
        for document in self.documents:
            if document.view.background_follows_theme:
                document.update_view(background=theme_background(is_dark()))

    def changeEvent(self, event):
        if event.type() in (QEvent.PaletteChange, QEvent.ThemeChange,
                            QEvent.ApplicationPaletteChange):
            self._follow_theme()
        super().changeEvent(event)

    def choose_background(self) -> None:
        document = self.current_document()
        if document is None:
            return
        current = QColor(*document.view.background)
        chosen = QColorDialog.getColor(current, self, "Background")
        if chosen.isValid():
            self.set_view(background=(chosen.red(), chosen.green(),
                                      chosen.blue()))

    def reset_view(self) -> None:
        viewport = self.current_viewport()
        if viewport is not None and hasattr(viewport, "reset_view"):
            viewport.reset_view()

    def look_along(self, axis: int) -> None:
        viewport = self.current_viewport()
        if viewport is not None and hasattr(viewport, "look_along_axis"):
            viewport.look_along_axis(axis)

    def look_along_plane(self, hkl) -> None:
        viewport = self.current_viewport()
        if viewport is not None and hasattr(viewport, "look_along_plane"):
            viewport.look_along_plane(hkl)

    def show_plane_view(self) -> None:
        """View ▸ Along (hkl)...: one dialog per window, kept rather
        than rebuilt so it still holds the last plane looked along."""
        if self.plane_view_dialog is None:
            self.plane_view_dialog = PlaneViewDialog(self)
        windows.present(self.plane_view_dialog)

    # ==================================================================
    #  SELECTION AND EDITING
    # ==================================================================

    def set_preview_interval(self, milliseconds: int) -> None:
        """How often a running calculation redraws the viewport.

        A setting rather than a constant because the right answer
        depends on the structure: every step is smooth on a molecule
        and is the slowest thing in the run on a framework.
        """
        self.settings.preview_interval = int(milliseconds)
        for index in range(self.tabs.count()):
            viewport = self.tabs.widget(index)
            if hasattr(viewport, "preview_interval_ms"):
                viewport.preview_interval_ms = int(milliseconds)
        # The two run panels show the same number, and one of them is
        # usually where it was changed.  Their setter announces
        # nothing back, so this cannot loop.
        for dock in (self.ff_dock, self.dftb_dock):
            dock.set_preview_interval(int(milliseconds))

    def show_atom_types(self, showing: bool) -> None:
        """Put the force field's reading into the viewport tooltip, or
        take it out again.

        Driven by the Force Field dock's own visibility, so the
        tooltip follows what is on screen rather than a preference
        nobody set.  Every tab and not just the current one: a dock is
        the window's, and switching tabs must not change what a
        tooltip says.
        """
        self._show_atom_types = bool(showing)
        for index in range(self.tabs.count()):
            viewport = self.tabs.widget(index)
            if hasattr(viewport, "show_types"):
                viewport.show_types = self._show_atom_types

    #: A place in a context menu for the Set Bond Type submenu.  Not
    #: an action name, because the entry is a menu and not an action --
    #: the registry holds the five types inside it.
    BOND_TYPE_MENU = "@bond_type"

    #: The same, for the three boundary answers.
    BOUNDARY_MENU = "@boundary"
    #: Replace with group: its entries are the library's groups.
    GROUP_MENU = "@group"

    #: The measurement the selection admits, whichever it is.
    #: Built at click time because it depends on what was clicked and
    #: on how much of it there is, and absent where nothing is
    #: admitted -- so it reads "Measure angle" over three atoms and
    #: "Measure bond length" over a bond.
    MEASURE_ENTRY = "@measure"

    #: What a right click offers, by what was under it.  Every entry
    #: is a name in the action registry, so each one is already
    #: undoable, already has a keyboard shortcut and already appears in
    #: the menu bar -- and adding one costs a name in a list.
    #: The cell is the one thing that is always under the cursor,
    #: whatever was clicked, so ``edit_cell`` and ``display_range``
    #: end all three lists rather than only the one for empty space.
    CONTEXT_MENUS = {
        "atom": ["change_element", GROUP_MENU, "delete_selection",
                 None,
                 "expand_bonded", "expand_neighbours",
                 "expand_fragment", "expand_orbit", "select_same",
                 None, "hide_selected", "color_selected",
                 "group_selected", None, "copy", "cut", "duplicate",
                 "add_centroid", MEASURE_ENTRY, None,
                 "recompute_bonds", None,
                 "edit_cell", "display_range"],
        "bond": ["delete_bond", BOND_TYPE_MENU, MEASURE_ENTRY, None,
                 "select_none",
                 None, "recompute_bonds", None,
                 "edit_cell", "display_range"],
        "view": ["select_all", "select_none", None,
                 BOUNDARY_MENU, None, "orthographic",
                 "reset_view", None,
                 "edit_cell", "display_range"],
        # The Workspace panel.  Read-only until now: a run folder
        # could only be reached through the desktop's file browser,
        # and the path of the thing under the cursor could not be had
        # at all.
        "workspace": ["workspace_open", None, "workspace_reveal",
                      "workspace_copy_path", None, "workspace_rename",
                      "workspace_trash"],
    }

    #: The entries whose wording should say how much they will take.
    #: "Delete" and "Delete 14 atoms" are different promises, and a
    #: menu that makes the first while meaning the second is the one
    #: that loses somebody's work.
    COUNTED_ACTIONS = {"delete_selection": "Delete {n} {noun}",
                       "delete_bond": "Delete {n} {noun}"}

    def build_context_menu(self, kind: str):
        """The menu for whatever was right-clicked, or ``None``.

        Built from this window's registry -- which is what keeps a
        context-menu entry and a menu-bar entry the same object,
        enabled and disabled by the same rule.  The building is
        :func:`xtalapp.menus.context_menu`; the name stays here
        because the viewport and five tests call it on the window.
        """
        return menus.context_menu(self, kind)

    def show_context_menu(self, kind: str, position) -> None:
        menu = self.build_context_menu(kind)
        if menu is not None:
            menus.popup(menu, position)

    def set_mode(self, name: str) -> None:
        modes.get(name)                     # validate before switching
        viewport = self.current_viewport()
        if viewport is not None and hasattr(viewport, "set_mode"):
            # The viewport says what entering the mode means here and
            # now -- Add atom over a selected atom starts anchored --
            # through its own status signal, and saying the plain hint
            # afterwards would overwrite it.
            viewport.set_mode(name)
            return
        self.statusBar().showMessage(modes.get(name).hint, 6000)

    def cancel_gesture(self) -> None:
        """Escape, from wherever the focus happens to be.

        A window action rather than a key handler on the viewport,
        because a key event goes to the widget that has focus and the
        viewport almost never does: entering a mode means pressing a
        toolbar button, which leaves the focus on the toolbar.

        And an escalation, because Escape means "back out of whatever
        I am in the middle of" and there are three depths of that: a
        half-finished click gesture, a mode that is not Select, and a
        selection.  Each press goes up one rung, so the key never does
        nothing while there is still something to back out of -- and
        it still ends where it has always ended, clearing the
        selection.
        """
        viewport = self.current_viewport()
        if (viewport is not None
                and hasattr(viewport, "cancel_gesture")
                and viewport.cancel_gesture()):
            return
        self.select_none()

    def sync_mode_action(self, name: str) -> None:
        """Press the toolbar button for the mode the viewport is in.

        The viewport changes mode by itself when Escape leaves one, so
        the button cannot be the thing that decides which mode is
        current -- it has to follow.  ``setChecked`` and not
        ``trigger``: triggering would call back into
        :meth:`set_mode` and set the mode that is already set.
        """
        action = self.actions_.get(f"mode_{name}")
        if action is not None and not action.isChecked():
            action.setChecked(True)

    def _on_measure_target(self, count: int) -> None:
        """The measurement chooser sets how many atoms a click run
        takes; the mode is where that lives."""
        mode = modes.get("measure")
        mode.target = int(count)
        mode.picked = []

    def _on_element_changed(self, text: str) -> None:
        from xtal.core import elements as el
        symbol = el.canonical_symbol(text)
        if symbol is not None:
            modes.get("add_atom").element = symbol

    def choose_element_to_place(self, symbol: str) -> None:
        """The toolbar's periodic table: the element goes in the box
        and the mouse goes to placing it, since picking an element to
        place is asking to place one."""
        self.element_combo.setCurrentText(symbol)
        self.actions_["mode_add_atom"].trigger()

    # ==================================================================
    #  FORCE FIELD
    # ==================================================================
    #
    # Both menu entries drive the panel rather than duplicating it: a
    # single point run from the menu has to show the same breakdown,
    # and an optimisation has to be cancellable, so the panel is the
    # thing that runs them and the menu raises it first.

    def show_status(self, text: str) -> None:
        """Replace the permanent status line.

        This is where a panel says what it just computed, and it
        stands until the next refresh rewrites it from the document.
        """
        self.status_label.setText(text)

    def show_message(self, text: str, milliseconds: int = 6000) -> None:
        """Say something in passing, without taking over the line that
        describes the crystal."""
        self.statusBar().showMessage(text, milliseconds)

    # ==================================================================
    #  MODULES
    # ==================================================================
    #
    # The running of them is :mod:`xtalapp.module_runner`; what is left
    # here is the three names the rest of the application reaches it
    # by.  The modules dock, the run-progress dialog, ``closeEvent``
    # and the generated menu entries all call these, so they stay on
    # the window whatever the runner is called.

    @property
    def module_worker(self):
        """The run that is going, or ``None``.

        Read-only, and read from the runner rather than mirrored here:
        two copies of "is something running" is one copy too many, and
        the enabling of half the menu bar is decided by it.
        """
        return self.module_runner.module_worker

    def run_module_action(self, module_name: str, action_name: str,
                          values: dict | None = None,
                          initial: dict | None = None) -> None:
        self.module_runner.run_module_action(module_name, action_name,
                                             values, initial)

    def open_net_explorer(self):
        """The merged-net explorer, one per window, raised if open."""
        from xtalapp.dialogs.net_explorer import NetExplorer

        explorer = self.__dict__.get("_net_explorer")
        if explorer is None:
            explorer = self._net_explorer = NetExplorer(self)
        windows.present(explorer)
        return explorer

    def stop_module(self) -> None:
        self.module_runner.stop_module()

    def show_force_field(self) -> None:
        self.ff_dock.show()
        self.ff_dock.raise_()

    def single_point_energy(self) -> None:
        self.show_force_field()
        self.ff_dock.single_point()

    def optimize_geometry(self) -> None:
        self.show_force_field()
        self.ff_dock.start()

    def open_refine_workbench(self):
        """The refinement workbench for the structure in front.

        One per document, raised if it is already open: a second
        window over the same structure would file a second set of
        runs against it with nothing to say which answer is current.
        """
        from xtalapp.refine.workbench import RefinementWorkbench

        document = self.current_document()
        benches = self.__dict__.setdefault("_workbenches", {})
        bench = benches.get(id(document))
        if bench is None or bench.document is not document:
            bench = RefinementWorkbench(self, document)
            benches[id(document)] = bench
        windows.present(bench)
        return bench

    def show_dftb_panel(self) -> None:
        self.dftb_dock.show()
        self.dftb_dock.raise_()

    def dftb_single_point(self) -> None:
        self.show_dftb_panel()
        self.dftb_dock.single_point()

    def dftb_optimize(self) -> None:
        self.show_dftb_panel()
        self.dftb_dock.start()

    def display_range_dialog(self) -> None:
        document = self.current_document()
        if document is not None:
            DisplayRangeDialog.ask(document, self)

    # ==================================================================
    #  HOUSEKEEPING
    # ==================================================================

    def _rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        files = self.settings.recent_files()
        for path in files:
            self.recent_menu.addAction(
                Path(path).name,
                lambda checked=False, p=path: self.open_path(p))
        if not files:
            empty = self.recent_menu.addAction("Nothing yet")
            empty.setEnabled(False)
        else:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction("Clear", self._clear_recent)

    def _clear_recent(self) -> None:
        self.settings.clear_recent_files()
        self._rebuild_recent_menu()

    def show_log(self) -> None:
        """Reveal the application log, or say why there is not one.

        There is no log in a test or in an embedded window: logging
        is started by :func:`xtalapp.main.main` and by nothing else,
        so a window built directly has never had one.  Saying so is
        better than a menu entry that does nothing.
        """
        from xtalapp import applog
        if applog.log_file() is None:
            QMessageBox.information(
                self, "Log",
                "This window was not started by the application, so "
                "nothing is being logged to a file.")
            return
        applog.reveal()

    def send_feedback(self) -> None:
        from xtalapp.dialogs.feedback import FeedbackDialog
        message = FeedbackDialog.ask(self)
        if message:
            self.show_message(message, 12000)

    def check_for_updates(self) -> None:
        """Ask GitHub for the latest release and say what it means.

        The entry is greyed while a request is out, so impatient
        clicks are one request and one answer rather than a stack of
        boxes arriving together.
        """
        action = self.actions_["check_updates"]
        if not action.isEnabled():
            return
        action.setEnabled(False)
        self.show_message("Checking for updates...")
        self._fetch_release(self._release_arrived)

    def _fetch_release(self, done) -> None:
        """GET the latest release; ``done(body, error)`` when it lands.

        Qt's network rather than urllib, on this thread and with no
        worker: its TLS is the system's (Secure Transport, Schannel),
        where a frozen Python has no CA bundle unless one is shipped.
        """
        from PySide6.QtNetwork import (
            QNetworkAccessManager,
            QNetworkReply,
            QNetworkRequest,
        )

        from xtal import __version__
        from xtalapp import updates

        if getattr(self, "_network", None) is None:
            self._network = QNetworkAccessManager(self)
        request = QNetworkRequest(QUrl(updates.RELEASES_API))
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setRawHeader(b"User-Agent",
                             f"CrystalBuilder/{__version__}".encode())
        request.setTransferTimeout(10_000)
        reply = self._network.get(request)

        def finished():
            body = bytes(reply.readAll().data())
            failed = reply.error() != QNetworkReply.NetworkError.NoError
            # Not deleteLater: the reply is the manager's child and is
            # freed with it, rather than at a moment Qt chooses (see
            # workers.py on what that cost).  One per click.
            reply.close()
            done(body, reply.errorString() if failed else "")

        reply.finished.connect(finished)

    def _release_arrived(self, body: bytes, error: str) -> None:
        from xtal import __version__
        from xtalapp import updates

        self.actions_["check_updates"].setEnabled(True)
        self.show_message("")
        # A refusal (GitHub's rate limit is a 403) still has a body
        # that says why, and that is the better reason to give.
        if body:
            verdict = updates.judge(__version__, body)
        else:
            verdict = updates.Verdict(updates.UNKNOWN, __version__,
                                      reason=error or "no reply")
        title = "Check for Updates"
        if verdict.state in (updates.CURRENT, updates.AHEAD):
            QMessageBox.information(self, title, verdict.message())
            return
        prompt = ("Open the download page in your browser?"
                  if verdict.state == updates.NEWER_AVAILABLE else
                  "Open the releases page in your browser?")
        answer = QMessageBox.question(
            self, title, f"{verdict.message()}\n\n{prompt}")
        if answer == QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl(verdict.url))

    def preferences_dialog(self):
        """The Preferences window, wired to this one.

        Built here rather than in the dialog, because these three are
        the whole of what a preference has to reach outside itself:
        the recent list is drawn in the File menu, the layout is this
        window's own, and a program's path has to reach the Modules
        menu and the run panels.  Everything else on those
        pages is a QSettings write and is read the next time something
        asks.

        Separate from :meth:`show_preferences` so a test can have the
        dialog without a modal loop.
        """
        from xtalapp.dialogs.preferences import PreferencesDialog
        dialog = PreferencesDialog(self.settings, self)
        dialog.recentCleared.connect(self._rebuild_recent_menu)
        dialog.layoutReset.connect(self.reset_layout)
        dialog.followGeometryChanged.connect(self._follow_geometry_set)
        dialog.toolPathsChanged.connect(self._tool_paths_changed)
        dialog.autosaveChanged.connect(self.autosaver.apply_interval)
        dialog.serveChanged.connect(self.set_agent_serving)
        dialog.portChanged.connect(self._agent_port_set)
        dialog.page(AGENT_PAGE).attach(self.ensure_agent_server())
        return dialog

    def _tool_paths_changed(self) -> None:
        """A program was named in Preferences > Engines.

        Everything that says whether a tool can run is asked again,
        here and now: the Modules menu greys its entries from the same
        lookup, and the two run panels report the engine's
        availability beside the button.  Without this the answer is
        right only after a restart, which is exactly the thing a
        person filling in a path is trying to avoid.
        """
        external.apply_hints(self.settings)
        self._refresh_module_availability()
        self._refresh_chemdraft()
        for dock in (self.ff_dock, self.dftb_dock):
            dock.set_parameter_directory(
                self.settings.path_setting(external.SLATER_KOSTER))
            dock.refresh()

    def _follow_geometry_set(self, on: bool) -> None:
        """The Bonding page's copy of ``Structure > Bonds follow the
        geometry``.

        The menu entry is the action and this ticks it, because
        ``setChecked`` raises ``toggled`` and not ``triggered`` -- so
        the action's own slot has to be called as well, and it is the
        one that reaches the documents already open.
        """
        self.actions_["bonds_follow"].setChecked(bool(on))
        self.set_bonds_follow_geometry(bool(on))

    def show_preferences(self, page: str = "") -> None:
        from xtalapp.dialogs.answered import answered
        with answered(self.preferences_dialog()) as dialog:
            if page:
                dialog.show_page(page)
            dialog.exec()

    def show_module_setup(self, module_name: str) -> None:
        """A greyed module's reason row was activated.

        The whole reason goes where it stays -- the Modules panel's
        footer, not a six-second status line -- and Preferences opens
        at Engines, which is where a program's path is named and
        tested, and where an optional extra says what to install.
        """
        from xtal.modules import MODULES
        if module_name in MODULES:
            available = MODULES.get(module_name).blocked()
            if not available:
                self.modules_dock.set_idle(available.reason)
        self.show_preferences("Engines")
        # Naming a program there may have been the fix.
        self._refresh_module_availability()
        self.modules_dock.refresh()

    def show_help(self) -> None:
        """The generated help pages.

        Modeless and kept on the window: help about a command is read
        while looking for the command, so a modal sheet over the top
        of the structure would be the wrong shape.  Built once and
        raised again after that -- the pages are read off the action
        registry and the module registry, and neither changes while a
        window is open.
        """
        if self._help_window is None:
            self._help_window = HelpWindow(self, self)
        windows.present(self._help_window)

    def install_ai_skill(self) -> None:
        """Copy the shipped skill to ``~/.claude/skills``.

        The skill is the core's (:mod:`xtal.agent.skill`); this is only
        the door to it for somebody who never opens a terminal.  An
        installed copy that differs is somebody's edits, so replacing
        it is a question, never a default.
        """
        from xtal.agent import skill

        try:
            target = skill.install(user=True)
        except FileExistsError:
            answer = QMessageBox.question(
                self, "Replace the AI assistant skill?",
                f"{skill.target()} holds a copy that differs from this "
                f"version's -- perhaps one you edited.  Replace it?",
                QMessageBox.Yes | QMessageBox.No)
            if answer != QMessageBox.Yes:
                self.show_status("the installed skill was left as it "
                                 "was")
                return
            target = skill.install(user=True, force=True)
        except OSError as exc:
            self.show_status(f"could not install the skill: {exc}")
            return
        self.show_status(f"AI assistant skill installed in {target}; "
                         f"Claude Code reads it from there")

    def connect_ai_assistant(self) -> None:
        """Help > Connect an AI assistant: Preferences, on the page
        with the switch and the lines to paste."""
        self.show_preferences(AGENT_PAGE)

    def ensure_agent_server(self):
        """This window's :class:`~xtalapp.agent_server.AgentServer`,
        made once and kept, so its token holds until the application
        quits however often it is turned off and on."""
        if self.agent_server is None:
            from xtalapp.agent_server import AgentServer
            server = AgentServer(self, port=self.settings.agent_port)
            server.started.connect(self._agent_started)
            server.failed.connect(self._agent_said)
            server.clientConnected.connect(self._agent_connected)
            server.verbLanded.connect(self._agent_said)
            # The strip shows only while an assistant can connect.
            server.started.connect(self.agent_strip.refresh)
            server.stopped.connect(self.agent_strip.refresh)
            self.agent_server = server
        return self.agent_server

    def set_agent_serving(self, on: bool) -> None:
        """Preferences > AI assistant's switch, and the setting read
        at startup.  A refusal is said by the server's ``failed``,
        here and on the page."""
        server = self.ensure_agent_server()
        if not on:
            server.stop()
            return
        server.preferred_port = self.settings.agent_port
        try:
            server.start()
        except RuntimeError:
            pass

    def _agent_port_set(self, port: int) -> None:
        # Applied on the next start; a running server keeps its port,
        # which is the one in the lines already pasted.
        self.ensure_agent_server().preferred_port = int(port)

    def _agent_started(self, port: int) -> None:
        self.show_message(f"AI assistant: listening on 127.0.0.1:{port}")

    def _agent_connected(self) -> None:
        self.show_message("AI assistant connected")

    def _agent_said(self, text: str) -> None:
        self.show_message(f"AI assistant: {text}")

    def show_manual(self) -> None:
        """Open the user manual in the browser -- see
        :mod:`xtalapp.manual` for where it is looked for."""
        from xtalapp import manual

        page = manual.index()
        if page is None:
            self.show_message(manual.MISSING, 15000)
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(page))):
            self.show_message(f"could not open {page}")

    def show_about(self) -> None:
        from xtal import __version__
        from xtalapp import manual

        notices = manual.notices()
        # A link only where there is a file: a checkout that has not
        # written them would otherwise offer a link to nothing.
        licences = ""
        if notices is not None:
            url = QUrl.fromLocalFile(str(notices)).toString()
            licences = (f'<br><br><a href="{url}">Third-party '
                        f"notices</a>: the software and data this "
                        f"build carries, and their licences.")
        QMessageBox.about(
            self, f"About {APP_NAME}",
            f"<b>{APP_NAME}</b> {__version__}<br><br>"
            "Build, manipulate, analyse and export crystal "
            "structures.<br>"
            "Structure model and symmetry: gemmi and spglib. "
            "Rendering: VTK.<br><br>"
            "Written by Jules Oppenheim, with help from Sam "
            "Oppenheim.<br>"
            f"Code written with Claude Code.{licences}")

    # -- drag and drop -------------------------------------------------

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.is_file():
                self.open_path(path)

    # -- quitting ------------------------------------------------------
    #
    # Three ways in and one question.  The red button and Ctrl-W reach
    # ``closeEvent``; Quit and the desktop asking us to terminate do
    # not, and ``confirm_quit`` is what they call instead.  Both end at
    # ``may_discard_unsaved``, so the question is written once.

    def has_unsaved_work(self) -> bool:
        """Whether any open document holds edits nobody has saved."""
        return (not no_confirm_close()
                and any(d.modified for d in self.documents))

    def may_discard_unsaved(self, question: str = "") -> bool:
        """Ask, once, whether the unsaved work may be thrown away.

        The question is a parameter because there are two of them and
        the difference matters to whoever is answering: quitting and
        leaving a workspace throw away the same work for different
        reasons, and "Quit anyway?" in front of a workspace switch is
        a dialog about something that is not happening.
        """
        if not self.has_unsaved_work():
            return True
        answer = QMessageBox.question(
            self, "Unsaved changes",
            question or "Some structures have unsaved changes. "
                        "Quit anyway?",
            QMessageBox.Yes | QMessageBox.No)
        return answer == QMessageBox.Yes

    def has_running_calculation(self) -> bool:
        """Whether a module run, a Force Field optimisation or an AI
        assistant's calculation is going."""
        ff_dock = getattr(self, "ff_dock", None)
        return (self.module_worker is not None
                or (ff_dock is not None and ff_dock.is_running)
                or bool(self.agent_calculations))

    @property
    def agent_host(self):
        """The tabs as an AI assistant's sessions -- see
        :mod:`xtalapp.agent_host`.  First asked for on the GUI thread."""
        if self._agent_host is None:
            from xtalapp.agent_host import WindowHost
            self._agent_host = WindowHost(self)
        return self._agent_host

    def may_stop_calculations(self, question: str = "") -> bool:
        """Ask, once, whether a running calculation may be stopped.

        ``question`` is for a caller that is not quitting -- leaving
        the workspace -- and its answer is not remembered: the yes a
        quit keeps is a yes to quitting, not to whatever comes next.

        Asked *before* anything is stopped.  ``closeEvent`` used to
        stop the run first and ask about unsaved edits second, so a
        No to the second question kept the window and lost the run
        anyway -- and the scan this program is built for is an
        overnight job.  Honours ``XTAL_NO_CONFIRM_CLOSE`` like the
        unsaved question, which is what keeps the suite from waiting.
        """
        if (self._stop_confirmed or no_confirm_close()
                or not self.has_running_calculation()):
            return True
        answer = QMessageBox.question(
            self, "A calculation is running",
            question or "A calculation is still running. Stop it and "
                        "quit?",
            QMessageBox.Yes | QMessageBox.No)
        if question:
            return answer == QMessageBox.Yes
        self._stop_confirmed = answer == QMessageBox.Yes
        return self._stop_confirmed

    def stop_calculations(self) -> None:
        """Ask the module run and the optimisation to stop.  Each
        finishes on its own afterwards, and finds the tab it ran on
        gone if it has been closed."""
        self.stop_module()
        if getattr(self, "ff_dock", None) is not None:
            self.ff_dock.stop()

    def confirm_quit(self) -> bool:
        """Whether a quit that did not come through this window may go
        ahead.

        Cmd-Q is delivered to the application and not to the window, so
        a dialog can be in front of it -- and a dialog is a modal that
        holds the keyboard, so the question asked from underneath one
        is a question nobody can answer.  It reads as a quit that never
        asked, which is how unsaved work was lost.  The dialogs go
        first, and then the question.

        **A yes is kept**, because one Cmd-Q is more than one event: the
        menu action and the terminate the desktop sends after it are
        the same quit, and so is the close that quit causes.  The
        documents are still modified through all of it, so asking again
        each time -- which is what recomputing the answer did -- put the
        question up twice on the way out.  Nothing clears the flag: a
        quit somebody has agreed to is not a question to reopen.
        """
        if self._quit_confirmed:
            return True
        if not self.has_unsaved_work() and (
                self._stop_confirmed or not self.has_running_calculation()
                or no_confirm_close()):
            return True
        _dismiss_modals()
        if not self.may_stop_calculations():
            return False
        self._quit_confirmed = self.may_discard_unsaved()
        # A quit called off is called off whole: the run's yes is not
        # carried into a later quit it was not given for.
        self._stop_confirmed = self._quit_confirmed
        return self._quit_confirmed

    def request_quit(self) -> None:
        """*File > Quit*.  Ask first, then close."""
        if self.confirm_quit():
            self.close()

    def closeEvent(self, event):
        # Both questions before anything is stopped, so that No to
        # either leaves the window, the edits and the run as they were.
        if not self.may_stop_calculations():
            event.ignore()
            return
        if not self._quit_confirmed and not self.may_discard_unsaved():
            self._stop_confirmed = False
            event.ignore()
            return
        # Agreed to, or nothing was unsaved: either way what is left in
        # .autosave now would be work somebody chose to throw away.
        self.autosaver.forget_modified()
        # A module run outlives the window that started it unless it
        # is stopped -- an external process especially, which would go
        # on writing into a run folder nobody is watching.
        self.stop_module()
        # And so does an optimisation. FFPanel.closeEvent would stop
        # it, but a docked widget gets no close event when its window
        # closes -- Qt delivers one to the top level only, which is why
        # that method was never covered. Then wait: a QThread destroyed
        # while it is still running aborts the process, and closing the
        # window destroys the whole object tree.
        if getattr(self, "ff_dock", None) is not None:
            self.ff_dock.stop()
        # Before the workers: a tool call waiting on this thread is
        # answered while it stops, and none is let in after.
        if self.agent_server is not None:
            self.agent_server.stop()
        workers.stop_all()
        self.workspace_shell.save_session()
        self.settings.save_window(self)
        self.settings.sync()
        super().closeEvent(event)
        if event.isAccepted():
            layout.stop_scrolling_dock_tabs(self)
