"""Modules on screen: the menu, the tree, the generated form, the run.

The window is driven with the stub viewport from test_app_shell, so
none of this needs a display, and the module under test is the stub --
which is what lets the worker, the run folder and the Stop button be
checked on a machine with no external binary installed.
"""

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QLineEdit,
    QMenu,
    QSpinBox,
)

from tests.test_app_shell import StubViewport  # noqa: E402
from xtal.io import write_cif  # noqa: E402
from xtal.modules import MODULES, stub  # noqa: E402
from xtal.modules.registry import (  # noqa: E402
    Action,
    Availability,
    Module,
    Param,
)
from xtalapp.dialogs.module_form import ModuleDialog, ParamForm  # noqa: E402
from xtalapp.docks.modules import (  # noqa: E402
    MODULE_ROLE,
    WHY_ROLE,
    ModuleTree,
)
from xtalapp.mainwindow import MainWindow  # noqa: E402
from xtalapp.settings import AppSettings  # noqa: E402


@pytest.fixture
def registered():
    """The stub, in the registry the window reads, for one test."""
    stub.register(MODULES)
    yield MODULES
    MODULES.unregister("stub")


@pytest.fixture
def settings(tmp_path):
    settings = AppSettings("CrystalBuilderTest",
                           f"Modules{tmp_path.name}")
    settings.clear_recent_files()
    settings.last_directory = str(tmp_path)
    settings.last_workspace = ""
    return settings


@pytest.fixture
def window(qtbot, settings, registered):
    win = MainWindow(viewport_factory=StubViewport, settings=settings)
    qtbot.addWidget(win)
    return win


@pytest.fixture
def opened(window, tmp_path, rutile):
    """A workspace, with rutile opened into it."""
    source = tmp_path / "rutile.cif"
    write_cif(rutile, source)
    window.set_workspace(tmp_path / "ws", create=True)
    document = window.open_path(source)
    return window, document


@pytest.fixture
def quick(monkeypatch):
    """Answer the parameter dialog without showing it."""
    asked = []

    def ask(module, action, parent=None, initial=None):
        asked.append((module.name, action.name, initial))
        return action.coerce({"steps": 2, "interval": 0.0,
                              "note": "from the form", "fail": False})

    monkeypatch.setattr(ModuleDialog, "ask", staticmethod(ask))
    return asked


def run_and_wait(window, qtbot, module, action):
    window.run_module_action(module, action)
    qtbot.waitUntil(lambda: window.module_worker is None,
                    timeout=15000)


# ------------------------------------------------------- the menu

def test_the_menu_bar_has_modules_where_calculate_was(window):
    titles = [a.text() for a in window.menuBar().actions()]
    assert "&Modules" in titles
    assert "Ca&lculate" not in titles


def test_the_menu_is_built_from_the_registry(window):
    """Nothing in the window names a module.  A module registered
    before it opens appears without this file changing."""
    submenus = [a.text() for a in window.modules_menu.actions()
                if not a.isSeparator()]
    titles = [m.menu or m.label for m in MODULES if m.listed]
    assert submenus == list(dict.fromkeys(titles))
    assert "Stub" in submenus


def test_modules_of_one_kind_sit_together_between_separators(window):
    """A separator where the group changes, and nowhere else.  If this
    fails, the menu is a flat list again, or a group is split in
    two."""
    group = {m.menu or m.label: m.group for m in MODULES}
    runs = [[]]
    for action in window.modules_menu.actions():
        if action.isSeparator():
            runs.append([])
        else:
            runs[-1].append(group[action.text()])
    assert all(run for run in runs)
    assert all(len(set(run)) == 1 for run in runs)
    kinds = [run[0] for run in runs]
    assert len(kinds) == len(set(kinds))
    # No "export": Blender's two entries are in File and nowhere else.
    assert kinds[:3] == ["build", "characterise", "energy"]


def _submenu(menu, title):
    """The submenu of that name.

    Found among the menu's *children* rather than through
    ``action.menu()``.  PySide6 hands the caller of ``QAction.menu()``
    ownership of the QMenu, so the submenu is destroyed as soon as the
    QAction wrapper that produced it goes out of scope -- and the
    assertion afterwards then fails on a deleted C++ object rather
    than on what it was checking.
    """
    for child in menu.findChildren(QMenu):
        if child.title() == title:
            return child
    raise AssertionError(f"no {title!r} submenu")


