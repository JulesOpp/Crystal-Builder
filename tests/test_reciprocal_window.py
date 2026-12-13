"""The reciprocal space window: a crystal's zone, its path, and the
coordinates in whichever cell they are wanted in."""

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

from xtal import Lattice, Structure  # noqa: E402
from xtal.analysis import kpath  # noqa: E402
from xtal.io import read_cif  # noqa: E402
from xtalapp.mainwindow import MainWindow  # noqa: E402
from xtalapp.reciprocal import window as reciprocal  # noqa: E402
from xtalapp.reciprocal.point import AddPointDialog, problem_with  # noqa: E402
from xtalapp.settings import AppSettings  # noqa: E402


class _Stub(QWidget):
    def __init__(self, document, parent=None):
        super().__init__(parent)
        self.document = document


@pytest.fixture
def window(qtbot, tmp_path):
    settings = AppSettings("CrystalBuilderTest", f"Recip{tmp_path.name}")
    settings.clear_window()
    settings.last_directory = str(tmp_path)
    win = MainWindow(viewport_factory=_Stub, settings=settings)
    qtbot.addWidget(win)
    return win


@pytest.fixture
def space(window):
    """The window over a structure, opened as a person opens it."""
    def over(structure, name="crystal"):
        window.document_set.new_document(structure, name)
        window.actions_["reciprocal_space"].trigger()
        return window.open_reciprocal_space()
    return over


def _column(table, column) -> list[str]:
    return [table.item(row, column).text()
            for row in range(table.rowCount())]


def _click(qtbot, view, label, modifier=Qt.NoModifier):
    qtbot.mouseClick(view, Qt.LeftButton, modifier,
                     view.screen_point(label).toPoint())


# ----------------------------------------------------------------------
#  One window for one document
# ----------------------------------------------------------------------

def test_reciprocal_space_opens_over_the_tab_in_front(
        window, space, halite, rutile):
    """It shows the crystal it was opened over, and goes on showing it
    when another tab is brought forward: the point of a second window
    is that the two can be side by side."""
    assert not window.actions_["reciprocal_space"].isEnabled()
    first = space(halite, "salt")
    assert first.isVisible()
    assert "salt" in first.windowTitle()
    assert first.path.bravais == "cF2"
    assert first.path_edit.text() == "GXU,KGLWX"
    assert window.open_reciprocal_space() is first

    second = space(rutile, "rutile")
    assert second is not first
    assert second.path.bravais == "tP1"
    assert first.path.bravais == "cF2"


def test_the_window_closes_with_its_document(window, space, halite, rutile):
    """A zone whose crystal is no longer open is of nothing, and its
    Export would write a path for a file that is not there to run."""
    first, second = space(halite), space(rutile)
    window.document_set.close_document(0)
    assert not first.isVisible()
    assert second.isVisible()
    window.document_set.close_all(force=True)
    assert not second.isVisible()
    assert not window._reciprocal


def test_editing_the_cell_redraws_the_zone_without_an_undo_step(
        window, space, qtbot, halite):
    shown = space(halite)
    document = window.current_document()
    before = shown.view.reciprocal.copy()
    document.set_lattice(Lattice.cubic(6.0), keep="fractional")
    qtbot.waitUntil(
        lambda: not np.allclose(shown.view.reciprocal, before))
    assert shown.path.cell.parameters[0] == pytest.approx(6.0)
    document.undo()
    assert not document.can_undo
    qtbot.waitUntil(lambda: np.allclose(shown.view.reciprocal, before))


def test_a_path_of_ones_own_survives_an_edit_that_keeps_its_points(
        window, space, qtbot, halite):
    """The crystal is read again after every edit, and a path somebody
    clicked together must not go back to the recommended one each
    time."""
    shown = space(halite)
    shown.set_text("GLW")
    window.current_document().set_lattice(Lattice.cubic(6.0),
                                          keep="fractional")
    qtbot.waitUntil(
        lambda: shown.path.cell.parameters[0] == pytest.approx(6.0))
    assert shown.path_edit.text() == "GLW"
    assert shown.view.runs == (("G", "L", "W"),)


def test_a_path_whose_points_are_gone_gives_way_and_says_so(
        window, space, qtbot, halite):
    shown = space(halite)
    shown.set_text("GLW")
    window.current_document().set_lattice(
        Lattice.from_parameters(5.0, 5.6, 6.2, 90, 90, 90),
        keep="fractional")
    qtbot.waitUntil(lambda: shown.path.bravais.startswith("oF"))
    assert shown.path_edit.text() == shown.recommended.text
    assert "recommended" in shown.statusBar().currentMessage()


