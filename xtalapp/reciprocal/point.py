"""
xtalapp.reciprocal.point
========================
A point of one's own for a band path: a name, three numbers and the
cell they are of.
"""

from __future__ import annotations

import re
from fractions import Fraction

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from xtal.analysis import kpath
from xtalapp.dialogs.answered import answered
from xtalapp.widgets.brillouin import BASIS_NAMES
from xtalapp.widgets.tone import WARNING, set_tone

#: One letter, and a number after it if you like: ``P``, ``K1``,
#: ``K_1``.  A path is names run together and read longest first, so a
#: point called GX would be what G then X had meant.
NAME = re.compile(r"[A-Za-z](_?\d+)?")


def problem_with(name: str, points) -> str:
    """Why ``name`` cannot be a point's, or ``""``."""
    if not NAME.fullmatch(name):
        return ("A name is one letter, with a number after it if you "
                "like: P, K1")
    if name in points:
        return f"{kpath.pretty(name)} is already a point of this crystal"
    return ""


class AddPointDialog(QDialog):
    """Asks for a named point."""

    def __init__(self, path, basis: str = "cell", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add point")
        self.points = path.points
        self.name = QLineEdit()
        self.name.setPlaceholderText("P")
        self.numbers = [QLineEdit("0") for _ in range(3)]
        row = QHBoxLayout()
        for number in self.numbers:
            number.setToolTip("A decimal or a fraction: 0.25, 1/3")
            number.textChanged.connect(self._check)
            row.addWidget(number)
        self.basis = QComboBox()
        for key, label in BASIS_NAMES.items():
            if key == "cell" or not path.fallback:
                self.basis.addItem(label, key)
        self.basis.setCurrentIndex(max(self.basis.findData(basis), 0))
        self.name.textChanged.connect(self._check)
        self.warning = QLabel(" ")
        self.warning.setWordWrap(True)
        set_tone(self.warning, WARNING)
        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("k", row)
        form.addRow("In fractions of", self.basis)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok
                                   | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.ok.setText("Add")
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.warning)
        layout.addWidget(buttons)
        self._check()

    def _fractions(self) -> tuple:
        """Exact until the last moment, so 1/3 is the nearest float to
        a third.  It refuses nan and infinity by itself."""
        return tuple(float(Fraction(box.text().strip()))
                     for box in self.numbers)

    def _check(self) -> None:
        name = self.name.text().strip()
        said = problem_with(name, self.points)
        if not said:
            try:
                self._fractions()
            except (ValueError, ZeroDivisionError, OverflowError):
                said = "Each number is a decimal or a fraction, like 1/3"
        # Nothing is wrong yet with a name nobody has typed.
        self.warning.setText(said if name else " ")
        self.ok.setEnabled(not said)

    def answer(self) -> tuple:
        """``(name, k, basis)``."""
        return (self.name.text().strip(), self._fractions(),
                self.basis.currentData())

    @classmethod
    def ask(cls, path, basis: str, parent=None) -> tuple | None:
        with answered(cls(path, basis, parent)) as dialog:
            if dialog.exec() != QDialog.Accepted:
                return None
            return dialog.answer()
