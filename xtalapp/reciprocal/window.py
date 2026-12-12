"""
xtalapp.reciprocal.window
=========================
The reciprocal space of one open structure: its Brillouin zone, the
path a band structure would take through it, and the coordinates to
put into a calculation.

**Every number on it is of the cell the box at the top names.**  A
k-point's coordinates are nothing without their cell, and there are
two a person may want: the one in the tab, and the crystal's standard
primitive cell, where the bands are not folded.  So one box governs
the lattice, the arrows on the zone, the points and what is exported,
and an export in the primitive basis writes that cell as well.

**It reads the document and never edits it.**  There is no undo step
here.  The one way to a new structure, *Open primitive cell*, opens it
in a tab of its own: reducing the tab in front would cost it its
bonds, its hidden atoms and its groups.

The crystal is read again a moment after each edit rather than during
it, because a drag announces every step of itself; anything that
writes asks for the reading first (:meth:`ReciprocalWindow.catch_up`).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from xtal.analysis import kpath
from xtal.analysis import kpath_formats as formats
from xtal.core.elements import is_dummy
from xtal.core.spacegroup import SpaceGroup
from xtal.workspace import safe_name
from xtalapp import windows
from xtalapp.docks import scrolling
from xtalapp.reciprocal.point import AddPointDialog
from xtalapp.widgets.brillouin import AXIS_NAMES, BASIS_NAMES, BrillouinView
from xtalapp.widgets.tone import HINT, WARNING, WARNING_BOX, set_tone

#: How long after the last edit the crystal is read again, in ms.
SETTLE = 120


class ReciprocalWindow(QMainWindow):
    """One document's zone, path and points."""

    def __init__(self, window, document):
        super().__init__(window, Qt.Window)
        self.window_ = window
        self.document = document
        #: What is shown, with the points and the runs as a person has
        #: made them; ``recommended`` is as the convention gives it.
        self.path: kpath.KPath | None = None
        self.recommended: kpath.KPath | None = None
        #: name -> (k, basis): kept as they were given, because the
        #: cell they are fractions of may be edited.
        self._custom: dict = {}
        self._own = False               # whether the runs are a person's
        self._text_problem = ""
        self._stale = False
        self._folder: str | None = None
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(SETTLE)
        self._settle.timeout.connect(self.catch_up)

        self._build()
        document.structureChanged.connect(self._on_structure_changed)
        document.titleChanged.connect(self._retitle)
        self._retitle()
        self.refresh()
        self.resize(1160, 800)

    # ==================================================================
    #  THE WIDGETS
    # ==================================================================

    def _build(self) -> None:
        self.view = BrillouinView()
        self.view.set_editable(True)
        self.view.setMinimumSize(260, 260)
        self.view.pathEdited.connect(self._on_path_clicked)

        side = QWidget()
        column = QVBoxLayout(side)
        column.addWidget(self._basis_section())
        column.addWidget(self._symmetry_section())
        column.addWidget(self._path_section(), 1)
        column.addWidget(self._lattice_section())

        right = QWidget()
        layout = QVBoxLayout(right)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(scrolling(side), 1)
        layout.addWidget(self._export_section())

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.view)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setSizes([610, 550])
        split.setChildrenCollapsible(False)
        self.setCentralWidget(split)
        self.statusBar()

    def _basis_section(self) -> QWidget:
        self.basis_box = QComboBox()
        self.basis_box.setToolTip(
            "Which cell every number here is of, and the one a "
            "calculation has to be run in")
        for key, label in BASIS_NAMES.items():
            self.basis_box.addItem(label, key)
        self.basis_box.currentIndexChanged.connect(self._on_basis)
        self.note = QLabel()
        self.note.setWordWrap(True)
        set_tone(self.note, WARNING_BOX)
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Coordinates in"))
        row.addWidget(self.basis_box, 1)
        layout.addLayout(row)
        layout.addWidget(self.note)
        return box

    def _lattice_section(self) -> QWidget:
        self.lattice_table = _table(("", "x", "y", "z", "Length"))
        self.lattice_table.setRowCount(6)
        self.lattice_table.setSelectionMode(
            QAbstractItemView.NoSelection)
        self.two_pi = QCheckBox("Include 2π in b₁, b₂, b₃")
        self.two_pi.setToolTip(
            "Off, a reciprocal length is 1/d, as a crystallographer "
            "writes it. The Cartesian k-points always have it.")
        self.two_pi.toggled.connect(lambda _on: self._show_lattice())
        self.volumes = QLabel()
        self.volumes.setWordWrap(True)
        self.volumes.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box = QGroupBox("Lattice")
        layout = QVBoxLayout(box)
        layout.addWidget(self.lattice_table)
        layout.addWidget(self.volumes)
        layout.addWidget(self.two_pi)
        return box

    def _symmetry_section(self) -> QWidget:
        self.group = QLabel()
        self.group.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.convention_box = QComboBox()
        self.convention_box.setToolTip(
            "Whose special points and whose path through them")
        for name in kpath.CONVENTIONS.names():
            convention = kpath.CONVENTIONS.get(name)
            self.convention_box.addItem(convention.label, name)
            here = convention.availability()
            if not here:
                row = self.convention_box.count() - 1
                item = self.convention_box.model().item(row)
                item.setEnabled(False)
                item.setToolTip(here.reason)
        self.convention_box.currentIndexChanged.connect(
            self._on_convention)
        self.time_reversal = QCheckBox("Time reversal")
        self.time_reversal.setChecked(True)
        self.time_reversal.setToolTip(
            "Clear it for a magnetic crystal with no inversion centre, "
            "where the bands at -k are not those at k: the path then "
            "goes through both")
        self.time_reversal.toggled.connect(lambda _on: self.refresh())
        self.citation = QLabel()
        self.citation.setWordWrap(True)
        self.citation.setTextInteractionFlags(Qt.TextSelectableByMouse)
        set_tone(self.citation, HINT)
        box = QGroupBox("Symmetry")
        layout = QVBoxLayout(box)
        form = QFormLayout()
        form.addRow("Space group", self.group)
        row = QHBoxLayout()
        row.addWidget(self.convention_box)
        row.addWidget(self.time_reversal)
        form.addRow("Convention", row)
        layout.addLayout(form)
        # Across the box: in the form it was a narrow column, cut off.
        layout.addWidget(self.citation)
        return box

    def _path_section(self) -> QWidget:
        self.path_edit = QLineEdit()
        self.path_edit.setToolTip(
            "The points in order, Γ written G, with a comma where the "
            "path jumps: GXWKGL,UX")
        self.path_edit.textEdited.connect(self._on_text)
        self.path_note = QLabel()
        self.path_note.setWordWrap(True)
        set_tone(self.path_note, WARNING)
        self.recommended_button = QPushButton("Recommended")
        self.recommended_button.setToolTip(
            "Back to the convention's own path")
        self.recommended_button.clicked.connect(self.use_recommended)
        self.add_button = QPushButton("Add point…")
        self.add_button.setToolTip(
            "Name a point of your own, to click or type into the path")
        self.add_button.clicked.connect(self.add_point)
        self.remove_button = QPushButton("Remove my points")
        self.remove_button.setToolTip(
            "Forget the points added here, and go back to the "
            "recommended path if it used one")
        self.remove_button.clicked.connect(self.remove_points)
        self.density = QDoubleSpinBox()
        self.density.setRange(1, 1000)
        self.density.setDecimals(0)
        self.density.setValue(kpath.DEFAULT_DENSITY)
        self.density.setToolTip(
            "How finely the path is sampled, in points per 1/Å of it")
        self.density.valueChanged.connect(lambda _v: self._show_points())

        self.table = _table(("Point", "k (fractions)", "k (1/Å)",
                             "Distance", "Samples"))
        # As wide as what is in them, and scrolled where that is too
        # wide: half a coordinate is none.
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setStretchLastSection(True)
        self.table.horizontalHeaderItem(2).setToolTip(
            "Cartesian, with the 2π")
        self.table.horizontalHeaderItem(3).setToolTip(
            "Along the path, in 1/Å")
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeaderItem(4).setToolTip(
            "How many k-points to the next row")
        self.table.setMinimumHeight(210)
        self.table.itemSelectionChanged.connect(self._on_row)

        box = QGroupBox("Path")
        layout = QVBoxLayout(box)
        layout.addWidget(self.path_edit)
        layout.addWidget(self.path_note)
        row = QHBoxLayout()
        for button in (self.recommended_button, self.add_button,
                       self.remove_button):
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Points per 1/Å"))
        row.addWidget(self.density)
        row.addStretch(1)
        layout.addLayout(row)
        return box

    def _export_section(self) -> QWidget:
        self.format_box = QComboBox()
        for name in formats.FORMATS.names():
            self.format_box.addItem(formats.FORMATS.get(name).label, name)
        self.format_box.currentIndexChanged.connect(
            lambda _i: self._show_export())
        self.format_note = QLabel()
        self.format_note.setWordWrap(True)
        set_tone(self.format_note, HINT)
        self.export_button = QPushButton("Export…")
        self.export_button.clicked.connect(self.export)
        self.copy_button = QPushButton("Copy table")
        self.copy_button.setToolTip(
            "The points as CSV, for a spreadsheet")
        self.copy_button.clicked.connect(self.copy)
        self.primitive_button = QPushButton("Open primitive cell")
        self.primitive_button.setToolTip(
            "The crystal in its standard primitive cell, in a new tab. "
            "This tab is left as it is.")
        self.primitive_button.clicked.connect(self.open_primitive)
        box = QWidget()
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        row.addWidget(self.format_box, 1)
        row.addWidget(self.export_button)
        layout.addLayout(row)
        layout.addWidget(self.format_note)
        row = QHBoxLayout()
        row.addWidget(self.copy_button)
        row.addStretch(1)
        row.addWidget(self.primitive_button)
        layout.addLayout(row)
        return box

    # ==================================================================
    #  READING THE CRYSTAL
    # ==================================================================

    @property
    def basis(self) -> str:
        return self.basis_box.currentData()

    def _retitle(self, *_args) -> None:
        self.setWindowTitle(
            f"Reciprocal space — {self.document.title.rstrip('*')}")

    def _on_structure_changed(self, _change) -> None:
        self._stale = True
        if self.isVisible():
            self._settle.start()

    def catch_up(self) -> None:
        """Read the crystal again if it has been edited since."""
        self._settle.stop()
        if self._stale:
            self.refresh()

    def showEvent(self, event) -> None:             # noqa: N802
        self.catch_up()
        super().showEvent(event)

    def refresh(self) -> None:
        """The crystal's path, and a person's own where its points are
        still there."""
        self._stale = False
        before = self.path
        try:
            found = kpath.special_path(
                self.document.structure,
                self.convention_box.currentData(),
                self.time_reversal.isChecked())
            self.view.set_kpath(found)
        except (RuntimeError, ValueError) as exc:
            self._show_nothing(str(exc))
            return
        self.recommended = found
        self.path = self._with_custom(found)
        if self._own:
            if before is not None and before.bravais == found.bravais \
                    and all(name in self.path.points
                            for run in before.runs for name in run):
                self.path = replace(self.path, runs=before.runs)
            else:
                self._own = False
                self.say("Those points are not this crystal's; back to "
                         "the recommended path")
        self._show_all()

    def _with_custom(self, path):
        """``path`` with the points a person added, in the basis of the
        cell it is of now."""
        points = dict(path.points)
        for name, (k, basis) in self._custom.items():
            if basis == "primitive":
                k = np.array(k) @ np.array(path.to_cell)
            # The crystal's own keeps its name: it may have come by
            # one since the point was added.
            points.setdefault(name, tuple(float(v) + 0.0 for v in k))
        return replace(path, points=points)

    def _on_convention(self, _index) -> None:
        # The same letter is another vector in the other convention.
        self._own = False
        self.refresh()

    # ==================================================================
    #  THE PATH
    # ==================================================================

    def set_text(self, text: str) -> None:
        """The path as it would be typed."""
        self.path_edit.setText(text)
        self._on_text(text)

    def _on_text(self, text: str) -> None:
        if self.path is None:
            return
        try:
            runs = kpath.parse_path(text, self.path.points)
        except ValueError as exc:
            # The last path that was one stays on the zone and in the
            # table while this is being typed.
            self._text_problem = str(exc)
            self._show_export()
            return
        self._take(runs)

    def _on_path_clicked(self, runs) -> None:
        self._take(runs)
        self.path_edit.setText(self.path.text)
        if self.table.rowCount():
            self.table.scrollToBottom()

    def _take(self, runs) -> None:
        self._own = True
        self._text_problem = ""
        self.path = replace(self.path, runs=tuple(runs))
        self.view.set_path(self.path.points, self.path.runs)
        self._show_points()
        self._show_export()

    def use_recommended(self) -> None:
        if self.recommended is None:
            return
        self._own = False
        self._text_problem = ""
        self.path = self._with_custom(self.recommended)
        self._show_all()

    def add_point(self) -> None:
        self.catch_up()
        if self.path is None:
            return
        answer = AddPointDialog.ask(self.path, self.basis, self)
        if answer is None:
            return
        name, k, basis = answer
        self._custom[name] = (k, basis)
        self.path = replace(self._with_custom(self.recommended),
                            runs=self.path.runs)
        self._show_all()
        self.say(f"{kpath.pretty(name)} added; click it or type it to "
                 f"put it on the path")

    def remove_points(self) -> None:
        used = {name for run in self.path.runs for name in run}
        mine = set(self._custom) - set(self.recommended.points)
        self._custom.clear()
        if used & mine:
            self.use_recommended()
            return
        self.path = replace(self.recommended, runs=self.path.runs)
        self._show_all()

    def _on_row(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.view.set_selected(
                self.table.item(rows[0].row(), 0).data(Qt.UserRole))

    # ==================================================================
    #  SHOWING IT
    # ==================================================================

    def _on_basis(self, _index) -> None:
        if self.path is not None:
            self._show_all()

    def _two_bases(self) -> bool:
        """Whether the two cells' numbers differ at all."""
        return (self.path is not None and not self.path.fallback
                and not np.array_equal(self.path.to_cell, np.eye(3)))

    def _show_nothing(self, reason: str) -> None:
        self.path = self.recommended = None
        self.note.setText(reason)
        self.note.show()
        self.table.setRowCount(0)
        self.lattice_table.clearContents()
        self.basis_box.setEnabled(False)
        self._show_export()

    def _show_all(self) -> None:
        path = self.path
        two = self._two_bases()
        if not two and self.basis != "cell":
            self.basis_box.blockSignals(True)
            self.basis_box.setCurrentIndex(0)
            self.basis_box.blockSignals(False)
        self.basis_box.setEnabled(two)
        atoms = sum(not is_dummy(e) for e in self.document.cell.elements)
        for row, (label, count) in enumerate(zip(
                BASIS_NAMES.values(), (atoms, atoms / path.folds),
                strict=True)):
            count = int(round(count))
            self.basis_box.setItemText(
                row, f"{label} ({count} atom{'s' * (count != 1)})")
        # The folding is the cell's, and the primitive one has none.
        said = [note for note in path.notes
                if self.basis == "cell" or "folded" not in note]
        self.note.setText("\n\n".join(said))
        self.note.setVisible(bool(said))

        self.view.set_basis(self.basis)
        self.view.set_path(path.points, path.runs)
        self.path_edit.setText(path.text)
        self._show_symmetry()
        self._show_lattice()
        self._show_points()
        self._show_export()

    def _show_symmetry(self) -> None:
        path = self.path
        self.group.setText(
            "not found" if path.fallback else
            f"{path.group_found}, {path.bravais}"
            + (f" (declared {path.group_declared})"
               if path.group_declared != path.group_found else ""))
        # Without the atoms it is ASE's path of the cell's shape that
        # is shown, whichever was asked for, or Gamma and nobody's.
        whose = "setyawan-curtarolo" if path.fallback else path.convention
        self.citation.setText(
            f"Cite {kpath.CONVENTIONS.get(whose).citation}"
            if path.runs or not path.fallback else "")
        self.convention_box.setEnabled(not path.fallback)
        self.time_reversal.setEnabled(
            not path.fallback and not _centrosymmetric(path.group_found))

    def _show_lattice(self) -> None:
        if self.path is None:
            return
        lattice = self.path.lattice(self.basis)
        back = kpath.ReciprocalLattice.of(lattice,
                                          self.two_pi.isChecked())
        rows = [(name, vector, 4, "Å") for name, vector in
                zip("abc", lattice.matrix, strict=True)]
        rows += [(name, vector, None, "1/Å") for name, vector in
                 zip(AXIS_NAMES, back.vectors, strict=True)]
        for row, (name, vector, places, unit) in enumerate(rows):
            numbers = [*vector, np.linalg.norm(vector)]
            cells = [name, *(
                f"{v + 0.0:.{places}f}" if places else _short(v)
                for v in numbers)]
            for column, text in enumerate(cells):
                item = _cell(text)
                item.setToolTip(unit)
                self.lattice_table.setItem(row, column, item)
        self.lattice_table.resizeRowsToContents()
        self.lattice_table.setFixedHeight(
            self.lattice_table.horizontalHeader().height()
            + sum(self.lattice_table.rowHeight(r) for r in range(6)) + 4)
        _a, _b, _c, *angles = lattice.parameters
        self.volumes.setText(
            "α, β, γ = " + ", ".join(f"{v:.2f}°" for v in angles)
            + f"\nVolume {lattice.volume:.3f} Å³, of its Brillouin zone "
              f"{back.zone_volume:.4g} 1/Å³")

    def _show_points(self) -> None:
        if self.path is None:
            return
        rows = kpath.vertex_table(self.path, self.basis,
                                  self.density.value())
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for number, row in enumerate(rows):
            last = number == len(rows) - 1
            cells = (kpath.pretty(row.label),
                     ", ".join(_fraction(v) for v in row.k),
                     ", ".join(_short(v) for v in row.cartesian),
                     f"{row.distance:.4f}",
                     str(row.samples) if row.samples
                     else "" if last else "jump")
            for column, text in enumerate(cells):
                item = _cell(text)
                item.setData(Qt.UserRole, row.label)
                self.table.setItem(number, column, item)
        self.table.clearSelection()
        self.table.resizeRowsToContents()
        self.table.blockSignals(False)

    def _show_export(self) -> None:
        """What can be taken away, and why not where it cannot."""
        path = self.path
        said = self._text_problem
        if path is None:
            said = " "
        elif not said and not path.runs:
            said = ("The path is empty. Click a point of the zone to "
                    "start one.")
        elif not said and any(len(run) < 2 for run in path.runs):
            said = ("One part of the path has one point. Click another "
                    "to go on from it.")
        self.path_note.setText(said)
        self.path_note.setVisible(bool(said.strip()))
        self.export_button.setEnabled(not said)
        self.copy_button.setEnabled(not said)
        self.primitive_button.setEnabled(self._two_bases())
        self.remove_button.setVisible(bool(self._custom))
        chosen = formats.FORMATS.get(self.format_box.currentData())
        self.format_note.setText(
            chosen.note + (" The primitive cell is written beside it."
                           if self.basis == "primitive" else ""))

    def say(self, text: str) -> None:
        self.statusBar().showMessage(text, 10000)

    # ==================================================================
    #  TAKING IT AWAY
    # ==================================================================

    def _stem(self) -> str:
        path = self.document.path
        return path.stem if path is not None else safe_name(
            self.document.title.rstrip("*"))

    def export(self) -> None:
        """Write the path for the chosen code, and the cell it belongs
        to where that is not the one in the tab."""
        self.catch_up()
        if not self.export_button.isEnabled():
            return                  # the edit took the path with it
        chosen = formats.FORMATS.get(self.format_box.currentData())
        start = self._folder or (
            str(self.document.path.parent) if self.document.path
            else self.window_.settings.last_directory)
        folder = QFileDialog.getExistingDirectory(
            self, "Export the path into", start)
        if not folder:
            return
        self._folder = folder
        # A folder was chosen and not a name, so nothing has yet asked
        # about a file that is already there.
        there = [name for name in formats.file_names(
            chosen, self.basis, self._stem())
            if (Path(folder) / name).exists()]
        if there and QMessageBox.question(
                self, "Export the path",
                f"Replace {' and '.join(there)} in {folder}?",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            written = formats.write_with_cell(
                chosen, self.document.structure, self.path, self.basis,
                folder, self.density.value(), self._stem())
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Export the path", str(exc))
            return
        names = " and ".join(file.name for file in written if file)
        self.say(f"Wrote {names} in {folder}")

    def copy(self) -> None:
        self.catch_up()
        if not self.copy_button.isEnabled():
            return
        QApplication.clipboard().setText(formats.path_text(
            formats.FORMATS.get("csv"), self.path, self.basis,
            self.density.value()))
        self.say("Copied the points as CSV")

    def open_primitive(self) -> None:
        """The crystal in the standard primitive cell, in a tab and an
        entry of its own."""
        self.catch_up()
        if not self._two_bases():
            return
        try:
            structure = formats.primitive_structure(
                self.document.structure, self.path)
        except ValueError as exc:
            QMessageBox.warning(self, "Open primitive cell", str(exc))
            return
        self.window_.document_set.new_document(
            structure, f"{self._stem()}-primitive")
        windows.present(self.window_)

    def retire(self) -> None:
        """The document has closed, and this goes with it."""
        self._settle.stop()
        self.document.structureChanged.disconnect(
            self._on_structure_changed)
        self.document.titleChanged.disconnect(self._retitle)
        self.close()
        self.deleteLater()


# ======================================================================
#  PIECES
# ======================================================================

def _table(headers) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(list(headers))
    table.verticalHeader().hide()
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.setWordWrap(False)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.Stretch)
    header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
    return table


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignCenter)
    return item


def _fraction(value: float) -> str:
    return f"{round(value, 4) + 0.0:g}"


def _short(value: float) -> str:
    """Four figures, and no -0 or 1e-17 from the arithmetic."""
    return f"{round(value, 6) + 0.0:.4g}"


def _centrosymmetric(group: str) -> bool:
    try:
        return SpaceGroup.from_name(group).is_centrosymmetric
    except ValueError:
        return False
