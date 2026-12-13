"""DFTB+ ▸ Band structure, against a stand-in for DFTB+.

The stand-in reads the input it was given the way DFTB+ would: a mesh
run leaves charges and a Fermi level, a Klines run leaves one KPT block
per point of the path.  So what is tested is our side -- the two
invocations, the charges carried between them, the energies made
relative, the files and the report -- and the real binary's side is in
``tests/data/dftb``.
"""

import json
import re
from pathlib import Path

import numpy as np
import pytest

from tests.conftest_program import write_program
from xtal import Lattice, Structure
from xtal.analysis import kpath
from xtal.modules import MODULES, Job
from xtal.modules import process as process_module

needs_ase = pytest.mark.skipif(not kpath.installed(),
                               reason="Setyawan-Curtarolo needs ASE")

A = 5.431

FAKE = r'''
import pathlib, re, sys
text = pathlib.Path("dftb_in.hsd").read_text()
pathlib.Path("inputs.log").open("a").write(text + "\n=====\n")
if "Klines" in text:
    if "ReadInitialCharges = Yes" in text and \
            not pathlib.Path("charges.bin").exists():
        print("ERROR: no charges.bin", flush=True)
        sys.exit(1)
    block = text.split("Klines {")[1].split("}")[0]
    count = sum(int(line.split()[0]) for line in block.splitlines()
                if line.strip())
    out = []
    for k in range(count):
        out.append(f" KPT {k + 1} SPIN 1 KWEIGHT 1.0")
        for n, (e, occ) in enumerate([(-9.0 + 0.01 * k, 2.0),
                                      (-4.0, 2.0), (-2.5, 0.0),
                                      (1.0, 0.0)]):
            out.append(f"  {n + 1}  {e:.3f}  {occ:.5f}")
        out.append("")
    pathlib.Path("band.out").write_text("\n".join(out))
else:
    pathlib.Path("charges.bin").write_bytes(b"charges")
    for label in re.findall(r'Label = "([^"]+)"', text):
        pathlib.Path(f"{label}.out").write_text(
            " KPT 1 SPIN 1 KWEIGHT 1.0\n  -4.0  1.0\n  -2.5  1.0\n")
    pathlib.Path("detailed.out").write_text(
        "Fermi level:  -0.1250000000 H  -3.4014 eV\n")
print("DFTB+ done", flush=True)
'''


@pytest.fixture
def silicon():
    matrix = np.array([[0, A / 2, A / 2], [A / 2, 0, A / 2],
                       [A / 2, A / 2, 0]])
    return Structure.from_arrays(Lattice(matrix), ["Si", "Si"],
                                 [[0, 0, 0], [0.25, 0.25, 0.25]],
                                 space_group="P1")


@pytest.fixture
def parameters(tmp_path):
    directory = tmp_path / "skf"
    directory.mkdir()
    (directory / "Si-Si.skf").write_text("1.0 10\n")
    return directory


@pytest.fixture
def fake_dftb(tmp_path, monkeypatch):
    process_module.clear_hints()
    script = write_program(tmp_path, "dftb+", FAKE)
    monkeypatch.setenv("XTAL_DFTB", str(script))
    yield script
    process_module.clear_hints()


class _Folder:
    def __init__(self, path):
        self.path = Path(path)

    def log(self):
        return None


def _run(structure, folder, parameters, **params):
    _module, action = MODULES.find("dftb.band-structure")
    values = {"path": "", "density": 10.0,
              "hamiltonian": {"method": "scc",
                              "parameter_directory": str(parameters)}}
    values.update(params)
    return action.run(Job(structure=structure, params=values,
                          folder=folder))


def test_charges_on_a_mesh_then_eigenvalues_along_the_path(
        fake_dftb, silicon, parameters, tmp_path):
    run = tmp_path / "run"
    result = _run(silicon, _Folder(run), parameters)
    assert result.ok, result.detail

    mesh = (run / "scc" / "dftb_in.hsd").read_text()
    path = (run / "bands" / "dftb_in.hsd").read_text()
    assert "SupercellFolding" in mesh
    assert "Klines" in path
    assert "ReadInitialCharges = Yes" in path
    assert re.search(r"MaxSccIterations = 1\b", path)

    bands = result.report.bands[0]
    assert bands.fermi == pytest.approx(-3.4014)
    # Relative to the Fermi level: the highest occupied band was -4.0.
    assert bands.energies[0, 0, 1] == pytest.approx(-4.0 + 3.4014)
    assert len(bands.x) == bands.energies.shape[1]
    assert [label for _x, label in bands.ticks][0] == "Γ"
    assert bands.gap() == pytest.approx((-0.5986, 0.9014), abs=1e-4)
    assert (run / "bands.dat").read_text(
        encoding="utf-8").startswith("# x(1/A)")
    assert (run / "bands.csv").is_file()
    assert result.report.zones[0].runs == \
        kpath.special_path(silicon).runs