def test_the_three_forcefield_entries_moved_unchanged(window):
    """The panel's three, as they were, and then the thermochemistry
    run, which is a registry action like any module's."""
    forcefield = _submenu(window.modules_menu, "Force Field")
    entries = [a.text() for a in forcefield.actions()]
    assert entries[:3] == ["&Setup and atom types...",
                           "&Single point energy", "&Optimise geometry"]
    assert entries[3:] == ["Frequencies and thermochemistry...",
                           "IR spectrum..."]
    # And they are the very same actions, not copies of them.
    assert forcefield.actions()[1] is window.actions_["single_point"]
    assert forcefield.actions()[3] is \
        window.actions_["module.forcefield.thermo"]


def test_random_frameworks_are_in_neither_the_menu_nor_the_panel(
        window):
    """``mof.random`` fills a folder and opens nothing, so by decision
    it is the command line's alone."""
    assert "mof.random" in MODULES.paths()
    assert "module.mof.random" not in window.actions_
    entries = [a.text() for a in
               _submenu(window.modules_menu, "MOF builder").actions()]
    assert entries and not any("andom" in text for text in entries)
    model = window.findChild(ModuleTree).model()
    roots = [model.item(row) for row in range(model.rowCount())]
    shown = [root.child(row).data(MODULE_ROLE) for root in roots
             for row in range(root.rowCount())]
    assert ("mof", "build") in shown and ("mof", "random") not in shown


def test_the_shortcuts_followed_the_entries_into_the_menu(window):
    forcefield = _submenu(window.modules_menu, "Force Field")
    shortcuts = {s.toString() for a in forcefield.actions()
                 for s in a.shortcuts()}
    assert QKeySequence("Ctrl+M").toString() in shortcuts


def test_a_registry_action_gets_an_action_of_its_own(window):
    assert "module.stub.count" in window.actions_
    assert window.actions_["module.stub.count"].text() == \
        "Count here..."


def test_the_carbon_builders_are_one_submenu_by_dimension(window):
    """Fullerene, nanotube, graphene, disordered carbon: one Carbon
    builder submenu, 0D to 3D, where there were a submenu each."""
    carbon = _submenu(window.modules_menu, "Carbon builder")
    assert [a.text() for a in carbon.actions()] == [
        "Fullerene...", "Nanotube...", "Graphene...",
        "Disordered carbon (ZTC, schwarzite)..."]
    titles = [a.text() for a in window.modules_menu.actions()]
    for gone in ("Fullerene builder", "Nanotube builder",
                 "Disordered carbon builder"):
        assert gone not in titles


def test_sharing_a_submenu_keeps_every_registry_key(window):
    """Only the menu moved: ``xtal run nanotube.build``, a saved
    shortcut and a test still name each entry as they did."""
    for path in ("fullerene.build", "nanotube.build", "graphene.build",
                 "carbon.build"):
        module, action = MODULES.find(path)
        assert module.menu == "Carbon builder"
        assert f"module.{path}" in window.actions_


def _shared(name, label, available=True):
    reason = "" if available else f"{label} is not installed"
    return Module(
        name=name, label=label, order=800, menu="Shared",
        check=lambda: Availability(available, reason),
        actions=(Action(name="go", label=f"{label}...",
                        needs_structure=False,
                        run=lambda job: None),))


def test_a_greyed_module_in_a_shared_submenu_greys_only_its_entries(
        qtbot, settings):
    """The submenu runs while anything in it can, and the module that
    cannot is greyed entry by entry with its reason.  Greying the
    submenu, as a module's own is greyed, would have hidden the one
    that works."""
    MODULES.register(_shared("here", "Here"))
    MODULES.register(_shared("gone", "Gone", available=False))
    try:
        win = MainWindow(viewport_factory=StubViewport,
                         settings=settings)
        qtbot.addWidget(win)
        shared = _submenu(win.modules_menu, "Shared")
        assert shared.isEnabled()
        assert "Gone is not installed" in shared.toolTip()
        assert win.actions_["module.here.go"].isEnabled()
        gone = win.actions_["module.gone.go"]
        assert not gone.isEnabled()
        assert "Gone is not installed" in gone.toolTip()
    finally:
        MODULES.unregister("here")
        MODULES.unregister("gone")


def test_an_unavailable_module_is_greyed_out_with_the_reason(
        qtbot, settings):
    MODULES.register(Module(
        name="absent", label="Absent", order=800,
        check=lambda: Availability(False, "nothing is installed"),
        actions=(Action(name="go", label="Go",
                        run=lambda job: None),)))
    try:
        win = MainWindow(viewport_factory=StubViewport,
                         settings=settings)
        qtbot.addWidget(win)
        absent = _submenu(win.modules_menu, "Absent")
        assert not absent.isEnabled()
        assert "nothing is installed" in absent.toolTip()
    finally:
        MODULES.unregister("absent")


