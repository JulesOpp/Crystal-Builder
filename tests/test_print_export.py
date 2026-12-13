"""File > Export as STL in several colors: the run, headless, and
the one form the window opens for both exports."""

import zipfile

import numpy as np
import pytest

from xtal.core import cellcut, limits, p1
from xtal.core.site import Site
from xtal.io.stl import read_stl
from xtal.modules import MODULES, Job, print3d
from xtal.printing import check


class _Log:
    def __init__(self, path):
        self.path = path
        self.lines = []

    def write(self, text):
        self.lines.append(text)


class _Folder:
    def __init__(self, path):
        self.path = path
        self._log = _Log(path / "run.log")

    def log(self):
        return self._log


def _run(structure, tmp_path, **params):
    folder = tmp_path / "run"
    folder.mkdir(parents=True, exist_ok=True)
    _module, action = MODULES.find("print3d.export")
    values = action.coerce({"output": str(tmp_path / "out" / "model"),
                            "colors": 2, "voxel_size": 0.2,
                            **params})
    job = Job(structure=structure, params=values, folder=_Folder(folder))
    return action.run(job), job


def test_the_export_writes_a_two_part_3mf_and_an_stl_of_each_color(
        tmp_path, halite):
    result, _job = _run(halite, tmp_path, element_colors="Na=2")
    assert result.ok, result.message
    out = tmp_path / "out"
    assert sorted(p.name for p in out.iterdir()) == [
        "model.3mf", "model_color1.stl", "model_color2.stl"]
    with zipfile.ZipFile(out / "model.3mf") as archive:
        assert "Metadata/model_settings.config" in archive.namelist()
    for color in (1, 2):
        report = check.report(*read_stl(out / f"model_color{color}.stl"))
        assert report.ok, report.says()
    assert (tmp_path / "run" / "model.3mf").is_file()


def test_the_two_stls_meet_on_the_same_vertices(tmp_path, halite):
    """What the slicer will check when both are loaded as one object:
    the interface is the same numbers in both files."""
    _run(halite, tmp_path, element_colors="Na=2")
    one, _ = read_stl(tmp_path / "out" / "model_color1.stl")
    two, _ = read_stl(tmp_path / "out" / "model_color2.stl")
    shared = {tuple(v) for v in one} & {tuple(v) for v in two}
    assert len(shared) > 100


def test_an_unassigned_element_is_color_one(halite):
    cut = cellcut.cut_cell(halite)
    colors = print3d.image_colors(cut, {"Na": 2}, {})
    for element, color in zip(cut.elements, colors, strict=True):
        assert color == (2 if element == "Na" else 1)


def test_an_atom_group_choice_overrides_its_elements_color(halite):
    """Color by element, then pick one atom out: every copy of that
    atom in the cut follows it, and no other."""
    cut = cellcut.cut_cell(halite)
    na = [k for k, e in enumerate(p1.expand(halite).elements) if e == "Na"]
    chosen = na[0]
    colors = print3d.image_colors(cut, {"Na": 2}, {chosen: 1})
    for site, element, color in zip(cut.sites, cut.elements, colors,
                                     strict=True):
        if site == chosen:
            assert color == 1
        else:
            assert color == (2 if element == "Na" else 1)


def test_a_badly_written_color_is_refused_before_anything_is_built(
        tmp_path, halite):
    result, _job = _run(halite, tmp_path, element_colors="Na=two")
    assert not result.ok
    assert "NAME=1 to NAME=2" in result.message
    result, _job = _run(halite, tmp_path, element_colors="Qq=2")
    assert not result.ok
    assert not (tmp_path / "out").exists()


def test_a_structure_too_big_for_the_budget_is_meshed_coarser_and_says_so(
        tmp_path, halite):
    result, job = _run(halite, tmp_path, element_colors="Na=2",
                       voxel_size=0.05, max_tris=40000)
    assert result.ok, result.message
    said = "\n".join(job.folder.log().lines)
    assert "coarser than the 0.050 A asked" in said
    assert "0.050 A" not in result.message


def test_bonds_in_a_color_of_their_own_still_fit_the_budget(tmp_path,
                                                           halite):
    """Every stick end inside a ball of another color is an interface
    written twice: estimated at one color's rate, such a print came
    out at twice the budget asked for."""
    result, _job = _run(halite, tmp_path, colors=3, element_colors="Na=2",
                        bonds="3", voxel_size=0.05, max_tris=40000)
    assert result.ok, result.message
    written = sum(len(read_stl(tmp_path / "out" /
                               f"model_color{c}.stl")[1])
                  for c in (1, 2, 3))
    assert 20000 < written <= 40000