def test_a_window_put_away_is_right_when_it_comes_back(
        window, space, halite):
    """It does not follow edits nobody is looking at, so it has to
    catch up before anything is read or written from it."""
    shown = space(halite)
    shown.close()
    window.current_document().set_lattice(Lattice.cubic(6.0),
                                          keep="fractional")
    assert window.open_reciprocal_space() is shown
    assert shown.path.cell.parameters[0] == pytest.approx(6.0)


# ----------------------------------------------------------------------
#  Which cell the numbers are of
# ----------------------------------------------------------------------

def test_the_basis_box_changes_every_coordinate_and_the_note(
        space, halite):
    """fcc X is (0, 1, 0) in the conventional cell and (1/2, 0, 1/2)
    in the primitive one.  Both are right, and only beside the cell
    they are of."""
    shown = space(halite)
    assert shown.basis == "cell"
    assert [shown.basis_box.itemText(i) for i in range(2)] == [
        "This cell (8 atoms)", "Standard primitive cell (2 atoms)"]
    points = dict(zip(_column(shown.table, 0), _column(shown.table, 1),
                      strict=True))
    assert points["X"] == "0, 1, 0"
    assert "folded 4 times" in shown.note.text()
    assert not shown.note.isHidden()
    lengths = _column(shown.lattice_table, 4)
    assert lengths[0] == "5.6402"

    shown.basis_box.setCurrentIndex(1)
    points = dict(zip(_column(shown.table, 0), _column(shown.table, 1),
                      strict=True))
    assert points["X"] == "0.5, 0, 0.5"
    assert "folded" not in shown.note.text()
    assert shown.note.isHidden()
    assert _column(shown.lattice_table, 4)[0] == "3.9882"
    # The arrows on the zone are the ones the table lists.
    assert np.linalg.norm(shown.view.arrows, axis=1) == pytest.approx(
        np.linalg.norm(kpath.reciprocal(shown.path.primitive), axis=1))


def test_a_primitive_cell_has_one_basis_to_choose(space, rutile):
    """Two entries giving the same numbers ask a question with no
    answer."""
    shown = space(rutile)
    assert not shown.basis_box.isEnabled()
    assert shown.note.isHidden()
    assert not shown.primitive_button.isEnabled()


def test_the_two_pi_box_scales_the_reciprocal_vectors_alone(space, halite):
    """Off is the crystallographer's 1/d.  The k-points keep the 2 pi
    either way, as every band structure's axis does."""
    shown = space(halite)
    cartesian = _column(shown.table, 2)
    assert not shown.two_pi.isChecked()
    assert _column(shown.lattice_table, 4)[3] == "0.1773"
    shown.two_pi.setChecked(True)
    assert _column(shown.lattice_table, 4)[3] == "1.114"
    assert _column(shown.table, 2) == cartesian


def test_atoms_that_cannot_be_read_say_so_and_still_show_a_zone(space):
    stacked = Structure.from_arrays(
        Lattice.cubic(4.0), ["Na", "Cl"],
        [[0.0, 0.0, 0.0], [0.001, 0.0, 0.0]], space_group="P1")
    shown = space(stacked)
    assert "Prepare for simulation" in shown.note.text()
    # The path is then ASE's over the cell's shape, whichever
    # convention was asked for, and that is whom to cite.
    assert "Hinuma" not in shown.citation.text()
    assert not shown.convention_box.isEnabled()
    assert shown.view.zone is not None
    assert not shown.basis_box.isEnabled()
    assert not shown.primitive_button.isEnabled()


# ----------------------------------------------------------------------
#  The path
# ----------------------------------------------------------------------

def test_the_text_the_zone_and_the_table_are_one_path(
        space, qtbot, halite):
    shown = space(halite)
    shown.set_text("GX")
    assert shown.view.runs == (("G", "X"),)
    _click(qtbot, shown.view, "L")
    assert shown.path_edit.text() == "GXL"
    assert _column(shown.table, 0) == ["Γ", "X", "L"]
    _click(qtbot, shown.view, "W", Qt.ShiftModifier)
    assert shown.path_edit.text() == "GXL,W"
    # Half a segment is no path any code can read yet.
    assert not shown.export_button.isEnabled()
    assert "one point" in shown.path_note.text()
    _click(qtbot, shown.view, "L")
    assert shown.path_edit.text() == "GXL,WL"
    assert shown.export_button.isEnabled()
    assert shown.path_note.isHidden()
    shown.recommended_button.click()
    assert shown.path_edit.text() == "GXU,KGLWX"


