"""
xtal.mof.metal_nodes
====================
A single metal as a node, with its coordination shape held.

PORMAKE2 places a lone metal one of two ways, and reads which off the
block's *name*.  Its own ``M1``-``M88`` start with ``M``: after the
cell is scaled each connection point is put on the net's direction, so
**the net decides** the angles at the metal, and ``sod`` gives a zinc
72 to 131 degrees.  Any other one-metal block is a rigid node like a
cluster: it is fitted to its slot, and **its shape is held**.

This module writes blocks of the second kind, ``Zn_T4`` or ``Cu_SP4``,
from the polyhedra the molecule builder already uses
(:data:`xtal.build.coordination.SHAPES`).  It is a writer of ``.xyz``
files and nothing more: the fitting is PORMAKE2's, and so is the
distance to the donor, which the connection points' radius here does
not decide (``_reach`` in the vendored assembler).

They are *virtual* in the catalogue -- listed without a file -- and
written into the run folder when a build uses one
(:meth:`xtal.mof.catalog.BuildingBlock.on_disk`).
"""

from __future__ import annotations

import csv
import re
from functools import lru_cache

import numpy as np

from xtal.core import elements as el
from xtal.mof.catalog import (
    CONNECTION,
    SINGLE_METALS,
    BuildingBlock,
    pormake2_blocks,
)

#: The shape's name in a block's, and in ``coordination.SHAPES``.  Two
#: neighbours are left out: PORMAKE2 sizes a single metal on a *node*
#: slot only, and a linear one is an edge.
CODES = {
    "TP3": "trigonal_planar",
    "T4": "tetrahedral",
    "SP4": "square_planar",
    "TBP5": "trigonal_bipyramidal",
    "SPY5": "square_pyramidal",
    "OC6": "octahedral",
    "PBP7": "pentagonal_bipyramidal",
    "SAP8": "square_antiprismatic",
    "CUB8": "cubic",
}

#: The metals listed: PORMAKE2's, one for one with ``M1``-``M88``.  Any
#: other metal is built by name all the same (``Pd_SP4``).
ELEMENTS = ("Ag", "Al", "Cd", "Co", "Cu", "Dy", "Eu", "Fe", "Gd", "In",
            "La", "Mg", "Mn", "Mo", "Na", "Nd", "Ni", "Tb", "U", "W",
            "Zn", "Zr")

#: Past this many donors a shape is offered only where PORMAKE2's
#: table of limits allows it.
COMMON = 6

#: How far the connection points are written from the metal, which is
#: where PORMAKE2 writes its own.
RADIUS = 0.9

_NAME = re.compile(r"^([A-Z][a-z]?)_([A-Z]+\d)$")


#: Metal to pyridine nitrogen, A, by metal and donor count, with
#: ``None`` for the metal over every count: the median over the nodes
#: PORMAKE cut from crystals (:func:`measured_pyridyl_lengths`), where
#: at least :data:`SEEN` bonds were measured.  PORMAKE2 sizes every bond
#: to a lone metal as the covalent radii plus 0.10, which is Cu-N 2.13
#: where those crystals have 2.04 and Zn-N 2.03 where they have 2.15.
#: An azolate is left to PORMAKE2: on ``sod`` its scaler shortens every
#: edge by 3 %, and its longer target is what keeps ZIF-8 near its
#: cell (``pormake2/PROVENANCE.md``); the crystals' 1.99 built it 2.6 %
#: short.
PYRIDYL_N = {
    ("Ag", None): 2.23, ("Ag", 2): 2.19, ("Ag", 3): 2.21, ("Ag", 4): 2.32,
    ("Cd", None): 2.33, ("Cd", 4): 2.35, ("Cd", 6): 2.34, ("Cd", 7): 2.32,
    ("Co", None): 2.14, ("Co", 4): 2.14, ("Co", 5): 2.13, ("Co", 6): 2.14,
    ("Cu", None): 2.04, ("Cu", 3): 1.99, ("Cu", 4): 2.04, ("Cu", 5): 2.12,
    ("Cu", 6): 2.06, ("Fe", None): 2.14, ("Fe", 6): 2.14, ("Mn", None): 2.31,
    ("Mn", 6): 2.31, ("Ni", None): 2.11, ("Ni", 4): 2.10, ("Ni", 6): 2.11,
    ("Pd", None): 2.02, ("Pd", 4): 2.02, ("Zn", None): 2.15, ("Zn", 4): 2.15,
    ("Zn", 5): 2.14, ("Zn", 6): 2.16,
}

#: The fewest bonds a median in :data:`PYRIDYL_N` is taken over.
SEEN = 6


def pyridyl_length(metal: str, n_donors: int | None) -> float | None:
    """The crystals' metal to pyridine nitrogen for this many donors,
    the metal's over every count, or ``None`` for a metal not seen."""
    return PYRIDYL_N.get((metal, n_donors)) or PYRIDYL_N.get(
        (metal, None))


