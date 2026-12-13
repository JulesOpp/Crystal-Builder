"""
xtal.analysis.kpath
===================
Where a band structure goes: the Brillouin zone, and a path through it.

**The special points are this cell's, not a textbook's.**  Gamma, X,
M and L are defined for a standard setting, and the same letter is a
different vector in a cell that is not in it -- a fractional k of
(0.5, 0, 0) is X in one fcc setting and nothing in particular in the
primitive cell a user actually has open.  ASE's ``Cell.bandpath``
works out the Bravais type and returns the points already expressed
in the reciprocal basis of the cell it was handed, which is the only
basis DFTB+ can be given them in.  It is the ``ase`` extra, and the
band-structure entry greys out naming it; the check is ``find_spec``.

**But a cell's shape is not its crystal.**  ASE reads the metric and
nothing else, so every centred crystal written in its conventional
cell -- halite, MOF-5, HKUST-1, MFU-4l -- was given the simple-cubic
path.  :func:`special_path` reads the space group off the atoms first,
by default through seekpath (the HPKOT convention), and
:class:`KPath` carries every point in two bases: the cell in front and
the crystal's standard primitive cell.  **A k-point's coordinates are
written together with the cell they belong to**: fcc X is (0, 1, 0) in
the conventional cell, which is Gamma there.

**A layer's path stays in its plane** (:mod:`xtal.analysis.layer`): a
structure with vacuum on one side of a plane gets the points of that
plane by default, and a stack of sheets is offered them.  It is one
more convention, read off the same symmetry and carried by the same
:class:`KPath`, whose zone is then flat.

**The zone itself needs nothing but scipy.**  It is the Wigner-Seitz
cell of the reciprocal lattice -- every point nearer the origin than
any other reciprocal lattice point -- which is the Voronoi cell of the
origin among its neighbours.  A fcc crystal's is the truncated
octahedron, fourteen faces and twenty-four corners, and that is the
test.

Positions along the path are cartesian reciprocal distances, in 1/A
including the 2 pi, so a band structure's x axis is to scale and a
long segment looks long.
"""

from __future__ import annotations

import importlib.util
import itertools
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import numpy as np
import spglib
from scipy.spatial import ConvexHull, Voronoi

from xtal import install
from xtal.analysis import layer
from xtal.analysis.layer import Sheet, find_sheet
from xtal.core import p1, symmetry
from xtal.core.lattice import Lattice
from xtal.core.spacegroup import SpaceGroup
from xtal.ff import markers
from xtal.ff.dftb.hsd import KLines
from xtal.params import Availability, Registry

#: Points per reciprocal Angstrom along the path.
DEFAULT_DENSITY = 40

#: How a label is shown.  Gamma is spelled ``G`` everywhere a path is
#: typed, as ASE spells it, so the point HPKOT itself calls G (two of
#: its lattices have one) is ``G_1`` here: see :func:`_hpkot_name`.
GREEK = {"G": "Γ", "DELTA": "Δ", "LAMBDA": "Λ", "SIGMA": "Σ"}
HPKOT_G = "G_1"
SUBSCRIPTS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")

NOT_INSTALLED = Availability(
    False, "the band path needs ASE, which works out the special points "
           "of this cell", install.command("ase"))


def installed() -> bool:
    return importlib.util.find_spec("ase") is not None


def _seekpath_available() -> Availability:
    """seekpath is a core dependency, so it is missing only from a
    checkout installed before it was one."""
    if importlib.util.find_spec("seekpath") is not None:
        return Availability(True)
    return Availability(
        False, "the HPKOT path needs seekpath, which reads the special "
               "points off the crystal", install.packages(["seekpath"]))


def reciprocal(lattice) -> np.ndarray:
    """The reciprocal vectors as rows, with the 2 pi."""
    return 2 * np.pi * np.linalg.inv(
        np.asarray(lattice.matrix, dtype=float)).T


def pretty(label: str) -> str:
    """``SIGMA_0`` as the paper prints it, Σ₀."""
    stem, prime = label.rstrip("'"), label[len(label.rstrip("'")):]
    if stem == HPKOT_G:
        return "G" + prime
    name, _, index = stem.partition("_")
    return (GREEK.get(name, name) + index.translate(SUBSCRIPTS)
            + prime)


