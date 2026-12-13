"""
xtal.io.pdb
===========
PDB files: read as a structure, and written for two kinds of program.

:func:`read_pdb` is the registered reader; what it makes of a file is
said there.

Written as a finite set of atoms and bonds -- HETATM lines and CONECT
records -- for one reader above all, Blender's *Atomic Blender* importer,
which is what turns a cell into a printable mesh.  It reads the
element from the atom-name columns before the element columns, reads
CONECT as fixed five-character fields, takes a ``TER`` anywhere in a
line as the end of a chain, and draws sticks only from CONECT -- it
never works a bond out for itself.  So the atom name is the element
spelled the standard way, nothing else is written that could contain
``TER``, and every bond is a CONECT.

:func:`pdb_text` is that file, from a
:class:`~xtal.core.cellcut.CellCut` whose bonds were settled before it
was made, with no CRYST1: the cell has been cut out of the crystal,
and a reader that saw a cell would put the periodicity back.

:func:`periodic_pdb_text` is the registered *PDB* export, for PyMOL,
VMD and Mercury: CRYST1, the P1 cell's atoms in the frame CRYST1
implies (*a* along x, *b* in the xy plane -- LAMMPS's box, so
:func:`xtal.io.lammps.lammps_box` turns the cell), and a CONECT for
every stored bond inside the cell.  A bond through a cell face is left
out, since CONECT joins two serials and has no image to say which copy
is meant; a viewer drawing it would draw it across the cell.  Like
the LAMMPS file it is registered with ``settles_bonds`` and reads the
graph on screen itself, markers dropped.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from xtal.io import atomic

if TYPE_CHECKING:
    from xtal.core.structure import Structure

#: The widest serial five columns hold.
MAX_ATOMS = 99999

#: CONECT holds four partners a line; more continue on a line of their
#: own for the same atom.
PARTNERS_PER_LINE = 4

#: The shortest cell edge, A, that is a crystal's.  A molecule's file
#: has a 1 A cube where CRYST1 is wanted, or zeros.
MIN_EDGE = 1.5


# ======================================================================
#  READING
# ======================================================================

def read_pdb(path) -> Structure:
    """A PDB file as a structure: its cell, its atoms and its bonds.

    **The bonds are the CONECT records and nothing is perceived**, not
    even in a file that has none.  A CONECT is somebody's statement of
    what is joined, where a CIF's ``_geom_bond`` is nearly always a
    refinement's table of distances -- which is why one is read and the
    other is not.

    A file with no cell is a molecule's, and is put in a box and said
    to be.  Each alternate location is an atom group, as a SHELX PART
    is.  Chains, residues and every other record are dropped; an
    atom's name and residue number are its label.
    """
    import gemmi

    from xtal.core import atom_groups
    from xtal.core.structure import Site, Structure
    from xtal.io.xyz import PAD, padded_box

    path = Path(path)
    try:
        st = gemmi.read_pdb(str(path))
    except (RuntimeError, ValueError) as exc:
        raise ValueError(f"{path.name} is not a PDB this can read: "
                         f"{exc}") from exc
    atoms = _atoms_of(st)
    if not atoms:
        # gemmi reads any text at all as a PDB of nothing.
        raise ValueError(f"{path.name} has no atoms in it: no ATOM or "
                         f"HETATM line was found")

    warnings = []
    cart = np.array([a.pos.tolist() for _, _, a in atoms])
    if _has_cell(st.cell):
        lattice, frac = _in_cell(st.cell, cart)
        group = _space_group(st, warnings)
    else:
        lattice, moved = padded_box(cart)
        frac = lattice.to_frac(moved)
        group = None
        warnings.append(f"no cell in this file: the atoms are in a box "
                        f"with {PAD:g} A of vacuum")
    if len(st) > 1:
        warnings.append(f"only the first of {len(st)} models was read")

    sites = []
    for (_, _, atom), label, at in zip(
            atoms, _labels(atoms), frac, strict=True):
        sites.append(Site(
            element=atom.element.name, frac=at, label=label,
            # A blank column is read as 0, and so is one a program
            # that has no occupancies filled with zeros.
            occupancy=float(atom.occ) or 1.0,
            u_iso=(float(atom.b_iso) / (8.0 * np.pi ** 2)
                   if atom.b_iso > 0 else None)))
    structure = Structure(lattice=lattice, sites=sites)
    if group is not None:
        structure.space_group = group
    structure.ensure_labels()
    renamed = structure.ensure_unique_labels()
    if renamed:
        warnings.append(
            f"renamed {renamed} duplicate label"
            f"{'s' if renamed != 1 else ''} so that bonds can name "
            f"their atoms")

    _state_bonds(structure, _conect(st, atoms, warnings))
    structure.meta.update({"title": path.stem, "source": str(path),
                           "format": "pdb"})
    groups = _altloc_groups(atoms)
    if groups:
        structure.meta[atom_groups.META_KEY] = groups
    if warnings:
        structure.meta["warnings"] = warnings
    return structure


def _atoms_of(st) -> list:
    """``(chain, residue, atom)`` for each atom of the first model."""
    if not len(st):
        return []
    return [(chain.name, residue, atom) for chain in st[0]
            for residue in chain for atom in residue]


def _has_cell(cell) -> bool:
    """Whether CRYST1 is a crystal's.  Not gemmi's ``is_crystal``,
    which calls a cell of zeros one."""
    return min(cell.a, cell.b, cell.c) > MIN_EDGE and cell.volume > 0


def _in_cell(cell, cart):
    """The lattice, and the atoms in it by the file's own ``SCALE``
    records where those differ from the standard frame."""
    import gemmi

    from xtal.core.lattice import Lattice

    lattice = Lattice.from_parameters(cell.a, cell.b, cell.c, cell.alpha,
                                      cell.beta, cell.gamma)
    frac = np.array([cell.fractionalize(gemmi.Position(*xyz)).tolist()
                     for xyz in cart])
    return lattice, frac


def _space_group(st, warnings):
    """CRYST1's space group, or ``None`` for P1.

    gemmi's lookup, because the PDB spells some its own way: ``H 3`` is
    R3 on hexagonal axes, and so is ``R 3`` when gamma is 120."""
    from xtal.core.spacegroup import SpaceGroup

    if not st.spacegroup_hm.strip():
        return None
    found = st.find_spacegroup()
    if found is None:
        warnings.append(f"no space group is called "
                        f"{st.spacegroup_hm!r}: read as P1, with only "
                        f"the atoms written in the file")
        return None
    return SpaceGroup.from_any(found)


def _labels(atoms) -> list[str]:
    """``CA_12`` for atom CA of residue 12, and ``""`` -- to be
    numbered as any unlabelled atom is -- where the name does not tell
    it from its neighbours: our own export calls every carbon ``C``."""
    from collections import Counter

    keys = [(chain, str(residue.seqid), atom.name, atom.altloc)
            for chain, residue, atom in atoms]
    times = Counter(keys)
    return [f"{atom.name}_{residue.seqid.num}" if times[key] == 1 else ""
            for key, (_, residue, atom) in zip(keys, atoms, strict=True)]


def _altloc_groups(atoms) -> list:
    """One named group a letter of alternate location, as
    ``atom_groups.META_KEY`` holds them."""
    found: dict[str, list[int]] = {}
    for k, (_, _, atom) in enumerate(atoms):
        if atom.has_altloc():
            found.setdefault(atom.altloc, []).append(k)
    return [(f"Altloc {letter}", None, sites)
            for letter, sites in sorted(found.items())]


def _conect(st, atoms, warnings) -> list[tuple[int, int]]:
    """The CONECT records as pairs of sites, each once.

    A serial two atoms share names neither: a program that runs out of
    columns writes ``*****`` for every atom past 99999.
    """
    index: dict[int, int] = {}
    shared = set()
    for k, (_, _, atom) in enumerate(atoms):
        if atom.serial in index:
            shared.add(atom.serial)
        index[atom.serial] = k
    pairs, lost = set(), set()
    for serial, partners in st.conect_map.items():
        for other in partners:
            pair = (min(serial, other), max(serial, other))
            if serial == other:
                continue
            if any(s in shared or s not in index for s in pair):
                lost.add(pair)
            else:
                pairs.add(tuple(sorted((index[serial], index[other]))))
    if shared:
        # Said of the atoms and not of the bonds: gemmi drops a CONECT
        # whose serial is not a number, so those cannot be counted.
        warnings.append("some atoms share a serial number (a program "
                        "that ran out of columns writes *****), so the "
                        "CONECT bonds to them cannot be read")
    if lost:
        warnings.append(
            f"{len(lost)} CONECT bond{'s' if len(lost) != 1 else ''} "
            f"left out: the serial number of an end is no atom's, or "
            f"more than one atom's")
    if not pairs and not lost and not shared:
        warnings.append("no CONECT records in this file, so it opens "
                        "with no bonds; Recalculate Bonds finds them "
                        "by distance")
    return sorted(pairs)


def _state_bonds(structure, pairs) -> None:
    """The file's bonds as the stored graph, empty when it has none.

    CONECT joins two atoms of the asymmetric unit and does not say
    which copy of the second: it is the nearest, since a program that
    folds its atoms into the cell writes the ends of a bond on opposite
    faces.  Each bond is then carried through every operation, as
    :func:`xtal.core.bonding.map_explicit_bond` carries a drawn one,
    but all of them at once: a lookup a bond is seconds on a large
    file.

    A bond to a marker is stored as a drawn one instead, since the
    stored graph never holds an ``X``.
    """
    from xtal.core import elements, p1
    from xtal.core.bonding import BondRules, find_atoms
    from xtal.core.structure import Bond, CellBond

    cell = p1.expand(structure)
    rules = BondRules.from_dict(structure.bond_rules)
    found: dict[tuple, CellBond] = {}
    if pairs:
        ends = np.array(pairs, dtype=int)
        at = np.array([site.frac for site in structure.sites])
        near, far = at[ends[:, 0]], at[ends[:, 1]]
        images = _nearest(far - near, structure.lattice.matrix)
        drawn = np.array([any(elements.is_dummy(structure.sites[k].element)
                              for k in pair) for pair in pairs])
        for k in np.flatnonzero(drawn):
            structure.add_bond(Bond(*pairs[k],
                                    tuple(int(v) for v in images[k])))
        near, far = near[~drawn], (far + images)[~drawn]
        for rotation, translation in zip(
                *structure.space_group.stacked, strict=True):
            here = near @ rotation.T + translation
            there = far @ rotation.T + translation
            a = find_atoms(cell, here, structure.lattice)
            b = find_atoms(cell, there, structure.lattice)
            image = np.round((there - cell.frac[b])
                             - (here - cell.frac[a])).astype(int)
            length = np.linalg.norm(
                (cell.frac[b] + image - cell.frac[a])
                @ structure.lattice.matrix, axis=1)
            for i, j, n, d in zip(a, b, image, length, strict=True):
                key = CellBond(int(i), int(j), tuple(int(v) for v in n),
                               float(d)).key()
                found[key] = CellBond(*key, float(d))
    structure.set_perceived(
        [found[key] for key in sorted(found)], rules.signature(), cell)


def _nearest(steps, matrix) -> np.ndarray:
    """The lattice translation that makes each fractional step the
    shortest it can be."""
    around = np.array([(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1)
                       for c in (-1, 0, 1)], dtype=float)
    first = -np.round(steps)
    tried = (steps + first)[:, None, :] + around[None]
    # Of two as near, the one that moves least: a bond half a cell
    # long would otherwise be whichever rounding chose.
    size = np.linalg.norm(tried @ matrix, axis=2) \
        + 1e-6 * np.abs(around + first[:, None, :]).sum(axis=2)
    return (first + around[np.argmin(size, axis=1)]).astype(int)


# ======================================================================
#  WRITING
# ======================================================================

def pdb_text(cut) -> str:
    """The PDB, as text."""
    if cut.n_atoms > MAX_ATOMS:
        raise ValueError(
            f"{cut.n_atoms} atoms is more than a PDB can number "
            f"({MAX_ATOMS})")
    lines = []
    for serial, (symbol, (x, y, z)) in enumerate(
            zip(cut.elements, cut.cart, strict=True), start=1):
        lines.append(_hetatm(serial, symbol, x, y, z))
    partners: dict[int, list[int]] = {}
    for i, j, _order in cut.bonds:
        partners.setdefault(i + 1, []).append(j + 1)
        partners.setdefault(j + 1, []).append(i + 1)
    for serial in sorted(partners):
        bonded = sorted(partners[serial])
        for start in range(0, len(bonded), PARTNERS_PER_LINE):
            chunk = bonded[start:start + PARTNERS_PER_LINE]
            lines.append(f"CONECT{serial:5d}"
                         + "".join(f"{p:5d}" for p in chunk))
    lines.append("END")
    return "\n".join(lines) + "\n"


def periodic_pdb_text(structure) -> str:
    """The P1 cell as a PDB with its CRYST1 and its bonds."""
    from xtal.core import bonding, elements, p1
    from xtal.io.lammps import lammps_box

    cell = p1.expand(structure)
    kept = [k for k in range(cell.n_atoms)
            if not elements.is_dummy(cell.elements[k])]
    if not kept:
        raise ValueError("a PDB needs at least one atom that is not a "
                         "marker")
    if len(kept) > MAX_ATOMS:
        raise ValueError(
            f"{len(kept)} atoms is more than a PDB can number "
            f"({MAX_ATOMS})")
    serial = {k: n + 1 for n, k in enumerate(kept)}
    box, rotation = lammps_box(structure.lattice.matrix)
    frac = cell.frac[kept]
    wrap = np.floor(frac).astype(int)
    cart = structure.lattice.to_cart(frac - wrap) @ rotation
    a, b, c, alpha, beta, gamma = structure.lattice.parameters
    lines = [f"CRYST1{a:9.3f}{b:9.3f}{c:9.3f}{alpha:7.2f}{beta:7.2f}"
             f"{gamma:7.2f} P 1           1"]
    for n, k in enumerate(kept):
        lines.append(_hetatm(n + 1, cell.elements[k], *cart[n]))
    shift = dict(zip(kept, wrap, strict=True))
    partners: dict[int, list[int]] = {}
    for bond in bonding.graph(structure).bonds:
        if bond.i not in serial or bond.j not in serial:
            continue
        image = np.asarray(bond.image) + shift[bond.j] - shift[bond.i]
        if np.any(image):
            continue                    # through a face: see above
        i, j = serial[bond.i], serial[bond.j]
        partners.setdefault(i, []).append(j)
        partners.setdefault(j, []).append(i)
    for i in sorted(partners):
        bonded = sorted(partners[i])
        for start in range(0, len(bonded), PARTNERS_PER_LINE):
            chunk = bonded[start:start + PARTNERS_PER_LINE]
            lines.append(f"CONECT{i:5d}"
                         + "".join(f"{p:5d}" for p in chunk))
    lines.append("END")
    return "\n".join(lines) + "\n"


def write_periodic_pdb(structure, path) -> Path:
    path = Path(path)
    atomic.write_text(path, periodic_pdb_text(structure),
                      encoding="utf-8")
    return path


def write_pdb(cut, path) -> Path:
    path = Path(path)
    atomic.write_text(path, pdb_text(cut), encoding="utf-8")
    return path


def _hetatm(serial: int, symbol: str, x: float, y: float,
            z: float) -> str:
    """One atom, in the columns the standard fixes.

    The name is the element right-justified into columns 13-14, which
    is how the standard tells calcium (``CA``) from an alpha carbon
    (`` CA``) -- and it is the only thing Atomic Blender reads the
    element from when it is not in its table under the element
    columns.
    """
    element = symbol.upper()
    name = f"{element:>2s}  "
    return (f"HETATM{serial:5d} {name:4s} UNL A   1    "
            f"{x:8.3f}{y:8.3f}{z:8.3f}{1.0:6.2f}{0.0:6.2f}"
            f"          {element:>2s}")
