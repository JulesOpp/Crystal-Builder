"""
xtal.analysis.layer
===================
Whether a structure is a layer, and the lattice of its plane.

**The atoms' positions decide, and the bonds are not asked.**  A layer
has a family of lattice planes with nothing between two of them:
:data:`VACUUM` or more and it stands on its own, :data:`STACKED` or
more and it is one of a stack.  The bond graph would say less.  A file
just read has none, and SIFSIX-1-Cu's, its long Cu-F bonds not
perceived, says that a framework which fills space is 2-periodic.
Every family of planes is looked at and not the three faces of the
cell, so it does not matter which way the cell was drawn round the
vacuum.

**The points are HPKOT's, those that lie in the plane** (:data:`TABLE`)
with the segments of its path that do: seekpath has no convention for
two dimensions, and this way a letter is one wave vector whichever path
it is read on.  The five plane lattices are in the notation of the
International Tables: ``mp`` oblique, ``op`` rectangular, ``oc``
centred rectangular, ``tp`` square and ``hp`` hexagonal.

**A point is in the plane as it is drawn, in Cartesian space.**  Its
third fraction is 0 where an edge of the cell stands straight up from
the layer, and is not where the cell leans.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import spglib

from xtal.core import p1
from xtal.core.slab import _reduce_in_plane, surface_basis
from xtal.ff import markers

#: The least empty spacing, in A, that is vacuum.  The widest between
#: two sheets that touch is 3.4 A, and nobody puts in less than this.
VACUUM = 5.0

#: The least that parts the sheets of a stack.  2H-MoS2 has 2.98 A and
#: graphite 3.36; a framework has under 1.8.  CsCl has 2.92, but in
#: six directions, and a stack has one.
STACKED = 2.5


@dataclass(frozen=True)
class Sheet:
    """The one family of planes a structure leaves a gap between."""

    #: Its Miller indices in the cell the structure is in.
    plane: tuple
    #: How much of nothing there is between two sheets, in A, from the
    #: middle of an atom to the middle of an atom.
    gap: float

    @property
    def vacuum(self) -> bool:
        return self.gap >= VACUUM

    @property
    def text(self) -> str:
        h = " ".join(map(str, self.plane))
        what = "vacuum" if self.vacuum else "space between the sheets"
        return f"plane ({h}), {self.gap:.2f} Å of {what}"


def find_sheet(structure) -> Sheet | None:
    """The plane of the layer this is, or of the sheets it is a stack
    of; ``None`` for a crystal that fills space, and for a chain or a
    molecule in a box, which has vacuum beside more than one plane.
    A marker in the vacuum fills none of it.
    """
    structure, _kept = markers.hold_back(structure)
    cell = p1.expand(structure)
    if not cell.n_atoms:
        return None
    planes, gaps = _gaps(np.asarray(structure.lattice.matrix, float),
                         np.asarray(cell.frac, float))
    if (gaps >= VACUUM).any():
        wide = np.flatnonzero(gaps >= VACUUM)
    else:
        wide = np.arange(len(gaps))
    if len(wide) != 1:
        return None
    return Sheet(tuple(int(v) for v in planes[wide[0]]),
                 float(gaps[wide[0]]))


def _gaps(matrix, frac) -> tuple:
    """Every family of planes with :data:`STACKED` of nothing between
    two, and how much."""
    # |h| <= |a| / d for the index along each edge.
    reach = [int(length / STACKED + 1e-9)
             for length in np.linalg.norm(matrix, axis=1)]
    grid = np.stack(np.meshgrid(*(np.arange(-n, n + 1) for n in reach),
                                indexing="ij"), axis=-1).reshape(-1, 3)
    # One of h and -h, the one whose first index that is not 0 is
    # positive, and no multiples.
    signs = np.sign(grid)
    first = np.where(signs[:, 0], signs[:, 0],
                     np.where(signs[:, 1], signs[:, 1], signs[:, 2]))
    grid = grid[(first > 0)
                & (np.gcd.reduce(np.abs(grid), axis=1) == 1)]
    spacing = 1 / np.linalg.norm(grid @ np.linalg.inv(matrix).T, axis=1)
    grid, spacing = grid[spacing >= STACKED], spacing[spacing >= STACKED]
    gaps = spacing
    # An atom only ever narrows a gap, so a few of them are enough to
    # be rid of nearly all the planes of a large cell.
    for few in (40, 400, len(frac)):
        some = frac[::max(1, len(frac) // few)]
        widest = np.zeros(len(grid))
        for at in range(0, len(grid), 512):
            heights = np.sort(np.mod(some @ grid[at:at + 512].T, 1.0),
                              axis=0)
            widest[at:at + 512] = np.diff(
                np.vstack([heights, heights[:1] + 1]), axis=0).max(axis=0)
        gaps = widest * spacing
        left = gaps >= STACKED
        grid, spacing, gaps = grid[left], spacing[left], gaps[left]
    return grid, gaps


# ======================================================================
#  THE LATTICE OF THE PLANE
# ======================================================================

def plane_basis(plane, matrix) -> np.ndarray:
    """Rows ``u, v, w`` in whole edges of ``matrix``: ``u`` and ``v``
    span the lattice in ``plane``, and ``w`` is the shortest step out
    of it.  A cell's own edges where the plane is one of its faces."""
    plane = np.array(plane, dtype=int)
    if np.count_nonzero(plane) == 1:
        k = int(np.flatnonzero(plane)[0])
        rows = np.eye(3, dtype=int)[[(k + 1) % 3, (k + 2) % 3, k]]
        rows[1:] *= np.sign(plane[k])
        return rows
    return _reduce_in_plane(surface_basis(plane), matrix)


