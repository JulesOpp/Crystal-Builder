"""
xtal.mof.analogue
=================
A cluster the catalogue does not draw, from the one it does with the
metal swapped: UiO-66(Hf) on UiO-66's Zr6.

**One pair, and no geometry.**  Zirconium and hafnium are both only
ever +4 here and all but one size: 2.20 and 2.18 A to oxygen over the
catalogue's own clusters, so the coordinates stand as they are.  No
other pair is that near -- zinc for nickel is 0.07 A and another
coordination, cerium for zirconium 0.33 -- and a count of metals is
not a cluster: the catalogue's Co6 and Zr6 have nothing in common.

A swapped cluster is hypothetical: nobody cut it from a crystal.  Its
name says what it came from (``Hf-N419``), and whoever builds with it
is told (:func:`said`).
"""

from __future__ import annotations

import re
from pathlib import Path

#: The metal typed, and the one whose clusters stand in for its own.
STAND_IN = {"Hf": "Zr"}

_NAME = re.compile(rf"^({'|'.join(STAND_IN)})-(N\d+)$")


def said(name: str) -> str:
    """``hypothetical node, Hf in place of N419's Zr``, or ``""`` for
    any other block."""
    found = _NAME.match(name)
    if found is None:
        return ""
    metal, source = found.groups()
    return f"hypothetical node, {metal} in place of {source}'s " \
           f"{STAND_IN[metal]}"


def write_swapped(block, metal: str, folder) -> Path:
    """``block`` with its metal changed to ``metal``, as
    ``Hf-N419.xyz``.  One already there is kept, as a linker's is."""
    from xtal.io.atomic import write_text

    path = Path(folder) / f"{metal}-{block.name}.xyz"
    if not path.is_file():
        lines = block.path.read_text(encoding="utf-8").splitlines()
        atoms = slice(2, 2 + int(lines[0]))
        lines[atoms] = [
            re.sub(rf"^(\s*){STAND_IN[metal]}\b", rf"\g<1>{metal}", line)
            for line in lines[atoms]]
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text(path, "\n".join(lines) + "\n")
    return path


__all__ = ["STAND_IN", "said", "write_swapped"]