def _absent_module(name="absent", label="Absent"):
    return Module(
        name=name, label=label, order=800,
        check=lambda: Availability(
            False, "Absent is not installed.\nIt is at example.org"),
        actions=(Action(name="go", label="Go", run=lambda job: None),))


def _tree_row(tree, label):
    for row in range(tree.model_.rowCount()):
        item = tree.model_.item(row)
        if item.text() == label:
            return item
    raise AssertionError(f"no {label} row")


def test_an_unavailable_module_says_why_in_the_panel(qtbot, settings):
    """The reason was the tooltip of a disabled row, which macOS never
    shows and nobody can click.  It is a row of its own now, and not
    greyed -- while the entries under it are."""
    MODULES.register(_absent_module())
    try:
        win = MainWindow(viewport_factory=StubViewport,
                         settings=settings)
        qtbot.addWidget(win)
        module = _tree_row(win.modules_dock.tree, "Absent")

        why = module.child(0)
        assert why.data(WHY_ROLE)
        assert why.isEnabled()
        assert why.text() == "Absent is not installed."
        assert "example.org" in why.toolTip()
        assert not module.child(1).isEnabled()          # Go
    finally:
        MODULES.unregister("absent")


def test_an_available_module_has_no_reason_row(window):
    stub_row = _tree_row(window.modules_dock.tree, "Stub")
    assert not any(stub_row.child(c).data(WHY_ROLE)
                   for c in range(stub_row.rowCount()))


def test_activating_the_reason_opens_engines_and_keeps_the_reason(
        qtbot, settings, monkeypatch):
    MODULES.register(_absent_module())
    try:
        win = MainWindow(viewport_factory=StubViewport,
                         settings=settings)
        qtbot.addWidget(win)
        shown = []

        class _Preferences:
            def show_page(self, title):
                shown.append(title)

            def exec(self):
                shown.append("exec")

            def deleteLater(self):
                shown.append("deleted")

        monkeypatch.setattr(win, "preferences_dialog",
                            lambda: _Preferences())
        tree = win.modules_dock.tree
        why = _tree_row(tree, "Absent").child(0)

        tree.activated.emit(why.index())

        assert shown == ["Engines", "exec", "deleted"]
        assert "example.org" in win.modules_dock.status.text()
    finally:
        MODULES.unregister("absent")


def test_the_modules_menu_shows_its_tooltips(window):
    """A greyed module's reason is its submenu's tooltip."""
    assert window.modules_menu.toolTipsVisible()


def test_availability_is_asked_again_when_the_menu_opens(qtbot,
                                                          settings):
    """A binary installed while the window was open should stop the
    module being greyed out, so nothing may cache the answer."""
    installed = []
    MODULES.register(Module(
        name="later", label="Later", order=810,
        check=lambda: Availability(bool(installed), "not yet"),
        actions=(Action(name="go", label="Go",
                        run=lambda job: None),)))
    try:
        win = MainWindow(viewport_factory=StubViewport,
                         settings=settings)
        qtbot.addWidget(win)
        assert not _submenu(win.modules_menu, "Later").isEnabled()
        installed.append(True)
        win.modules_menu.aboutToShow.emit()
        assert _submenu(win.modules_menu, "Later").isEnabled()
    finally:
        MODULES.unregister("later")


# ------------------------------------------------------- the tree

def test_the_tree_shows_every_module_and_its_entries(window):
    tree = window.modules_dock.tree
    labels = []
    for row in range(tree.model_.rowCount()):
        item = tree.model_.item(row)
        labels.append((item.text(),
                       [item.child(c).text()
                        for c in range(item.rowCount())]))
    assert ("Stub", ["Count here...",
                     "Count in a subprocess..."]) in labels


def test_activating_a_leaf_runs_that_action(window, qtbot, quick,
                                            monkeypatch):
    started = []
    monkeypatch.setattr(
        window, "run_module_action",
        lambda m, a: started.append((m, a)))
    tree = window.modules_dock.tree
    index = _index_of(tree, "stub", "count")
    tree.activated.emit(index)
    assert started == [("stub", "count")]


def test_activating_a_module_row_folds_it_rather_than_running(window):
    tree = window.modules_dock.tree
    index = _index_of(tree, "stub", "")
    was = tree.isExpanded(index)
    tree.activated.emit(index)
    assert tree.isExpanded(index) is not was


def test_an_unavailable_module_is_disabled_in_the_tree(qapp):
    # ``qapp`` because this one builds a widget without going through
    # the window: a QTreeView with no QApplication aborts the process
    # rather than raising, so without it the test passes only when it
    # shares an xdist worker with a test that made one first.
    registry = type(MODULES)()
    registry.register(Module(
        name="absent", label="Absent",
        check=lambda: Availability(False, "no binary here"),
        actions=(Action(name="go", label="Go",
                        run=lambda job: None),)))
    tree = ModuleTree(registry)
    item = tree.model_.item(0)
    assert not item.isEnabled()
    assert "no binary here" in item.toolTip()
    entries = [item.child(c) for c in range(item.rowCount())
               if not item.child(c).data(WHY_ROLE)]
    assert [e.text() for e in entries] == ["Go"]
    assert not entries[0].isEnabled()