def test_a_path_typed_by_the_user_is_the_one_run(fake_dftb, silicon,
                                                 parameters, tmp_path):
    result = _run(silicon, _Folder(tmp_path / "run"), parameters,
                  path="LGX")
    assert result.ok, result.detail
    ticks = [label for _x, label in result.report.bands[0].ticks]
    assert ticks == ["L", "Γ", "X"]


def test_a_path_through_a_point_the_cell_does_not_have_is_refused(
        fake_dftb, silicon, parameters, tmp_path):
    run = tmp_path / "run"
    result = _run(silicon, _Folder(run), parameters, path="GQ")
    assert not result.ok
    assert "not a point" in result.message
    assert not (run / "scc").exists()


def test_non_scc_skips_the_mesh(fake_dftb, silicon, parameters,
                                tmp_path):
    run = tmp_path / "run"
    result = _run(silicon, _Folder(run), parameters,
                  hamiltonian={"method": "non-scc",
                               "parameter_directory": str(parameters)})
    assert result.ok, result.detail
    assert not (run / "scc").exists()
    assert "ReadInitialCharges" not in \
        (run / "bands" / "dftb_in.hsd").read_text()
    # Mid-gap, between -4.0 and -2.5.
    assert result.report.bands[0].fermi == pytest.approx(-3.25)