def plane_in(plane, to_cell) -> np.ndarray:
    """The indices of ``plane``, given in a cell, in the cell that
    ``to_cell`` goes from."""
    size = round(abs(np.linalg.det(to_cell)))
    found = np.rint(np.array(plane) @ np.linalg.inv(to_cell)
                    * size).astype(int)
    return found // np.gcd.reduce(np.abs(found))


@dataclass(frozen=True)
class PlaneLattice:
    """A layer's standard primitive cell, and the points of its
    zone."""

    #: ``mp``, ``op``, ``oc``, ``tp`` or ``hp``.
    bravais: str
    #: Two edges in the plane and one out of it, as rows in whole
    #: edges of the cell this was asked of, and in A.
    rows: np.ndarray
    matrix: np.ndarray
    points: dict
    runs: tuple
    #: Whether -k is k by symmetry: a two-fold axis straight up, or a
    #: centre.
    centric: bool
    #: How far the third edge is from standing straight up, as whole
    #: and broken steps along the first two.
    lean: tuple


def plane_lattice(matrix, plane, rotations, near, tol: float
                  ) -> PlaneLattice:
    """The lattice in ``plane`` of a crystal whose primitive cell is
    ``matrix`` and whose ``rotations`` act on fractions of it.

    ``near`` is two vectors in A, the edges of the cell in front: of
    the ways round a symmetric lattice can be written, the one nearest
    to those is taken, so that a cell that is standard already is its
    own standard cell.
    """
    rows = _reduce_in_plane(plane_basis(plane, matrix), matrix)
    back = np.linalg.inv(rows.T)
    turns = []
    for rotation in rotations:
        turn = np.rint(back @ rotation @ rows.T).astype(int)
        if not turn[2, :2].any():       # it keeps the plane
            turns.append(turn[:2, :2])
    turns = np.unique(np.array(turns), axis=0)
    edges = rows[:2] @ matrix
    kind, ways = _standard(turns, edges)
    near = near / np.linalg.norm(near, axis=1)[:, None]
    scored = []
    for way in ways:
        along = way @ edges
        along = along / np.linalg.norm(along, axis=1)[:, None] @ near.T
        # Edge by edge; then, where the cell has them the other way
        # round, at least not backwards.
        scored.append((round(float(np.trace(along)), 6),
                       round(float(along.sum()), 6)))
    way = ways[max(range(len(ways)), key=scored.__getitem__)]
    u, v = way @ rows[:2]
    out = np.array([u, v, rows[2]])
    if round(np.linalg.det(out)) < 0:
        out[2] = -out[2]
    cart = out @ matrix
    # The third edge as near straight up as the lattice has one.
    lean = np.linalg.lstsq(cart[:2].T, cart[2], rcond=None)[0]
    out[2] -= np.rint(lean).astype(int) @ out[:2]
    cart = out @ matrix
    lean = np.linalg.lstsq(cart[:2].T, cart[2], rcond=None)[0]
    if np.linalg.norm(lean @ cart[:2]) < tol:
        lean = np.zeros(2)
    points, runs = TABLE[kind](*_shape(kind, cart[:2]))
    return PlaneLattice(
        kind, out, cart,
        # k.w = 2 pi k3, and w's own part in the plane is the lean.
        {name: (*k, float(np.dot(k, lean))) for name, k in
         points.items()},
        runs, any((turn == -np.eye(2)).all() for turn in turns),
        tuple(float(v) for v in lean))


