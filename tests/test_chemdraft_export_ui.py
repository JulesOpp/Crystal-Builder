"""The window's doors to ChemDraft and ChemDraw.

File > Export to ChemDraft... writes the exchange CIF beside the
structure with the window's camera in it, and Export Image's CDXML is
written through the live camera.  Both are the view the person was
looking at; a fixed axis would still write a plausible file, which is
what these hold against.
"""

from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QWidget  # noqa: E402

from xtal.core.site import Site  # noqa: E402
from xtal.io import write_cif  # noqa: E402
from xtal.io.cif_reader import read_cif_string  # noqa: E402
from xtalapp.mainwindow import MainWindow  # noqa: E402
from xtalapp.settings import AppSettings  # noqa: E402

#: Where the stub's camera looks, and its up: down b, c up -- not any
#: view a window opens with, so a file that has it got it from here.
LOOKING = (np.array([0.0, -1.0, 0.0]), np.array([0.0, 0.0, 1.0]), False)


class _Camera(QWidget):
    """A viewport whose camera is turned and can be read."""

    def __init__(self, document, parent=None):
        super().__init__(parent)
        self.document = document

    def camera_state(self):
        return LOOKING


@pytest.fixture
def window(qtbot, tmp_path):
    settings = AppSettings("CrystalBuilderTest", f"Draft{tmp_path.name}")
    settings.clear_window()
    settings.last_directory = str(tmp_path)
    win = MainWindow(viewport_factory=_Camera, settings=settings)
    qtbot.addWidget(win)
    return win


def _block(path):
    return read_cif_string(path.read_text())


def test_export_to_chemdraft_writes_beside_the_entry_and_says_what_was_left_out(  # noqa: E501
        window, rutile, tmp_path):
    """Into the workspace entry, named for the file and never asked
    where; the status bar names the marker the file does not carry."""
    rutile.add_site(Site("X", (0.25, 0.25, 0.25), label="X1"))
    source = tmp_path / "rutile.cif"
    write_cif(rutile, source)
    document = window.open_path(source)
    assert window.actions_["export_chemdraft"].isEnabled()

    window.actions_["export_chemdraft"].trigger()

    written = document.entry.path / "rutile.chemdraft.cif"
    assert written.exists()
    text = written.read_text()
    assert "_xtal_cell_atom_id" in text
    message = window.statusBar().currentMessage()
    assert "rutile.chemdraft.cif" in message
    assert "1 marker" in message


def test_the_windows_camera_reaches_the_chemdraft_file(window, rutile,
                                                       tmp_path):
    """The view tags are the camera the person left the window at --
    looking down b with c up, in perspective -- not a default."""
    source = tmp_path / "rutile.cif"
    write_cif(rutile, source)
    document = window.open_path(source)
    window.export_chemdraft()
    text = (document.entry.path / "rutile.chemdraft.cif").read_text()
    assert "_xtal_view_direction '0.000000 -1.000000 0.000000'" in text
    assert "_xtal_view_up '0.000000 0.000000 1.000000'" in text
    assert "_xtal_view_projection perspective" in text


def test_export_to_chemdraft_is_greyed_with_nothing_open(window):
    assert not window.actions_["export_chemdraft"].isEnabled()


def test_the_cdxml_export_writes_through_the_live_camera(dry_ice,
                                                         tmp_path):
    """``ViewportWidget.save_cdxml`` reads the camera the way the SVG
    export does: turn it, and the atoms land elsewhere on the page,
    exactly where :func:`projection_for` puts them."""
    pytest.importorskip("vtkmodules")
    from xtal.io import cdxml
    from xtal.view.builder import build_scene
    from xtal.view.settings import ViewSettings
    from xtalapp.viewport.vtk_scene import VtkScene, projection_for
    from xtalapp.viewport.widget import ViewportWidget

    model = build_scene(dry_ice, ViewSettings())
    scene = VtkScene()
    scene.set_model(model)
    scene.reset_camera()
    size = (400, 300)
    window = SimpleNamespace(GetSize=lambda: size)
    fake = SimpleNamespace(
        scene=scene, model=model,
        document=SimpleNamespace(structure=dry_ice,
                                 hidden_mask=lambda: None),
        _interactor=SimpleNamespace(GetRenderWindow=lambda: window))

    written = []
    for direction in ([0.0, 0.0, -1.0], [1.0, 0.3, 0.2]):
        scene.look_along(direction)
        scene.renderer.ResetCamera()
        path = tmp_path / f"view{len(written)}.cdxml"
        assert ViewportWidget.save_cdxml(fake, path) == path
        expected = cdxml.cdxml_string(
            model, projection_for(scene.renderer, size), dry_ice)
        assert path.read_text() == expected
        assert fake.last_summary.atoms > 0
        written.append(path.read_text())
    assert written[0] != written[1]


# -- File > Send to ChemDraft ------------------------------------------

class _Drawing(_Camera):
    """A viewport that writes its view as CDXML, as the real one does."""

    def save_cdxml(self, path):
        path.write_text("<CDXML/>")
        self.last_summary = SimpleNamespace(text="12 atoms drawn")
        return path


@pytest.fixture
def drawing(qtbot, tmp_path):
    settings = AppSettings("CrystalBuilderTest", f"Send{tmp_path.name}")
    settings.clear_window()
    settings.last_directory = str(tmp_path)
    win = MainWindow(viewport_factory=_Drawing, settings=settings)
    qtbot.addWidget(win)
    return win