# ======================================================================
#  THE PATH
# ======================================================================

@dataclass(frozen=True)
class BandPath:
    """Named points in fractions of the reciprocal vectors, and the
    runs of them the path visits -- a new run is a jump, drawn as one
    tick labelled ``U|K``."""

    points: dict = field(default_factory=dict)
    runs: tuple = ()

    @property
    def text(self) -> str:
        return ",".join("".join(run) for run in self.runs)

    def with_text(self, text: str) -> BandPath:
        return replace(self, runs=parse_path(text, self.points))


def band_path(lattice) -> BandPath:
    """ASE's recommended path for this cell."""
    if not installed():
        raise RuntimeError(NOT_INSTALLED.reason)
    from ase.cell import Cell
    path = Cell(np.asarray(lattice.matrix, dtype=float)).bandpath(
        npoints=0)
    points = {name: tuple(float(v) for v in k)
              for name, k in path.special_points.items()}
    return BandPath(points, parse_path(path.path, points))


def parse_path(text: str, points) -> tuple:
    """``"GXWKGL,UX"`` into runs of point names.

    Longest name first, because ASE has ``X`` and ``X1`` in the same
    lattice and reading ``X1`` as ``X`` then ``1`` is not an error it
    would otherwise report.
    """
    names = sorted(points, key=len, reverse=True)
    runs = []
    for chunk in str(text).replace(" ", "").split(","):
        run, rest = [], chunk
        while rest:
            for name in names:
                if rest.startswith(name):
                    run.append(name)
                    rest = rest[len(name):]
                    break
            else:
                raise ValueError(
                    f"{rest[:3]!r} is not a point of this cell; it has "
                    f"{', '.join(sorted(points))}")
        if run:
            runs.append(tuple(run))
    if not runs or sum(len(run) for run in runs) < 2:
        raise ValueError("a band path needs at least two points")
    return tuple(runs)


def klines(path: BandPath, lattice,
           density: float = DEFAULT_DENSITY) -> KLines:
    """The path as DFTB+'s ``Klines``, sampled at ``density`` points
    per reciprocal Angstrom and never fewer than two a segment."""
    b = reciprocal(lattice)
    segments, labels = [], []
    previous = None
    for run in path.runs:
        for number, name in enumerate(run):
            k = np.array(path.points[name])
            if previous is None or number == 0:
                segments.append((1, tuple(float(v) for v in k)))
            else:
                length = float(np.linalg.norm((k - previous) @ b))
                segments.append((max(2, int(round(length * density))),
                                 tuple(float(v) for v in k)))
            labels.append(name)
            previous = k
    return KLines(tuple(segments), tuple(labels))


def positions(lines: KLines, lattice) -> tuple[np.ndarray, list]:
    """``(x, ticks)``: each k-point's distance along the path in 1/A,
    and ``(x, label)`` at every named point, a jump's two names joined
    with a bar."""
    b = reciprocal(lattice)
    x, ticks = [], []
    here, previous = 0.0, None
    for (count, k), label in zip(lines.segments, lines.labels,
                                 strict=True):
        k = np.array(k, dtype=float)
        if previous is None or count == 1:
            x.append(here)
            name = pretty(label)
            if ticks and np.isclose(ticks[-1][0], here):
                ticks[-1] = (here, f"{ticks[-1][1]}|{name}")
            else:
                ticks.append((here, name))
        else:
            step = float(np.linalg.norm((k - previous) @ b)) / count
            x.extend(here + step * (i + 1) for i in range(count))
            here += step * count
            ticks.append((here, pretty(label)))
        previous = k
    return np.array(x), ticks


# ======================================================================
#  THE CRYSTAL'S PATH
# ======================================================================

@dataclass(frozen=True)
class Convention:
    """A published choice of special points and of the path through
    them, and whom to cite for it."""

    name: str
    label: str
    citation: str
    availability: Callable[[], Availability]


class ConventionRegistry(Registry):
    noun = "k-path convention"


#: In the order a chooser lists them, the default first.
CONVENTIONS = ConventionRegistry()
CONVENTIONS.register(Convention(
    "hpkot", "HPKOT (seekpath)",
    "Y. Hinuma, G. Pizzi, Y. Kumagai, F. Oba and I. Tanaka, Comput. "
    "Mater. Sci. 128, 140 (2017), doi:10.1016/j.commatsci.2016.10.015",
    _seekpath_available))