def measured_pyridyl_lengths(blocks) -> dict:
    """:data:`PYRIDYL_N` measured afresh over ``blocks``: each metal's
    bonds to a nitrogen of a six-membered ring of carbons and that
    nitrogen, by how many atoms the metal is bonded to."""
    from collections import defaultdict, deque

    found: dict = defaultdict(list)
    for block in blocks:
        symbols = block.symbols
        near: dict = defaultdict(set)
        for i, j in block.bond_pairs():
            near[i].add(j)
            near[j].add(i)

        def real(i, symbols=symbols):
            return symbols[i] != CONNECTION

        def metal(i, symbols=symbols):
            return real(i) and el.element(symbols[i]).is_metal

        positions = np.asarray(block.positions, dtype=float)
        for m in (i for i in range(len(symbols)) if metal(i)):
            donors = [i for i in near[m] if real(i) and not metal(i)]
            for n in donors:
                carbons = [k for k in near[n] if symbols[k] == "C"]
                if symbols[n] != "N" or len(near[n] - {m}) != 2 \
                        or len(carbons) != 2:
                    continue
                # The ring the two carbons close without the nitrogen.
                steps, queue = {carbons[0]: 0}, deque([carbons[0]])
                while queue:
                    u = queue.popleft()
                    for v in near[u]:
                        if v not in steps and v not in (n, m) \
                                and real(v) and not metal(v):
                            steps[v] = steps[u] + 1
                            queue.append(v)
                if steps.get(carbons[1], -9) + 2 == 6:
                    found[symbols[m], len(donors)].append(
                        float(np.linalg.norm(positions[m]
                                             - positions[n])))
    out = {}
    for metal_ in sorted({s for s, _ in found}):
        every = [x for (s, _), xs in found.items() if s == metal_
                 for x in xs]
        if len(every) >= SEEN:
            out[metal_, None] = round(float(np.median(every)), 2)
        for (s, n), xs in sorted(found.items()):
            if s == metal_ and len(xs) >= SEEN:
                out[s, n] = round(float(np.median(xs)), 2)
    return out


@lru_cache(maxsize=1)
def donor_limits() -> dict[str, int]:
    """PORMAKE2's most donors a metal takes, by element."""
    folder = pormake2_blocks()
    if folder is None:
        return {}
    path = (folder.parent / "data"
            / "metal_donor_coordination_limits.csv")
    with path.open(encoding="utf-8", newline="") as f:
        return {row["element"]: int(row["max_donor_coordination"])
                for row in csv.DictReader(f)}


def allowed(element: str, n_donors: int) -> bool:
    """Whether a shape with this many vertices is offered: up to six
    always, seven and eight where the table allows eight or more."""
    return (n_donors <= COMMON
            or donor_limits().get(element, 0) >= 8)


def template(element: str, code: str) -> BuildingBlock:
    """The one-metal block of this element and shape."""
    from xtal.build.coordination import SHAPES

    vectors = RADIUS * np.asarray(SHAPES[CODES[code]][1], dtype=float)
    n = len(vectors)
    rows = [str(n + 1), " ".join(str(i + 1) for i in range(n)),
            f"{element} 0.0000 0.0000 0.0000"]
    rows += [f"{CONNECTION} {x:.6f} {y:.6f} {z:.6f}"
             for x, y, z in vectors]
    rows += [f"0 {i + 1} S" for i in range(n)]
    return BuildingBlock(
        f"{element}_{code}", None,
        (element,) + (CONNECTION,) * n,
        np.vstack([np.zeros(3), vectors]),
        tuple(range(1, n + 1)),
        tuple((0, i + 1, "S") for i in range(n)),
        text="\n".join(rows) + "\n")


def templates() -> tuple[BuildingBlock, ...]:
    """Every template the catalogue lists."""
    return tuple(
        template(element, code)
        for element in ELEMENTS for code in CODES
        if allowed(element, int(code[-1])))


def named(name: str) -> BuildingBlock | None:
    """The template ``name`` spells, listed or not, or ``None``."""
    match = _NAME.match(str(name))
    if match is None:
        return None
    element, code = match.groups()
    if (code not in CODES or not el.is_symbol(element)
            or not el.element(element).is_metal):
        return None
    return (template(element, code)
            if allowed(element, int(code[-1])) else None)


def shape_of(block: BuildingBlock) -> str:
    """What sets the angles at a single-metal node, as a report says
    it: the shape held, or the net."""
    from xtal.build.coordination import SHAPES

    code = block.name.rpartition("_")[2]
    if block.text and code in CODES:
        return f"{SHAPES[CODES[code]][0].lower()}, held"
    if block.name.startswith("M"):
        return "angles from the net"
    return "shape of the block, held"


def label(block: BuildingBlock) -> str:
    """A single metal as a picker names it: ``Zn, tetrahedral, shape
    held`` or ``Zn, the net decides``."""
    metal = next(iter(block.body_symbols), "")
    shape = shape_of(block)
    if shape.endswith(", held"):
        return f"{metal}, {shape.removesuffix(', held')}, shape held"
    return f"{metal}, the net decides"


def is_held(block: BuildingBlock) -> bool:
    """Whether a single metal keeps its own shape, or takes the net's
    angles as PORMAKE2's ``M1``-``M88`` do."""
    return not label(block).endswith("the net decides")


__all__ = ["CODES", "ELEMENTS", "PYRIDYL_N", "SINGLE_METALS", "allowed",
           "donor_limits", "is_held", "label",
           "measured_pyridyl_lengths", "named", "pyridyl_length",
           "shape_of", "template", "templates"]
