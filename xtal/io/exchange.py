"""
xtal.io.exchange
================
The CIF written for ChemDraft: the structure, and the cell drawn out.

ChemDraft places a crystal on its page as one object it can turn in
3D (its ``crystal3d``), and keeps the CIF it was made from so that
*Send back to Crystal Builder* hands back exactly what it was given.
So the file has two readers with different needs, and it is two
things in one block:

* **the ordinary CIF** this application writes and reads -- the
  asymmetric unit, the operations, ``_geom_bond`` and the stored
  perceived graph (``write_cif(perception=True)``) -- which is what
  comes back whole;
* **the cell, drawn out** (``_xtal_cell_*``): every atom of the unit
  cell once and every bond of the graph once, with the lattice
  translation it crosses and its order.  ChemDraft draws from this
  section alone and never applies an operation.  Expanding orbits is
  where a site written a rounding place off a mirror is generated
  twice (``p1.SPECIAL_POSITION_TOL``), and a second program repeating
  that expansion would repeat the bugs it took this one a year to
  find.

What is written is the chemistry, as for any export: no marker and no
net edge.  A suppression stays in the symmetric part, because that
part is read back here and a suppressed bond is the record that it
was deleted -- dropped, the next Recalculate would draw it again.
The format is specified, tag by tag, in
``docs/formats/chemdraft-exchange.md``; a tag is added, never renamed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from xtal.core import elements as el
from xtal.core.structure import TOPOLOGY, Structure
from xtal.io import atomic

#: Bumped only when a tag's meaning changes; a new tag is not a new
#: version, and a reader ignores tags it does not know.  A reader
#: refuses a version it does not know rather than guess at it.  2
#: split version 1's ``_xtal_cell_atom_charge``, which had to mean an
#: oxidation state and a partial charge at once.
VERSION = 2
#: The versions :func:`read_cell_section` reads.
READS = (1, 2)

VERSION_TAG = "_xtal_exchange_version"
ATOM_TAGS = ("_xtal_cell_atom_id", "_xtal_cell_atom_type_symbol",
             "_xtal_cell_atom_fract_x", "_xtal_cell_atom_fract_y",
             "_xtal_cell_atom_fract_z", "_xtal_cell_atom_site_label",
             "_xtal_cell_atom_oxidation_state",
             "_xtal_cell_atom_partial_charge",
             "_xtal_cell_atom_occupancy",
             "_xtal_cell_atom_disorder_group")
#: Version 1's one column for both kinds of charge.
CHARGE_TAG_V1 = "_xtal_cell_atom_charge"
BOND_TAGS = ("_xtal_cell_bond_atom_1", "_xtal_cell_bond_atom_2",
             "_xtal_cell_bond_image", "_xtal_cell_bond_order",
             "_xtal_cell_bond_kind")
VIEW_TAGS = ("_xtal_view_direction", "_xtal_view_up",
             "_xtal_view_projection")


@dataclass(frozen=True)
class View:
    """Which way the structure was being looked at.

    ``direction`` points from the camera into the scene and ``up`` is
    the screen's up, both cartesian in the file's own cell setting
    (a along x, b in the xy plane), so a reader that builds the cell
    from ``_cell_*`` the standard way can use them as they are.
    """

    direction: tuple[float, float, float]
    up: tuple[float, float, float]
    parallel: bool = True

    def __post_init__(self):
        # Made here as well as by view_of: a View built by hand with a
        # zero direction was written as "0 0 0", which no reader can
        # look along.
        for name in ("direction", "up"):
            v = np.asarray(getattr(self, name), float).reshape(-1)
            if v.shape != (3,) or not np.all(np.isfinite(v)) \
                    or not np.any(v):
                raise ValueError(f"a camera's {name} is three finite "
                                 f"numbers, not all zero: {v}")


def view_of(lattice, direction, up, parallel: bool = True) -> View:
    """A camera in the structure's own cartesian frame, as the
    :class:`View` a file written now carries.

    The file's frame is the one its ``_cell_*`` rebuild (a along x),
    and a structure need not be held in it -- a transformed or
    rotated cell keeps its matrix -- so both vectors go through
    fractional coordinates into the standard orientation.  Left in the
    structure's frame, ChemDraft would look at it from wherever that
    rotation pointed.  A pure rotation, so lengths are unchanged.
    """
    to_file = (np.asarray(lattice.inverse, float)
               @ np.asarray(lattice.standard_orientation().matrix, float))

    def moved(vector):
        v = np.asarray(vector, float).reshape(3)
        if not np.all(np.isfinite(v)):
            raise ValueError("a camera direction is three finite "
                             f"numbers, not {v}")
        if v.any():
            # Scaled first: (1e-200, 0, 0) is the a axis, not zero.
            v = v / np.abs(v).max()
        v = v @ to_file
        if not np.linalg.norm(v) > 0:
            raise ValueError("a camera with no direction is not a view")
        # Rounded off the frame change's last bits, and +0.0, so an
        # axis is written as one and not as "-0.000000".
        return tuple(round(float(x), 12) + 0.0
                     for x in v / np.linalg.norm(v))

    return View(direction=moved(direction), up=moved(up),
                parallel=bool(parallel))


def left_out(structure: Structure) -> str:
    """What the file will not carry, in the status bar's words --
    the markers and the drawn net (:func:`chemistry_of`) -- or ``""``.
    Counted, not copied, so asking costs nothing on a large cell."""
    markers = sum(1 for site in structure.sites
                  if el.is_dummy(site.element))
    edges = sum(1 for b in structure.bonds if b.kind == TOPOLOGY)
    said = []
    if markers:
        said.append(f"{markers} marker{'s' if markers != 1 else ''}")
    if edges:
        said.append(f"{edges} net edge{'s' if edges != 1 else ''}")
    return " and ".join(said)


@dataclass(frozen=True)
class CellAtom:
    id: int
    element: str
    frac: tuple[float, float, float]
    site_label: str
    oxidation_state: int | None = None
    partial_charge: float | None = None
    occupancy: float = 1.0
    disorder_group: str = ""


@dataclass(frozen=True)
class CellBond:
    atom_1: int
    atom_2: int
    image: tuple[int, int, int]
    order: float
    kind: str                       # "explicit" | "perceived"


def chemistry_of(structure: Structure) -> tuple[Structure, int, int]:
    """``(copy, markers, edges)``: ``structure`` without its markers
    and net edges, keeping its suppressions and its stored graph.

    :func:`xtal.io.export.for_export` drops the suppressions too,
    which is right for a file nobody reads back; this one is.  And
    removing the markers renumbers the cell, so the stored perception
    is carried through the removal, as Delete carries it, rather than
    left to be perceived again at whatever geometry the file has.
    """
    from xtal.core import bonding, p1

    markers = [i for i, site in enumerate(structure.sites)
               if el.is_dummy(site.element)]
    edges = sum(1 for b in structure.bonds if b.kind == TOPOLOGY)
    clean = structure.copy()
    if edges:
        clean.bonds = [b for b in clean.bonds if b.kind != TOPOLOGY]
    if markers:
        before = p1.expand(clean)
        clean.remove_sites(markers)
        bonding.hold_through_removal(clean, before, markers)
    return clean, len(markers), edges


def exchange_string(structure: Structure, title: str | None = None,
                    view: View | None = None) -> str:
    """The whole file, as text."""
    from xtal.io.cif_writer import cif_string

    clean, _, _ = chemistry_of(structure)
    # The section first: it asks for the graph, which a structure
    # nobody has drawn yet has only once asked, and the symmetric
    # part's perception loop writes only a graph that is stored.
    atoms, bonds = cell_section(clean)
    text = cif_string(clean, title=title, perception=True)
    return text + "\n".join(_section_lines(atoms, bonds, view)) + "\n"


def write_for_chemdraft(structure: Structure, path,
                        view: View | None = None, **_) -> Path:
    """Write the ChemDraft CIF; registered as the ``chemdraft`` format.

    Handed the structure as it is (``Format.settles_bonds``), since it
    reads the graph itself and drops the markers itself.

    Refuses rather than writes a file that does not read back: an
    empty document, or one of only markers, has no atom to write, and
    a loop with no rows was a file gemmi refused while ``xtal
    convert`` said it had written it.
    """
    import gemmi

    path = Path(path)
    if not any(not el.is_dummy(site.element)
               for site in structure.sites):
        raise ValueError("there are no atoms to write for ChemDraft")
    text = exchange_string(structure, title=path.stem, view=view)
    try:
        gemmi.cif.read_string(text)
    except (RuntimeError, ValueError) as exc:     # pragma: no cover
        raise ValueError(f"the ChemDraft CIF would not read back: "
                         f"{exc}") from exc
    atomic.write_text(path, text, encoding="utf-8")
    return path


def cell_section(structure: Structure
                 ) -> tuple[list[CellAtom], list[CellBond]]:
    """Every atom of the cell and every bond of the graph, once each.

    Against the coordinates *as printed*, six decimals, for the reason
    :func:`xtal.io.cif_writer._perception_loop` gives: an atom a
    rounding place inside a face is outside it once read back, and a
    bond's image read against the other wrap joins the wrong copy.
    """
    from xtal.core import bonding, p1

    cell = p1.expand(structure)
    graph = bonding.graph(structure)
    orders = bonding.orders(structure)
    printed = structure.copy()
    for site in printed.sites:
        site.frac = [float(f"{v:.6f}") for v in site.frac]
    read_back = p1.expand(printed)
    if read_back.elements != cell.elements:
        raise ValueError(                       # pragma: no cover
            "the cell expands differently once its coordinates are "
            "rounded to six places")
    rebased = bonding.rebase(graph.bonds, cell.tau, read_back.tau)

    labelled = structure.copy()
    labelled.ensure_labels()
    labelled.ensure_unique_labels()
    atoms = []
    for k in range(read_back.n_atoms):
        site = labelled.sites[int(read_back.site_idx[k])]
        state, partial = _charge_kinds(site.charge)
        atoms.append(CellAtom(
            k + 1, read_back.elements[k],
            tuple(float(v) for v in read_back.frac[k]),
            site.label, state, partial, float(site.occupancy),
            str(site.props.get("disorder_group", "") or "").strip()))
    bonds = [CellBond(b.i + 1, b.j + 1,
                      tuple(int(t) for t in b.image),
                      float(order),
                      "explicit" if b.explicit else "perceived")
             for b, order in zip(rebased, orders, strict=True)]
    return atoms, bonds


def _charge_kinds(charge) -> tuple[int | None, float | None]:
    """``(oxidation state, partial charge)`` for a site's one charge:
    a whole number is the file's type symbol (``Zn2+``), a fraction a
    computed charge (EQeq, DDEC), as the CDXML export reads them."""
    if charge is None:
        return None, None
    if abs(charge - round(charge)) <= 1e-6:
        return int(round(charge)), None
    return None, float(charge)


def _unit_text(vector) -> str:
    """A camera vector written at length one: a :class:`View` built by
    hand with (1e-13, 0, 0) was written "0.000000 0.000000 0.000000",
    which no reader can look along.  Scaled by its largest component
    first, so neither a tiny nor a huge one under- or overflows."""
    v = np.asarray(vector, float).reshape(3)
    v = v / np.abs(v).max()
    v = v / np.linalg.norm(v) + 0.0
    return " ".join(f"{x:.6f}" for x in v)


def _square(up, direction):
    """``up`` less its part along ``direction``, which a camera does
    not use: (1000, 0.0001, 0) beside (1, 0, 0) was written as
    (1, 0, 0) twice, two parallel vectors no reader can look along.
    Left as it is when what is left is rounding (projection's own
    1e-12): an up that is parallel stays one, and is refused there."""
    u = np.asarray(up, float).reshape(3)
    d = np.asarray(direction, float).reshape(3)
    u, d = u / np.abs(u).max(), d / np.abs(d).max()
    d = d / np.linalg.norm(d)
    rest = u / np.linalg.norm(u)
    rest = rest - (rest @ d) * d
    return rest if np.linalg.norm(rest) > 1e-12 else u


def _section_lines(atoms, bonds, view) -> list[str]:
    lines = ["", "# The unit cell drawn out, for ChemDraft: every atom",
             "# once and every bond once.  The symmetric part above is",
             "# what Crystal Builder reads back.",
             "", f"{VERSION_TAG} {VERSION}"]
    if view is not None:
        direction, up = (_unit_text(view.direction),
                         _unit_text(_square(view.up, view.direction)))
        lines += [f"{VIEW_TAGS[0]} '{direction}'",
                  f"{VIEW_TAGS[1]} '{up}'",
                  f"{VIEW_TAGS[2]} "
                  f"{'parallel' if view.parallel else 'perspective'}"]
    lines += ["", "loop_", *ATOM_TAGS]
    for atom in atoms:
        x, y, z = atom.frac
        state = ("?" if atom.oxidation_state is None
                 else f"{atom.oxidation_state:d}")
        partial = ("?" if atom.partial_charge is None
                   else f"{atom.partial_charge: .5f}")
        group = _label(atom.disorder_group) if atom.disorder_group \
            else "."
        lines.append(f"{atom.id:6d} {atom.element:<3s} "
                     f"{x: .6f} {y: .6f} {z: .6f} "
                     f"{_label(atom.site_label):<8s} {state:>3s} "
                     f"{partial:>9s} {atom.occupancy:.4f} {group}")
    if bonds:
        lines += ["", "loop_", *BOND_TAGS]
        for bond in bonds:
            image = ",".join(str(t) for t in bond.image)
            lines.append(f"{bond.atom_1:6d} {bond.atom_2:6d} "
                         f"{image:<10s} {bond.order:5.3f} {bond.kind}")
    return lines


def _label(text: str) -> str:
    from xtal.io.cif_writer import _quote
    return _quote(text)


class UnknownVersion(ValueError):
    """A section of an exchange version this reader does not know."""


def read_cell_section(block) -> tuple[list[CellAtom], list[CellBond]]:
    """The ``_xtal_cell_*`` section of a gemmi block, or ``([], [])``.

    The reference reading of the section, quoted by the spec; this
    application reads the symmetric part and uses this only to check
    the two agree (:func:`check`).  A version not in :data:`READS` is
    refused (:class:`UnknownVersion`), never guessed at.
    """
    import gemmi

    def column(tag, n=None):
        values = block.find_values(tag)
        if values:
            return [gemmi.cif.as_string(v) for v in values]
        return [""] * n if n is not None else []

    ids = column(ATOM_TAGS[0])
    if not ids:
        return [], []
    said = block.find_value(VERSION_TAG)
    try:
        version = int(gemmi.cif.as_string(said)) if said else None
    except ValueError:
        version = None
    if version not in READS:
        raise UnknownVersion(
            f"exchange version {gemmi.cif.as_string(said) if said else '?'}")

    def given(text) -> bool:
        return text not in ("", "?", ".")

    n = len(ids)
    symbols, xs, ys, zs, labels = (column(t) for t in ATOM_TAGS[1:6])
    if version == 1:
        kinds = [_charge_kinds(float(c) if given(c) else None)
                 for c in column(CHARGE_TAG_V1, n)]
        occupancies, groups = [""] * n, [""] * n
    else:
        states, partials, occupancies, groups = (
            column(t, n) for t in ATOM_TAGS[6:])
        kinds = [(int(s) if given(s) else None,
                  float(p) if given(p) else None)
                 for s, p in zip(states, partials, strict=True)]
    atoms = [CellAtom(int(ids[k]), symbols[k],
                      (float(xs[k]), float(ys[k]), float(zs[k])),
                      labels[k], *kinds[k],
                      float(occupancies[k]) if given(occupancies[k])
                      else 1.0,
                      groups[k] if given(groups[k]) else "")
             for k in range(n)]
    ones = column(BOND_TAGS[0])
    twos, images, orders, kinds = (column(t) for t in BOND_TAGS[1:])
    bonds = [CellBond(int(ones[n]), int(twos[n]),
                      tuple(int(v) for v in images[n].split(",")),
                      float(orders[n]), kinds[n])
             for n in range(len(ones))]
    return atoms, bonds


def check(block, structure: Structure) -> str:
    """Why the cell section disagrees with the structure read from
    the same block, or ``""`` when it agrees or is absent.

    The symmetric part is the truth: a hand-edited section, or one
    written by another program that changed the atoms and not the
    section, is reported and ignored, never used.  Bonds are compared
    only where the graph was read from the file -- asking for a graph
    that is not stored would perceive one, which opening a file never
    does.
    """
    from xtal.core import bonding, p1

    try:
        atoms, bonds = read_cell_section(block)
    except UnknownVersion as error:
        return (f"its ChemDraft section is {error}, which this version "
                f"of Crystal Builder does not read")
    except (ValueError, IndexError):
        return "its ChemDraft section could not be read"
    if not atoms:
        return ""
    cell = p1.expand(structure)
    if len(atoms) != cell.n_atoms or any(
            a.element != e for a, e in zip(atoms, cell.elements,
                                           strict=True)):
        return (f"its ChemDraft section lists {len(atoms)} atoms where "
                f"the structure has {cell.n_atoms}")
    if structure.perceived is None:
        return ""
    have = {_key(b.i, b.j, b.image)
            for b in bonding.graph(structure).bonds}
    said = {_key(b.atom_1 - 1, b.atom_2 - 1, b.image) for b in bonds}
    if have != said:
        return (f"its ChemDraft section lists {len(said)} bonds where "
                f"the structure has {len(have)}")
    return ""


def _key(i, j, image):
    image = tuple(int(t) for t in image)
    flipped = tuple(-t for t in image)
    return min((i, j, image), (j, i, flipped))

