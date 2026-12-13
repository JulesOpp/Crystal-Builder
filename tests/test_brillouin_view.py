"""The zone as a person meets it: turned, read, and clicked into a
path."""

import os
import sys
from itertools import combinations

import numpy as np
import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QMouseEvent, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from xtal import Lattice, Structure  # noqa: E402
from xtal.analysis import kpath  # noqa: E402
from xtalapp.widgets import brillouin  # noqa: E402
from xtalapp.widgets.brillouin import BrillouinView  # noqa: E402

LIGHT = QPalette(QColor("#f0f0f0"), QColor("#ffffff"))
DARK = QPalette(QColor("#353535"), QColor("#1e1e1e"))


@pytest.fixture
def triclinic():
    return Structure.from_arrays(
        Lattice.from_parameters(5.2, 6.4, 7.9, 82.0, 74.0, 67.0),
        ["Ca", "O", "C"],
        [[0.0, 0.0, 0.0], [0.31, 0.22, 0.13], [0.57, 0.41, 0.68]],
        space_group="P1")


@pytest.fixture
def show(qtbot):
    """A view of a structure's zone that clicks go into, at the size
    the window gives it."""
    def make(structure, editable=True, palette=LIGHT):
        view = BrillouinView()
        qtbot.addWidget(view)
        view.setPalette(palette)
        view.set_editable(editable)
        view.set_kpath(kpath.special_path(structure))
        view.resize(420, 420)
        view.show()
        return view
    return make


def _click(qtbot, view, label, modifier=Qt.NoModifier):
    qtbot.mouseClick(view, Qt.LeftButton, modifier,
                     view.screen_point(label).toPoint())


def _mouse(view, kind, where, button=Qt.NoButton, held=Qt.NoButton):
    """One mouse event where it is meant to be.  Sent rather than
    moved: qtbot's goes through a cursor the suite's windows, which
    are never on screen, do not have."""
    where = QPointF(where)
    QApplication.sendEvent(view, QMouseEvent(
        kind, where, QPointF(view.mapToGlobal(where.toPoint())), button,
        held, Qt.NoModifier))


def _count(view, color, tolerance=40) -> int:
    """How many pixels of the drawn view are near ``color``."""
    image = view.grab().toImage()
    want = np.array(QColor(color).getRgb()[:3])
    pixels = np.array([[image.pixelColor(x, y).getRgb()[:3]
                        for x in range(0, image.width(), 2)]
                       for y in range(0, image.height(), 2)])
    return int((np.abs(pixels - want).max(axis=2) < tolerance).sum())


# ----------------------------------------------------------------------
#  The path, built by clicking
# ----------------------------------------------------------------------

def test_clicking_a_point_appends_it_to_the_path(show, qtbot, halite):
    """XCrySDen's gesture, and the reason the points are drawn at
    all.  The window keeps its text in step with what is emitted."""
    view = show(halite)
    before = view.runs
    with qtbot.waitSignal(view.pathEdited) as said:
        _click(qtbot, view, "L")
    assert view.runs == (*before[:-1], (*before[-1], "L"))
    assert said.args == [view.runs]


def test_the_first_click_on_an_empty_path_starts_it(show, qtbot, halite):
    view = show(halite)
    view.set_path(view.points, ())
    _click(qtbot, view, "L")
    _click(qtbot, view, "G")
    assert view.runs == (("L", "G"),)


def test_shift_click_starts_a_new_run(show, qtbot, halite):
    view = show(halite)
    view.set_path(view.points, (("G", "X"),))
    _click(qtbot, view, "L", Qt.ShiftModifier)
    assert view.runs == (("G", "X"), ("L",))
    _click(qtbot, view, "W")
    assert view.runs == (("G", "X"), ("L", "W"))


def test_a_second_shift_click_moves_the_start_of_the_run(
        show, qtbot, halite):
    """A run of one point is nothing any code can read, so two in a
    row are one start thought better of and not two runs."""
    view = show(halite)
    view.set_path(view.points, (("G", "X"),))
    _click(qtbot, view, "L", Qt.ShiftModifier)
    _click(qtbot, view, "W", Qt.ShiftModifier)
    assert view.runs == (("G", "X"), ("W",))