def test_the_tree_groups_a_shared_submenu_under_one_row(window):
    """The panel says what the menu says: one Carbon builder row, the
    four builders' entries under it, each still running its own
    module."""
    tree = window.modules_dock.tree
    carbon = _tree_row(tree, "Carbon builder")
    leaves = [carbon.child(k) for k in range(carbon.rowCount())]
    assert [leaf.text() for leaf in leaves] == [
        "Fullerene...", "Nanotube...", "Graphene...",
        "Disordered carbon (ZTC, schwarzite)..."]
    assert [leaf.data(MODULE_ROLE) for leaf in leaves] == [
        ("fullerene", "build"), ("nanotube", "build"),
        ("graphene", "build"), ("carbon", "build")]


def test_a_greyed_module_in_a_shared_row_greys_only_its_entries(qapp):
    registry = type(MODULES)()
    registry.register(_shared("here", "Here"))
    registry.register(_shared("gone", "Gone", available=False))
    tree = ModuleTree(registry)
    shared = tree.model_.item(0)
    assert shared.text() == "Shared" and shared.isEnabled()
    entries = {shared.child(k).text(): shared.child(k)
               for k in range(shared.rowCount())
               if not shared.child(k).data(WHY_ROLE)}
    assert entries["Here..."].isEnabled()
    assert not entries["Gone..."].isEnabled()
    assert "Gone is not installed" in entries["Gone..."].toolTip()


def _porosity_tree(monkeypatch):
    from dataclasses import replace

    from xtal.modules import zeopp
    monkeypatch.setenv("XTAL_ZEOPP", "/nowhere/network")
    monkeypatch.setattr(zeopp, "bundled", lambda: None)
    monkeypatch.setattr(
        zeopp, "PROGRAM",
        replace(zeopp.PROGRAM, name="network-that-is-not-installed"))
    registry = type(MODULES)()
    zeopp.register(registry)
    # The tree is returned too: its model dies with it.
    tree = ModuleTree(registry)
    return tree, tree.model_.item(0)


def test_a_missing_zeopp_greys_only_its_own_entries(qapp, monkeypatch):
    """Porosity runs without Zeo++ -- its (faster) entries read the
    grid -- so the module stays live and only the four entries that
    launch the binary are greyed, each with the reason as its tip."""
    _tree, porosity = _porosity_tree(monkeypatch)
    assert porosity.text() == "Porosity"
    assert porosity.isEnabled()
    entries = {porosity.child(c).text(): porosity.child(c)
               for c in range(porosity.rowCount())
               if not porosity.child(c).data(WHY_ROLE)}
    assert entries["Surface area (faster)..."].isEnabled()
    assert entries["Accessible volume (faster)..."].isEnabled()
    for label in ("Pore diameters and channels...", "Surface area...",
                  "Accessible volume...", "Pore size distribution..."):
        assert not entries[label].isEnabled(), label
        assert "zeoplusplus" in entries[label].toolTip()


def test_a_greyed_zeopp_entry_still_says_why(qapp, monkeypatch):
    """The reason row is the way to Preferences > Engines, where the
    binary is named.  Keyed to the module being greyed, it would have
    vanished with the module no longer greyed."""
    _tree, porosity = _porosity_tree(monkeypatch)
    why = porosity.child(0)
    assert why.data(WHY_ROLE)
    assert why.isEnabled()
    assert "Zeo++" in why.text()


def _index_of(tree, module, action):
    for row in range(tree.model_.rowCount()):
        item = tree.model_.item(row)
        if item.data(MODULE_ROLE) == (module, ""):
            if not action:
                return tree.model_.indexFromItem(item)
            for child in range(item.rowCount()):
                leaf = item.child(child)
                if leaf.data(MODULE_ROLE) == (module, action):
                    return tree.model_.indexFromItem(leaf)
    raise AssertionError(f"no {module}.{action} in the tree")


# ------------------------------------------------------- the form