def shape_turns(matrix, plane, tol: float) -> list:
    """The turns that leave the lattice in ``plane`` as it is, going by
    its edges alone: what is left where no atoms can be read."""
    rows = _reduce_in_plane(plane_basis(plane, matrix), matrix)
    edges = rows[:2] @ matrix
    metric = edges @ edges.T
    longest = np.linalg.norm(edges, axis=1).max()
    out = []
    for numbers in itertools.product((-1, 0, 1), repeat=4):
        turn = np.array(numbers).reshape(2, 2)
        if abs(round(np.linalg.det(turn))) == 1 and np.abs(
                turn.T @ metric @ turn - metric).max() \
                < 2 * longest * tol:
            full = np.eye(3)
            full[:2, :2] = turn
            out.append(np.rint(rows.T @ full
                               @ np.linalg.inv(rows.T)).astype(int))
    return out


def _standard(turns, edges) -> tuple:
    """The kind of lattice, and every standard primitive cell of it,
    each two rows in whole ``edges``."""
    proper = [t for t in turns if round(np.linalg.det(t)) == 1]
    for trace, kind in ((-1, "hp"), (0, "tp")):
        about = [t for t in proper if np.trace(t) == trace]
        if about:
            # The edges are as short as the lattice has, so a turn of
            # the first is the second: 120 degrees or 90.
            first = [t @ [1, 0] for t in proper]
            first += [-u for u in first]
            return kind, [np.array([u, t @ u]) for u in first
                          for t in about]
    mirrors = [t for t in turns if round(np.linalg.det(t)) == -1]
    if not mirrors:
        a, b = np.eye(2, dtype=int)
        if edges[0] @ edges[1] > 0:     # obtuse, as HPKOT has it
            b = -b
        ways = [np.array([a, b]), np.array([b, a])]
        kind = "mp"
    else:
        a, b = _fixed(mirrors[0]), _fixed(-mirrors[0])
        centred = abs(round(np.linalg.det([a, b]))) == 2
        kind = "oc" if centred else "op"
        ways = [np.array(pair) for pair in
                ((a, b), (a, -b), (b, a), (b, -a))]
    lengths = [np.linalg.norm(way @ edges, axis=1) for way in ways]
    ways = [way for way, (short, long) in zip(ways, lengths, strict=True)
            if short <= long * (1 + 1e-6)]
    ways += [-way for way in ways]
    if kind == "oc":
        # HPKOT's C-centred one: (a - b)/2 and (a + b)/2.
        ways = [np.array([way[0] - way[1], way[0] + way[1]]) // 2
                for way in ways]
    return kind, ways


def _fixed(turn) -> np.ndarray:
    """The shortest whole vector ``turn`` leaves where it is."""
    for vector in ((1, 0), (0, 1)):
        found = (turn + np.eye(2, dtype=int)) @ vector
        if found.any():
            return found // np.gcd.reduce(np.abs(found))
    raise ValueError("a mirror with no line in it")  # pragma: no cover


def _shape(kind: str, edges) -> tuple:
    """``a``, ``b`` and the cosine between them, of the rectangle where
    the lattice is a centred one."""
    a, b = edges if kind != "oc" else (edges[0] + edges[1],
                                       edges[1] - edges[0])
    long, wide = np.linalg.norm(a), np.linalg.norm(b)
    return float(long), float(wide), float(a @ b / long / wide)


# ======================================================================
#  THE FIVE LATTICES
# ======================================================================