CONVENTIONS.register(Convention(
    "setyawan-curtarolo", "Setyawan–Curtarolo (ASE)",
    "W. Setyawan and S. Curtarolo, Comput. Mater. Sci. 49, 299 "
    "(2010), doi:10.1016/j.commatsci.2010.05.010",
    lambda: Availability(True) if installed() else NOT_INSTALLED))

#: The path of a layer, in its plane.
LAYER = "layer"
CONVENTIONS.register(Convention(
    LAYER, "Layer, in its plane (HPKOT)",
    "Y. Hinuma, G. Pizzi, Y. Kumagai, F. Oba and I. Tanaka, Comput. "
    "Mater. Sci. 128, 140 (2017), doi:10.1016/j.commatsci.2016.10.015"
    ", of whose points and path these are the part in the plane of "
    "the layer", _seekpath_available))

#: Not a convention but a way to have one chosen: :data:`LAYER` for a
#: structure with vacuum beside it, and HPKOT's for any other.
AUTO = "auto"


def choices() -> tuple:
    """``(name, label)`` of everything :func:`special_path` takes for
    its convention, the default first."""
    return ((AUTO, "Automatic"), *(
        (name, CONVENTIONS.get(name).label)
        for name in CONVENTIONS.names()))


BASES = ("cell", "primitive")


@dataclass(frozen=True, kw_only=True)
class KPath(BandPath):
    """A crystal's path, with both cells its points can be written in.

    ``points`` are in the basis of the cell the structure is in, so
    this is a :class:`BandPath` to everything that takes one with that
    cell's lattice.
    """

    #: The cell the structure is in.
    cell: Lattice
    #: The standard primitive cell, in the convention's own Cartesian
    #: frame.  HPKOT's, which is **not** always the one
    #: ``symmetry.standardize(to_primitive=True)`` makes: that is
    #: spglib's, and for a C-centred monoclinic, an A-centred or a
    #: triclinic crystal its axes are others, and these coordinates
    #: are wrong in it.
    primitive: Lattice
    #: ``k_cell = k_primitive @ to_cell``.  Whole numbers, because
    #: every edge of the cell is a lattice vector of the crystal; the
    #: same matrix takes a position the other way, ``x_primitive =
    #: to_cell @ x_cell``.
    to_cell: tuple
    #: The kind of lattice in the convention's words: ``cF2``, ``FCC``.
    bravais: str = ""
    group_found: str = ""
    group_declared: str = ""
    convention: str = "hpkot"
    #: Whether the atoms could not be read, and this is the path of
    #: the cell's shape alone.  Both bases are then the cell's.
    fallback: bool = False
    #: What a person reading the coordinates has to know, a sentence
    #: each.
    notes: tuple = ()
    #: The plane this is a layer in, or has its sheets stacked along;
    #: ``None`` for a crystal that fills space.  Known whichever path
    #: this is, so that the other can be offered.
    sheet: Sheet | None = None
    #: Whether the bands at -k are those at k by the crystal's
    #: symmetry, without time reversal.
    centric: bool = False

    @property
    def flat(self) -> bool:
        """Whether this is the path of a layer, in its plane."""
        return self.convention == LAYER

    @property
    def folds(self) -> int:
        """How many primitive cells the cell holds, which is how many
        times over the bands calculated in it are folded."""
        return abs(int(round(np.linalg.det(self.to_cell))))

    @property
    def whose(self) -> str:
        """The convention this path is of, which is the one to cite.
        Where the atoms could not be read that is ASE's, whichever was
        asked for: it is what drew a path from the cell's shape."""
        return ("setyawan-curtarolo" if self.fallback and not self.flat
                else self.convention)

    @property
    def citation(self) -> str:
        """The paper to cite, or nothing for Gamma alone, which is
        nobody's."""
        return CONVENTIONS.get(self.whose).citation if (
            self.runs or not self.fallback) else ""

    @property
    def cautions(self) -> tuple:
        """The notes that change what a band structure run in the cell
        in front means: folded, or not the crystal's path at all.  The
        rest are only worth knowing -- a file in P1 that is of a higher
        group is an ordinary file."""
        return tuple(note for note in self.notes
                     if self.fallback or "folded" in note)

    def notes_in(self, basis: str) -> tuple:
        """The notes that hold of the points written in ``basis``.  The
        folding is the cell's, and the primitive one has none."""
        return tuple(note for note in self.notes
                     if basis == "cell" or "folded" not in note)

    def lattice(self, basis: str) -> Lattice:
        """The cell whose reciprocal vectors ``basis`` is."""
        if basis not in BASES:
            raise ValueError(f"unknown basis: {basis!r}; have "
                             f"{', '.join(BASES)}")
        return self.cell if basis == "cell" else self.primitive

    def _edges(self, basis: str) -> np.ndarray:
        """That cell's edges in the frame of the cell in front, which
        is the one everything can be drawn in; a layer's third is the
        one out of its plane."""
        matrix = np.asarray(self.cell.matrix, dtype=float)
        plane = self.sheet.plane if self.flat else None
        if basis == "primitive" and not self.fallback:
            matrix = np.linalg.inv(self.to_cell).T @ matrix
            if self.flat:
                plane = layer.plane_in(plane, self.to_cell)
        return matrix if plane is None else \
            layer.plane_basis(plane, matrix) @ matrix

    def zone(self, basis: str = "primitive") -> Zone:
        """The first Brillouin zone of that cell, in the frame of the
        cell in front: a solid, or the flat one of a layer."""
        edges = self._edges(basis)
        return flat_zone(edges[:2]) if self.flat else \
            brillouin_zone(Lattice(edges))

    def zone_measure(self, basis: str) -> float:
        """That zone's volume in 1/A^3, or of a layer its area in
        1/A^2, with the 2 pi."""
        edges = self._edges(basis)
        if self.flat:
            return float((2 * np.pi) ** 2
                         / np.linalg.norm(np.cross(*edges[:2])))
        return float((2 * np.pi) ** 3 / abs(np.linalg.det(edges)))

    def in_basis(self, basis: str) -> dict:
        """The points in fractions of that cell's reciprocal
        vectors."""
        if self.lattice(basis) is self.cell:
            return dict(self.points)
        back = np.linalg.inv(self.to_cell)
        # The inverse of a whole matrix has a whole numerator, and
        # writing it so is what keeps X at 0.5 and not 0.49999999.
        back = np.rint(back * self.folds) / self.folds
        return {name: _triple(np.array(k) @ back)
                for name, k in self.points.items()}


