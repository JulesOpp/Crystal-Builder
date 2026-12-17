"""
xtalapp.reciprocal.choice
=========================
The box that says whose path it is, in the reciprocal space window and
in DFTB+'s band dialog: one list, with what cannot be had here greyed
and why.
"""

from __future__ import annotations

from xtal.analysis import kpath

NO_LAYER = ("This is not a layer, nor a stack of them: there is no one "
            "plane with a gap beside it")


def show_choices(box, path) -> None:
    """Fit the box to ``path``, the one just read off the structure, or
    to none.

    *Automatic* says what it comes to, so that nobody has to know the
    rule to know whose path is shown.
    """
    sheet = path.sheet if path is not None else None
    picked = (kpath.LAYER if sheet is not None and sheet.vacuum
              else "hpkot")
    for row in range(box.count()):
        name = box.itemData(row)
        if name == kpath.AUTO:
            box.setItemText(
                row, f"Automatic: {kpath.CONVENTIONS.get(picked).label}")
            continue
        here = kpath.CONVENTIONS.get(name).availability()
        said = "" if here else here.reason
        if name == kpath.LAYER and sheet is None and not said:
            said = NO_LAYER
        item = box.model().item(row)
        item.setEnabled(not said)
        item.setToolTip(said)


def layer_hint(path) -> str:
    """What a person is told about a layer, or a stack of them, beside
    the box; nothing for a crystal."""
    sheet = path.sheet
    if sheet is None:
        return ""
    plane = "({} {} {})".format(*sheet.plane)
    if sheet.vacuum:
        return (f"A layer in the plane {plane}, with {sheet.gap:.2f} Å "
                f"of vacuum beside it."
                + ("" if path.flat else
                   " Its bands are flat across the vacuum: choose "
                   "Layer under Convention for the path that stays in "
                   "the plane."))
    return (f"A stack of sheets in the plane {plane}, {sheet.gap:.2f} Å "
            f"apart."
            + ("" if path.flat else
               " Choose Layer under Convention for the path in the "
               "plane of one sheet."))


__all__ = ["layer_hint", "show_choices"]