def test_text_that_is_no_path_is_said_and_not_exported(space, halite):
    shown = space(halite)
    shown.set_text("GQ")
    assert "'Q' is not a point" in shown.path_note.text()
    assert not shown.export_button.isEnabled()
    assert not shown.copy_button.isEnabled()
    shown.set_text("GL")
    assert shown.path_note.isHidden()
    assert shown.export_button.isEnabled()


def test_backspacing_the_whole_path_leaves_somewhere_to_start(
        space, qtbot, halite):
    shown = space(halite)
    shown.set_text("GX")
    for _ in range(2):
        qtbot.keyClick(shown.view, Qt.Key_Backspace)
    assert shown.path_edit.text() == ""
    assert shown.table.rowCount() == 0
    assert not shown.export_button.isEnabled()
    _click(qtbot, shown.view, "L")
    assert shown.path_edit.text() == "L"


def test_no_coordinate_is_cut_short(space, quartz):
    """K of a hexagonal crystal is 0.3333, 0.3333, 0, and a table that
    showed 0.3333, 0.33... showed nothing anyone could copy."""
    shown = space(quartz)
    shown.resize(700, 600)
    for column in range(shown.table.columnCount()):
        assert shown.table.columnWidth(column) >= \
            shown.table.sizeHintForColumn(column)


def test_choosing_a_row_marks_its_point(space, halite):
    shown = space(halite)
    shown.table.selectRow(1)
    assert shown.view.selected == "X"


def test_a_custom_point_can_be_put_on_the_path(
        space, qtbot, halite, monkeypatch):
    """Given in either basis and shown in both: a point half way to X
    is (0, 1/2, 0) of this cell whichever it was typed in."""
    shown = space(halite)
    monkeypatch.setattr(
        AddPointDialog, "ask",
        staticmethod(lambda *_a: ("P", (0.25, 0.0, 0.25), "primitive")))
    shown.add_button.click()
    assert shown.path.points["P"] == pytest.approx((0, 0.5, 0))
    shown.set_text("GPL")
    assert _column(shown.table, 1)[1] == "0, 0.5, 0"
    shown.basis_box.setCurrentIndex(1)
    assert _column(shown.table, 1)[1] == "0.25, 0, 0.25"
    _click(qtbot, shown.view, "P")
    assert shown.path_edit.text() == "GPLP"
    shown.remove_button.click()
    assert "P" not in shown.path.points
    assert shown.path_edit.text() == shown.recommended.text


def test_a_custom_point_keeps_its_place_in_the_cell_it_was_given_in(
        window, space, qtbot, halite, monkeypatch):
    shown = space(halite)
    monkeypatch.setattr(
        AddPointDialog, "ask",
        staticmethod(lambda *_a: ("P", (0.0, 0.5, 0.0), "cell")))
    shown.add_button.click()
    window.current_document().set_lattice(Lattice.cubic(6.0),
                                          keep="fractional")
    qtbot.waitUntil(
        lambda: shown.path.cell.parameters[0] == pytest.approx(6.0))
    assert shown.path.points["P"] == pytest.approx((0, 0.5, 0))


def test_a_points_name_must_not_change_how_a_path_reads():
    """The path is letters run together and read longest name first,
    so a point called GX would be what G then X had meant."""
    points = {"G": (0, 0, 0), "X": (0, 1, 0), "K_2": (1, 0, 0)}
    assert not problem_with("P", points)
    assert not problem_with("X1", points)
    assert not problem_with("X_3", points)
    assert "already" in problem_with("X", points)
    for name in ("GX", "", "1", "P Q", "P,", "Pt"):
        assert problem_with(name, points), name


def test_the_point_dialog_reads_fractions_and_halves(qtbot, halite):
    dialog = AddPointDialog(kpath.special_path(halite), "primitive")
    qtbot.addWidget(dialog)
    dialog.name.setText("P")
    for box, text in zip(dialog.numbers, ("1/4", "0", ".25"), strict=True):
        box.setText(text)
    assert dialog.answer() == ("P", (0.25, 0.0, 0.25), "primitive")
    assert dialog.ok.isEnabled()
    dialog.numbers[0].setText("1/0")
    assert not dialog.ok.isEnabled()
    dialog.numbers[0].setText("nan")
    assert not dialog.ok.isEnabled()