def test_clicking_where_the_path_already_ends_adds_nothing(
        show, qtbot, halite):
    """A double click is two clicks, and a segment from a point to
    itself has no length to sample."""
    view = show(halite)
    view.set_path(view.points, (("G", "L"),))
    with qtbot.assertNotEmitted(view.pathEdited):
        _click(qtbot, view, "L")
    assert view.runs == (("G", "L"),)


def test_backspace_removes_the_last_point(show, qtbot, halite):
    view = show(halite)
    view.set_path(view.points, (("G", "X"), ("L", "W")))
    said = []
    view.pathEdited.connect(said.append)
    for _ in range(4):
        qtbot.keyClick(view, Qt.Key_Backspace)
    assert said == [(("G", "X"), ("L",)), (("G", "X"),), (("G",),), ()]
    with qtbot.assertNotEmitted(view.pathEdited):
        qtbot.keyClick(view, Qt.Key_Backspace)


def test_a_drag_that_turns_the_zone_is_not_a_click(show, qtbot, halite):
    """Turning starts with a press, and often on a point.  Read as a
    click it would add a point every time the zone was turned -- and
    it is still not one when it comes back to where it began."""
    view = show(halite)
    start = view.screen_point("L")
    before, turned = view.runs, view.rotation.copy()
    with qtbot.assertNotEmitted(view.pathEdited):
        _mouse(view, QEvent.MouseButtonPress, start, Qt.LeftButton,
               Qt.LeftButton)
        for step in (QPointF(30, 0), QPointF(60, 25)):
            _mouse(view, QEvent.MouseMove, start + step,
                   held=Qt.LeftButton)
        assert not np.allclose(view.rotation, turned)
        _mouse(view, QEvent.MouseMove, start, held=Qt.LeftButton)
        _mouse(view, QEvent.MouseButtonRelease, start, Qt.LeftButton)
    assert view.runs == before


def test_a_hand_that_shakes_on_a_click_still_clicks(show, halite):
    view = show(halite)
    start, turned = view.screen_point("L"), view.rotation.copy()
    _mouse(view, QEvent.MouseButtonPress, start, Qt.LeftButton,
           Qt.LeftButton)
    _mouse(view, QEvent.MouseMove, start + QPointF(2, 1),
           held=Qt.LeftButton)
    _mouse(view, QEvent.MouseButtonRelease, start + QPointF(2, 1),
           Qt.LeftButton)
    assert view.runs[-1][-1] == "L"
    assert view.rotation == pytest.approx(turned)


def test_a_view_nobody_made_editable_keeps_its_path(show, qtbot, halite):
    """The band dialog's path is its text box and the results' is what
    was run; a click there that changed only the picture would show a
    path nothing else has."""
    view = show(halite, editable=False)
    before = view.runs
    with qtbot.assertNotEmitted(view.pathEdited):
        _click(qtbot, view, "L")
        qtbot.keyClick(view, Qt.Key_Backspace)
    assert view.runs == before


# ----------------------------------------------------------------------
#  Reading a point
# ----------------------------------------------------------------------

def test_hover_names_the_point_and_both_coordinates(
        show, halite, monkeypatch):
    """fcc X is (0, 1, 0) in this cell and (1/2, 0, 1/2) in the
    primitive one; either without its cell is a point of nothing."""
    said = []
    monkeypatch.setattr(brillouin.QToolTip, "showText",
                        lambda _at, text, *_rest: said.append(text))
    view = show(halite)
    _mouse(view, QEvent.MouseMove, view.screen_point("X"))
    assert view.hovered == "X"
    assert "X" in said[-1]
    cell, primitive = said[-1].split("<br>")[1:3]
    assert "This cell" in cell and "0, 1, 0" in cell
    assert "Standard primitive cell" in primitive
    assert "0.5, 0, 0.5" in primitive
    _mouse(view, QEvent.MouseMove, QPointF(2, 2))
    assert view.hovered is None