def _oblique(a, b, cosine) -> tuple:
    """HPKOT's mP1 across its unique axis."""
    y = (1 + a / b * cosine) / 2 / (1 - cosine ** 2)
    n = 0.5 + y * b * cosine / a
    return ({"G": (0., 0.), "Y_2": (-.5, 0.), "A": (-.5, .5),
             "B": (0., .5), "H": (-y, 1 - n), "H_2": (y - 1, n),
             "H_4": (-y, -n)},
            (("B", "G", "A"), ("Y_2", "G")))


def _rectangular(_a, _b, _cosine) -> tuple:
    """oP1."""
    return ({"G": (0., 0.), "X": (.5, 0.), "S": (.5, .5),
             "Y": (0., .5)}, (("G", "X", "S", "Y", "G"),))


def _centred(a, b, _cosine) -> tuple:
    """oC1, where a is the shorter edge of the rectangle."""
    x = (1 + (a / b) ** 2) / 4
    return ({"G": (0., 0.), "Y": (-.5, .5), "C_0": (-x, 1 - x),
             "SIGMA_0": (x, x), "S": (0., .5)},
            (("G", "Y", "C_0"), ("SIGMA_0", "G", "S")))


def _square(_a, _b, _cosine) -> tuple:
    """tP1."""
    return ({"G": (0., 0.), "X": (0., .5), "M": (.5, .5)},
            (("G", "X", "M", "G"),))


def _hexagonal(_a, _b, _cosine) -> tuple:
    """hP2."""
    return ({"G": (0., 0.), "M": (.5, 0.), "K": (1 / 3, 1 / 3)},
            (("G", "M", "K", "G"),))


#: ``(a, b, cosine) -> (points, runs)``, the points in fractions of the
#: primitive cell.  A test holds each against seekpath's path for a
#: sheet of that lattice, less what leaves the plane.
TABLE: dict[str, Callable] = {
    "mp": _oblique, "op": _rectangular, "oc": _centred,
    "tp": _square, "hp": _hexagonal}


# ======================================================================
#  A LAYER ON ITS OWN
# ======================================================================

def alone(cell, to_primitive, matrix, plane, symprec: float):
    """spglib's dataset for one layer with its third edge straight up,
    and the cell it is in, as rows in A.

    What the third edge does across vacuum is nothing to the layer,
    and is everything to a space group: a leaning one leaves graphene
    with a centre and no more.  ``cell`` is the crystal as spglib takes
    one, ``to_primitive`` its whole-number matrix to the primitive cell
    ``matrix``.
    """
    _lattice, frac, numbers = cell
    rows = plane_basis(plane, matrix)
    own = rows @ matrix
    frac = np.asarray(frac) @ np.asarray(
        np.linalg.inv(rows.T) @ to_primitive).T
    # One of the copies a cell of several primitive ones has.
    crystal = spglib.get_symmetry_dataset(cell, symprec=symprec)
    _, first = np.unique(crystal.mapping_to_primitive,
                         return_index=True)
    frac, numbers = frac[first], np.asarray(numbers)[first]
    # Whole again: measured up from the top of the widest gap.
    height = np.mod(frac[:, 2], 1.0)
    order = np.sort(height)
    gaps = np.diff(np.append(order, order[0] + 1))
    floor = order[(int(np.argmax(gaps)) + 1) % len(order)]
    frac[:, 2] -= np.floor(frac[:, 2] - floor + 1e-9)
    normal = np.cross(own[0], own[1])
    normal /= np.linalg.norm(normal)
    cart = frac @ own
    thick = np.ptp(cart @ normal)
    straight = np.array([own[0], own[1], normal * (thick + 4 * VACUUM)])
    found = spglib.get_symmetry_dataset(
        (straight, cart @ np.linalg.inv(straight), numbers),
        symprec=symprec)
    if found is None:
        raise ValueError("no symmetry could be read from the layer")
    # As they act on the primitive cell.  Only what keeps the plane is
    # the layer's; the rest is of the stack this made of it.
    back = np.linalg.inv(rows.T)
    turns = [np.rint(rows.T @ turn @ back).astype(int)
             for turn in found.rotations
             if not turn[2, :2].any() and not turn[:2, 2].any()]
    return found, turns
