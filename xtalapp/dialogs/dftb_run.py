"""
xtalapp.dialogs.dftb_run
========================
The parameters of one of DFTB+'s own runs, and the Hamiltonian it
inherits.

Every run of :mod:`xtal.modules.dftb_runs` is computed with the DFTB+
panel's Hamiltonian, and this is where that is made true: the values
the dialog hands back carry the panel's form under ``hamiltonian``, and
the dialog says which Hamiltonian it is in a line at the top -- because
a band structure started with the panel set to non-SCC, and not
noticed, is an afternoon lost.

:class:`BandStructureDialog` adds what a band structure needs a
picture for: whose path to take, and the path itself as letters in a
line that can be edited, drawn through the Brillouin zone of the open
crystal as it is typed or clicked.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
)

from xtal.analysis import kpath
from xtal.core import p1
from xtal.ff.dftb import params as dftb_params
from xtalapp.dialogs.answered import answered
from xtalapp.dialogs.module_form import ModuleDialog
from xtalapp.docks.ff_panel import panel_options
from xtalapp.reciprocal.choice import show_choices
from xtalapp.widgets.tone import HINT, WARNING_BOX, set_tone


class DftbRunDialog(ModuleDialog):
    """The generated form, the Hamiltonian line above it, and the
    panel's values under ``hamiltonian`` in what it returns."""

    def __init__(self, module, action, parent=None, initial=None):
        super().__init__(module, action, parent, initial)
        # Empty when there is no panel: the run then gets
        # DFTBOptions' defaults, which are the panel's.
        self.hamiltonian = panel_options(parent, "dftb")
        method = dict(dftb_params.METHODS).get(
            self.hamiltonian.get("method", "dftb3"), "DFTB3")
        self.summary = QLabel(
            f"Hamiltonian from the DFTB+ panel: {method}"
            + (f", {self.hamiltonian['dispersion']} dispersion"
               if self.hamiltonian.get("dispersion", "none") != "none"
               else ""))
        self.summary.setWordWrap(True)
        self.layout().insertWidget(0, self.summary)

    def values(self) -> dict:
        values = super().values()
        values["hamiltonian"] = dict(self.hamiltonian)
        values["frozen"] = frozen_labels(self.parent())
        return values

    @classmethod
    def ask(cls, module, action, parent=None, initial=None):
        with answered(cls(module, action, parent, initial)) as dialog:
            if dialog.exec() != QDialog.Accepted:
                return None
            return dialog.values()