def test_a_model_over_the_hard_limit_is_refused_with_a_voxel_that_fits(
        tmp_path, halite):
    result, _job = _run(halite, tmp_path, voxel_size=0.02, max_tris=0)
    assert not result.ok
    assert "fits" in result.message
    assert limits.count(limits.bounds("print")[1]) in result.message


def test_no_destination_is_refused_before_anything_is_built(tmp_path,
                                                           halite):
    result, _job = _run(halite, tmp_path, output="")
    assert not result.ok
    assert "where the 3MF" in result.message


def test_one_color_throughout_writes_one_part_and_says_so(tmp_path,
                                                          halite):
    result, _job = _run(halite, tmp_path, bonds="1")
    assert result.ok, result.message
    assert "nothing is color 2" in result.message
    assert not (tmp_path / "out" / "model_color2.stl").exists()


def _extruders(path):
    """Each part's extruder, as Bambu Studio's and PrusaSlicer's side
    files say it, in the order the model lists the parts."""
    import xml.etree.ElementTree as ET

    from xtal.io.threemf import BAMBU_CONFIG, MODEL_PATH, PRUSA_CONFIG

    ns = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/"
               "2015/02"}
    with zipfile.ZipFile(path) as archive:
        model = ET.fromstring(archive.read(MODEL_PATH))
        bambu = ET.fromstring(archive.read(BAMBU_CONFIG))
        prusa = ET.fromstring(archive.read(PRUSA_CONFIG))
    (item,) = model.findall("m:build/m:item", ns)
    objects = {o.get("id"): o for o in model.iterfind(
        "m:resources/m:object", ns)}
    refs = [c.get("objectid") for c in objects[item.get(
        "objectid")].iterfind("m:components/m:component", ns)]
    (config,) = bambu.findall("object")
    by_part = {q.get("id"): q.find("metadata[@key='extruder']").get(
        "value") for q in config.findall("part")}
    by_object = {o.get("id"): o.find(
        "volume/metadata[@key='extruder']").get("value")
        for o in prusa.findall("object")}
    return ([int(by_part[r]) for r in refs],
            [int(by_object[r]) for r in refs])


def test_three_colors_write_a_three_part_3mf_and_three_stls(tmp_path,
                                                             halite):
    """If this breaks, a third filament is asked for in the form and
    the slicer is never told which part it prints."""
    chlorine = p1.expand(halite).elements.index("Cl")
    result, _job = _run(halite, tmp_path, colors=3,
                        element_colors="Na=2",
                        atom_colors=f"{chlorine}=3")
    assert result.ok, result.message
    assert "3 parts" in result.message
    out = tmp_path / "out"
    assert sorted(p.name for p in out.iterdir()) == [
        "model.3mf", "model_color1.stl", "model_color2.stl",
        "model_color3.stl"]
    assert _extruders(out / "model.3mf") == ([1, 2, 3], [1, 2, 3])
    for color in (1, 2, 3):
        report = check.report(*read_stl(out / f"model_color{color}.stl"))
        assert report.ok, report.says()


def test_an_old_two_color_true_still_runs_two_colors(tmp_path, halite):
    """A remembered form, an old log line and an old command line say
    ``two_color``; dropped, they would print one color through
    Blender, or be refused as an unknown name."""
    from xtal import cli

    _module, action = MODULES.find("print3d.export")
    assert action.coerce({"two_color": True})["colors"] == 2
    assert action.coerce({"two_color": "false"})["colors"] == 1
    assert action.coerce({"two_color": True, "colors": 4})["colors"] == 4
    typed = cli._parsed_params(["two_color=true"], action.params,
                               action.upgraded)
    assert typed == {"colors": 2}

    folder = tmp_path / "run"
    folder.mkdir()
    job = Job(structure=halite, params={
        "output": str(tmp_path / "out" / "model.stl"), "two_color": True,
        "element_colors": "Na=2", "voxel_size": 0.2},
        folder=_Folder(folder))
    result = print3d.export(job)
    assert result.ok, result.message
    assert (tmp_path / "out" / "model.3mf").is_file()
    assert (tmp_path / "out" / "model_color2.stl").is_file()


def test_a_color_above_the_count_is_refused_by_name(tmp_path, halite):
    """A color the count leaves out is a filament the slicer was never
    told about: refused, saying which and how many there are."""
    result, _job = _run(halite, tmp_path, colors=2,
                        element_colors="Na=3")
    assert not result.ok
    assert "'Na=3'" in result.message
    assert "there are 2 colors" in result.message
    result, _job = _run(halite, tmp_path, colors=2, bonds="3")
    assert not result.ok
    assert "bonds in color 3" in result.message
    assert "there are 2 colors" in result.message
    assert not (tmp_path / "out").exists()