def special_path(structure, convention: str = AUTO,
                 time_reversal: bool = True,
                 symprec: float = p1.SPECIAL_POSITION_TOL) -> KPath:
    """The path of the crystal ``structure`` is, whatever cell it is
    written in.

    ``symprec`` is the tolerance a site is on a special position to,
    and not seekpath's 1e-5: MFU-4l's four decimals are coarser than
    that, and at 1e-5 it is orthorhombic.  Markers are held back.

    ``time_reversal=False`` adds the path through -k for a crystal
    with no inversion centre, where the bands there are others.

    ``convention`` is a name of :data:`CONVENTIONS`, or ``"auto"``: a
    layer's path in its plane where there is vacuum beside it, HPKOT's
    for anything else.  Asking for a layer's where there is neither a
    layer nor a stack of them is refused.

    A structure whose atoms spglib refuses -- two on one place, as in
    a disordered file -- gets the path of its cell's shape, or Gamma
    alone without ASE, with ``fallback`` set and a note saying so.
    """
    named = "hpkot" if convention == AUTO else convention
    for needed in (CONVENTIONS.get(named).availability(),
                   _seekpath_available()):    # the cell is its, always
        if not needed:
            raise RuntimeError(needed.reason)
    symmetry._check_symprec(symprec)
    declared = structure.space_group
    structure, _kept = markers.hold_back(structure)
    sheet = find_sheet(structure)
    if convention == LAYER and sheet is None:
        raise ValueError(
            f"this is not a layer, nor a stack of them: there is no one "
            f"plane with {layer.STACKED:g} Å or more of nothing beside "
            f"it")
    if convention == AUTO:
        convention = (LAYER if sheet is not None and sheet.vacuum
                      else "hpkot")
    path = (_layer_path if convention == LAYER else _space_path)(
        structure, declared, convention, time_reversal, symprec, sheet)
    if path.folds > 1:
        path = replace(path, notes=(
            *path.notes, f"This cell holds {path.folds} primitive "
            f"cells, so bands calculated in it are folded {path.folds} "
            f"times."))
    return replace(path, sheet=sheet)