def test_a_cells_own_path_is_read_in_that_cell_alone(qtbot):
    """What the band dialog and the results hand over has one basis,
    and naming a second would be inventing one."""
    view = BrillouinView()
    qtbot.addWidget(view)
    view.set_lattice(Lattice.cubic(4.0).matrix)
    view.set_path({"G": (0, 0, 0), "R": (0.5, 0.5, 0.5)}, (("G", "R"),))
    said = view.point_text("R")
    assert "This cell" in said and "0.5, 0.5, 0.5" in said
    assert "rimitive" not in said


def test_a_fallback_path_does_not_name_a_primitive_cell(show):
    """Nothing was read off the atoms, so no cell is known to be the
    primitive one."""
    stacked = Structure.from_arrays(
        Lattice.cubic(4.0), ["Na", "Cl"],
        [[0.0, 0.0, 0.0], [0.001, 0.0, 0.0]], space_group="P1")
    view = show(stacked)
    assert "rimitive" not in view.point_text("G")
    assert view.folded_zone is None


# ----------------------------------------------------------------------
#  The two zones
# ----------------------------------------------------------------------

def test_the_zone_is_the_crystals_in_the_frame_of_the_cell(
        show, halite, quartz, rutile, triclinic):
    """A conventional fcc cell's own zone is a cube.  The crystal's is
    the truncated octahedron, and turned into any other frame than the
    cell's its points would come off its faces."""
    assert len(show(halite).zone.faces) == 14
    for structure in (halite, quartz, rutile, triclinic):
        view = show(structure)
        for label, k in view.points.items():
            k = np.array(k) @ view.reciprocal
            outside = [k @ n - d for n, d in _planes(view.zone)]
            assert max(outside) < 1e-6, label
            if label in ("X", "L", "W", "M", "K", "A", "Z"):
                assert max(outside) == pytest.approx(0, abs=1e-6)


def test_the_folded_zone_is_drawn_only_for_a_non_primitive_cell(
        show, halite, rutile):
    """It is what makes folding visible; on a primitive cell it would
    be the same solid twice."""
    view = show(halite)
    folded = brillouin.colors(view.palette()).folded
    assert len(view.folded_zone.faces) == 6
    assert _count(view, folded) > 50
    view.set_show_folded(False)
    assert _count(view, folded) == 0

    view = show(rutile)
    assert view.folded_zone is None
    assert _count(view, folded) == 0


def test_the_folded_zone_is_inside_the_crystals(show, halite):
    view = show(halite)
    for corner in view.folded_zone.vertices:
        assert all(corner @ n <= d + 1e-9 for n, d in _planes(view.zone))


def _planes(zone):
    for face in zone.faces:
        ring = zone.vertices[list(face)]
        normal = np.cross(ring[1] - ring[0], ring[2] - ring[1])
        normal *= np.sign(normal @ ring[0]) / np.linalg.norm(normal)
        yield normal, normal @ ring[0]


# ----------------------------------------------------------------------
#  Drawing it
# ----------------------------------------------------------------------

def test_the_edges_behind_the_solid_are_the_hidden_ones(qtbot):
    """A cube seen off its axes hides the three edges that meet at its
    far corner, and drawn like the rest it reads inside out."""
    view = BrillouinView()
    qtbot.addWidget(view)
    view.set_lattice(Lattice.cubic(4.0).matrix)
    hidden = view.hidden_edges()
    assert len(hidden) == 3
    shared = set.intersection(*(set(edge) for edge in hidden))
    assert len(shared) == 1
    depth = (view.zone.vertices @ view.rotation.T)[:, 2]
    assert shared == {int(np.argmin(depth))}


def test_the_arrows_can_be_turned_off(show, rutile):
    view = show(rutile)
    blue = brillouin.colors(view.palette()).axes[2]
    assert _count(view, blue) > 20
    view.set_show_axes(False)
    assert _count(view, blue) == 0


