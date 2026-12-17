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


def test_export_to_chemdraft_writes_into_the_entry_and_says_what_was_left_out(  # noqa: E501
        window, rutile, tmp_path):
    """Into the workspace entry's ``chemdraft/``, named for the file
    and never asked where; the notice bar names the marker the file
    does not carry.  Written beside the structure, the ``.cif`` sorted
    first and became the entry's structure."""
    rutile.add_site(Site("X", (0.25, 0.25, 0.25), label="X1"))
    source = tmp_path / "rutile.cif"
    write_cif(rutile, source)
    document = window.open_path(source)
    assert window.actions_["export_chemdraft"].isEnabled()

    window.actions_["export_chemdraft"].trigger()

    written = document.entry.path / "chemdraft" / "rutile.chemdraft.cif"
    assert written.exists()
    assert not list(document.entry.path.glob("*.chemdraft.cif"))
    text = written.read_text()
    assert "_xtal_cell_atom_id" in text
    message = window.notice.label.text()
    assert not window.notice.isHidden()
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
    text = (document.entry.path / "chemdraft"
            / "rutile.chemdraft.cif").read_text()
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

    options = None

    def save_cdxml(self, path, options=None):
        path.write_text("<CDXML/>")
        self.options = options
        self.last_summary = SimpleNamespace(text="12 atoms drawn")
        return path

    def image_size(self):
        return (400, 300)

    def save_image(self, path, magnification=2, transparent=False):
        raise AssertionError("a .cdxml is written by save_cdxml")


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
    assert "12 atoms drawn" in drawing.notice.label.text()


def test_the_cif_send_is_greyed_naming_why_while_the_gate_is_unnamed(
        drawing, installed, rutile, tmp_path):
    """Greyed and still there, saying it is ChemDraft that does not
    read the file yet -- never hidden."""
    _open(drawing, rutile, tmp_path)
    drawing._refresh_chemdraft()
    action = drawing.actions_["send_chemdraft_cif"]
    assert not action.isEnabled()
    assert "does not read .cif" in action.toolTip()
    assert action.statusTip() == action.toolTip()