def _space_path(structure, declared, convention: str,
                time_reversal: bool, symprec: float, _sheet) -> KPath:
    """The path through a crystal's zone."""
    try:
        found = symmetry.detect(structure, symprec)
        primitive, to_cell, points, runs, bravais, notes = _hpkot(
            structure, found, symprec)
    except ValueError as exc:
        return _shape_alone(structure.lattice, declared, convention,
                            str(exc))
    if convention == "setyawan-curtarolo":
        # ASE over the crystal's own cell, not the one in front: the
        # metric it reads is then the lattice's.
        path = band_path(primitive)
        points, runs, notes = path.points, path.runs, []
        bravais = _ase_name(primitive)
    centric = found.space_group.is_centrosymmetric
    if not time_reversal and not centric:
        points, runs = _with_minus_k(points, runs)

    group = found.space_group
    if group.number != declared.number:
        notes.append(
            f"The atoms have the symmetry {group.short_name}, not the "
            f"{declared.short_name} this structure declares; the path "
            f"is {group.short_name}'s.")
    return KPath(
        {name: _triple(np.array(k) @ np.array(to_cell))
         for name, k in points.items()}, runs,
        cell=structure.lattice, primitive=primitive, to_cell=to_cell,
        bravais=bravais, group_found=group.short_name,
        group_declared=declared.short_name, convention=convention,
        notes=tuple(notes), centric=centric)


def _layer_path(structure, declared, convention: str,
                time_reversal: bool, symprec: float,
                sheet: Sheet) -> KPath:
    """The path in the plane of a layer, or of one sheet of a stack,
    with the symmetry of its atoms."""
    cell = np.asarray(structure.lattice.matrix, dtype=float)
    near = layer.plane_basis(sheet.plane, cell)[:2] @ cell
    notes = []
    try:
        found = symmetry.detect(structure, symprec)
        _lattice, whole, *_rest = _hpkot(structure, found, symprec)
        whole = np.array(whole)
        primitive = np.linalg.inv(whole).T @ cell
        plane = layer.plane_in(sheet.plane, whole)
        atoms = symmetry._spglib_cell(structure)[0]
        if sheet.vacuum:
            data, turns = layer.alone(atoms, whole, primitive, plane,
                                      symprec)
        else:
            data = spglib.get_symmetry_dataset(atoms, symprec=symprec)
            turns = whole @ data.rotations @ np.linalg.inv(whole)
        group = SpaceGroup.from_hall(
            spglib.get_spacegroup_type(data.hall_number).hall_symbol)
    except ValueError as exc:
        return _plane_alone(structure.lattice, declared, near, symprec,
                            sheet, str(exc))
    flat = layer.plane_lattice(primitive, plane, turns, near, symprec)
    to_cell = np.rint(np.linalg.inv(flat.rows.T) @ whole).astype(int)
    points, runs = flat.points, flat.runs
    if not time_reversal and not flat.centric:
        points, runs = _with_minus_k(points, runs)
    points = {name: _triple(np.round(np.array(k) @ to_cell, 12))
              for name, k in points.items()}

    if not sheet.vacuum:
        notes.append(
            f"The sheets are stacked {sheet.gap:.2f} Å apart, and this "
            f"path has nothing of how the bands run from one to the "
            f"next.")
    if any(flat.lean) and not sheet.vacuum:
        notes.append(
            "The sheets do not stand straight over one another, so the "
            "points at the edge of this zone are special to one sheet "
            "and not to the stack.")
    elif any(flat.lean):
        notes.append(
            "The cell leans over the layer, so a point in the plane "
            "has a third fraction that is not 0. It changes no band: "
            "there is vacuum that way.")
    elif group.number != declared.number:
        # Not of a leaning cell, whose own group is less than its
        # layer's and rightly declared.
        notes.append(
            f"The atoms have the symmetry {group.short_name}, not the "
            f"{declared.short_name} this structure declares.")
    return KPath(
        points, runs, cell=structure.lattice,
        primitive=_upright(flat.matrix),
        to_cell=tuple(tuple(int(v) for v in row) for row in to_cell),
        bravais=flat.bravais, group_found=group.short_name,
        group_declared=declared.short_name, convention=convention,
        notes=tuple(notes), centric=flat.centric)