def test_the_arrows_can_be_the_primitive_cells(show, halite):
    """Beside a table of that cell's vectors, the conventional cell's
    b1 would be another vector of the same name."""
    view = show(halite)
    view.set_basis("primitive")
    lengths = np.linalg.norm(view.arrows, axis=1)
    b = kpath.reciprocal(kpath.special_path(halite).primitive)
    assert lengths == pytest.approx(np.linalg.norm(b, axis=1))
    # X is (1/2, 0, 1/2) of them, and has not moved.
    x = np.array(view.points["X"]) @ view.reciprocal
    assert (view.arrows[0] + view.arrows[2]) / 2 == pytest.approx(x)
    view.set_basis("cell")
    assert view.arrows == pytest.approx(view.reciprocal)


@pytest.mark.parametrize("name", ["halite", "quartz", "rutile",
                                  "triclinic"])
def test_no_two_labels_are_drawn_over_each_other(show, request, name):
    """Nine letters on one wedge of a solid: put beside each point
    without looking, U and K were one blot."""
    view = show(request.getfixturevalue(name))
    boxes = view.label_boxes()
    assert {"b₁", "b₂", "b₃", "Γ"} <= set(boxes)
    for (one, a), (two, b) in combinations(boxes.items(), 2):
        assert not a.intersects(b), f"{one} over {two}"
    for label, box in boxes.items():
        assert view.rect().toRectF().contains(box), label


def test_the_legend_has_the_top_of_a_small_view_to_itself(show, halite):
    """The results panel's is 260 px high, and the words ran through
    the tip of b3."""
    view = show(halite)
    view.resize(240, 240)

    def top():
        """As high as anything is ever drawn, whichever way it is
        turned: an arrow pointing straight up."""
        at = view._projection(view.rect().toRectF())
        return at((0, view._solid.reach * brillouin.ARROW, 0)).y()

    assert top() >= 2 * view.fontMetrics().height()
    below = top()
    view.set_show_folded(False)         # and gives the room back
    assert top() < below