@pytest.mark.parametrize("key", ["send_chemdraft",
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


def test_the_cif_send_is_greyed_naming_the_version_it_needs(
        drawing, installed, monkeypatch, rutile, tmp_path):
    from xtal import chemdraft
    monkeypatch.setattr(chemdraft, "READS_CIF", "1.5")
    _open(drawing, rutile, tmp_path)
    drawing._refresh_chemdraft()
    action = drawing.actions_["send_chemdraft_cif"]
    assert not action.isEnabled()
    assert "from 1.5; this one is 1.2.4" in action.toolTip()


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


# -- File > Export to Draw ---------------------------------------------

def test_the_chemdraft_and_chemdraw_entries_are_one_export_to_draw_submenu(
        window):
    """Four entries of one intent were a list to read through in File;
    they are one submenu, and nothing of it is left in File itself."""
    keys = {"export_chemdraft", "export_chemdraw", "send_chemdraft",
            "send_chemdraft_cif"}
    assert window.draw_menu.title() == "Export to &Draw"
    inside = {a for a in window.draw_menu.actions() if not a.isSeparator()}
    assert inside == {window.actions_[k] for k in keys}
    file_menu = window.draw_menu.parent()
    assert window.draw_menu.menuAction() in file_menu.actions()
    assert not inside & set(file_menu.actions())


def test_export_to_chemdraw_is_greyed_with_nothing_open(window):
    assert not window.actions_["export_chemdraw"].isEnabled()


# -- Export to ChemDraw's dialog ---------------------------------------

def _answer(monkeypatch, style="acs", name=None, **ticks):
    """Answer the dialog as a person would: a style, the boxes named
    ticked or not, a file name typed -- and Export."""
    from PySide6.QtWidgets import QDialog

    from xtalapp.dialogs.chemdraw_export import ChemDrawExportDialog
    seen = []

    def exec_(self):
        seen.append(self)
        self.style_box.setCurrentIndex(self.style_box.findData(style))
        for key, value in ticks.items():
            box = getattr(self, key)
            if box.isChecked() != value:
                box.click()
        if name is not None:
            self.name.setText(name)
        return QDialog.Accepted

    monkeypatch.setattr(ChemDrawExportDialog, "exec", exec_)
    return seen


def test_export_to_chemdraw_asks_and_writes_the_chosen_name_into_the_entry(  # noqa: E501
        drawing, rutile, tmp_path, monkeypatch):
    """Asked how to draw and what to call it, never where: the name
    typed lands in the entry, drawn as chosen, in the view's own
    element colours, and the status bar says what the drawing holds."""
    from xtal.io import cdxml
    document = _open(drawing, rutile, tmp_path)
    document.view.element_colors["Ti"] = (1, 2, 3)
    seen = _answer(monkeypatch, style="skeletal", name="drawn",
                   color_by_element=True)
    assert drawing.actions_["export_chemdraw"].isEnabled()

    drawing.actions_["export_chemdraw"].trigger()

    assert len(seen) == 1
    written = document.entry.path / "drawn.cdxml"
    assert written.read_text() == "<CDXML/>"
    options = drawing.current_viewport().options
    assert options.style is cdxml.SKELETAL
    assert options.color_by_element
    assert options.color_of("Ti") == (1, 2, 3)
    message = drawing.notice.label.text()
    assert "drawn.cdxml" in message and "12 atoms drawn" in message


def test_the_dialog_opens_at_the_entry_s_own_file_name(drawing, rutile,
                                                     tmp_path,
                                                     monkeypatch):
    seen = _answer(monkeypatch)
    document = _open(drawing, rutile, tmp_path)
    drawing.export_chemdraw()
    assert seen[0].name.text() == "structure.cdxml"
    assert (document.entry.path / "structure.cdxml").exists()


def test_the_dialogs_choice_is_what_send_to_chemdraft_writes_next(
        drawing, installed, rutile, tmp_path, monkeypatch):
    """Send asks nothing: before the dialog is ever answered it draws
    the file as it always was, and afterwards as the dialog last
    chose."""
    from xtal.io import cdxml
    _open(drawing, rutile, tmp_path)
    drawing._refresh_chemdraft()
    viewport = drawing.current_viewport()

    drawing.actions_["send_chemdraft"].trigger()
    assert viewport.options.style is cdxml.ACS
    assert viewport.options.cell and viewport.options.fold_hydrogens

    _answer(monkeypatch, style="skeletal", cell=False,
            fold_hydrogens=False)
    drawing.export_chemdraw()
    drawing.actions_["send_chemdraft"].trigger()
    assert viewport.options.style is cdxml.SKELETAL
    assert not viewport.options.cell
    assert not viewport.options.fold_hydrogens


def test_a_send_draws_no_wedges_whatever_the_dialog_chose(
        drawing, installed, rutile, tmp_path, monkeypatch):
    """ChemDraft reads a wedge as stereochemistry; in a send it would
    only have said which end of a bond is nearer the eye.  Export to
    ChemDraw keeps them."""
    _open(drawing, rutile, tmp_path)
    drawing._refresh_chemdraft()
    _answer(monkeypatch, style="skeletal")
    drawing.export_chemdraw()
    viewport = drawing.current_viewport()
    assert viewport.options.draws_wedges
    drawing.actions_["send_chemdraft"].trigger()
    assert not viewport.options.draws_wedges


def test_every_send_is_a_new_file_so_one_edited_in_chemdraft_is_kept(
        drawing, installed, rutile, tmp_path):
    """The last send may have been saved over in ChemDraft; a second
    send writes beside it, never over it."""
    document = _open(drawing, rutile, tmp_path)
    drawing._refresh_chemdraft()
    folder = document.entry.path / "chemdraft"
    drawing.actions_["send_chemdraft"].trigger()
    (folder / "structure.cdxml").write_text("edited in ChemDraft")
    drawing.actions_["send_chemdraft"].trigger()
    drawing.actions_["send_chemdraft"].trigger()
    assert (folder / "structure.cdxml").read_text() == \
        "edited in ChemDraft"
    assert [p for _app, p in installed.opened] == [
        folder / "structure.cdxml", folder / "structure-2.cdxml",
        folder / "structure-3.cdxml"]


def test_export_images_cdxml_draws_as_the_dialog_last_chose(
        drawing, rutile, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QDialog

    from xtal.io import cdxml
    from xtalapp.dialogs.image_export import ImageExportDialog
    _open(drawing, rutile, tmp_path)
    _answer(monkeypatch, style="skeletal")
    drawing.export_chemdraw()
    target = tmp_path / "picture.cdxml"

    def stub(self):
        self.format.setCurrentIndex(self.format.findData(".cdxml"))
        self.path.setText(str(target))
        return QDialog.Accepted

    monkeypatch.setattr(ImageExportDialog, "exec", stub)
    drawing.export_image()
    assert target.read_text() == "<CDXML/>"
    assert drawing.current_viewport().options.style is cdxml.SKELETAL


def test_a_cancelled_dialog_writes_nothing(drawing, rutile, tmp_path,
                                           monkeypatch):
    """Nothing in the entry, and no choice kept: Cancel is not a
    choice Send should go on drawing with."""
    from PySide6.QtWidgets import QDialog

    from xtal.io import cdxml
    from xtalapp.dialogs.chemdraw_export import ChemDrawExportDialog

    def cancel(self):
        self.style_box.setCurrentIndex(
            self.style_box.findData("skeletal"))
        return QDialog.Rejected

    monkeypatch.setattr(ChemDrawExportDialog, "exec", cancel)
    document = _open(drawing, rutile, tmp_path)
    drawing.export_chemdraw()
    assert not list(document.entry.path.glob("*.cdxml"))
    assert drawing.current_viewport().options is None
    assert drawing.settings.chemdraw_options == cdxml.DrawOptions()


def _dialog(qtbot, view=None, **kwargs):
    from xtal.view.settings import ViewSettings
    from xtalapp.dialogs.chemdraw_export import ChemDrawExportDialog
    dialog = ChemDrawExportDialog(view or ViewSettings(), "MOF-5",
                                  **kwargs)
    qtbot.addWidget(dialog)
    return dialog


def test_choosing_skeletal_turns_on_wedges_unless_they_were_set_by_hand(
        qtbot):
    """Skeletal wedges on screen and ACS does not, so the box follows
    the style -- until it is clicked, when it is the person's and
    stays where they put it."""
    dialog = _dialog(qtbot)
    skeletal = dialog.style_box.findData("skeletal")
    acs = dialog.style_box.findData("acs")
    assert not dialog.wedges.isChecked()
    dialog.style_box.setCurrentIndex(skeletal)
    assert dialog.wedges.isChecked()
    assert dialog.options().wedges is None
    assert dialog.options().draws_wedges
    dialog.style_box.setCurrentIndex(acs)
    assert not dialog.wedges.isChecked()

    by_hand = _dialog(qtbot)
    by_hand.wedges.click()
    by_hand.wedges.click()
    by_hand.style_box.setCurrentIndex(skeletal)
    assert not by_hand.wedges.isChecked()
    assert by_hand.options().wedges is False


def test_a_kept_choice_of_wedges_is_still_by_hand_when_reopened(qtbot):
    from xtal.io import cdxml
    dialog = _dialog(qtbot, last=cdxml.DrawOptions(wedges=False))
    dialog.style_box.setCurrentIndex(dialog.style_box.findData(
        "skeletal"))
    assert not dialog.wedges.isChecked()


def test_the_skeletal_style_says_its_back_is_grey_with_the_cue_off(
        qtbot):
    dialog = _dialog(qtbot)
    assert "ink" in dialog.cue_note.text()
    dialog.style_box.setCurrentIndex(dialog.style_box.findData(
        "skeletal"))
    assert "greyed" in dialog.cue_note.text()


def test_the_depth_cue_opens_at_the_views_own_settings(qtbot):
    """The fade is the view's, whatever was chosen last time."""
    from xtal.io import cdxml
    from xtal.view.settings import ViewSettings
    view = ViewSettings(depth_cue=True, depth_cue_start=0.2,
                        depth_cue_end=0.8, depth_cue_strength=0.5)
    last = cdxml.DrawOptions(depth_cue=(0.0, 1.0, 1.0))
    dialog = _dialog(qtbot, view=view, last=last)
    assert dialog.depth_cue.isChecked()
    assert (dialog.cue_start.value(), dialog.cue_end.value(),
            dialog.cue_strength.value()) == (20, 80, 50)
    assert dialog.options().depth_cue == (0.2, 0.8, 0.5)

    off = _dialog(qtbot, last=last)
    assert not off.depth_cue.isChecked()
    assert off.options().depth_cue is None


def test_a_name_that_is_a_path_cannot_be_exported(qtbot, tmp_path):
    from PySide6.QtWidgets import QDialogButtonBox
    dialog = _dialog(qtbot, folder=tmp_path)
    ok = dialog.buttons.button(QDialogButtonBox.Ok)
    assert ok.isEnabled() and dialog.file_name() == "MOF-5.cdxml"
    dialog.name.setText("../elsewhere")
    assert not ok.isEnabled()
    dialog.name.setText("drawn")
    assert dialog.file_name() == "drawn.cdxml"
    assert tmp_path.name in dialog.where.text()


def test_a_stored_choice_from_a_later_version_falls_back_to_the_default(
        drawing):
    """A style this version has not heard of, a key it does not know
    and a value of the wrong kind are each the default, and what it
    does know is kept; a value that is not JSON at all is the
    default drawing, never an export that will not start."""
    import json

    from xtal.io import cdxml
    settings = drawing.settings
    settings._q.setValue("export/chemdraw_options", json.dumps({
        "style": "watercolour", "sparkle": True, "cell": False,
        "fold_hydrogens": "maybe", "depth_cue": [0.1, "far"]}))
    options = settings.chemdraw_options
    assert options.style is cdxml.ACS
    assert options.cell is False
    assert options.fold_hydrogens is True
    assert options.depth_cue is None

    settings._q.setValue("export/chemdraw_options", "{not json")
    assert settings.chemdraw_options == cdxml.DrawOptions()


def test_a_choice_kept_is_the_choice_read_back(drawing):
    from xtal.io import cdxml
    chosen = cdxml.DrawOptions(style=cdxml.SKELETAL,
                               depth_cue=(0.1, 0.9, 0.4),
                               color_by_element=True, wedges=False,
                               cell=False, fold_hydrogens=False)
    drawing.settings.chemdraw_options = chosen
    assert drawing.settings.chemdraw_options == chosen


def test_the_chemdraw_dialog_fits_a_laptop_screen(qtbot, tmp_path):
    """A 1280x800 laptop less its menu bar, as the window's own rules
    hold it, and no wider than a dialog of a handful of boxes needs."""
    dialog = _dialog(qtbot, folder=tmp_path)
    dialog.show()
    assert dialog.sizeHint().height() <= 775
    assert dialog.minimumSizeHint().height() <= 775
    assert dialog.sizeHint().width() <= 640
    assert dialog.height() <= 775 and dialog.width() <= 1280


@pytest.mark.parametrize("name", ["a:b", "what?", "x|y", 'q"t', "CON",
                                  "lpt1.cdxml", "tab\there",
                                  "COM\u00b9.cdxml", "com0", "CONIN$"])
def test_a_name_windows_cannot_hold_is_refused_and_said(qtbot, tmp_path,
                                                        name):
    """The dialog took ``:`` and the other characters Windows refuses;
    a workspace synced to a Windows machine then could not hold the
    file."""
    from PySide6.QtWidgets import QDialogButtonBox

    from xtalapp.dialogs.chemdraw_export import unwritable
    assert unwritable(name)
    dialog = _dialog(qtbot, folder=tmp_path)
    dialog.name.setText(name)
    assert dialog.file_name() is None
    assert not dialog.buttons.button(QDialogButtonBox.Ok).isEnabled()
    assert dialog.where.text() == unwritable(name)


@pytest.mark.parametrize("value", [["acs"], {"name": "acs"}, 3])
def test_a_stored_style_of_the_wrong_kind_is_the_default(value):
    """A list where the style's name belongs raised ``unhashable
    type`` out of the settings, and the export would not start."""
    from xtal.io import cdxml
    assert cdxml.options_from_dict({"style": value}).style is cdxml.ACS