def _plane_alone(lattice, declared, near, symprec: float, sheet: Sheet,
                 reason: str) -> KPath:
    """A layer's path when the atoms cannot be read: of the shape the
    cell has in the plane."""
    cell = np.asarray(lattice.matrix, dtype=float)
    flat = layer.plane_lattice(
        cell, sheet.plane, layer.shape_turns(cell, sheet.plane, symprec),
        near, symprec)
    to_cell = np.rint(np.linalg.inv(flat.rows.T))
    return KPath(
        {name: _triple(np.round(np.array(k) @ to_cell, 12))
         for name, k in flat.points.items()}, flat.runs,
        cell=lattice, primitive=lattice,
        to_cell=((1, 0, 0), (0, 1, 0), (0, 0, 1)), bravais=flat.bravais,
        group_declared=declared.short_name, convention=LAYER,
        fallback=True, notes=(_unread(
            reason, "this is the path of the shape the cell has in the "
                    "plane of the layer"),))


def _upright(matrix) -> Lattice:
    """The cell with its first edge along x and its second in the xy
    plane, as the conventions' own frames are."""
    x = matrix[0] / np.linalg.norm(matrix[0])
    z = np.cross(matrix[0], matrix[1])
    z /= np.linalg.norm(z)
    return Lattice(matrix @ np.array([x, np.cross(z, x), z]).T)


def _hpkot(structure, found, symprec: float) -> tuple:
    """``(primitive, to_cell, points, runs, lattice type, notes)``
    from seekpath, the points in the primitive cell's basis."""
    import seekpath
    from seekpath.hpkot import EdgeCaseWarning

    cell, _back, _atoms = symmetry._spglib_cell(structure)
    with warnings.catch_warnings(record=True) as said:
        warnings.simplefilter("always", EdgeCaseWarning)
        try:
            out = seekpath.get_path(cell, symprec=symprec)
        except Exception as exc:         # spglib's, and seekpath's own
            raise ValueError(f"seekpath refused it: {exc}") from exc
    edges = [str(w.message) for w in said
             if issubclass(w.category, EdgeCaseWarning)]

    primitive = np.array(out["primitive_lattice"], dtype=float)
    # x_std = P x_cell is spglib's and exact, and the standard and the
    # primitive lattice are in one Cartesian frame; nothing here goes
    # through the rotation between that frame and the structure's.
    to_cell = (np.linalg.inv(primitive.T) @ found.std_lattice.T
               @ found.transformation_matrix)
    whole = np.rint(to_cell)
    if np.abs(to_cell - whole).max() > 0.1 or not round(
            np.linalg.det(whole)):
        raise ValueError("the primitive cell found does not fit a "
                         "whole number of times into this one")
    points = {_hpkot_name(name): _triple(k)
              for name, k in out["point_coords"].items()}
    runs = _joined([(_hpkot_name(a), _hpkot_name(b))
                    for a, b in out["path"]])
    notes = [f"This lattice is on the border between two shapes of "
             f"zone ({text}), and a small change of the cell may "
             f"change the path." for text in edges]
    return (Lattice(primitive),
            tuple(tuple(int(v) for v in row) for row in whole),
            points, runs, out["bravais_lattice_extended"], notes)


def _hpkot_name(name: str) -> str:
    return {"GAMMA": "G", "G": HPKOT_G}.get(name, name)


def _ase_name(lattice) -> str:
    from ase.cell import Cell
    return Cell(lattice.matrix).get_bravais_lattice().variant


def _triple(k) -> tuple:
    """Plain floats, and no -0."""
    return tuple(float(v) + 0.0 for v in k)


def _joined(pairs) -> tuple:
    """``(G,X), (X,U), (K,G)`` as runs: ``(G,X,U), (K,G)``."""
    runs: list[list] = []
    for start, stop in pairs:
        if runs and runs[-1][-1] == start:
            runs[-1].append(stop)
        else:
            runs.append([start, stop])
    return tuple(tuple(run) for run in runs)