def test_a_widget_per_kind(qtbot):
    form = ParamForm((Param("a", kind="bool"),
                      Param("b", kind="int", default=3),
                      Param("c", kind="float", default=1.5),
                      Param("d", kind="choice", choices=("x", "y")),
                      Param("e", kind="text", default="hello")))
    qtbot.addWidget(form)
    assert isinstance(form.widgets["a"], QCheckBox)
    assert isinstance(form.widgets["b"], QSpinBox)
    assert isinstance(form.widgets["c"], QDoubleSpinBox)
    assert isinstance(form.widgets["d"], QComboBox)
    assert isinstance(form.widgets["e"], QLineEdit)
    assert form.values() == {"a": False, "b": 3, "c": 1.5,
                             "d": "x", "e": "hello"}


def test_the_form_hands_back_declared_types(qtbot):
    form = ParamForm((Param("n", kind="int", default=2),))
    qtbot.addWidget(form)
    form.widgets["n"].setValue(9)
    assert form.values() == {"n": 9}
    assert isinstance(form.values()["n"], int)


def test_a_field_that_needs_a_box_ticked_is_greyed_while_it_is_not(
        qtbot):
    """Frameworks to open means nothing with Build unticked, and a box
    left editable says it does.  Greying it keeps its value, so ticking
    Build again brings back what was there."""
    form = ParamForm((Param("build", kind="bool", default=True),
                      Param("top", kind="int", default=2, when="build"),
                      Param("other", kind="int")))
    qtbot.addWidget(form)
    assert form.widgets["top"].isEnabled()

    form.widgets["build"].setChecked(False)
    assert not form.widgets["top"].isEnabled()
    assert form.widgets["other"].isEnabled()
    assert form.values()["top"] == 2

    form.set_values({"build": True})
    assert form.widgets["top"].isEnabled()


def test_a_field_is_greyed_from_the_start_when_its_box_starts_unticked(
        qtbot):
    form = ParamForm((Param("build", kind="bool", default=False),
                      Param("top", kind="int", when="build")))
    qtbot.addWidget(form)
    assert not form.widgets["top"].isEnabled()


def test_a_field_cannot_wait_on_a_box_the_form_does_not_have(qtbot):
    with pytest.raises(ValueError, match="build"):
        ParamForm((Param("top", kind="int", when="build"),))


def test_a_molecule_box_has_a_draw_button_that_writes_the_drawing_back(
        qtbot, monkeypatch):
    """Jules's ask: a SMILES typed blind is a SMILES got wrong, and the
    MOF builder's rows already have a sketcher.  Draw opens on what the
    box says; OK puts the drawing in it and Cancel leaves it."""
    from xtalapp.dialogs import draw_smiles

    asked = []

    def answer(title, smiles, parent=None):
        asked.append((title, smiles))
        return replies.pop(0)

    replies = ["c1ccccc1O", None]
    monkeypatch.setattr(draw_smiles.DrawSmilesDialog, "ask",
                        staticmethod(answer))
    form = ParamForm((Param("m", "Molecule", kind="text", default="CCO",
                            sketch=True),
                      Param("n", kind="text")))
    qtbot.addWidget(form)
    box = form.widgets["m"]
    assert box.draw.text() == "Draw..."
    assert not hasattr(form.widgets["n"], "draw")

    box.draw.click()
    assert asked == [("Molecule", "CCO")]
    assert form.values()["m"] == "c1ccccc1O"

    box.draw.click()
    assert form.values()["m"] == "c1ccccc1O"


def test_a_box_of_several_draws_the_part_its_parameter_names(
        qtbot, monkeypatch):
    """A parameter that holds a list says which part Draw is about and
    how the drawing goes back, so the rest of the list survives."""
    from xtalapp.dialogs import draw_smiles

    monkeypatch.setattr(draw_smiles.DrawSmilesDialog, "ask",
                        staticmethod(lambda title, smiles, parent=None:
                                     smiles.upper()))
    first = (lambda text: text.split(";")[0],
             lambda text, smiles: ";".join([smiles]
                                           + text.split(";")[1:]))
    form = ParamForm((Param("m", kind="text", default="cco;ccn",
                            sketch=first),))
    qtbot.addWidget(form)

    form.widgets["m"].draw.click()
    assert form.values()["m"] == "CCO;ccn"


def test_a_path_says_where_its_file_is_had_when_it_declares_it(qtbot):
    """The MACE model file's Download link, beside Browse: a path
    nobody can fill without knowing where the file comes from.  One
    that declares nothing draws no link."""
    url = "https://doi.org/10.6084/m9.figshare.33311829"
    form = ParamForm((Param("f", kind="path", link=("Download", url)),
                      Param("g", kind="path")))
    qtbot.addWidget(form)
    link = form.widgets["f"].link
    assert link.openExternalLinks()
    assert f'href="{url}"' in link.text() and "Download" in link.text()
    assert form.widgets["g"].link is None
    assert form.values() == {"f": "", "g": ""}