@pytest.mark.parametrize("palette", [LIGHT, DARK])
def test_the_colors_follow_the_theme(show, halite, palette):
    """The blue arrow was the light window's on a dark page, where it
    can hardly be seen."""
    view = show(halite, palette=palette)
    chosen = brillouin.colors(view.palette())
    base = view.palette().base().color().lightnessF()
    page = view.grab().toImage().pixelColor(2, view.height() // 2)
    assert page.lightnessF() == pytest.approx(base, abs=0.02)
    for color in (*chosen.axes, chosen.path, chosen.folded, chosen.text):
        assert abs(color.lightnessF() - base) > 0.3, color.name()


def test_of_two_points_on_one_place_the_paths_own_is_had(show, qtbot):
    """Some lattices put two of HPKOT's names on one vector.  The
    empty marker was drawn over the filled one, and the path seemed to
    end at nothing."""
    from pathlib import Path

    from xtal.io import read_cif
    view = show(read_cif(Path(__file__).resolve().parents[1]
                         / "resources" / "samples" / "ZIF-8.cif"))
    gap = view.screen_point("I_2") - view.screen_point("K_4")
    assert gap.manhattanLength() < 2
    view.set_path(view.points, (("G", "I_2"),))
    assert view.point_at(view.screen_point("I_2")) == "I_2"
    middle = view.screen_point("I_2").toPoint()
    ratio = view.grab().devicePixelRatio()
    assert view.grab().toImage().pixelColor(
        middle * ratio) == brillouin.colors(LIGHT).path
    view.set_path(view.points, (("G", "K_4"),))
    assert view.point_at(view.screen_point("K_4")) == "K_4"


# ----------------------------------------------------------------------
#  Where it is seen from
# ----------------------------------------------------------------------

def test_looking_along_a_reciprocal_vector_puts_it_end_on(
        show, triclinic):
    """In the sense the viewport's Along a has: the vector runs away
    from the eye."""
    view = show(triclinic)
    for axis in range(3):
        view.look_along_axis(axis)
        x, y, z = view.rotation @ view.reciprocal[axis]
        assert (x, y) == pytest.approx((0, 0), abs=1e-9)
        assert z < 0
        assert np.linalg.det(view.rotation) == pytest.approx(1)


def test_looking_from_gamma_to_a_point_puts_one_behind_the_other(
        show, halite):
    view = show(halite)
    view.look_at_point("L")
    gap = view.screen_point("L") - view.screen_point("G")
    assert (gap.x(), gap.y()) == pytest.approx((0, 0), abs=1e-6)
    before = view.rotation.copy()
    view.look_at_point("G")                 # no direction to look in
    assert view.rotation == pytest.approx(before)


def test_a_view_turned_by_hand_stays_when_the_path_is_read_again(
        show, halite):
    """The window reads the path again after every edit of the crystal,
    and a zone that jumped back each time could not be studied."""
    view = show(halite)
    view.look_along_axis(0)
    turned = view.rotation.copy()
    view.set_kpath(kpath.special_path(halite))
    assert view.rotation == pytest.approx(turned)
    view.reset_view()
    assert view.rotation != pytest.approx(turned)


def test_the_right_click_menu_turns_the_zone_and_saves_it(
        show, halite, monkeypatch, tmp_path):
    from PySide6.QtGui import QContextMenuEvent

    from xtalapp import menus
    view = show(halite)
    at = view.screen_point("L").toPoint()
    offered = []

    def choose(text):
        """Right-click the L point and take one entry, while the menu
        is up: it is gone once it has been answered."""
        def answer(menu, _at):
            entries = {a.text(): a for a in menu.actions() if a.text()}
            offered.append(list(entries))
            entries[text].trigger()
        monkeypatch.setattr(menus, "popup", answer)
        QApplication.sendEvent(view, QContextMenuEvent(
            QContextMenuEvent.Mouse, at, view.mapToGlobal(at)))

    choose("This cell's zone")
    assert not view.show_folded
    assert offered[0] == [
        "Along b₁", "Along b₂", "Along b₃", "From Γ to L",
        "Reset the view", "Reciprocal vectors", "This cell's zone",
        "Save the picture…"]
    monkeypatch.setattr(
        brillouin.QFileDialog, "getSaveFileName",
        lambda *_a, **_k: (str(tmp_path / "zone"), "SVG drawing (*.svg)"))
    choose("Save the picture…")
    assert (tmp_path / "zone.svg").is_file()
    choose("Along b₂")
    assert (view.rotation @ view.reciprocal[1])[:2] == pytest.approx(
        (0, 0), abs=1e-9)


# ----------------------------------------------------------------------
#  A file of it
# ----------------------------------------------------------------------

def test_the_zone_is_saved_as_a_png_and_as_an_svg(show, halite, tmp_path):
    from PySide6.QtGui import QImage
    from PySide6.QtSvg import QSvgRenderer
    view = show(halite, palette=DARK)
    png = view.save(tmp_path / "zone.png", size=(300, 200), scale=3)
    image = QImage(str(png))
    assert (image.width(), image.height()) == (900, 600)
    # On white whatever the window is, and in white's colours: it is
    # going on a page.
    assert image.pixelColor(3, 3) == QColor("white")
    drawn = {image.pixelColor(x, y).rgb() for x in range(900)
             for y in range(600)}
    assert brillouin.colors(LIGHT).axes[2].rgb() in drawn
    assert brillouin.colors(DARK).axes[2].rgb() not in drawn
    svg = view.save(tmp_path / "zone.svg", size=(300, 200))
    drawn = QSvgRenderer(str(svg))
    assert drawn.isValid()
    assert (drawn.viewBoxF().width(), drawn.viewBoxF().height()) == (
        300, 200)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows refuses "
                    "the rename itself, which the tests above meet")