def _with_minus_k(points: dict, runs: tuple) -> tuple[dict, tuple]:
    """The path, and then the same one through -k, primed as HPKOT
    primes it."""
    def primed(name):
        return name if name == "G" else f"{name}'"

    return ({**points, **{primed(name): _triple(-np.array(k))
                          for name, k in points.items()}},
            runs + tuple(tuple(primed(name) for name in run)
                         for run in runs))


def _shape_alone(lattice, declared, convention: str,
                 reason: str) -> KPath:
    """What is left when the atoms cannot be read."""
    try:
        path = band_path(lattice) if installed() else None
    except Exception:            # ASE, on a cell it has no name for
        path = None
    if path is None:
        path = BandPath({"G": (0.0, 0.0, 0.0)}, ())
        given = ("only the zone of this cell and Γ are given"
                 + ("" if installed() else
                    "; with ASE there would be the path of the cell's "
                    "shape"))
    else:
        given = "this is the path of the cell's shape alone"
    return KPath(
        path.points, path.runs, cell=lattice, primitive=lattice,
        to_cell=((1, 0, 0), (0, 1, 0), (0, 0, 1)),
        group_declared=declared.short_name, convention=convention,
        fallback=True,
        notes=(_unread(reason, given),))


def _unread(reason: str, given: str) -> str:
    return (f"No symmetry could be read from the atoms ({reason}), so "
            f"{given}. Structure ▸ Prepare for simulation may put the "
            f"atoms right.")


# ======================================================================
#  THE RECIPROCAL LATTICE, AND A PATH AS A TABLE
# ======================================================================

@dataclass(frozen=True)
class ReciprocalLattice:
    """a*, b*, c* as rows, with the 2 pi or without it.

    Without is the crystallographer's, and what a d spacing is read
    off; with it is the wave vector's.
    """

    vectors: np.ndarray
    lengths: tuple
    angles: tuple
    volume: float
    #: The first zone's volume in 1/A^3, always with the 2 pi: a
    #: wave vector carries it however the vectors beside it are
    #: written.
    zone_volume: float
    two_pi: bool

    @classmethod
    def of(cls, lattice, two_pi: bool = False) -> ReciprocalLattice:
        found = lattice.reciprocal(two_pi)
        return cls(found.matrix, found.lengths, found.angles,
                   found.volume, (2 * np.pi) ** 3 / lattice.volume,
                   two_pi)


@dataclass(frozen=True)
class Vertex:
    """One named point of a path, in the order the path visits it."""

    label: str
    #: In fractions of the basis cell's reciprocal vectors.
    k: tuple
    #: In 1/A, the 2 pi included, in that cell's Cartesian frame.
    cartesian: tuple
    #: Along the path, in 1/A; nothing is added across a jump.
    distance: float
    #: How many k-points :func:`klines` puts between here and the next
    #: vertex, that one counted; 0 where a run ends.
    samples: int
    #: Which run it is in; a new one is a jump.
    run: int


def vertex_table(path: KPath, basis: str = "cell",
                 density: float = DEFAULT_DENSITY) -> tuple:
    """The path's vertices as rows, in ``basis``: what a window lists
    and a format writes.  The distances and the counts are
    :func:`klines`' and :func:`positions`', so a table and the
    calculation sampled from it agree."""
    lattice = path.lattice(basis)
    points = path.in_basis(basis)
    lines = klines(BandPath(points, path.runs), lattice, density)
    if not lines.segments:
        return ()
    x, _ticks = positions(lines, lattice)
    counts = [count for count, _k in lines.segments]
    b = reciprocal(lattice)
    rows = []
    for run, names in enumerate(path.runs):
        for place, name in enumerate(names):
            number = len(rows)
            rows.append(Vertex(
                name, points[name],
                _triple(np.array(points[name]) @ b),
                float(x[sum(counts[:number + 1]) - 1]),
                counts[number + 1] if place < len(names) - 1 else 0,
                run))
    return tuple(rows)


# ======================================================================
#  THE ZONE
# ======================================================================

@dataclass(frozen=True)
class Zone:
    """The first Brillouin zone: corners in cartesian 1/A, faces as
    loops of corner indices in order, and each edge once."""

    vertices: np.ndarray
    faces: tuple
    edges: tuple


