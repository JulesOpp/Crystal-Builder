"""
xtalapp.dialogs.chemdraw_export
===============================
File > Export to Draw > Export to ChemDraw...: how the view is drawn
on ChemDraw's page, and what the file is called.

Presentation only.  The styles, the fade, the wedges and the folding
are :class:`xtal.io.cdxml.DrawOptions`; this asks for one and names
the file.  The file goes into the workspace entry, as Export to
ChemDraft's does, so there is a name to edit and no folder to choose.

**A style's defaults follow the style, until a box is ticked by
hand.**  Skeletal wedges its bonds on screen and ACS does not, so
choosing a style turns *Wedges* on or off to match -- unless the
person has clicked it, and then it is theirs.  The fade is the same
bargain told the other way: the Skeletal style greys the back of the
drawing whatever the depth cue says, as the window does, so with the
cue off the hint under it says so rather than promising ink.

The depth cue opens at the view's own (on or off, start, end,
amount), whatever was chosen last: the fade is a property of the view
being drawn.  Everything else opens at the last choice
(:attr:`xtalapp.settings.AppSettings.chemdraw_options`), which is
also what Send to ChemDraft and Export Image's CDXML draw with.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
)

from xtal.io import cdxml
from xtalapp.dialogs.answered import answered
from xtalapp.widgets.tone import HINT, WARNING, set_tone

SUFFIX = ".cdxml"
#: What Windows refuses in a file name, so a workspace synced to a
#: Windows machine, or opened on one, can still be written.
_FORBIDDEN = '<>:"|?*'
#: Windows' device names, its superscript digits among them (``COM¹``)
#: and the console's own two.
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
             *(f"{port}{k}" for port in ("COM", "LPT")
               for k in "0123456789\u00b9\u00b2\u00b3")}


def unwritable(name: str) -> str:
    """Why ``name`` is not a file name on every system, or ``""``.

    Checked on every platform, not only Windows: the entry may be
    synced to a Windows machine, and a file there named ``a:b.cdxml``
    is a stream of ``a``, not a drawing.
    """
    if not name or name in (".", "..") or "/" in name \
            or "\\" in name:
        return ("A file name, not a path: the file goes into the "
                "structure's entry.")
    bad = sorted({c for c in name
                  if c in _FORBIDDEN or ord(c) < 32})
    if bad:
        shown = " ".join(repr(c)[1:-1] for c in bad)
        return f"A file name cannot hold {shown}."
    if name.split(".")[0].upper() in _RESERVED:
        return (f"{name.split('.')[0]} is a name Windows keeps for a "
                "device.")
    return ""

#: Under the depth cue, by style, when the cue is off.
_UNCUED = {
    cdxml.ACS.name: "Off, the drawing is ink throughout.",
    cdxml.SKELETAL.name: ("Off, the back is still greyed as the "
                          "Skeletal style greys it on screen."),
}


def _percent(tip: str, value: float) -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(0, 100)
    spin.setSuffix(" %")
    spin.setValue(round(100 * float(value)))
    spin.setToolTip(tip)
    return spin


class ChemDrawExportDialog(QDialog):
    """The style, the fade, what is drawn, and the file's name."""

    def __init__(self, view, stem: str, *, last=None, folder=None,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export to ChemDraw")
        last = last if last is not None else cdxml.DrawOptions()
        self.folder = Path(folder) if folder is not None else None
        #: A box the person clicked keeps its state through a change
        #: of style.
        self._by_hand: set[str] = set()

        form = QFormLayout()
        self.style_box = QComboBox()
        for style in cdxml.STYLES.values():
            self.style_box.addItem(style.label, style.name)
        self.style_box.setCurrentIndex(
            max(0, self.style_box.findData(last.style.name)))
        self.style_box.setToolTip(
            "ChemDraw's document settings the drawing opens in: ACS "
            "Document 1996, or the window's Skeletal style brought to "
            "the page")
        form.addRow("Style", self.style_box)

        self.depth_cue = QGroupBox("Depth cue")
        self.depth_cue.setCheckable(True)
        self.depth_cue.setChecked(bool(view.depth_cue))
        self.depth_cue.setToolTip(
            "Fade the back of the drawing towards white, by the "
            "window's own fade in 16 greys")
        cue = QFormLayout(self.depth_cue)
        self.cue_start = _percent(
            "Atoms nearer than this are not faded.  0% is the front of "
            "the nearest atom, 100% the back of the farthest",
            view.depth_cue_start)
        self.cue_end = _percent(
            "Atoms farther than this are faded by the whole amount",
            view.depth_cue_end)
        self.cue_strength = _percent(
            "How far towards white the farthest atoms go",
            view.depth_cue_strength)
        cue.addRow("Fade starts at", self.cue_start)
        cue.addRow("Fully faded at", self.cue_end)
        cue.addRow("Amount", self.cue_strength)
        self.cue_note = QLabel()
        self.cue_note.setWordWrap(True)
        set_tone(self.cue_note, HINT)

        self.color_by_element = QCheckBox("Colour labels by element")
        self.color_by_element.setChecked(bool(last.color_by_element))
        self.color_by_element.setToolTip(
            "Heteroatom labels in their element's colour, as the "
            "window colours them; bonds and carbons stay black")
        self.wedges = QCheckBox("Wedges")
        self.wedges.setToolTip(
            "A bond tilted out of the page drawn as a wedge, or a "
            "hashed wedge going back, by the Skeletal style's rule")
        self.cell = QCheckBox("Cell box")
        self.cell.setChecked(bool(last.cell))
        self.cell.setToolTip("The cell's edges, as lines behind the "
                             "drawing")
        self.fold_hydrogens = QCheckBox("Hydrogens in labels")
        self.fold_hydrogens.setChecked(bool(last.fold_hydrogens))
        self.fold_hydrogens.setToolTip(
            "NH2, OH: each hydrogen written into its neighbour's "
            "label.  Off, every hydrogen is an atom with its bond")
        self.oxidation_states = QCheckBox("Oxidation states")
        self.oxidation_states.setChecked(bool(last.oxidation_states))
        self.oxidation_states.setToolTip(
            "Each metal's oxidation state as a superscript Roman "
            "numeral tied to its atom, as Zn(II) is written.  Charges "
            "are written either way")
        if last.wedges is not None:
            self._by_hand.add("wedges")
            self.wedges.setChecked(bool(last.wedges))
        self.wedges.clicked.connect(
            lambda: self._by_hand.add("wedges"))

        self.name = QLineEdit(f"{stem}{SUFFIX}")
        self.name.setToolTip("The file's name; it is written into the "
                             "structure's workspace entry")
        self.where = QLabel()
        self.where.setWordWrap(True)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok
                                        | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Export")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.depth_cue)
        layout.addWidget(self.cue_note)
        for box in (self.color_by_element, self.wedges, self.cell,
                    self.fold_hydrogens, self.oxidation_states):
            layout.addWidget(box)
        file_form = QFormLayout()
        file_form.addRow("File name", self.name)
        layout.addLayout(file_form)
        layout.addWidget(self.where)
        layout.addWidget(self.buttons)

        self.style_box.currentIndexChanged.connect(self._on_style)
        self.depth_cue.toggled.connect(self._say_cue)
        self.name.textChanged.connect(self._check_name)
        self._on_style()
        self._check_name()

    # -- reading -------------------------------------------------------

    def style(self) -> cdxml.DrawStyle:
        return cdxml.STYLES[self.style_box.currentData()]

    def options(self) -> cdxml.DrawOptions:
        """The drawing chosen, without element colours -- those are
        the view's when it is drawn."""
        cue = None
        if self.depth_cue.isChecked():
            cue = (self.cue_start.value() / 100.0,
                   self.cue_end.value() / 100.0,
                   self.cue_strength.value() / 100.0)
        wedges = (self.wedges.isChecked()
                  if "wedges" in self._by_hand else None)
        return cdxml.DrawOptions(
            style=self.style(), depth_cue=cue,
            color_by_element=self.color_by_element.isChecked(),
            wedges=wedges, cell=self.cell.isChecked(),
            fold_hydrogens=self.fold_hydrogens.isChecked(),
            oxidation_states=self.oxidation_states.isChecked())

    def file_name(self) -> str | None:
        """The name typed, with ``.cdxml`` if it was left off; ``None``
        for one that is not a file name."""
        name = self.name.text().strip()
        if unwritable(name):
            return None
        if not name.lower().endswith(SUFFIX):
            name += SUFFIX
        return name

    # -- reacting ------------------------------------------------------

    def _on_style(self, *_args) -> None:
        if "wedges" not in self._by_hand:
            self.wedges.setChecked(
                cdxml.DrawOptions(style=self.style()).draws_wedges)
        self._say_cue()

    def _say_cue(self, *_args) -> None:
        if self.depth_cue.isChecked():
            self.cue_note.setText("The back fades towards white, in "
                                  f"{cdxml.DEPTH_LEVELS} greys.")
        else:
            self.cue_note.setText(_UNCUED[self.style().name])

    def _check_name(self, *_args) -> None:
        name = self.file_name()
        ok = self.buttons.button(QDialogButtonBox.Ok)
        ok.setEnabled(name is not None)
        if name is None:
            self.where.setText(unwritable(self.name.text().strip()))
            set_tone(self.where, WARNING)
            return
        set_tone(self.where, HINT)
        if self.folder is None:
            self.where.setText("This structure has no workspace entry; "
                               "you will be asked where to save it.")
        elif (self.folder / name).exists():
            self.where.setText(f"Replaces {name} in "
                               f"{self.folder.name}/.")
        else:
            self.where.setText(f"Written into {self.folder.name}/.")

    @classmethod
    def ask(cls, view, stem: str, *, last=None, folder=None,
            parent=None):
        """``(file name, DrawOptions)``, or ``None`` if cancelled."""
        with answered(cls(view, stem, last=last, folder=folder,
                          parent=parent)) as dialog:
            if dialog.exec() != QDialog.Accepted:
                return None
            name = dialog.file_name()
            if name is None:                        # pragma: no cover
                return None
            return name, dialog.options()


__all__ = ["ChemDrawExportDialog"]