@pytest.mark.parametrize("name", ["zone.png", "zone.svg"])
def test_a_picture_is_closed_before_it_takes_its_name(
        show, halite, tmp_path, monkeypatch, name):
    """Windows renames no file that is open, and Qt's SVG writer keeps
    its own open until it is deleted: no SVG could be saved there,
    while every other system took it."""
    held = []
    replace = os.replace

    def watched(partial, path):
        written = os.stat(partial)
        for number in range(256):
            try:
                if os.path.samestat(os.fstat(number), written):
                    held.append(number)
            except OSError:
                pass
        replace(partial, path)

    monkeypatch.setattr(os, "replace", watched)
    assert show(halite).save(tmp_path / name).stat().st_size
    assert not held


def test_a_picture_that_cannot_be_written_leaves_the_last_one(
        show, halite, tmp_path):
    view = show(halite)
    with pytest.raises(ValueError, match="PNG or SVG"):
        view.save(tmp_path / "zone.docx")
    with pytest.raises(OSError):
        view.save(tmp_path / "nowhere" / "zone.png")
    assert not list(tmp_path.iterdir())


# ----------------------------------------------------------------------
#  A layer's zone, which is flat
# ----------------------------------------------------------------------

def test_a_layers_zone_is_drawn_flat_and_seen_from_above(show, graphene):
    """Edge on it is a line, and from anywhere but above its hexagon
    is not one."""
    view = show(graphene)
    assert len(view.zone.faces) == 1
    assert view.hidden_edges() == []
    assert view.folded_zone is None
    corners = view.zone.vertices @ view.rotation.T
    assert np.abs(corners[:, 2]).max() < 1e-9
    assert view.zone.vertices[:, 2] == pytest.approx(np.zeros(6))
    # From the side c is on, so the sheet is not seen mirrored.
    assert view.rotation[2] == pytest.approx([0, 0, 1])
    assert _count(view, QColor(220, 105, 10)) > 20      # the path


def test_the_arrow_that_stands_on_a_flat_zone_is_not_drawn(show,
                                                           graphene):
    """Straight at the eye it is a dot over Gamma."""
    view = show(graphene)
    assert {"b₁", "b₂"} <= set(view.label_boxes())
    assert "b₃" not in view.label_boxes()


def test_an_arrow_leaves_a_flat_zone_at_its_edge(show, graphene):
    view = show(graphene)
    unit = view.arrows[0] / np.linalg.norm(view.arrows[0])
    # b1 goes through the middle of a side, where M is.
    assert view._solid.exit(unit) == pytest.approx(
        np.linalg.norm(view.arrows[0]) / 2)


def test_a_point_of_a_flat_zone_is_clicked_like_any_other(show, qtbot,
                                                          graphene):
    view = show(graphene)
    view.set_path(view.points, (("M", "K"),))
    _click(qtbot, view, "G")
    assert view.runs == (("M", "K", "G"),)


def test_a_supercell_of_a_layer_has_its_zone_inside(show, graphene):
    from xtal.core.supercell import supercell
    big = supercell(graphene, 2, 2, 1)
    view = show(big)
    assert len(view.folded_zone.faces) == 1
    assert view._legend()[0] == "The layer's zone"
    assert "folded 4 times" in view._legend()[1]
    assert _count(view, QColor(0, 125, 140)) > 20


def test_turning_a_zone_by_hand_does_not_leave_the_flat_one_edge_on(
        show, graphene):
    """Going from the path in space to the one in the plane is another
    picture, and the view somebody turned was of the solid."""
    view = show(graphene)
    view.set_kpath(kpath.special_path(graphene, "hpkot"))
    view.look_along_axis(0)
    view.set_kpath(kpath.special_path(graphene))
    assert view.rotation[2] == pytest.approx([0, 0, 1])


def test_a_flat_zone_is_saved(show, graphene, tmp_path):
    view = show(graphene)
    for name in ("zone.png", "zone.svg"):
        assert view.save(tmp_path / name).stat().st_size > 500