def test_bonds_in_their_own_color_print_as_a_separate_part(tmp_path,
                                                           halite):
    """Atoms in color 1 and every bond in color 2: the sticks between
    the balls are a body of their own, closed, meeting the balls."""
    result, _job = _run(halite, tmp_path, colors=2, bonds="2")
    assert result.ok, result.message
    assert "nothing is color" not in result.message
    out = tmp_path / "out"
    assert _extruders(out / "model.3mf") == ([1, 2], [1, 2])
    balls = read_stl(out / "model_color1.stl")
    sticks = read_stl(out / "model_color2.stl")
    for body in (balls, sticks):
        report = check.report(*body)
        assert report.ok, report.says()
    shared = {tuple(v) for v in balls[0]} & {tuple(v) for v in sticks[0]}
    assert len(shared) > 100


def test_more_than_sixteen_colors_is_refused(tmp_path, halite):
    """Clamped to sixteen, a seventeenth color's atoms would be
    printed in a filament nobody asked for."""
    result, _job = _run(halite, tmp_path, colors=print3d.MAX_COLORS + 1)
    assert not result.ok
    assert f"1 to {print3d.MAX_COLORS}" in result.message
    assert not (tmp_path / "out").exists()
    result, _job = _run(halite, tmp_path, colors=print3d.MAX_COLORS,
                        bonds=str(print3d.MAX_COLORS))
    assert result.ok, result.message
    assert "nothing is color 2, 3," in result.message


def test_markers_are_left_out_of_the_print(tmp_path, halite):
    """A centroid placed to measure from is not a ball to print."""
    with_marker = halite.copy()
    with_marker.sites.append(
        Site("X", np.array([0.25, 0.25, 0.25]), label="X1"))
    plain, _ = _run(halite, tmp_path / "a", element_colors="Na=2")
    marked, _ = _run(with_marker, tmp_path / "b", element_colors="Na=2")
    assert plain.ok and marked.ok
    a = read_stl(tmp_path / "a" / "out" / "model_color1.stl")[1]
    b = read_stl(tmp_path / "b" / "out" / "model_color1.stl")[1]
    assert len(a) == len(b)


def test_target_size_scales_the_longest_side_to_millimetres(tmp_path,
                                                            halite):
    _run(halite, tmp_path, element_colors="Na=2", target_size=50.0)
    one, _ = read_stl(tmp_path / "out" / "model_color1.stl")
    two, _ = read_stl(tmp_path / "out" / "model_color2.stl")
    both = np.vstack([one, two])
    assert (both.max(axis=0) - both.min(axis=0)).max() == \
        pytest.approx(50.0, rel=1e-4)


# ---------------------------------------------------------------- window

@pytest.fixture
def window(qtbot, tmp_path):
    pytest.importorskip("pytestqt")
    from PySide6.QtWidgets import QWidget

    from xtalapp.mainwindow import MainWindow
    from xtalapp.settings import AppSettings

    class _Stub(QWidget):
        def __init__(self, document, parent=None):
            super().__init__(parent)
            self.document = document

    settings = AppSettings("CrystalBuilderTest", f"Print{tmp_path.name}")
    settings.clear_window()
    settings.last_directory = str(tmp_path)
    win = MainWindow(viewport_factory=_Stub, settings=settings)
    qtbot.addWidget(win)
    return win


def _open(window, structure):
    document = window.new_document()
    document.set_structure(structure, modified=False)
    return document


def _dialog(window, qtbot, initial=None, colors=2):
    from xtalapp.dialogs import module_dialog

    module, action = MODULES.find("print3d.export")
    initial = {"colors": colors, **(initial or {})}
    dialog = module_dialog(action.dialog)(module, action, window, initial)
    qtbot.addWidget(dialog)
    return dialog


def _rows(table):
    return [table.item(r, 0).text() for r in range(table.rowCount())]


def test_the_dialog_lists_each_element_present_once_metals_in_color_two(
        window, qtbot, halite):
    """A first export with nothing remembered: the elements of the
    cell, once each, the metal already in color 2."""
    _open(window, halite)
    dialog = _dialog(window, qtbot)
    assert sorted(_rows(dialog.elements)) == ["Cl", "Na"]
    colors = dict(item.split("=") for item in
                   dialog.values()["element_colors"].split())
    assert colors == {"Na": "2", "Cl": "1"}
    assert dialog.group_table is None
    assert dialog.output.text().endswith(".3mf")
    assert dialog.form.widgets["element_colors"].isHidden()