@pytest.fixture
def installed(monkeypatch, tmp_path):
    """ChemDraft 1.2.4 is found, and what it is asked to open is
    recorded instead of opened."""
    from xtal import chemdraft
    opened = []
    app = chemdraft.ChemDraft(tmp_path / "ChemDraft.app", "1.2.4")
    monkeypatch.setattr(chemdraft, "find_chemdraft",
                        lambda hint=None, system=None: app)
    monkeypatch.setattr(chemdraft, "launch",
                        lambda found, file, system=None:
                        opened.append((found, file)))
    return SimpleNamespace(app=app, opened=opened)


def _open(window, structure, tmp_path):
    source = tmp_path / "structure.cif"
    write_cif(structure, source)
    return window.open_path(source)


def test_send_to_chemdraft_opens_the_cdxml_with_the_app(
        drawing, installed, rutile, tmp_path):
    """Written into the entry's chemdraft folder, where Send back has
    somewhere real to point, and handed to that ChemDraft."""
    document = _open(drawing, rutile, tmp_path)
    drawing._refresh_chemdraft()
    assert drawing.actions_["send_chemdraft"].isEnabled()

    drawing.actions_["send_chemdraft"].trigger()

    target = document.entry.path / "chemdraft" / "structure.cdxml"
    assert target.read_text() == "<CDXML/>"
    assert installed.opened == [(installed.app, target)]
    assert "12 atoms drawn" in drawing.statusBar().currentMessage()


@pytest.mark.parametrize("key", ["send_chemdraft_xyz",
                                 "send_chemdraft_cif"])
def test_a_gated_send_is_greyed_naming_why_while_the_gate_is_unnamed(
        drawing, installed, rutile, tmp_path, key):
    """Greyed and still there, saying it is ChemDraft that does not
    read the file yet -- never hidden."""
    _open(drawing, rutile, tmp_path)
    drawing._refresh_chemdraft()
    action = drawing.actions_[key]
    assert not action.isEnabled()
    assert "does not read" in action.toolTip()
    assert action.statusTip() == action.toolTip()


@pytest.mark.parametrize("key", ["send_chemdraft", "send_chemdraft_xyz",
                                 "send_chemdraft_cif"])
def test_every_send_is_greyed_naming_why_without_chemdraft(
        drawing, monkeypatch, rutile, tmp_path, key):
    from xtal import chemdraft
    monkeypatch.setattr(chemdraft, "find_chemdraft",
                        lambda hint=None, system=None: None)
    _open(drawing, rutile, tmp_path)
    drawing._refresh_chemdraft()
    assert not drawing.actions_[key].isEnabled()
    assert "not found" in drawing.actions_[key].toolTip()


@pytest.mark.parametrize("constant", ["READS_XYZ", "READS_CIF"])
def test_a_gated_send_is_greyed_naming_the_version_it_needs(
        drawing, installed, monkeypatch, rutile, tmp_path, constant):
    from xtal import chemdraft
    monkeypatch.setattr(chemdraft, constant, "1.5")
    _open(drawing, rutile, tmp_path)
    drawing._refresh_chemdraft()
    key = {"READS_XYZ": "send_chemdraft_xyz",
           "READS_CIF": "send_chemdraft_cif"}[constant]
    assert not drawing.actions_[key].isEnabled()
    assert "from 1.5; this one is 1.2.4" in \
        drawing.actions_[key].toolTip()


def test_the_xyz_send_opens_the_cluster_once_chemdraft_reads_it(
        drawing, installed, monkeypatch, dry_ice, tmp_path):
    """Whole molecules, no marker, the file handed to ChemDraft."""
    from xtal import chemdraft
    monkeypatch.setattr(chemdraft, "READS_XYZ", "1.2.4")
    dry_ice.add_site(Site("X", (0.25, 0.25, 0.25), label="X1"))
    document = _open(drawing, dry_ice, tmp_path)
    drawing._refresh_chemdraft()
    assert drawing.actions_["send_chemdraft_xyz"].isEnabled()

    drawing.actions_["send_chemdraft_xyz"].trigger()

    target = document.entry.path / "chemdraft" / "structure.xyz"
    assert installed.opened == [(installed.app, target)]
    symbols = [line.split()[0]
               for line in target.read_text().splitlines()[2:]]
    assert set(symbols) == {"C", "O"}
    assert "markers left out" in drawing.statusBar().currentMessage()


def test_the_xyz_send_takes_the_selection_when_there_is_one(
        drawing, installed, monkeypatch, dry_ice, tmp_path):
    from xtal import chemdraft
    monkeypatch.setattr(chemdraft, "READS_XYZ", "1.0")
    document = _open(drawing, dry_ice, tmp_path)
    document.select([0])
    drawing._refresh_chemdraft()
    drawing.actions_["send_chemdraft_xyz"].trigger()
    target = document.entry.path / "chemdraft" / "structure.xyz"
    assert target.read_text().splitlines()[0] == "1"


def test_the_cif_send_opens_the_chemdraft_cif_with_the_camera(
        drawing, installed, monkeypatch, rutile, tmp_path):
    from xtal import chemdraft
    monkeypatch.setattr(chemdraft, "READS_CIF", "1.2")
    document = _open(drawing, rutile, tmp_path)
    drawing._refresh_chemdraft()
    assert drawing.actions_["send_chemdraft_cif"].isEnabled()

    drawing.actions_["send_chemdraft_cif"].trigger()

    target = document.entry.path / "chemdraft" / "structure.cif"
    assert installed.opened == [(installed.app, target)]
    assert "_xtal_cell_" in target.read_text()
    assert "_xtal_view_" in target.read_text()