def test_a_choice_gives_back_its_value_not_its_label(qtbot):
    form = ParamForm((Param("m", kind="choice",
                            choices=(("lbfgs", "L-BFGS"),
                                     ("fire", "FIRE"))),))
    qtbot.addWidget(form)
    form.widgets["m"].setCurrentIndex(1)
    assert form.values() == {"m": "fire"}


def test_a_saved_value_for_a_parameter_that_is_gone_is_ignored(qtbot):
    """A saved set of values outlives the parameter it was saved for,
    and the module that dropped one must still open its own form."""
    form = ParamForm((Param("n", kind="int", default=1),))
    qtbot.addWidget(form)
    form.set_values({"n": 4, "removed_last_year": True})
    assert form.values() == {"n": 4}


def test_the_form_says_when_any_of_its_widgets_is_touched(qtbot):
    """One signal for the whole form, because what wants it is a
    listener asking a question of *all* the values -- the xTB engine's
    availability, which is a different answer per method.

    Every widget kind is covered here rather than one of them,
    because the connection is made per kind and a kind that was
    missed is a control that silently stops telling anyone.
    """
    form = ParamForm((Param("b", kind="bool"),
                      Param("n", kind="int", default=1),
                      Param("x", kind="float", default=1.0),
                      Param("m", kind="choice",
                            choices=(("a", "A"), ("b", "B"))),
                      Param("t", kind="text", default="one")))
    qtbot.addWidget(form)
    for name, value in (("b", True), ("n", 5), ("x", 2.5),
                        ("m", "b"), ("t", "two")):
        with qtbot.waitSignal(form.changed, timeout=1000):
            form.set_values({name: value})


def test_an_action_with_no_parameters_gets_no_dialog(qtbot):
    action = Action(name="go", label="Go", run=lambda job: None)
    module = Module(name="m", label="M", actions=(action,))
    assert ModuleDialog.ask(module, action) == {}


def test_the_dialog_is_titled_by_what_it_will_run(qtbot, window):
    module, action = MODULES.find("stub.count")
    dialog = ModuleDialog(module, action, window)
    qtbot.addWidget(dialog)
    assert dialog.windowTitle() == "Stub: Count here"
    assert dialog.values()["steps"] == 5


def test_a_grid_spacing_says_what_it_comes_to_on_the_structure(
        qtbot, window):
    """MFU-4l at 0.2 A is 3.8 M points and about 2 GB, and the box
    gave no hint of it: the count is said under the form, in a
    warning tone once it is over the soft limit."""
    from pathlib import Path

    from PySide6.QtWidgets import QDoubleSpinBox
    window.open_path(str(Path(__file__).resolve().parents[1]
                         / "resources" / "samples" / "MFU4l.cif"))
    module, action = MODULES.find("zeopp.volume-grid")
    dialog = ModuleDialog(module, action, window)
    qtbot.addWidget(dialog)
    assert "points" in dialog.size.text()
    assert "comfortable" not in dialog.size.text()
    spin = dialog.form.widgets["spacing"]
    assert isinstance(spin, QDoubleSpinBox)
    spin.setValue(0.2)
    assert "comfortable" in dialog.size.text()


def test_a_form_with_no_size_says_nothing_about_one(qtbot, window):
    module, action = MODULES.find("stub.count")
    dialog = ModuleDialog(module, action, window)
    qtbot.addWidget(dialog)
    assert dialog.size.isHidden()


# -------------------------------------------------------- running

def test_a_run_leaves_a_folder_under_the_structure(opened, qtbot,
                                                   quick):
    window, document = opened
    run_and_wait(window, qtbot, "stub", "count")

    runs = document.entry.runs()
    assert [r.name for r in runs] == ["stub-count-001"]
    assert (runs[0].path / "counted.txt").read_text() == "1\n2\n"
    assert "counted to 2" in runs[0].log_path.read_text()


def test_what_the_form_collected_is_what_the_run_received(opened,
                                                          qtbot,
                                                          quick):
    window, document = opened
    run_and_wait(window, qtbot, "stub", "count")
    log = document.entry.runs()[0].log_path.read_text()
    assert "note         from the form" in log


def test_the_run_appears_in_the_workspace_tree(opened, qtbot, quick):
    window, _document = opened
    run_and_wait(window, qtbot, "stub", "count")
    names = _tree_labels(window.file_dock.tree)
    assert "stub-count-001" in names


def test_the_log_opens_while_the_run_is_going(opened, qtbot, quick):
    window, document = opened
    run_and_wait(window, qtbot, "stub", "count")
    assert window.log_dock.path == \
        document.entry.runs()[0].log_path


