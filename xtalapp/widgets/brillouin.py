"""
xtalapp.widgets.brillouin
=========================
The Brillouin zone, turned by hand, with the path drawn through it.

So that the letters under a band structure mean something.  Gamma, X
and L are corners and face centres of a solid most people have only
seen in a textbook's standard orientation, and this cell is not in
it; what makes the picture useful is that it is drawn in *this*
cell's frame, with the reciprocal vectors b1 b2 b3 on it and the real
a b c triad beside them, so a user can see that X lies along b1 + b3
and a lies across it.

**The zone is the crystal's, and the cell's is inside it.**  Given a
:class:`~xtal.analysis.kpath.KPath` (:meth:`BrillouinView.set_kpath`)
the solid is the zone of the crystal's primitive lattice, turned into
the frame of the cell in front, and a cell that is not primitive has
its own smaller zone drawn inside as a wireframe: how much of the
solid that fills is how far its bands are folded.  Given a lattice
alone (:meth:`BrillouinView.set_lattice`) there is one zone, the
cell's.

**A point is clicked into the path**, shift starts a new run and
Backspace takes the last point back, as in XCrySDen, but only in a
view somebody has made editable: where the path is somebody else's --
the band dialog's text box, the run a result came from -- a click that
changed the picture alone would show a path nothing else has.

**A layer's zone is flat**, a polygon in the plane of the layer, and is
looked at from above.

A ``QPainter`` drawing with an orthographic projection -- not VTK,
which would be a second GL context in a dialog for a few dozen
polygons -- turned by dragging, the way the viewport's trackball
turns.  A convex solid needs no depth sorting beyond its back faces
first, then what is inside, then its front ones.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import (
    QBuffer,
    QEvent,
    QPointF,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QToolTip,
    QWidget,
)

from xtal.analysis import kpath
from xtal.core.lattice import Lattice
from xtal.io import atomic

#: How near a point the cursor has to be to have hold of it, in
#: pixels.
REACH = 11.0

#: An arrow's length over the distance to the zone's furthest corner.
#: The same for all three, because what they say is which way.
ARROW = 1.2

#: Kept clear round the arrows for the letters at their ends.
MARGIN = 24.0

AXIS_NAMES = ("b₁", "b₂", "b₃")
BASIS_NAMES = {"cell": "This cell", "primitive": "Standard primitive cell"}


@dataclass(frozen=True)
class Colors:
    base: QColor
    text: QColor
    axes: tuple
    path: QColor
    folded: QColor
    face: QColor


def colors(palette: QPalette) -> Colors:
    """What the zone is drawn in, worked out from the page it is on:
    the blue that reads on white is nearly the page itself in a dark
    window."""
    base = palette.color(QPalette.Base)
    text = palette.color(QPalette.Text)
    if base.lightness() < 128:
        return Colors(base, text,
                      (QColor(255, 125, 120), QColor(110, 210, 110),
                       QColor(130, 165, 255)),
                      QColor(255, 165, 70), QColor(80, 205, 215),
                      QColor(140, 170, 225))
    return Colors(base, text,
                  (QColor(205, 45, 45), QColor(35, 140, 45),
                   QColor(50, 90, 215)),
                  QColor(220, 105, 10), QColor(0, 125, 140),
                  QColor(80, 120, 190))


#: A page, for a picture that is going into a document.
PAGE = QPalette(QColor("#f0f0f0"), QColor("#ffffff"))


class _Solid:
    """A zone with what drawing it asks for: which way each face looks
    and which faces meet at each edge."""

    def __init__(self, zone):
        self.zone = zone
        self.vertices = np.asarray(zone.vertices, dtype=float)
        self.reach = float(np.linalg.norm(self.vertices, axis=1).max())
        normals, offsets = [], []
        self.beside: dict = {edge: [] for edge in zone.edges}
        for number, face in enumerate(zone.faces):
            ring = self.vertices[list(face)]
            ahead = np.roll(ring, -1, axis=0)
            normal = np.cross(ring, ahead).sum(axis=0)
            normal /= np.linalg.norm(normal) or 1.0
            # A flat zone's one face has Gamma in it, and no outside.
            if len(zone.faces) > 1 and normal @ ring.mean(axis=0) < 0:
                normal = -normal
            normals.append(normal)
            offsets.append(float(normal @ ring.mean(axis=0)))
            for pair in zip(face, (*face[1:], face[0]), strict=True):
                self.beside[tuple(sorted(pair))].append(number)
        self.normals, self.offsets = np.array(normals), np.array(offsets)

    @property
    def flat(self) -> bool:
        return len(self.zone.faces) == 1

    def facing(self, rotation) -> np.ndarray:
        """Which faces look at the viewer.  Asked of the normal and
        not of the face's middle, which in a skewed zone can be on the
        near side of a face that looks away."""
        toward = (self.normals @ rotation.T)[:, 2]
        # One face is a flat zone, which has no far side to hide.
        return (toward > 1e-9) | self.flat

    def exit(self, direction) -> float:
        """How far from Gamma a unit direction leaves the solid."""
        normals, offsets = self.normals, self.offsets
        if self.flat:
            if abs(normals[0] @ direction) > 1e-6:
                return 0.0              # it leaves at once, upwards
            ring = self.vertices[list(self.zone.faces[0])]
            normals = np.cross(np.roll(ring, -1, axis=0) - ring,
                               normals[0])
            offsets = (normals * ring).sum(axis=1)
        along = normals @ direction
        out = along > 1e-9
        if not out.any():
            return 0.0
        return float((offsets[out] / along[out]).min())


class BrillouinView(QWidget):
    """A zone, and optionally a path through it."""

    #: The path after a click or a Backspace, as
    #: :attr:`BandPath.runs <xtal.analysis.kpath.BandPath.runs>`.  The
    #: last run can be a single point, where a new one has been
    #: started, which no format can write yet.
    pathEdited = Signal(object)                     # noqa: N815

    def __init__(self, parent=None):
        super().__init__(parent)
        self.zone = None
        self.folded_zone = None
        self.reciprocal = np.eye(3)
        #: The cell b1 b2 b3 and a b c are drawn for, and those
        #: vectors, in the frame everything else is in.
        self.basis = "cell"
        self.arrows = np.eye(3)
        self.triad = np.eye(3)
        self.points: dict = {}
        self.runs: tuple = ()
        self._real = np.eye(3)
        self.rotation = _looking((-1.0, -0.6, -0.4))
        #: The label under the cursor, and the one that is marked.
        self.hovered: str | None = None
        self.selected: str | None = None
        self.editable = False
        self.show_axes = True
        self.show_folded = True
        self._kpath = None
        self._solid = self._folded = None
        self._pressed = self._drag = None
        self._aimed = self._turned = False
        self.setMinimumSize(220, 220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.set_editable(False)

    def sizeHint(self):                             # noqa: N802
        return QSize(300, 300)

    # -- what is drawn -------------------------------------------------

    def set_kpath(self, path) -> None:
        """A crystal's :class:`~xtal.analysis.kpath.KPath`: its zone,
        its points and its path, and the zone of the cell inside where
        that is another one."""
        before, self._kpath = self._kpath, path
        # A layer whose cell only holds more of the vacuum has one
        # zone, though its bands are folded.
        smaller = path.zone_measure("primitive") > 1.5 * \
            path.zone_measure("cell")
        self._set_zones(path.cell, path.zone("primitive"),
                        path.zone("cell") if smaller else None)
        if before is None or (before.bravais, before.to_cell) != (
                path.bravais, path.to_cell):
            self._aimed = False
        if before is not None and before.flat != path.flat:
            # It was the other zone somebody turned.
            self._aimed = self._turned = False
        self.set_path(path.points, path.runs)

    def set_lattice(self, matrix) -> None:
        """A cell's own zone, whatever its crystal is."""
        self._kpath = None
        cell = Lattice(np.asarray(matrix, dtype=float))
        self._set_zones(cell, kpath.brillouin_zone(cell), None)
        self._aimed = False
        self._aim()
        self.update()

    def set_zone(self, block) -> None:
        """A :class:`~xtal.modules.report.Zone`: what a run was given,
        round which the crystal's zone is drawn where the cell holds
        several primitive ones."""
        cell = Lattice(np.asarray(block.lattice, dtype=float))
        if abs(np.linalg.det(block.to_cell)) < 1.5 and not block.plane:
            self.set_lattice(cell.matrix)
            self.set_path(dict(block.points), block.runs)
            return
        self.set_kpath(kpath.KPath(
            dict(block.points), block.runs, cell=cell,
            primitive=Lattice(np.linalg.inv(block.to_cell).T
                              @ cell.matrix),
            to_cell=block.to_cell, bravais=block.bravais,
            convention=block.convention,
            sheet=(kpath.Sheet(tuple(block.plane), 0.0)
                   if block.plane else None)))

    def _set_zones(self, cell, zone, folded) -> None:
        self.zone, self.folded_zone = zone, folded
        self._solid = _Solid(zone)
        self._folded = None if folded is None else _Solid(folded)
        self.reciprocal = kpath.reciprocal(cell)
        self._real = np.asarray(cell.matrix, dtype=float)
        self._set_arrows()

    def set_basis(self, basis: str) -> None:
        """Whose vectors the arrows and the triad are: the ``"cell"``'s
        or, of a path that has one, the ``"primitive"`` cell's.  The
        points are given in the cell's fractions either way."""
        self.basis = basis
        self._set_arrows()
        self.update()

    def _set_arrows(self) -> None:
        self.arrows, self.triad = self.reciprocal, self._real
        if self.basis == "primitive" and self._kpath is not None:
            to_cell = np.array(self._kpath.to_cell, dtype=float)
            self.arrows = to_cell @ self.reciprocal
            self.triad = np.linalg.inv(to_cell).T @ self._real

    def set_path(self, points, runs) -> None:
        """``points`` as ``{label: (k1, k2, k3)}`` in fractions of the
        cell's reciprocal vectors; ``runs`` as :attr:`BandPath.runs
        <xtal.analysis.kpath.BandPath.runs>`."""
        self.points = dict(points)
        self.runs = tuple(tuple(run) for run in runs)
        if self.hovered not in self.points:
            self.hovered = None
        if self.selected not in self.points:
            self.selected = None
        self._aim()
        self.update()

    def set_editable(self, editable: bool) -> None:
        """Whether clicking a point changes the path."""
        self.editable = bool(editable)
        self.setFocusPolicy(Qt.StrongFocus if editable else Qt.NoFocus)
        self.setToolTip(
            "Click a point to add it to the path, shift-click to start "
            "a new run, Backspace to take the last one back. Drag to "
            "turn the zone." if editable else
            "Drag to turn the zone. Right-click for views and to save "
            "it.")

    def set_selected(self, label: str | None) -> None:
        """Mark one point, as a table's row does."""
        self.selected = label if label in self.points else None
        self.update()

    def set_show_axes(self, shown: bool) -> None:
        """The reciprocal vectors, and the a b c triad with them."""
        self.show_axes = bool(shown)
        self.update()

    def set_show_folded(self, shown: bool) -> None:
        """The zone of the cell, inside its crystal's."""
        self.show_folded = bool(shown)
        self.update()

    # -- where it is seen from -----------------------------------------

    def look_along_axis(self, axis: int) -> None:
        """Look along a reciprocal vector (0 = b1), in the sense the
        viewport's *Along a* has: it runs away from the eye."""
        self._look(self.arrows[axis])

    def look_at_point(self, label: str) -> None:
        """Look from Gamma to a point.  Gamma itself is no direction,
        and leaves the view as it is."""
        self._look(np.asarray(self.points[label], float)
                   @ self.reciprocal)

    def _look(self, direction) -> None:
        if np.linalg.norm(direction) < 1e-9:
            return
        self.rotation = _looking(direction)
        self._turned = True
        self.update()

    def reset_view(self) -> None:
        """Back to the view that keeps the points apart."""
        self._aimed = self._turned = False
        self._aim()
        self.update()

    def _aim(self) -> None:
        """Choose where to look from, once for each zone and never
        over a view somebody turned."""
        if self._aimed or self._turned or self._solid is None:
            return
        if self._solid.flat:
            self._aimed = True
            self.rotation = _looking(-self._solid.normals[0])
            return
        spots = [self.arrows / np.linalg.norm(
            self.arrows, axis=1)[:, None] * self._solid.reach * ARROW]
        if self.points:
            spots.append(self._cartesian(self.points.values()))
            self._aimed = True
        self.rotation = _clearest(np.vstack(spots), len(self.points))

    def _cartesian(self, points) -> np.ndarray:
        return np.array(list(points), dtype=float).reshape(
            -1, 3) @ self.reciprocal

    # -- the mouse and the keyboard ------------------------------------

    def mousePressEvent(self, event):               # noqa: N802
        if event.button() == Qt.LeftButton:
            self._pressed = event.position()
            self._drag = None

    def mouseMoveEvent(self, event):                # noqa: N802
        here = event.position()
        if self._pressed is None:
            self._hover(self.point_at(here), event.globalPosition())
            return
        if self._drag is None:
            # A hand is never quite still on a click, and the zone
            # must not creep under it.
            if (here - self._pressed).manhattanLength() < \
                    QApplication.startDragDistance():
                return
            self._drag = self._pressed
            self._hover(None)
            self.setCursor(Qt.ClosedHandCursor)
        delta = here - self._drag
        self._drag = here
        self.rotation = _rotation(
            np.radians(delta.y() * 0.6),
            np.radians(delta.x() * 0.6)) @ self.rotation
        self._turned = True
        self.update()

    def mouseReleaseEvent(self, event):             # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        clicked = self._pressed is not None and self._drag is None
        self._pressed = self._drag = None
        self.unsetCursor()
        label = self.point_at(event.position()) if clicked else None
        if label is None:
            return
        self.set_selected(label)
        if self.editable:
            self._add(label, bool(event.modifiers() & Qt.ShiftModifier))

    def leaveEvent(self, event):                    # noqa: N802
        self._hover(None)
        super().leaveEvent(event)

    def keyPressEvent(self, event):                 # noqa: N802
        if not self.editable or event.key() != Qt.Key_Backspace:
            super().keyPressEvent(event)
            return
        if self.runs:
            rest = self.runs[-1][:-1]
            self._edited(self.runs[:-1] + ((rest,) if rest else ()))

    def event(self, event):
        # The widget's own help would otherwise replace a point's
        # coordinates once the cursor had rested on it.
        if event.type() == QEvent.ToolTip and self.hovered:
            QToolTip.showText(event.globalPos(),
                              self.point_text(self.hovered), self)
            return True
        return super().event(event)

    def _add(self, label: str, new_run: bool) -> None:
        runs = self.runs
        if new_run or not runs:
            # A run of one point is a start and not yet a path, so
            # starting again moves it.
            if runs and len(runs[-1]) == 1:
                runs = runs[:-1]
            runs += ((label,),)
        elif runs[-1][-1] != label:
            runs = (*runs[:-1], (*runs[-1], label))
        if runs != self.runs:
            self._edited(runs)

    def _edited(self, runs: tuple) -> None:
        self.runs = runs
        self.update()
        self.pathEdited.emit(runs)

    def _hover(self, label: str | None, where=None) -> None:
        if label == self.hovered:
            return
        self.hovered = label
        if label is None:
            QToolTip.hideText()
            self.unsetCursor()
        else:
            QToolTip.showText(where.toPoint(), self.point_text(label),
                              self)
            if self.editable:
                self.setCursor(Qt.PointingHandCursor)
        self.update()

    def point_text(self, label: str) -> str:
        """The point and its coordinates, each with the cell they are
        fractions of: fcc X is (0, 1, 0) in one and (1/2, 0, 1/2) in
        the other."""
        bases = {"cell": self.points}
        if self._kpath is not None and not self._kpath.fallback:
            bases["primitive"] = replace(
                self._kpath, points=self.points).in_basis("primitive")
        lines = [f"<b>{kpath.pretty(label)}</b>"]
        for basis, points in bases.items():
            k = ", ".join(f"{round(v, 4) + 0.0:g}" for v in points[label])
            lines.append(f"{BASIS_NAMES[basis]}: ({k})")
        return "<br>".join(lines)

    def screen_point(self, label: str) -> QPointF:
        """Where a point is drawn in the widget."""
        at = self._projection(QRectF(self.rect()))
        return at(self._cartesian([self.points[label]])[0]
                  @ self.rotation.T)

    def point_at(self, where) -> str | None:
        """The point under the cursor: the one nearest the eye where
        two are drawn on one place, and the path's own where a lattice
        gives one vector two names."""
        if self._solid is None or not self.points:
            return None
        at = self._projection(QRectF(self.rect()))
        visited = self._visited()
        found = []
        for label, spot in zip(
                self.points, self._cartesian(self.points.values())
                @ self.rotation.T, strict=True):
            gap = at(spot) - QPointF(where)
            distance = float(np.hypot(gap.x(), gap.y()))
            if distance <= REACH:
                found.append((
                    round(distance), -round(float(spot[2]), 2),
                    label not in visited, label))
        return min(found)[-1] if found else None

    # -- the right-click menu ------------------------------------------

    def contextMenuEvent(self, event) -> None:      # noqa: N802
        if self._solid is None:
            return
        from xtalapp import menus
        menu = self._menu(self.point_at(QPointF(event.pos()))
                          or self.selected)
        # Left to this widget to delete, as its child: a deleteLater
        # here destroyed the menu a second time and took the process
        # with it.
        menus.popup(menu, event.globalPos())

    def _menu(self, label: str | None) -> QMenu:
        menu = QMenu(self)
        for axis, name in enumerate(AXIS_NAMES):
            menu.addAction(f"Along {name}").triggered.connect(
                lambda _on=False, axis=axis: self.look_along_axis(axis))
        if label is not None and any(self.points[label]):
            menu.addAction(
                f"From Γ to {kpath.pretty(label)}").triggered.connect(
                lambda: self.look_at_point(label))
        menu.addAction("Reset the view").triggered.connect(
            self.reset_view)
        menu.addSeparator()
        axes = menu.addAction("Reciprocal vectors")
        axes.setCheckable(True)
        axes.setChecked(self.show_axes)
        axes.toggled.connect(self.set_show_axes)
        if self._folded is not None:
            folded = menu.addAction("This cell's zone")
            folded.setCheckable(True)
            folded.setChecked(self.show_folded)
            folded.toggled.connect(self.set_show_folded)
        menu.addSeparator()
        menu.addAction("Save the picture…").triggered.connect(
            self.ask_and_save)
        return menu

    # -- drawing -------------------------------------------------------

    def paintEvent(self, _event) -> None:           # noqa: N802
        painter = QPainter(self)
        try:
            self.paint(painter, QRectF(self.rect()))
        finally:
            painter.end()

    def paint(self, painter, rect, palette=None) -> None:
        ink = colors(palette or self.palette())
        painter.fillRect(rect, ink.base)
        if self._solid is None:
            return
        painter.setRenderHint(QPainter.Antialiasing, True)
        at = self._projection(rect)
        facing = self._solid.facing(self.rotation)

        arrows = self._arrows(ink) if self.show_axes else []
        for arrow in arrows:
            if arrow.tip[2] < 0:
                self._draw_arrow(painter, at, arrow)
        self._draw_faces(painter, at, ink, facing, front=False)
        hidden = self.hidden_edges()
        self._draw_edges(painter, at, self._solid, hidden,
                         QPen(_faded(ink.text, 120), 1, Qt.DashLine))
        for arrow in arrows:
            painter.setPen(QPen(_faded(arrow.color, 150), 1.2))
            painter.drawLine(at(np.zeros(3)), at(arrow.leaves))
        if self._folded is not None and self.show_folded:
            behind = self.hidden_edges(self._folded)
            self._draw_edges(painter, at, self._folded, behind,
                             QPen(_faded(ink.folded, 130), 1))
            self._draw_edges(
                painter, at, self._folded,
                set(self._folded.zone.edges) - set(behind),
                QPen(ink.folded, 1.6))
        self._draw_faces(painter, at, ink, facing, front=True)
        self._draw_edges(painter, at, self._solid,
                         set(self._solid.zone.edges) - set(hidden),
                         QPen(ink.text, 1.3))
        for arrow in arrows:
            if arrow.tip[2] >= 0:
                self._draw_arrow(painter, at, arrow)
        self._draw_path(painter, at, ink)
        self._draw_labels(painter, rect, ink)

    def _projection(self, rect):
        """A function from a rotated vector to where it is on the
        page."""
        rect = self._frame(rect)
        centre = rect.center()
        room = max(min(rect.width(), rect.height()) / 2 - MARGIN, 10.0)
        scale = room / ((self._solid.reach if self._solid else 1.0)
                        * ARROW)
        return lambda v: QPointF(centre.x() + v[0] * scale,
                                 centre.y() - v[1] * scale)

    def _frame(self, rect) -> QRectF:
        """What the legend leaves of the page."""
        return rect.adjusted(0, self._legend_height(), 0, 0)

    def hidden_edges(self, solid=None) -> list:
        """The edges with no face on this side of the solid, as pairs
        of corners."""
        solid = solid or self._solid
        facing = solid.facing(self.rotation)
        return [edge for edge, faces in solid.beside.items()
                if not facing[faces].any()]

    def _draw_faces(self, painter, at, ink, facing, front: bool) -> None:
        corners = self._solid.vertices @ self.rotation.T
        toward = (self._solid.normals @ self.rotation.T)[:, 2]
        painter.setPen(Qt.NoPen)
        for face, near, tilt in zip(self._solid.zone.faces, facing,
                                    toward, strict=True):
            if bool(near) != front:
                continue
            # A face square to the eye a little lighter than one seen
            # askew, which is what makes a flat drawing look solid.
            painter.setBrush(_faded(
                ink.face, int(52 - 30 * abs(tilt)) if front else 22))
            painter.drawPolygon(QPolygonF(
                [at(corners[i]) for i in face]))
        painter.setBrush(Qt.NoBrush)

    def _draw_edges(self, painter, at, solid, edges, pen) -> None:
        corners = solid.vertices @ self.rotation.T
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        for i, j in edges:
            painter.drawLine(at(corners[i]), at(corners[j]))

    def _arrows(self, ink) -> list[_Arrow]:
        arrows = []
        for vector, color, name in zip(self.arrows, ink.axes,
                                       AXIS_NAMES, strict=True):
            unit = vector / np.linalg.norm(vector)
            if self._solid.flat and abs(
                    self._solid.normals[0] @ unit) > 0.999:
                continue                # a dot over Gamma from above
            turned = unit @ self.rotation.T
            arrows.append(_Arrow(
                name, color, turned * self._solid.exit(unit),
                turned * self._solid.reach * ARROW))
        return arrows

    def _draw_arrow(self, painter, at, arrow) -> None:
        """The part outside the solid; the rest is drawn fainter, in
        among what is inside."""
        _draw_arrow(painter, at(arrow.leaves), at(arrow.tip),
                    arrow.color)

    def _draw_path(self, painter, at, ink) -> None:
        if not self.points:
            return
        spots = self._spots(at)
        pen = QPen(ink.path, 2.8)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        for run in self.runs:
            for first, second in zip(run, run[1:], strict=False):
                painter.drawLine(spots[first], spots[second])
        visited = self._visited()
        # The path's own last, over any other name for the same point.
        for label, spot in sorted(spots.items(),
                                  key=lambda item: item[0] in visited):
            on = label in visited
            painter.setPen(QPen(ink.base if on else ink.text, 1.2))
            painter.setBrush(ink.path if on else ink.base)
            painter.drawEllipse(spot, 4.5 if on else 3.5,
                                4.5 if on else 3.5)
            if label in (self.hovered, self.selected):
                painter.setPen(QPen(ink.path, 1.6))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(spot, 8, 8)
        painter.setBrush(Qt.NoBrush)

    def _visited(self) -> set:
        return {label for run in self.runs for label in run}

    def _spots(self, at) -> dict:
        return {label: at(v) for label, v in zip(
            self.points, self._cartesian(self.points.values())
            @ self.rotation.T, strict=True)}

    # -- the letters ---------------------------------------------------

    def label_boxes(self) -> dict:
        """Where each letter on the drawing goes, by what it says."""
        return {label.text: label.box
                for label in self._labels(QRectF(self.rect()),
                                          colors(self.palette()))}

    def _labels(self, rect, ink) -> list[_Label]:
        """Every letter with its place: beside what it names, on the
        side away from the middle of the solid where there is room
        there, and off the other letters, the points and the lines
        otherwise."""
        at = self._projection(rect)
        placer = _Placer(rect, self._font())
        for box in self._corners(rect):
            placer.taken.append(box)
        spots = self._spots(at) if self.points else {}
        for spot in spots.values():
            placer.taken_points.append((spot.x(), spot.y()))
        for run in self.runs:
            for first, second in zip(run, run[1:], strict=False):
                placer.avoid_line(spots[first], spots[second])
        arrows = self._arrows(ink) if self.show_axes else []
        for arrow in arrows:
            placer.avoid_line(at(np.zeros(3)), at(arrow.tip))
        centre = self._frame(rect).center()
        for arrow in arrows:
            placer.place(arrow.name, at(arrow.tip), centre, arrow.color)
        depth = dict(zip(self.points, self._cartesian(
            self.points.values()) @ self.rotation.T, strict=True))
        # The nearest first, so that where there is not room for all
        # of them it is a far one that stands off.
        for label in sorted(spots, key=lambda one: -depth[one][2]):
            placer.place(kpath.pretty(label), spots[label], centre,
                         ink.text)
        return placer.placed

    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setWeight(QFont.DemiBold)
        return font

    def _corners(self, rect) -> list[QRectF]:
        """What the legend and the triad take."""
        boxes = []
        if self.show_axes:
            boxes.append(QRectF(rect.left(), rect.bottom() - 60, 60, 60))
        if self._legend():
            metrics = QFontMetricsF(self.font())
            boxes.append(QRectF(
                rect.left(), rect.top(),
                max(map(metrics.horizontalAdvance, self._legend())) + 36,
                self._legend_height()))
        return boxes

    def _legend(self) -> tuple:
        if self._folded is None or not self.show_folded:
            return ()
        return (f"The {'layer' if self._solid.flat else 'crystal'}'s "
                f"zone",
                f"This cell's, folded {self._kpath.folds} times")

    def _legend_height(self) -> float:
        rows = len(self._legend())
        return rows and rows * QFontMetricsF(self.font()).height() + 8

    def _draw_labels(self, painter, rect, ink) -> None:
        metrics = QFontMetricsF(self.font())
        for row, (text, color) in enumerate(zip(
                self._legend(), (ink.text, ink.folded), strict=False)):
            y = rect.top() + 6 + (row + 0.5) * metrics.height()
            painter.setPen(QPen(color, 1.6))
            painter.drawLine(QPointF(rect.left() + 8, y),
                             QPointF(rect.left() + 24, y))
            _draw_text(painter, text, self.font(),
                       QPointF(rect.left() + 30,
                               y + metrics.capHeight() / 2), ink.text,
                       ink.base)
        if self.show_axes:
            self._draw_triad(painter, rect, ink)
        for label in self._labels(rect, ink):
            _draw_text(painter, label.text, self._font(), label.baseline,
                       label.color, ink.base)

    def _draw_triad(self, painter, rect, ink) -> None:
        # The real-space triad, small, in a corner: which way a, b and
        # c run in this frame is what relates the zone to the crystal.
        corner = QPointF(rect.left() + 30, rect.bottom() - 30)
        metrics = QFontMetricsF(self.font())
        for name, vector, color in zip("abc", self.triad, ink.axes,
                                       strict=True):
            x, y, _z = vector / np.linalg.norm(vector) @ self.rotation.T
            end = corner + QPointF(18 * x, -18 * y)
            painter.setPen(QPen(color, 1.5))
            painter.drawLine(corner, end)
            size = metrics.tightBoundingRect(name)
            middle = corner + QPointF(25 * x, -25 * y)
            _draw_text(painter, name, self.font(),
                       middle - size.center(), color, ink.base)

    # -- a file of it --------------------------------------------------

    def save(self, path, size=None, scale: int = 2,
             palette: QPalette | None = PAGE) -> Path:
        """Draw it into a PNG or an SVG, which the suffix names, as it
        is seen now.

        On white, because a picture somebody asked for is going into a
        document; ``palette=None`` draws it as the window has it.
        ``scale`` is a PNG's pixels to one of the ``size``'s.
        """
        path = Path(path)
        width, height = size or (self.width(), self.height())
        if path.suffix.lower() == ".svg":
            from PySide6.QtSvg import QSvgGenerator

            # Into memory and not to a file: the generator keeps a file
            # open until it is deleted, and Windows renames no open one.
            drawn = QBuffer()

            def device():
                out = QSvgGenerator()
                out.setOutputDevice(drawn)
                out.setSize(QSize(width, height))
                out.setViewBox(QRectF(0, 0, width, height))
                out.setTitle("Brillouin zone")
                return out
        elif path.suffix.lower() == ".png":
            def device():
                out = QImage(width * scale, height * scale,
                             QImage.Format_ARGB32_Premultiplied)
                out.setDevicePixelRatio(scale)
                return out
        else:
            raise ValueError(f"a zone is saved as PNG or SVG, and not as "
                             f"{path.suffix or 'a file with no suffix'}")
        if not path.parent.is_dir():
            raise FileNotFoundError(f"there is no folder {path.parent}")
        with atomic.replacing(path) as partial:
            canvas = device()
            painter = QPainter()
            if not painter.begin(canvas):
                raise OSError(f"could not write {path}")
            try:
                self.paint(painter, QRectF(0, 0, width, height), palette)
            finally:
                painter.end()
            if not isinstance(canvas, QImage):
                partial.write_bytes(drawn.data().data())
            elif not canvas.save(str(partial), "PNG"):
                raise OSError(f"could not write {path}")
        return path

    def ask_and_save(self) -> None:
        """Save it where somebody says."""
        name, chosen = QFileDialog.getSaveFileName(
            self, "Save the zone", "brillouin_zone.png",
            "PNG image (*.png);;SVG drawing (*.svg)")
        if not name:
            return
        path = Path(name)
        if not path.suffix:
            path = path.with_suffix(".svg" if "svg" in chosen else ".png")
        try:
            self.save(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Save the zone", str(exc))


# ======================================================================
#  PIECES OF THE DRAWING
# ======================================================================

@dataclass(frozen=True)
class _Arrow:
    name: str
    color: QColor
    #: Where it comes out of the solid, and its end, both rotated.
    leaves: np.ndarray
    tip: np.ndarray


@dataclass(frozen=True)
class _Label:
    text: str
    box: QRectF
    baseline: QPointF
    color: QColor


class _Placer:
    """Puts letters beside what they name without putting one over
    another.

    Each goes to the cheapest of a ring of places, in the order they
    are asked for, and a placed one is an obstacle to the next: greedy,
    which is enough for the dozen or two a zone has and quick enough to
    do again at every step of a drag.
    """

    ANGLES = np.radians(np.arange(0, 360, 22.5))
    GAPS = (7.0, 12.0, 18.0, 26.0)

    def __init__(self, rect, font):
        self.rect = rect
        self.metrics = QFontMetricsF(font)
        self.placed: list[_Label] = []
        self.taken: list[QRectF] = []
        self.taken_points: list[tuple] = []
        self._ink: list[np.ndarray] = []

    def avoid_line(self, start, stop) -> None:
        """A line is a string of points, close enough together that no
        letter fits between two."""
        a = np.array([start.x(), start.y()])
        b = np.array([stop.x(), stop.y()])
        steps = int(np.linalg.norm(b - a) // 4) + 2
        self._ink.append(a + np.linspace(0, 1, steps)[:, None] * (b - a))

    def place(self, text: str, spot, centre, color) -> None:
        tight = self.metrics.tightBoundingRect(text)
        # Wider than the ink, or two letters side by side are a word.
        half = np.array([tight.width() / 2 + 3, tight.height() / 2 + 1.5])
        here = np.array([spot.x(), spot.y()])
        away = here - [centre.x(), centre.y()]
        # Straight up for Gamma, which is in the middle.
        wanted = (np.arctan2(away[1], away[0])
                  if np.linalg.norm(away) > 4 else -np.pi / 2)

        turn, gap = (grid.ravel() for grid in np.meshgrid(
            self.ANGLES, self.GAPS, indexing="ij"))
        turn = turn + wanted
        way = np.stack([np.cos(turn), np.sin(turn)], axis=1)
        # The gap is to the letter's edge and not to its middle.
        edge = 1 / np.maximum(np.abs(way) / half, 1e-9).max(axis=1)
        middle = here + way * (gap + edge)[:, None]

        cost = gap * 0.5 + 3 * (1 - np.cos(turn - wanted))
        low, high = middle - half, middle + half
        page = self.rect.adjusted(2, 2, -2, -2)
        cost += 1000 * ((low < [page.left(), page.top()]).any(axis=1)
                        | (high > [page.right(), page.bottom()]).any(
                            axis=1))
        for box in self.taken:
            cost += 1000 * ((low[:, 0] < box.right())
                            & (high[:, 0] > box.left())
                            & (low[:, 1] < box.bottom())
                            & (high[:, 1] > box.top()))
        cost += 60 * _inside(np.array(self.taken_points), low - 4,
                             high + 4)
        for line in self._ink:
            cost += 6 * np.minimum(_inside(line, low, high), 2)

        best = int(np.argmin(cost))
        box = QRectF(QPointF(*low[best]), QPointF(*high[best]))
        self.taken.append(box)
        self.placed.append(_Label(
            text, box, box.center() - tight.center(), color))


def _inside(points, low, high) -> np.ndarray:
    """How many of ``points`` each box has in it."""
    if not len(points):
        return np.zeros(len(low))
    return ((points[None] > low[:, None])
            & (points[None] < high[:, None])).all(axis=2).sum(axis=1)


def _faded(color, alpha: int) -> QColor:
    color = QColor(color)
    color.setAlpha(alpha)
    return color


def _draw_text(painter, text, font, baseline, color, halo) -> None:
    """Letters with a rim of the page round them, so that a line
    behind does not run into one.  As outlines, which also leaves an
    SVG needing no font."""
    path = QPainterPath()
    path.addText(baseline, font, text)
    rim = QPen(_faded(halo, 215), 3.5)
    rim.setJoinStyle(Qt.RoundJoin)
    painter.setPen(rim)
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(path)
    painter.fillPath(path, color)


def _draw_arrow(painter, start, tip, color) -> None:
    along = np.array([tip.x() - start.x(), tip.y() - start.y()])
    length = float(np.linalg.norm(along))
    painter.setPen(QPen(color, 2))
    painter.setBrush(color)
    if length < 9:                       # end on, or very nearly
        painter.drawEllipse(tip, 2.5, 2.5)
        painter.setBrush(Qt.NoBrush)
        return
    along /= length
    across = np.array([-along[1], along[0]])
    end = np.array([tip.x(), tip.y()])
    neck = end - 9 * along
    painter.drawLine(start, QPointF(*neck))
    painter.setPen(Qt.NoPen)
    painter.drawPolygon(QPolygonF([
        tip, QPointF(*(neck + 4 * across)), QPointF(*(neck - 4 * across))]))
    painter.setBrush(Qt.NoBrush)


# ======================================================================
#  TURNING
# ======================================================================

def _rotation(about_x: float, about_y: float) -> np.ndarray:
    cx, sx = np.cos(about_x), np.sin(about_x)
    cy, sy = np.cos(about_y), np.sin(about_y)
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    return rx @ ry


def _looking(direction) -> np.ndarray:
    """The rotation that looks along ``direction``, with z up, or y
    where z is what is looked along: the viewport's rule
    (``CrystalScene.look_along``), so a zone seen along b1 is the way
    up the crystal is."""
    ahead = np.asarray(direction, dtype=float)
    ahead = ahead / np.linalg.norm(ahead)
    trial = np.array([0.0, 0.0, 1.0])
    if abs(trial @ ahead) > 0.9:
        trial = np.array([0.0, 1.0, 0.0])
    up = trial - (trial @ ahead) * ahead
    up /= np.linalg.norm(up)
    return np.array([np.cross(ahead, up), up, -ahead])


def _clearest(spots, points: int) -> np.ndarray:
    """The view from a little above in which ``spots`` are furthest
    apart, the last ``points`` of them on the near side.

    The points of a path are all in one wedge of the zone, so a fixed
    view has them edge on, or behind the solid, for whichever crystals
    it was not chosen for.
    """
    reach = float(np.linalg.norm(spots, axis=1).max()) or 1.0
    spots = spots / reach
    i, j = np.triu_indices(len(spots), 1)
    best, chosen = np.inf, None
    for height in (0.25, 0.4, 0.55):
        for turn in np.radians(np.arange(0, 360, 7.5)):
            flat = np.sqrt(1 - height ** 2)
            rotation = _looking((-flat * np.cos(turn),
                                 -flat * np.sin(turn), -height))
            seen = spots @ rotation.T
            apart = ((seen[i, :2] - seen[j, :2]) ** 2).sum(axis=1)
            cost = (1 / (apart + 2e-3)).sum()
            if points:
                cost *= 1.5 - np.clip(
                    3 * seen[-points:, 2].mean(), -0.5, 0.5)
            if cost < best * (1 - 1e-9):
                best, chosen = cost, rotation
    return chosen


def save_zone(zone_block, path, size=(520, 520), scale: int = 2) -> Path:
    """A :class:`~xtal.modules.report.Zone` as a PNG or an SVG for the
    run folder, in the window's colours as the plots beside it are."""
    view = BrillouinView()
    view.set_zone(zone_block)
    return view.save(path, size, scale, palette=None)