def _near_vectors(b) -> np.ndarray:
    """The reciprocal lattice ``b`` spans, in its shortest vectors.

    The zone's neighbours are within two steps of those.  They are not
    within two steps of a sheared cell's own -- an oblique supercell's
    are many apart -- and the zone came out too large, silently.
    """
    size = np.linalg.norm(b, axis=1).max()     # spglib's eps is for A
    found = spglib.niggli_reduce(b / size)
    return b if found is None else found * size


def brillouin_zone(lattice) -> Zone:
    b = _near_vectors(reciprocal(lattice))
    shifts = np.array(list(itertools.product(range(-2, 3), repeat=3)))
    points = shifts @ b
    origin = int(np.flatnonzero(~shifts.any(axis=1))[0])
    voronoi = Voronoi(points)
    region = voronoi.regions[voronoi.point_region[origin]]
    if -1 in region or not region:
        raise ValueError("the Brillouin zone did not close; the "
                         "reciprocal cell is degenerate")
    corners = voronoi.vertices[region]
    # A Voronoi cell is convex, so its hull is the zone; the hull's
    # triangles are merged back into the flat faces they tile.
    hull = ConvexHull(corners)
    faces = _flat_faces(corners, hull)
    edges = sorted({tuple(sorted((face[i], face[(i + 1) % len(face)])))
                    for face in faces for i in range(len(face))})
    return Zone(corners, tuple(faces), tuple(edges))


def flat_zone(edges) -> Zone:
    """A layer's zone, from the two edges of its cell in A, as rows:
    the points of the plane they span that are nearer the origin than
    any other of their reciprocal lattice, as a zone of one face."""
    b = 2 * np.pi * np.linalg.pinv(np.asarray(edges, dtype=float)).T
    while True:                         # the shortest two, as above
        if np.linalg.norm(b[0]) > np.linalg.norm(b[1]):
            b = b[::-1]
        steps = round(float(b[0] @ b[1] / (b[0] @ b[0])))
        if not steps:
            break
        b = np.array([b[0], b[1] - steps * b[0]])
    # Its corners go round as the edges do, so the face looks the way
    # the layer's third edge goes.
    normal = np.cross(*np.asarray(edges, dtype=float))
    x = b[0] / np.linalg.norm(b[0])
    frame = np.array([x, np.cross(normal / np.linalg.norm(normal), x)])
    shifts = np.array(list(itertools.product(range(-2, 3), repeat=2)))
    around = shifts[shifts.any(axis=1)] @ b @ frame.T
    # Every place two of the halfway lines cross that no third line
    # cuts off: the corners, each once however many meet there.
    corners = []
    for p, q in itertools.combinations(around, 2):
        if abs(p[0] * q[1] - p[1] * q[0]) < 1e-9 * (p @ p):
            continue
        spot = np.linalg.solve([p, q], [p @ p / 2, q @ q / 2])
        if (around @ spot <= (around ** 2).sum(axis=1) / 2
                * (1 + 1e-9)).all() and not any(
                np.linalg.norm(spot - c) < 1e-6 * np.linalg.norm(b[0])
                for c in corners):
            corners.append(spot)
    corners.sort(key=lambda c: np.arctan2(c[1], c[0]))
    ring = tuple(range(len(corners)))
    return Zone(np.array(corners) @ frame, (ring,), tuple(sorted(
        tuple(sorted((i, (i + 1) % len(ring)))) for i in ring)))


def _flat_faces(corners, hull) -> list[tuple]:
    planes: dict[tuple, set] = {}
    for simplex, equation in zip(hull.simplices, hull.equations,
                                 strict=True):
        key = tuple(np.round(equation, 6))
        planes.setdefault(key, set()).update(int(v) for v in simplex)
    faces = []
    for key, members in planes.items():
        normal = np.array(key[:3])
        ids = sorted(members)
        centre = corners[ids].mean(axis=0)
        u = corners[ids[0]] - centre
        u /= np.linalg.norm(u)
        v = np.cross(normal, u)
        angle = [np.arctan2((corners[i] - centre) @ v,
                            (corners[i] - centre) @ u) for i in ids]
        faces.append(tuple(i for _a, i in sorted(zip(angle, ids,
                                                     strict=True))))
    return faces