def test_the_parameters_are_offered_again_next_time(opened, qtbot,
                                                    quick):
    window, _document = opened
    run_and_wait(window, qtbot, "stub", "count")
    run_and_wait(window, qtbot, "stub", "count")
    # The second ask was handed what the first run used.
    assert quick[1][2]["note"] == "from the form"


def test_only_one_module_runs_at_a_time(opened, qtbot, monkeypatch):
    window, _document = opened
    monkeypatch.setattr(
        ModuleDialog, "ask",
        staticmethod(lambda m, a, parent=None, initial=None:
                     a.coerce({"steps": 40, "interval": 0.05})))
    window.run_module_action("stub", "count")
    assert window.module_worker is not None
    assert not window.actions_["module.stub.count"].isEnabled()
    window.run_module_action("stub", "subprocess")
    assert window.module_worker.action.name == "count"
    window.stop_module()
    qtbot.waitUntil(lambda: window.module_worker is None,
                    timeout=15000)


def test_stopping_a_run_is_not_a_failure(opened, qtbot, monkeypatch):
    window, document = opened
    monkeypatch.setattr(
        ModuleDialog, "ask",
        staticmethod(lambda m, a, parent=None, initial=None:
                     a.coerce({"steps": 200, "interval": 0.05})))
    window.run_module_action("stub", "count")
    qtbot.waitUntil(lambda: window.module_worker is not None)
    window.stop_module()
    qtbot.waitUntil(lambda: window.module_worker is None,
                    timeout=15000)
    log = document.entry.runs()[0].log_path.read_text()
    assert "where it got to" in log
    assert "failed" not in log


def test_a_failing_run_says_so_and_still_closes_its_log(opened, qtbot,
                                                        monkeypatch):
    window, document = opened
    monkeypatch.setattr(
        ModuleDialog, "ask",
        staticmethod(lambda m, a, parent=None, initial=None:
                     a.coerce({"steps": 1, "interval": 0.0,
                               "fail": True})))
    run_and_wait(window, qtbot, "stub", "count")
    log = document.entry.runs()[0].log_path.read_text()
    assert "asked to fail" in log
    assert "finished" in log


def test_a_module_that_raises_is_reported_not_a_traceback(opened,
                                                          qtbot,
                                                          monkeypatch):
    window, document = opened

    def explode(job):
        raise RuntimeError("the parameter set has no Zn-O pair")

    MODULES.register(Module(
        name="broken", label="Broken", order=850,
        actions=(Action(name="go", label="Go", run=explode),)))
    try:
        window._build_modules_menu()
        run_and_wait(window, qtbot, "broken", "go")
        log = (document.entry.runs()[0].log_path).read_text()
        assert "the run failed: the parameter set has no Zn-O pair" \
            in log
    finally:
        MODULES.unregister("broken")


def test_a_structure_a_module_produced_is_one_undoable_edit(opened,
                                                            qtbot):
    window, document = opened

    def double_the_cell(job):
        from xtal.core import supercell
        from xtal.modules.job import JobResult
        return JobResult(message="doubled",
                         structure=supercell.supercell(
                             job.structure, 2, 1, 1))

    MODULES.register(Module(
        name="doubler", label="Doubler", order=860,
        actions=(Action(name="go", label="Go", run=double_the_cell),)))
    try:
        window._build_modules_menu()
        before = document.structure.lattice.lengths[0]
        run_and_wait(window, qtbot, "doubler", "go")
        assert document.structure.lattice.lengths[0] == \
            pytest.approx(2 * before)
        document.undo()
        assert document.structure.lattice.lengths[0] == \
            pytest.approx(before)
    finally:
        MODULES.unregister("doubler")


def _held_doubler(release):
    """A module that doubles the cell once ``release`` is set, so a
    test can change tabs while it runs."""
    def double_the_cell(job):
        from xtal.core import supercell
        from xtal.modules.job import JobResult
        release.wait(10)
        return JobResult(message="doubled",
                         structure=supercell.supercell(
                             job.structure, 2, 1, 1))

    return Module(
        name="doubler", label="Doubler", order=860,
        actions=(Action(name="go", label="Go", run=double_the_cell),))


def test_a_result_lands_on_the_tab_it_ran_on_with_another_in_front(
        opened, qtbot, tmp_path, quartz):
    """Adoption read the tab in front when the run finished, so a
    DFTB+ optimisation of rutile that finished with quartz in front
    replaced quartz with rutile -- silently, and undoable only from the
    wrong tab."""
    import threading
    window, rutile_doc = opened
    release = threading.Event()
    MODULES.register(_held_doubler(release))
    try:
        window._build_modules_menu()
        before = rutile_doc.structure.lattice.lengths[0]
        window.run_module_action("doubler", "go")
        source = tmp_path / "quartz.cif"
        write_cif(quartz, source)
        quartz_doc = window.open_path(source)
        assert window.current_document() is quartz_doc
        release.set()
        qtbot.waitUntil(lambda: window.module_worker is None,
                        timeout=15000)
        assert rutile_doc.structure.lattice.lengths[0] == \
            pytest.approx(2 * before)
        assert sorted(set(quartz_doc.cell.elements)) == \
            ["O", "Si"]
        assert not quartz_doc.can_undo
    finally:
        release.set()
        MODULES.unregister("doubler")