class BandStructureDialog(DftbRunDialog):
    """The path, typed as letters or clicked in the zone.

    It is the crystal's, in the basis of the cell in front, because
    that is the cell DFTB+ is given.  Where that cell holds several
    primitive ones the bands come out folded, which the dialog says
    beside the button that reduces it.
    """

    def __init__(self, module, action, parent=None, initial=None):
        super().__init__(module, action, parent, initial)
        from xtalapp.widgets.brillouin import BrillouinView

        self.setWindowTitle("DFTB+: Band structure")
        self.document = _document_of(parent)
        #: The convention's own path for this crystal, or ``None``.
        self.path: kpath.KPath | None = None
        self.path_edit = self.form.widgets["path"]
        self.convention_box = self.form.widgets["convention"]
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.reduce_button = QPushButton("Reduce to primitive cell")
        self.reduce_button.setToolTip(
            "Symmetry ▸ Reduce to primitive cell, on the open "
            "structure: one step, which Ctrl+Z takes back")
        self.reduce_button.clicked.connect(self.reduce)
        self.view = BrillouinView(self)
        self.view.setMinimumHeight(220)
        self.view.set_editable(True)
        self.view.pathEdited.connect(self._path_clicked)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.citation = QLabel("")
        self.citation.setWordWrap(True)
        self.citation.setTextInteractionFlags(Qt.TextSelectableByMouse)
        set_tone(self.citation, HINT)
        reset = QPushButton("Recommended path")
        reset.setToolTip("The convention's own path for this crystal")
        reset.clicked.connect(self.use_preset)
        row = QHBoxLayout()
        row.addWidget(self.status, 1)
        row.addWidget(reset)
        layout = self.layout()
        # The form's trailing stretch would take the slack the zone
        # should have, and leave a hole under the path's description.
        for index in range(layout.count() - 1, -1, -1):
            if layout.itemAt(index).spacerItem() is not None:
                layout.takeAt(index)
        layout.insertWidget(layout.count() - 1, self.note)
        layout.insertWidget(layout.count() - 1, self.reduce_button, 0,
                            Qt.AlignLeft)
        layout.insertWidget(layout.count() - 1, self.view, 1)
        layout.insertLayout(layout.count() - 1, row)
        layout.insertWidget(layout.count() - 1, self.citation)

        self._read()
        self.path_edit.textChanged.connect(self._path_changed)
        self.convention_box.currentIndexChanged.connect(
            self._convention_changed)
        self.resize(520, 780)

    # -- reading the crystal -------------------------------------------

    def _read(self, keep: bool = True) -> None:
        """The path of the crystal as it is now.  ``keep`` leaves the
        text as it is where its letters are points of this crystal: it
        may be what was run last, on another one."""
        self.path, problem = None, ""
        if self.document is not None:
            try:
                self.path = kpath.special_path(
                    self.document.structure,
                    self._convention_for(self.document.structure))
                self.view.set_kpath(self.path)
            except (RuntimeError, ValueError) as exc:
                self.path, problem = None, str(exc)
        self._show_notes(problem)
        if self.path is None:
            self._allow(False)
            return
        text = self.path_edit.text()
        if not (keep and self._is_path(text)):
            self._write(self.path.text)
        self._path_changed()

    def _convention_for(self, structure) -> str:
        """The one in the box, unless that is a layer's, remembered
        from the last run, and this is none."""
        box = self.convention_box
        if box.currentData() == kpath.LAYER and kpath.find_sheet(
                structure) is None:
            box.blockSignals(True)
            box.setCurrentIndex(box.findData(kpath.AUTO))
            box.blockSignals(False)
        return box.currentData()

    def _is_path(self, text: str) -> bool:
        try:
            kpath.parse_path(text, self.path.points)
        except ValueError:
            return False
        return True

    def _convention_changed(self, _index) -> None:
        # The same letter is another vector in the other convention.
        self._read(keep=False)

    def _show_notes(self, problem: str) -> None:
        path = self.path
        said = [problem] if path is None else path.notes
        self.note.setText("\n\n".join(said))
        self.note.setVisible(any(said))
        set_tone(self.note, WARNING_BOX
                 if path is None or path.cautions else HINT)
        self.reduce_button.setVisible(
            path is not None and path.folds > 1)
        action = getattr(self.parent(), "actions_", {}).get("primitive")
        self.reduce_button.setEnabled(
            action is not None and action.isEnabled())
        show_choices(self.convention_box, path)
        self.convention_box.setEnabled(
            path is not None and (not path.fallback
                                  or path.sheet is not None))
        self.citation.setText(
            f"Cite {path.citation}" if path and path.citation else "")

    def reduce(self) -> None:
        """Reduce the open structure, as the Symmetry menu does, and
        read its path again: the axes may be others than HPKOT's."""
        # At the tolerance the cells were counted at.  The menu's
        # 1e-5 A finds none in MFU-4l, whose four decimals are coarser.
        self.parent().standardize_cell(
            to_primitive=True, symprec=p1.SPECIAL_POSITION_TOL)
        self._structure = self.document.structure
        self._read()

    # -- the path ------------------------------------------------------

    def use_preset(self) -> None:
        if self.path is not None:
            self._write(self.path.text)
            self._path_changed()

    def _write(self, text: str) -> None:
        self.path_edit.blockSignals(True)
        self.path_edit.setText(text)
        self.path_edit.blockSignals(False)

    def _path_changed(self, *_args) -> None:
        if self.path is None:
            return
        try:
            runs = kpath.parse_path(
                self.path_edit.text() or self.path.text,
                self.path.points)
        except ValueError as exc:
            self.status.setText(str(exc) if self.path.runs else "")
            self._allow(False)
            return
        self.view.set_path(self.path.points, runs)
        self._judge(runs)

    def _path_clicked(self, runs) -> None:
        """What was clicked, which may not be a path yet: the text
        parser refuses one point, and takes none to mean the
        recommended path."""
        self._write(",".join("".join(run) for run in runs))
        self._judge(runs)

    def _judge(self, runs) -> None:
        """Say what the path is made of, or what it still lacks."""
        if not runs:
            said = ("The path is empty. Click a point of the zone to "
                    "start one.")
        elif any(len(run) < 2 for run in runs):
            said = ("One part of the path has one point. Click another "
                    "to go on from it.")
        else:
            on_it = dict.fromkeys(name for run in runs for name in run)
            said = ("In fractions of this cell's reciprocal vectors: "
                    + ", ".join(f"{kpath.pretty(name)} "
                                f"({_numbers(self.path.points[name])})"
                                for name in on_it))
        self.status.setText(said)
        self._allow(bool(runs) and all(len(run) > 1 for run in runs))

    def _allow(self, run: bool) -> None:
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(run)


def _numbers(k) -> str:
    return " ".join(f"{round(v, 4) + 0.0:g}" for v in k)


def frozen_labels(window) -> list[str]:
    """The labels of the frozen sites of the tab in front.

    Labels and not indices: the run is handed the structure with its
    markers taken out, and an index from the document names a
    different site in that one.
    """
    document = _document_of(window)
    if document is None:
        return []
    sites = document.structure.sites
    return sorted(sites[i].label for i in document.frozen_sites()
                  if i < len(sites))


def _document_of(window):
    return window.current_document() if window is not None and \
        hasattr(window, "current_document") else None
