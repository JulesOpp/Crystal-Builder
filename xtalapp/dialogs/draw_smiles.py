"""Draw one molecule and hand back its SMILES.

What a generated form's *Draw...* opens (a text parameter declared
with ``sketch``, :class:`xtal.params.Param`): the sketcher every other
window that draws a molecule embeds, through
:func:`~xtalapp.dialogs.build_molecule.sketch_for`, and nothing else --
no build, no file.  The box it came from is where the answer goes.
"""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout

from xtalapp.dialogs.answered import answered
from xtalapp.dialogs.build_molecule import sketch_for


class DrawSmilesDialog(QDialog):
    """A sketcher, OK and Cancel."""

    def __init__(self, title: str, smiles: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Draw -- {title}")
        # No connection points: the box this answers takes a molecule,
        # and a tool that draws a star it would refuse is a trap.
        self.sketch = sketch_for(self, False)
        self._smiles = ""
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok
                                        | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.sketch, 1)
        layout.addWidget(self.buttons)
        self.sketch.smilesChanged.connect(self._drawn)
        self.sketch.set_smiles(smiles)
        self._drawn(smiles)
        self.resize(640, 480)

    def _drawn(self, smiles: str) -> None:
        self._smiles = str(smiles or "").strip()
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(
            bool(self._smiles))

    def smiles(self) -> str:
        return self._smiles

    @classmethod
    def ask(cls, title: str, smiles: str = "", parent=None) -> str | None:
        """What was drawn, or ``None`` if it was cancelled."""
        with answered(cls(title, smiles, parent)) as dialog:
            if dialog.exec() != QDialog.Accepted:
                return None
            return dialog.smiles()