def test_a_result_for_a_closed_tab_is_reported_not_adopted(
        opened, qtbot, tmp_path, quartz):
    """With the tab it ran on closed, the result has no document of
    its own, and the one in front is not it."""
    import threading
    window, rutile_doc = opened
    release = threading.Event()
    MODULES.register(_held_doubler(release))
    try:
        window._build_modules_menu()
        window.run_module_action("doubler", "go")
        source = tmp_path / "quartz.cif"
        write_cif(quartz, source)
        quartz_doc = window.open_path(source)
        window.close_document(window.documents.index(rutile_doc))
        assert rutile_doc not in window.documents
        release.set()
        qtbot.waitUntil(lambda: window.module_worker is None,
                        timeout=15000)
        assert sorted(set(quartz_doc.cell.elements)) == \
            ["O", "Si"]
        assert not quartz_doc.can_undo
    finally:
        release.set()
        MODULES.unregister("doubler")


def test_a_module_needs_a_structure(window, qtbot, quick):
    """With nothing open there is nothing to run against, and the menu
    entry says so by being disabled."""
    assert not window.actions_["module.stub.count"].isEnabled()
    window.run_module_action("stub", "count")
    assert window.module_worker is None
    assert quick == []


def test_a_document_with_no_workspace_still_runs(window, qtbot, quick,
                                                 tmp_path, rutile):
    """It just leaves nothing behind, which is what this application
    did before there was anywhere to leave anything.

    Reached now only when the default workspace could not be made --
    the window makes one otherwise -- so the state is set here rather
    than being what a fresh window is in.
    """
    window.workspace_shell.workspace = None
    source = tmp_path / "rutile.cif"
    write_cif(rutile, source)
    document = window.open_path(source)
    assert document.entry is None
    run_and_wait(window, qtbot, "stub", "count")
    assert window.module_worker is None


def test_the_stop_button_is_only_live_while_something_runs(opened,
                                                           qtbot,
                                                           quick):
    window, _document = opened
    dock = window.modules_dock
    assert not dock.stop_button.isEnabled()
    run_and_wait(window, qtbot, "stub", "count")
    assert not dock.stop_button.isEnabled()
    assert "counted to 2" in dock.status.text()


def _tree_labels(tree) -> list:
    out = []
    stack = [tree.model_.index(r, 0)
             for r in range(tree.model_.rowCount())]
    while stack:
        index = stack.pop()
        out.append(index.data(Qt.DisplayRole))
        for row in range(tree.model_.rowCount(index)):
            stack.append(tree.model_.index(row, 0, index))
    return out


def test_a_frame_being_played_is_not_something_to_run_against(
        opened, qtbot, quick, tmp_path, rutile):
    """The atoms are showing a trajectory frame, so the geometry a
    module would be handed is not the document's."""
    from xtal.io.trajectory import frame_of, write_trajectory

    window, document = opened
    frames = []
    for step in range(3):
        moved = rutile.copy()
        moved.set_frac(1, [0.3053 + 0.004 * step,
                           0.3053 + 0.004 * step, 0.0])
        frames.append(frame_of(moved, step=step))
    path = tmp_path / "run.extxyz"
    write_trajectory(frames, path)
    window.trajectory_dock.set_document(document)
    window.trajectory_dock.open_path(path)
    assert document.is_playing

    window.run_module_action("stub", "count")
    assert window.module_worker is None
    assert quick == []


def test_an_answered_module_dialog_is_deleted_on_the_gui_thread(
        qtbot, window, monkeypatch):
    """After ``exec`` PySide hands the dialog to Python, so a cycle
    through any of its callbacks would leave it to the cyclic
    collector -- on the run's worker thread, the next to allocate,
    where destroying widgets segfaults.  The form this action gets
    holds no cycle today; deleting it in ``ask`` keeps a later
    callback from adding the crash."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QDialog

    made = []

    def answer(self):
        made.append(self)
        return QDialog.Accepted

    monkeypatch.setattr(ModuleDialog, "exec", answer)
    module, action = MODULES.find("stub.count")
    values = ModuleDialog.ask(module, action, window)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    assert values
    assert not shiboken6.isValid(made[0])