def test_the_convention_box_changes_whose_path_it_is(space, halite):
    pytest.importorskip("ase")
    shown = space(halite)
    assert "Hinuma" in shown.citation.text()
    _take(shown.convention_box, "setyawan-curtarolo")
    assert shown.path.convention == "setyawan-curtarolo"
    assert shown.path_edit.text() == "GXWKGLUWLK,UX"
    assert "Setyawan" in shown.citation.text()


def test_time_reversal_is_asked_only_where_it_matters(
        space, halite, quartz):
    """With an inversion centre the bands at -k are those at k, and a
    box that does nothing reads as broken."""
    assert not space(halite).time_reversal.isEnabled()
    shown = space(quartz)
    assert shown.time_reversal.isEnabled()
    assert "K'" not in shown.path.points
    shown.time_reversal.setChecked(False)
    assert "K'" in shown.path.points
    assert "K'" in shown.path_edit.text()


def test_the_density_changes_the_samples(space, halite):
    shown = space(halite)
    before = [int(v) for v in _column(shown.table, 4) if v.isdigit()]
    shown.density.setValue(2 * shown.density.value())
    after = [int(v) for v in _column(shown.table, 4) if v.isdigit()]
    assert sum(after) > 1.8 * sum(before)


# ----------------------------------------------------------------------
#  Taking it away
# ----------------------------------------------------------------------