def test_the_dialog_starts_from_the_colors_last_used(window, qtbot,
                                                     halite):
    _open(window, halite)
    dialog = _dialog(window, qtbot, {"element_colors": "Na=1 Cl=2"})
    colors = dict(item.split("=") for item in
                   dialog.values()["element_colors"].split())
    assert colors == {"Na": "1", "Cl": "2"}


def test_a_group_set_to_color_two_reaches_the_run_as_its_atoms(
        window, qtbot, halite):
    """The run never sees groups -- they are view state -- so the form
    hands it their atoms, by P1 index."""
    from xtal.core import atom_groups

    document = _open(window, halite)
    cell = p1.expand(halite)
    chlorine = [k for k, e in enumerate(cell.elements) if e == "Cl"][:2]
    document.atom_groups.append(atom_groups.make(
        cell, halite.lattice, chlorine, "two chlorides"))
    dialog = _dialog(window, qtbot)
    assert _rows(dialog.group_table) == ["two chlorides"]
    assert dialog.values()["atom_colors"] == ""
    dialog.group_table.cellWidget(0, 1).setCurrentIndex(2)
    assert dialog.values()["atom_colors"] == " ".join(
        f"{k}=2" for k in sorted(chlorine))


def _blender(monkeypatch, found):
    from xtal.modules import blender
    from xtal.params import Availability

    monkeypatch.setattr(blender, "available", lambda: Availability(
        found, "" if found else "Blender is not installed"))


def _choices(box):
    return [box.itemText(i) for i in range(box.count())]


def test_a_count_of_one_hides_the_colors_and_names_an_stl(
        window, qtbot, halite, monkeypatch):
    """Remesh is Blender's alone, the bonds and colors several colors'
    alone; the path follows the count between .stl and .3mf."""
    _blender(monkeypatch, True)
    _open(window, halite)
    dialog = _dialog(window, qtbot, colors=1)
    hidden = dialog.form.widgets
    assert dialog.output.text().endswith(".stl")
    assert dialog.colors.isHidden() and hidden["bonds"].isHidden()
    assert not hidden["remesh"].isHidden()
    assert not hidden["colors"].isHidden()

    dialog.count.setValue(3)
    assert dialog.output.text().endswith(".3mf")
    assert not dialog.colors.isHidden()
    assert not hidden["bonds"].isHidden()
    assert hidden["remesh"].isHidden()
    assert dialog.values()["colors"] == 3

    dialog.count.setValue(1)
    assert dialog.output.text().endswith(".stl")
    assert dialog.colors.isHidden()
    assert dialog.values()["colors"] == 1


def test_raising_the_count_offers_every_color_in_every_row(
        window, qtbot, halite):
    """A row offering fewer colors than the count is a color nobody
    can choose; one offering more is one the run refuses."""
    from xtal.core import atom_groups

    document = _open(window, halite)
    cell = p1.expand(halite)
    document.atom_groups.append(atom_groups.make(
        cell, halite.lattice, [0], "one atom"))
    # Opened at 1, where the rows are hidden: raising the count must
    # still find the metal in color 2.
    dialog = _dialog(window, qtbot, colors=1)
    dialog.count.setValue(4)
    colors = [f"Color {k}" for k in range(1, 5)]
    for row in range(dialog.elements.rowCount()):
        assert _choices(dialog.elements.cellWidget(row, 1)) == colors
    assert _choices(dialog.group_table.cellWidget(0, 1)) == [
        "As its elements", *colors]
    assert _choices(dialog.form.widgets["bonds"]) == [
        "Half and half", *colors]
    # Each row kept what it had: the metal in 2, the rest in 1.
    values = dialog.values()
    assert sorted(values["element_colors"].split()) == ["Cl=1", "Na=2"]

    dialog.elements.cellWidget(_rows(dialog.elements).index("Cl"),
                               1).setCurrentIndex(3)
    dialog.form.widgets["bonds"].setCurrentIndex(4)
    values = dialog.values()
    assert "Cl=4" in values["element_colors"].split()
    assert values["bonds"] == "4"