def test_missing_parameters_are_a_sentence_before_anything_runs(
        fake_dftb, silicon, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    run = tmp_path / "run"
    result = _run(silicon, _Folder(run), empty)
    assert not result.ok
    assert "Si-Si.skf" in result.message
    assert not run.exists()


def test_without_a_workspace_it_still_answers(fake_dftb, silicon,
                                              parameters):
    result = _run(silicon, None, parameters)
    assert result.ok, result.detail
    assert result.report.bands


def _salt(a=5.64):
    """Rock salt in its conventional cell, of the one element the
    stand-in has parameters for: the cell holds four primitive ones."""
    return Structure.from_arrays(
        Lattice.from_parameters(a, a, a, 90, 90, 90), ["Si"],
        [[0, 0, 0]], space_group="Fm-3m")


def test_a_run_on_a_centred_cell_takes_the_crystals_path_in_its_basis(
        fake_dftb, parameters, tmp_path):
    """DFTB+ is given the cell as it is, so its k-points are fractions
    of that cell's vectors.  From the cell's shape alone this was the
    simple-cubic path; in the primitive cell's fractions X would be
    (1/2, 0, 1/2), which is another point here."""
    run = tmp_path / "run"
    result = _run(_salt(), _Folder(run), parameters)
    assert result.ok, result.detail
    zone = result.report.zones[0]
    assert zone.runs == (("G", "X", "U"), ("K", "G", "L", "W", "X"))
    points = dict(zone.points)
    assert points["X"] == pytest.approx((0, 1, 0))
    assert points["L"] == pytest.approx((0.5, 0.5, 0.5))
    block = (run / "bands" / "dftb_in.hsd").read_text()
    ends = [[float(v) for v in line.split()[1:4]] for line in
            block.split("Klines {")[1].split("}")[0].splitlines()
            if line.strip()]
    assert ends[0] == [0, 0, 0]
    assert ends[1] == pytest.approx([0, 1, 0])


def test_the_report_says_whose_path_it_is_and_that_it_is_folded(
        fake_dftb, parameters, tmp_path):
    """A band structure four times folded looks like a crystal with
    four times the bands; the numbers beside it have to say so."""
    report = _run(_salt(), _Folder(tmp_path / "run"), parameters).report
    said = report.as_text()
    assert "HPKOT" in said and "cF2" in said
    assert "folded 4 times" in said
    zone = report.zones[0]
    assert zone.convention == "hpkot"
    assert abs(round(np.linalg.det(zone.to_cell))) == 4
    assert "the cell as given" in (
        tmp_path / "run" / "bands.dat").read_text(encoding="utf-8")


@needs_ase
def test_the_run_takes_the_convention_it_is_given(
        fake_dftb, parameters, tmp_path):
    """The same letters are other paths in the two conventions, so the
    run has to read them in the one the dialog showed."""
    result = _run(_salt(), _Folder(tmp_path / "run"), parameters,
                  convention="setyawan-curtarolo")
    assert result.ok, result.detail
    zone = result.report.zones[0]
    assert zone.convention == "setyawan-curtarolo"
    assert zone.as_text().splitlines()[1] == "path GXWKGLUWLK,UX"


@needs_ase
def test_a_run_without_readable_atoms_credits_the_shape_to_ase(
        fake_dftb, parameters, tmp_path):
    """Where spglib refuses the atoms the path is ASE's, whichever was
    asked for; crediting HPKOT would be a wrong citation."""
    crowded = Structure.from_arrays(
        Lattice.from_parameters(5, 5, 5, 90, 90, 90), ["Si", "Si"],
        [[0, 0, 0], [0, 0, 0.0000001]], space_group="P1")
    assert kpath.special_path(crowded).fallback
    report = _run(crowded, _Folder(tmp_path / "run"), parameters).report
    assert report.zones[0].convention == "setyawan-curtarolo"
    assert "HPKOT" not in report.as_text()


def test_a_zone_saved_before_conventions_still_loads(tmp_path):
    """A report.json written by an earlier version has no convention
    and no primitive cell in it; what it was is the cell's own zone."""
    from xtal.modules.report import Report, Zone, load, save
    now = Zone(title="Brillouin zone", lattice=np.eye(3) * 4,
               points=(("G", (0, 0, 0)), ("X", (0, 0.5, 0))),
               runs=(("G", "X"),), convention="hpkot", bravais="cF2",
               to_cell=((-1, 1, 1), (1, -1, 1), (1, 1, -1)))
    path = save(Report(title="Bands", blocks=(now,)),
                tmp_path / "report.json")
    assert load(path).zones[0].to_cell == now.to_cell
    assert load(path).zones[0].convention == "hpkot"

    data = json.loads(path.read_text(encoding="utf-8"))
    fields = data["report"]["fields"]["blocks"]["tuple"][0]["fields"]
    for name in ("convention", "bravais", "to_cell"):
        del fields[name]
    path.write_text(json.dumps(data), encoding="utf-8")
    old = load(path).zones[0]
    assert old.convention == ""
    assert old.runs == (("G", "X"),)
    assert np.array_equal(old.to_cell, np.eye(3))


# ------------------------------------------------------------ the GUI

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

    settings = AppSettings("CrystalBuilderTest", f"Bands{tmp_path.name}")
    settings.clear_window()
    settings.last_directory = str(tmp_path)
    win = MainWindow(viewport_factory=_Stub, settings=settings)
    qtbot.addWidget(win)
    return win


def test_the_dialog_draws_the_path_and_carries_the_panels_hamiltonian(
        window, qtbot, silicon, parameters):
    from PySide6.QtWidgets import QDialogButtonBox

    from xtalapp.dialogs import module_dialog
    document = window.new_document()
    document.set_structure(silicon, modified=False)
    window.dftb_dock.engine_forms["dftb"].set_values(
        {"method": "scc", "parameter_directory": str(parameters)})
    module, action = MODULES.find("dftb.band-structure")
    dialog = module_dialog(action.dialog)(module, action, window)
    qtbot.addWidget(dialog)

    assert dialog.path_edit.text() == "GXU,KGLWX"
    assert dialog.view.zone is not None
    assert dialog.view.runs == kpath.special_path(silicon).runs
    assert "SCC-DFTB" in dialog.summary.text()
    values = dialog.values()
    assert values["hamiltonian"]["method"] == "scc"
    assert values["hamiltonian"]["parameter_directory"] == \
        str(parameters)

    ok = dialog.buttons.button(QDialogButtonBox.Ok)
    dialog.path_edit.setText("GQ")
    assert not ok.isEnabled()
    assert "not a point" in dialog.status.text()
    dialog.path_edit.setText("LGX")
    assert ok.isEnabled()
    assert dialog.view.runs == (("L", "G", "X"),)


@pytest.fixture
def band_dialog(window, qtbot):
    """The dialog over a structure, as the menu entry makes it."""
    from xtalapp.dialogs.dftb_run import BandStructureDialog

    def over(structure, initial=None):
        window.document_set.new_document(structure, "crystal")
        module, action = MODULES.find("dftb.band-structure")
        dialog = BandStructureDialog(module, action, window, initial)
        qtbot.addWidget(dialog)
        return dialog
    return over


def _ok(dialog):
    from PySide6.QtWidgets import QDialogButtonBox
    return dialog.buttons.button(QDialogButtonBox.Ok)


@needs_ase
def test_the_band_dialog_offers_both_conventions(band_dialog, silicon):
    """Choosing one changes the path, the line and what is run: a box
    that changed the picture alone would run the other's points."""
    dialog = band_dialog(silicon)
    box = dialog.convention_box
    assert [box.itemData(i) for i in range(box.count())] == [
        "auto", "hpkot", "setyawan-curtarolo", "layer"]
    assert box.currentData() == "auto"
    assert "HPKOT" in box.currentText()
    assert "Hinuma" in dialog.citation.text()

    box.setCurrentIndex(box.findData("setyawan-curtarolo"))
    assert dialog.path_edit.text() == "GXWKGLUWLK,UX"
    assert dialog.view.runs == kpath.special_path(
        silicon, "setyawan-curtarolo").runs
    assert "Setyawan" in dialog.citation.text()
    assert dialog.values()["convention"] == "setyawan-curtarolo"


def test_the_band_dialog_gives_mof5_the_fcc_path_in_its_own_basis(
        band_dialog):
    """MOF-5's file holds four primitive cells.  Its path was the
    simple-cubic one, read off a cubic cell; the points are fractions
    of the cell DFTB+ will be given, and the folding is said."""
    from xtal.io import read_cif
    dialog = band_dialog(read_cif("resources/samples/MOF-5.cif"))
    assert dialog.path_edit.text() == "GXU,KGLWX"
    assert dialog.view.points["X"] == pytest.approx((0, 1, 0))
    assert dialog.view.folded_zone is not None
    assert not dialog.note.isHidden()
    assert "folded 4 times" in dialog.note.text()
    assert not dialog.reduce_button.isHidden()


def test_reducing_from_the_band_dialog_reads_the_path_again(
        window, band_dialog):
    """MFU-4l is Fm-3m only to the decimals it was written with: at
    the 1e-5 A the menu's command detects at, reducing it leaves the
    648 atoms as they are.  The path's own tolerance found the four
    cells, so it is the one that has to take them away."""
    from xtal.io import read_cif
    dialog = band_dialog(read_cif("resources/samples/MFU4l.cif"))
    document = window.current_document()
    steps = len(document.stack.done())
    assert dialog.path.folds == 4
    dialog.reduce_button.click()
    assert document.cell.n_atoms == 162
    assert len(document.stack.done()) == steps + 1
    assert dialog.path.folds == 1
    assert dialog.path_edit.text() == "GXU,KGLWX"
    assert dialog.view.points["X"] == pytest.approx(
        dialog.path.in_basis("primitive")["X"])
    assert dialog.view.points["X"] != pytest.approx((0, 1, 0))
    assert dialog.reduce_button.isHidden()
    assert "folded" not in dialog.note.text()


def test_a_primitive_cell_is_not_offered_a_reduction(band_dialog,
                                                     silicon):
    dialog = band_dialog(silicon)
    assert dialog.reduce_button.isHidden()


def test_without_ase_the_bands_are_still_offered(band_dialog, silicon,
                                                 monkeypatch):
    """HPKOT needs no ASE, so an install without it loses one of the
    two conventions and not the whole run."""
    monkeypatch.setattr(kpath, "installed", lambda: False)
    _module, action = MODULES.find("dftb.band-structure")
    assert action.availability()
    dialog = band_dialog(silicon)
    assert _ok(dialog).isEnabled()
    box = dialog.convention_box
    item = box.model().item(box.findData("setyawan-curtarolo"))
    assert not item.isEnabled()
    assert "ASE" in item.toolTip()


@needs_ase
def test_the_band_dialog_credits_ase_where_the_atoms_cannot_be_read(
        band_dialog):
    """CFA-1's disorder is refused by spglib, and the path is then of
    the cell's shape, so it is ASE's and not HPKOT's."""
    from xtal.io import read_cif
    dialog = band_dialog(read_cif("resources/samples/CFA1.cif"))
    assert dialog.path.fallback
    assert "Setyawan" in dialog.citation.text()
    assert "Hinuma" not in dialog.citation.text()
    assert not dialog.convention_box.isEnabled()
    assert "No symmetry could be read" in dialog.note.text()


def test_a_remembered_path_of_another_crystal_is_not_kept(band_dialog,
                                                          silicon):
    """The dialog opens on what was run last, which may have been on
    another crystal; its letters are not points of this one, and the
    dialog would open on an error nobody made."""
    dialog = band_dialog(silicon, {"path": "GMKGALHA,LM,HK"})
    assert dialog.path_edit.text() == "GXU,KGLWX"
    assert _ok(dialog).isEnabled()
    kept = band_dialog(silicon, {"path": "LGX"})
    assert kept.path_edit.text() == "LGX"


def test_a_click_on_the_zone_edits_the_band_path(band_dialog, silicon,
                                                 qtbot):
    """The path can be clicked as in the reciprocal space window.  A
    part of one point is no line to run along, and says so."""
    from PySide6.QtCore import Qt
    dialog = band_dialog(silicon)
    dialog.resize(700, 900)
    dialog.show()
    dialog.path_edit.setText("LG")

    def click(label, modifier=Qt.NoModifier):
        qtbot.mouseClick(dialog.view, Qt.LeftButton, modifier,
                         dialog.view.screen_point(label).toPoint())
    click("K")
    assert dialog.path_edit.text() == "LGK"
    assert dialog.values()["path"] == "LGK"
    click("X", Qt.ShiftModifier)
    assert dialog.path_edit.text() == "LGK,X"
    assert not _ok(dialog).isEnabled()
    click("W")
    assert dialog.path_edit.text() == "LGK,XW"
    assert _ok(dialog).isEnabled()


def test_the_results_draw_the_crystals_zone_round_a_folded_cells(qtbot):
    """X of a conventional fcc cell is outside that cell's own cube,
    so drawn in it the path ran through the air."""
    from xtal.modules.report import Zone
    from xtalapp.docks.results import _zone_widget
    path = kpath.special_path(_salt())
    box = _zone_widget(Zone(
        title="Brillouin zone", lattice=np.eye(3) * 5.64,
        points=tuple(path.points.items()), runs=path.runs,
        convention="hpkot", bravais="cF2", to_cell=path.to_cell))
    qtbot.addWidget(box)
    assert len(box.view.zone.faces) == 14
    assert len(box.view.folded_zone.faces) == 6
    assert "HPKOT" in box.caption.text()
    old = _zone_widget(Zone(lattice=np.eye(3) * 5.64,
                            points=(("G", (0, 0, 0)),)))
    qtbot.addWidget(old)
    assert len(old.view.zone.faces) == 6


def test_the_results_show_the_bands_and_the_zone_and_save_both(
        window, qtbot, fake_dftb, silicon, parameters, tmp_path,
        monkeypatch):
    from xtalapp.dialogs.dftb_run import BandStructureDialog

    # The module is offered only where a parameter set is found, and a
    # checkout without resources/PTBP -- CI's -- has none of its own.
    monkeypatch.setenv("DFTB_PREFIX", str(parameters))
    document = window.new_document()
    document.set_structure(silicon, modified=False)

    def answer(module, action, parent=None, initial=None):
        return {"path": "", "density": 10.0,
                "hamiltonian": {"method": "scc",
                                "parameter_directory": str(parameters)}}
    monkeypatch.setattr(BandStructureDialog, "ask", staticmethod(answer))
    window.run_module_action("dftb", "band-structure")
    qtbot.waitUntil(lambda: window.module_worker is None, timeout=20000)

    dock = window.results_dock
    boxes = [b for b in dock._blocks if hasattr(b, "plot")]
    assert len(boxes) == 1
    box = boxes[0]
    box.low.setValue(-2.0)
    box.high.setValue(3.0)
    assert box.plot.energy_window == (-2.0, 3.0)
    assert any(hasattr(b, "view") for b in dock._blocks)
    written = {p.name for p in document.entry.path.rglob("*.png")}
    assert {"band_structure.png", "brillouin_zone.png"} <= written


def test_the_band_structure_exports_as_numbers_and_as_a_figure(
        tmp_path):
    from xtal.modules.report import Bands
    from xtalapp.bands import export_figure
    bands = Bands(x=np.linspace(0, 1, 5),
                  energies=np.array([[[-1.0, 1.0]] * 5]),
                  ticks=((0.0, "Γ"), (1.0, "X")))
    assert export_figure(bands, tmp_path / "b.dat").read_text(
        encoding="utf-8").count("\n") == 7
    assert export_figure(bands, tmp_path / "b.csv").is_file()
    pytest.importorskip("matplotlib")
    figure = export_figure(bands, tmp_path / "b.svg", (-2.0, 2.0))
    assert "<svg" in figure.read_text(encoding="utf-8")


# ------------------------------------------------------------ a layer

def _silicene(a=3.8, c=18.0):
    """A flat honeycomb of the one element the stand-in has."""
    return Structure.from_arrays(
        Lattice.from_parameters(a, a, c, 90, 90, 120), ["Si"],
        [[1 / 3, 2 / 3, 0.5]], space_group="P6/mmm")


def test_the_bands_of_a_layer_are_run_in_its_plane(
        fake_dftb, parameters, tmp_path):
    """With nothing chosen, as `xtal run` leaves it: the same path the
    window and the dialog open on."""
    run = tmp_path / "run"
    result = _run(_silicene(), _Folder(run), parameters)
    assert result.ok, result.detail
    zone = result.report.zones[0]
    assert zone.runs == (("G", "M", "K", "G"),)
    assert zone.convention == "layer" and zone.plane == (0, 0, 1)
    assert "Layer, in its plane" in result.report.as_text()
    block = (run / "bands" / "dftb_in.hsd").read_text()
    ends = [[float(v) for v in line.split()[1:4]] for line in
            block.split("Klines {")[1].split("}")[0].splitlines()
            if line.strip()]
    assert ends[1] == pytest.approx([0.5, 0, 0])
    assert ends[2] == pytest.approx([1 / 3, 1 / 3, 0], abs=1e-6)


def test_a_layers_bands_can_still_be_run_in_space(
        fake_dftb, parameters, tmp_path):
    result = _run(_silicene(), _Folder(tmp_path / "run"), parameters,
                  convention="hpkot")
    zone = result.report.zones[0]
    assert zone.plane == ()
    assert zone.runs[0] == ("G", "M", "K", "G", "A", "L", "H", "A")


def test_the_band_dialog_opens_a_layer_in_its_plane(band_dialog):
    dialog = band_dialog(_silicene())
    assert dialog.path_edit.text() == "GMKG"
    assert len(dialog.view.zone.faces) == 1
    assert "in its plane" in dialog.convention_box.currentText()
    assert dialog.values()["convention"] == "auto"


def test_the_band_dialog_keeps_the_layer_path_from_a_crystal(
        band_dialog, silicon):
    """What was run last on graphene is remembered, and a crystal has
    no such path: the box goes back to Automatic rather than open on a
    refusal."""
    dialog = band_dialog(silicon, {"convention": "layer"})
    box = dialog.convention_box
    assert not box.model().item(box.findData("layer")).isEnabled()
    assert box.currentData() == "auto"
    assert dialog.path_edit.text() == "GXU,KGLWX"


def test_the_results_draw_a_layers_zone_flat(qtbot, tmp_path):
    from xtal.modules.report import Report, Zone, load, save
    from xtalapp.docks.results import _zone_widget
    path = kpath.special_path(_silicene())
    block = Zone(
        title="Brillouin zone",
        lattice=np.asarray(path.cell.matrix, float),
        points=tuple(path.points.items()), runs=path.runs,
        convention="layer", bravais="hp", to_cell=path.to_cell,
        plane=path.sheet.plane)
    again = load(save(Report(title="Bands", blocks=(block,)),
                      tmp_path / "report.json")).zones[0]
    assert again.plane == (0, 0, 1)
    box = _zone_widget(again)
    qtbot.addWidget(box)
    assert len(box.view.zone.faces) == 1
    assert box.view.folded_zone is None