@pytest.fixture
def folder(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(reciprocal.QFileDialog, "getExistingDirectory",
                        lambda *_a, **_k: str(out))
    return out


def _choose(shown, name):
    shown.format_box.setCurrentIndex(shown.format_box.findData(name))


def test_export_in_the_primitive_basis_writes_the_cell_too(
        space, folder, halite):
    shown = space(halite, "salt")
    _choose(shown, "qe")
    shown.basis_box.setCurrentIndex(1)
    shown.export_button.click()
    assert {p.name for p in folder.iterdir()} == {
        "salt_kpath.in", "salt_primitive.cif"}
    assert "K_POINTS crystal_b" in (folder / "salt_kpath.in").read_text()
    written = read_cif(folder / "salt_primitive.cif")
    # A CIF holds the cell's shape and not which way it is turned.
    assert written.lattice.parameters == pytest.approx(
        shown.path.primitive.parameters, abs=1e-3)
    said = shown.statusBar().currentMessage()
    assert "salt_kpath.in" in said and "salt_primitive.cif" in said


def test_export_in_this_cell_writes_the_path_alone(space, folder, halite):
    shown = space(halite, "salt")
    _choose(shown, "vasp")
    assert "KPOINTS" in shown.format_note.text()
    shown.export_button.click()
    assert [p.name for p in folder.iterdir()] == ["salt_KPOINTS"]


def test_an_export_asks_before_it_replaces_a_file(
        space, folder, halite, monkeypatch):
    """A folder is chosen and not a name, so nothing else would say
    that last week's path is in it."""
    shown = space(halite, "salt")
    _choose(shown, "qe")
    (folder / "salt_kpath.in").write_text("mine")
    asked = []

    def answer(_parent, _title, text, *_rest):
        asked.append(text)
        return QMessageBox.No
    monkeypatch.setattr(QMessageBox, "question", staticmethod(answer))
    shown.export_button.click()
    assert "salt_kpath.in" in asked[0]
    assert (folder / "salt_kpath.in").read_text() == "mine"


def test_an_export_right_after_an_edit_is_of_the_edited_crystal(
        window, space, folder, halite):
    """The zone follows an edit a moment later, so that a drag does
    not work it out at every step; a file must not be caught in that
    moment."""
    shown = space(halite, "salt")
    _choose(shown, "qe")
    window.current_document().set_lattice(Lattice.cubic(6.0),
                                          keep="fractional")
    shown.export_button.click()
    assert "a=6.0000" in (folder / "salt_kpath.in").read_text()


def test_copy_puts_the_table_on_the_clipboard(space, halite):
    shown = space(halite)
    shown.copy_button.click()
    rows = QApplication.clipboard().text().splitlines()
    assert rows[0].startswith("label,k1,k2,k3")
    assert len(rows) == 1 + shown.table.rowCount()
    assert "the cell as given" in rows[1]


def test_open_primitive_cell_leaves_this_tab_unchanged(
        window, space, halite):
    """Reducing the tab in front would lose its bonds, its hidden
    atoms and its groups for the sake of a file to calculate on."""
    shown = space(halite, "salt")
    document = window.current_document()
    structure, sites = document.structure, document.structure.n_sites
    shown.primitive_button.click()
    assert len(window.documents) == 2
    opened = window.current_document()
    assert opened is not document
    assert opened.structure.lattice.almost_equal(shown.path.primitive, 1e-4)
    assert opened.cell.n_atoms == 2
    assert opened.path.name == "salt-primitive.cif"
    assert document.structure is structure
    assert structure.n_sites == sites
    assert not document.can_undo and not document.modified
    assert shown.document is document


# ----------------------------------------------------------------------
#  A layer
# ----------------------------------------------------------------------

def _take(box, name):
    box.setCurrentIndex(box.findData(name))


def test_a_layer_opens_on_the_path_in_its_plane(space, graphene):
    shown = space(graphene)
    assert shown.path_edit.text() == "GMKG"
    assert len(shown.view.zone.faces) == 1
    assert shown.convention_box.currentData() == "auto"
    assert "in its plane" in shown.convention_box.currentText()
    assert "15.00 Å of vacuum" in shown.layer_hint.text()
    assert not shown.layer_hint.isHidden()
    assert "1/Å²" in shown.volumes.text()
    assert "hp" in shown.group.text()
    assert shown.note.isHidden()
    # And the crystal's is a choice away, solid again.
    _take(shown.convention_box, "hpkot")
    assert shown.path_edit.text() == "GMKGALHA,LM,HK"
    assert len(shown.view.zone.faces) == 8


def test_a_stack_is_offered_its_sheets_path(space):
    """NiHITP opens on its own path, along c and all, and a line says
    the other one is there: in a closed box nobody would find it."""
    shown = space(read_cif("resources/samples/NiHITP.cif"))
    assert shown.path_edit.text() == "GMKGALHA,LM,HK"
    assert "3.24 Å" in shown.layer_hint.text()
    assert "Convention" in shown.layer_hint.text()
    _take(shown.convention_box, "layer")
    assert shown.path_edit.text() == "GMKG"
    assert len(shown.view.zone.faces) == 1
    assert "stacked" in shown.note.text()


def test_a_crystal_is_not_offered_a_layers_path(space, halite):
    shown = space(halite)
    box = shown.convention_box
    item = box.model().item(box.findData("layer"))
    assert not item.isEnabled()
    assert "not a layer" in item.toolTip()
    assert shown.layer_hint.isHidden()
    assert "HPKOT" in box.currentText()


def test_vacuum_put_over_a_stack_moves_it_to_the_plane(
        window, space, qtbot):
    """Automatic follows the structure: graphite's one cell with c
    made long is two sheets on their own."""
    shown = space(Structure.from_arrays(
        Lattice.from_parameters(2.46, 2.46, 3.35, 90, 90, 120), ["C"],
        [[1 / 3, 2 / 3, 0.5]], space_group="P6/mmm"))
    assert not shown.path.flat
    window.current_document().set_lattice(
        Lattice.from_parameters(2.46, 2.46, 15, 90, 90, 120),
        keep="fractional")
    qtbot.waitUntil(lambda: shown.path.flat)
    assert shown.path_edit.text() == "GMKG"


def test_a_layer_chosen_and_then_gone_says_why_there_is_no_path(
        window, space, qtbot, graphene):
    shown = space(graphene)
    _take(shown.convention_box, "layer")
    window.current_document().set_lattice(Lattice.cubic(2.2),
                                          keep="fractional")
    qtbot.waitUntil(lambda: shown.path is None)
    assert "not a layer" in shown.note.text()
    assert not shown.export_button.isEnabled()
    _take(shown.convention_box, "auto")
    assert shown.path is not None


def test_exporting_a_folded_layer_writes_its_primitive_cell(
        space, graphene, folder):
    from xtal.core.supercell import supercell
    big = supercell(graphene, 2, 2, 1)
    shown = space(big, "sheet")
    shown.basis_box.setCurrentIndex(1)
    shown.export()
    made = {p.suffix: p for p in folder.iterdir()}
    assert "Layer, in its plane" in made[".in"].read_text()
    assert len(read_cif(made[".cif"]).sites) == 2