def test_lowering_the_count_returns_a_row_above_it_to_its_default(
        window, qtbot, halite):
    """Lowered to 2, a row in color 4 goes back to what it started as
    -- the metal to 2, the rest to 1 -- and so does a group and the
    bonds; a row still inside the count keeps its choice."""
    from xtal.core import atom_groups

    document = _open(window, halite)
    cell = p1.expand(halite)
    document.atom_groups.append(atom_groups.make(
        cell, halite.lattice, [0], "one atom"))
    dialog = _dialog(window, qtbot, colors=4)
    rows = _rows(dialog.elements)
    sodium = dialog.elements.cellWidget(rows.index("Na"), 1)
    chlorine = dialog.elements.cellWidget(rows.index("Cl"), 1)
    group = dialog.group_table.cellWidget(0, 1)
    bonds = dialog.form.widgets["bonds"]
    sodium.setCurrentIndex(3)
    chlorine.setCurrentIndex(1)
    group.setCurrentIndex(4)
    bonds.setCurrentIndex(bonds.findData("3"))

    dialog.count.setValue(2)
    assert sodium.currentText() == "Color 2"
    assert chlorine.currentText() == "Color 2"
    assert group.currentText() == "As its elements"
    assert bonds.currentData() == "half"
    values = dialog.values()
    assert sorted(values["element_colors"].split()) == ["Cl=2", "Na=2"]
    assert values["atom_colors"] == ""

    # At 1 the rows are hidden and unread: through it, nothing is lost.
    dialog.count.setValue(1)
    dialog.count.setValue(2)
    assert _choices(chlorine) == ["Color 1", "Color 2"]
    assert chlorine.currentText() == "Color 2"


def test_without_blender_the_form_opens_and_runs_only_in_colors(
        window, qtbot, halite, monkeypatch):
    """The export in colors needs no Blender, so a missing Blender
    must not keep the form shut -- only Run, until Colors is 2 or
    more, with the reason and the way round it said."""
    from PySide6.QtWidgets import QDialogButtonBox

    _blender(monkeypatch, False)
    _open(window, halite)
    dialog = _dialog(window, qtbot, colors=1)
    run = dialog.buttons.button(QDialogButtonBox.Ok)
    assert not run.isEnabled()
    assert not dialog.no_blender.isHidden()
    assert "Blender is not installed" in dialog.no_blender.text()
    assert "Set Colors to 2 or more" in dialog.no_blender.text()
    dialog.count.setValue(2)
    assert run.isEnabled()
    assert dialog.no_blender.isHidden()


def test_one_color_without_blender_is_refused_saying_two_need_none(
        tmp_path, halite, monkeypatch):
    _blender(monkeypatch, False)
    result, _job = _run(halite, tmp_path, colors=1)
    assert not result.ok
    assert "Blender is not installed" in result.message
    assert "Two colors or more need no Blender" in result.message
    assert not (tmp_path / "out").exists()


def test_the_path_takes_the_suffix_of_what_is_made(tmp_path):
    from pathlib import Path

    assert print3d.with_suffix("a/m.stl", 2) == Path("a/m.3mf")
    assert print3d.with_suffix("a/m.stl", 5) == Path("a/m.3mf")
    assert print3d.with_suffix("a/m.3mf", 1) == Path("a/m.stl")
    assert print3d.with_suffix("a/m.STL", 1) == Path("a/m.STL")
    assert print3d.with_suffix("a/m.v2", 2) == Path("a/m.v2.3mf")


def test_a_path_naming_an_stl_still_writes_a_3mf_in_two_colors(
        tmp_path, halite):
    result, _job = _run(halite, tmp_path, element_colors="Na=2",
                        output=str(tmp_path / "out" / "model.stl"))
    assert result.ok, result.message
    assert (tmp_path / "out" / "model.3mf").is_file()
    assert not (tmp_path / "out" / "model.stl").exists()


def test_file_export_as_stl_runs_three_colors(window, qtbot, halite,
                                              tmp_path, monkeypatch):
    from xtalapp.dialogs.stl_export import PrintExportDialog

    _open(window, halite)
    destination = tmp_path / "salt.3mf"
    seen = {}

    def answer(module, action, parent=None, initial=None):
        seen["action"] = f"{module.name}.{action.name}"
        return action.coerce({"output": str(destination),
                              "colors": 3,
                              "element_colors": "Na=2",
                              "atom_colors": "0=3",
                              "voxel_size": 0.2})
    monkeypatch.setattr(PrintExportDialog, "ask", staticmethod(answer))

    assert "export_two_color" not in window.actions_
    assert window.actions_["export_stl"].isEnabled()
    window.actions_["export_stl"].trigger()
    qtbot.waitUntil(lambda: window.module_worker is None, timeout=30000)
    # What the run said of itself, first: a write refused part way
    # through was once only a missing file here, the reason lost.
    said = window.modules_dock.status.text()
    assert said.startswith("wrote salt.3mf: 3 parts"), said
    assert destination.is_file()
    for color in (1, 2, 3):
        assert (tmp_path / f"salt_color{color}.stl").is_file()
    assert seen["action"] == "print3d.export"
