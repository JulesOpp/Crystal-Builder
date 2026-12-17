"""
xtal.io.cif_reader
==================
Reading CIF files into a :class:`~xtal.core.structure.Structure`.

A CIF holds an asymmetric unit plus a space group, which is exactly our
data model, so the read is close to a straight copy.  The only genuine
decision is which symmetry statement to believe when a file carries
several, and files in the wild do:

1. a Hall symbol (unambiguous -- always wins),
2. a symmetry-operation loop (unambiguous about the *setting*),
3. an H-M symbol and/or an international number (ambiguous about
   origin choice and axes),
4. nothing at all (P1, with a warning).

We prefer the operation loop when it identifies a group and agrees in
size with the H-M symbol, and fall back to the symbol otherwise.  Any
disagreement is recorded in ``structure.meta["warnings"]`` so the GUI
can show it rather than the user finding out later.
"""

from __future__ import annotations

import re
from pathlib import Path

import gemmi
import numpy as np

from xtal.core.lattice import Lattice
from xtal.core.site import Site
from xtal.core.spacegroup import SpaceGroup
from xtal.core.structure import Bond, CellBond, Structure
from xtal.io import shelx
from xtal.io.text import has_bom, read_text


def read_cif(path) -> Structure:
    """Read the first data block of a CIF file.

    A file with more than one crystal in it -- how the CSD and most
    refinement programs ship a series -- says so in the first one's
    warnings, which the window shows on open.  Reading block one in
    silence answered a question about one crystal with no hint that
    the file held four.
    """
    blocks = read_cif_all(path)
    if not blocks:
        raise ValueError(f"no structure found in {path}")
    first = blocks[0]
    if len(blocks) > 1:
        first.meta.setdefault("warnings", []).append(
            f"{Path(path).name} holds {len(blocks)} structures; "
            f"the first ({first.meta.get('title') or 'block 1'}) "
            f"was opened")
    return first


#: Tags gemmi reads with ``as_int`` rather than ``as_string``, so that
#: a quoted value throws instead of being read.  A CIF may quote any
#: value it likes and plenty do: everything the RCSR's own generator
#: wrote carries ``_space_group_IT_number \'194\'``, and every one of
#: those files failed to open with ``not an integer: \'``.  The throw
#: is inside gemmi and happens before any of this module runs, so the
#: only place to fix it is before the block is handed over.
_INT_TAGS = (
    "_space_group_IT_number",
    "_symmetry_Int_Tables_number",
    "_cell_formula_units_Z",
)


def _unquote_ints(block):
    """Strip the quotes off the integer tags, in place.

    ``as_string`` is gemmi's own unquoting, so a value that was never
    quoted survives it unchanged and this is a no-op on a file that did
    not need it.
    """
    for tag in _INT_TAGS:
        value = block.find_value(tag)
        # ``?`` and ``.`` are CIF's own "unknown" and "not applicable",
        # which gemmi reads as no number.  Unquoting them gave an empty
        # string it then refused: ``_space_group_IT_number ?`` would not
        # open at all.
        if value is not None and value not in ("?", "."):
            unquoted = gemmi.cif.as_string(value)
            if unquoted != value:
                block.set_pair(tag, unquoted)
    return block


def _declares_sites(block) -> bool:
    """Whether this block says it holds atoms, however many it holds.

    A block with no site loop is metadata -- a journal reference, a
    publication table -- and is skipped.  A block with the loop and no
    rows in it is a crystal with no atoms yet, which is exactly what
    *File > New* writes into a workspace, and refusing to read one
    back meant the application could not open a file it had written
    itself.
    """
    return bool(block.find_loop("_atom_site_label"))


def read_cif_all(path) -> list[Structure]:
    """Read every data block that contains a structure."""
    path = Path(path)
    if has_bom(path):
        # gemmi reads bytes and takes the mark for the start of line
        # one; see xtal.io.text.
        doc = gemmi.cif.read_string(read_text(path))
    else:
        doc = gemmi.cif.read_file(str(path))
    out, refused = [], []
    for block in doc:
        small = gemmi.make_small_structure_from_block(
            _unquote_ints(block))
        if small.cell.volume <= 0:
            continue
        if not small.sites and not _declares_sites(block):
            continue                    # a metadata-only block
        try:
            out.append(_from_small_structure(small, block, path))
        except ValueError as exc:
            # One block of a series without a cell is that block
            # skipped and said, not the whole file refused.
            refused.append(str(exc))
    if not out:
        macro = _from_macromolecular(path)
        if macro is not None:
            out.append(macro)
    if refused:
        if not out:
            raise ValueError(refused[0])
        out[0].meta.setdefault("warnings", []).extend(
            f"skipped: {reason}" for reason in refused)
    return out


def _from_macromolecular(path: Path) -> Structure | None:
    """An mmCIF/PDBx file, read as a crystal.

    The small-molecule and macromolecular halves of a CIF are two
    different vocabularies -- ``_atom_site_fract_x`` against
    ``_atom_site.Cartn_x`` -- and gemmi, which this reader already
    depends on, speaks both.  Only the second is tried, and only when
    the first found nothing, so an ordinary CIF never reaches it.

    What is kept is what this application is about: the cell, the
    space group and the atoms.  The chain, residue and entity
    hierarchy is not represented here and is dropped; the atom's name
    within its residue becomes the site label, which is what makes a
    metal site findable afterwards.
    """
    try:
        st = gemmi.read_structure(str(path), merge_chain_parts=False)
    except Exception:                       # not a coordinate file
        return None
    if st.cell.volume <= 0 or not len(st):
        return None
    sites = []
    for model in st:
        for chain in model:
            for residue in chain:
                for atom in residue:
                    frac = st.cell.fractionalize(atom.pos)
                    sites.append(Site(
                        element=atom.element.name,
                        frac=[frac.x, frac.y, frac.z],
                        occupancy=float(atom.occ) or 1.0,
                        label=f"{atom.name}_{residue.seqid.num}",
                        u_iso=(float(atom.b_iso) / (8.0 * np.pi ** 2)
                               if atom.b_iso else None)))
        break                               # the first model only
    if not sites:
        return None
    lattice = Lattice.from_parameters(
        st.cell.a, st.cell.b, st.cell.c,
        st.cell.alpha, st.cell.beta, st.cell.gamma)
    structure = Structure(lattice=lattice, sites=sites)
    if st.spacegroup_hm:
        try:
            structure.space_group = SpaceGroup.from_any(st.spacegroup_hm)
        except Exception:                   # a setting we cannot name
            pass
    structure.meta.update({"title": st.name or path.stem,
                           "source": str(path), "format": "mmcif"})
    structure.ensure_labels()
    return structure


def read_cif_string(text: str, name: str = "<string>") -> Structure:
    """Read a CIF held in memory -- used by paste and by tests."""
    doc = gemmi.cif.read_string(text)
    for block in doc:
        small = gemmi.make_small_structure_from_block(
            _unquote_ints(block))
        if small.sites and small.cell.volume > 0:
            return _from_small_structure(small, block, Path(name))
    raise ValueError("no structure found in the CIF text")


#: The six numbers a crystal cannot be read without.
CELL_TAGS = ("_cell_length_a", "_cell_length_b", "_cell_length_c",
             "_cell_angle_alpha", "_cell_angle_beta", "_cell_angle_gamma")


def _check_cell(block) -> None:
    """Refuse a block whose cell is not all there, naming what is not.

    gemmi fills a missing length with 1 A and a missing angle with 90,
    so a file that lost ``_cell_length_a`` opened as a cube of 1 A with
    every atom piled on every other and nothing said.
    """
    for tag in CELL_TAGS:
        value = (block.find_value(tag)
                 or block.find_value(tag.replace("_cell_", "_cell.")))
        if value is None or not np.isfinite(gemmi.cif.as_number(value)):
            told = "has no" if value is None or value in ("?", ".") \
                else f"has an unreadable ({value})"
            raise ValueError(
                f"data_{block.name} {told} {tag}, so it has no unit "
                f"cell to put its atoms in")


def _from_small_structure(small, block, path: Path) -> Structure:
    warnings: list[str] = []
    _check_cell(block)
    lattice = Lattice.from_parameters(*small.cell.parameters)
    group = _resolve_space_group(small, block, warnings)

    sites = []
    for s in small.sites:
        symbol = s.element.name
        if not symbol or symbol == "X":
            symbol = s.type_symbol or s.label
        site = Site(
            element=symbol,
            frac=[s.fract.x, s.fract.y, s.fract.z],
            occupancy=s.occ if s.occ > 0 else 1.0,
            label=s.label,
            u_iso=s.u_iso if s.u_iso else None,
            u_aniso=_aniso(s),
            charge=float(s.charge) if s.charge else None,
        )
        if s.disorder_group:
            site.props["disorder_group"] = s.disorder_group
        sites.append(site)
    _read_partial_charges(block, sites)

    structure = Structure(lattice=lattice, sites=sites,
                          space_group=group)
    structure.meta.update({
        "title": small.name or block.name,
        "source": str(path),
        "format": "cif",
    })
    for key, tag in (("chemical_formula", "_chemical_formula_sum"),
                     ("mineral", "_chemical_name_mineral"),
                     ("systematic_name",
                      "_chemical_name_systematic")):
        value = block.find_value(tag)
        if value:
            structure.meta[key] = gemmi.cif.as_string(value)
    # Read before the labels are made unique: a renamed ``C1_2`` is
    # not the ``C1`` the instruction file names.
    parts = shelx.site_parts(
        [s.label for s in small.sites],
        shelx.atom_parts(shelx.instruction_text(block)))
    if parts:
        structure.meta[shelx.PARTS_KEY] = parts
    if warnings:
        structure.meta["warnings"] = warnings
    structure.ensure_labels()
    renamed = structure.ensure_unique_labels()
    if renamed:
        structure.meta.setdefault("warnings", []).append(
            f"renamed {renamed} duplicate label"
            f"{'s' if renamed != 1 else ''} (a second Zr1 is Zr1_2) "
            f"so that bonds can name their atoms")
    read_bonds(block, structure)
    read_perception(block, structure)
    from xtal.io import exchange
    disagreement = exchange.check(block, structure)
    if disagreement:
        structure.meta.setdefault("warnings", []).append(
            f"{disagreement}; it was ignored, and the structure is "
            f"what the file's sites and symmetry say")
    return structure


#: The tag that says a ``_geom_bond`` loop is a bond graph rather than
#: a distance table.  See :func:`read_bonds`.
KIND_TAG = "_xtal_bond_kind"

_SYMMETRY_CODE = re.compile(r"^(\d+)_(\d)(\d)(\d)$")


def read_bonds(block, structure) -> None:
    """Take the bonds out of a ``_geom_bond`` loop this program wrote.

    **Only one this program wrote**, which is what ``_xtal_bond_kind``
    is doing here.  Plenty of published CIFs carry a ``_geom_bond``
    loop and it is nearly always a *distance table* from the
    refinement -- a selection of contacts somebody chose to tabulate,
    not the bonding of the crystal.  Reading one of those in as the
    bond graph would hand the user a structure bonded by whoever
    prepared the file, silently, on open, which is the one thing
    `Recalculate Bonds` exists to stay in charge of.

    Everything is taken by label and the row is dropped if anything in
    it does not read: a bond loop that has drifted out of step with
    the atom-site loop is a file to open without its bonds, not a file
    to refuse.
    """
    kinds = _column(block, KIND_TAG)
    if not kinds:
        return
    where = {site.label: i for i, site in enumerate(structure.sites)}
    n_ops = len(structure.space_group.operations)
    ones = _column(block, "_geom_bond_atom_site_label_1")
    twos = _column(block, "_geom_bond_atom_site_label_2")
    codes = _column(block, "_geom_bond_site_symmetry_2")
    images = _column(block, "_xtal_bond_image")
    orders = _column(block, "_xtal_bond_order")
    stated = _column(block, "_xtal_bond_stated")
    for n, kind in enumerate(kinds):
        i = where.get(_at(ones, n))
        j = where.get(_at(twos, n))
        if i is None or j is None:
            continue
        op, image = _symmetry_of(_at(codes, n))
        if not 0 <= op < n_ops:
            # `9_555` in P1 used to be read, and then refused by the
            # writer -- a document that opened, looked right and could
            # never be saved.  Refused here instead, one row of it.
            continue
        told = _image_of(_at(images, n))
        try:
            order = float(_at(orders, n) or 1.0)
        except ValueError:
            order = 1.0
        try:
            structure.bonds.append(Bond(
                i=i, j=j, image=told if told is not None else image,
                order=order, kind=kind or "explicit", op=op,
                stated=_at(stated, n).lower() in ("yes", "true", "1")))
        except ValueError:
            # A bond that cannot exist -- a site to itself in its own
            # image, an operation index below zero.  A hand-edited
            # file, and one row of it, not the file.
            continue


#: How far a stored bond's length may be from the one its atoms give
#: before the stored graph is taken to describe some other cell.
PERCEIVED_SLACK = 0.01


def read_perception(block, structure) -> None:
    """Take back a perceived bond graph this program wrote.

    See :func:`xtal.io.cif_writer._perception_loop`.  It is the
    answer perception gave, not a request to perceive, so it is
    stored exactly as a project file would store it and Recalculate
    Bonds is still what replaces it.

    The rows index P1 atoms, so the graph is taken only when the
    expansion here is the one it was written over -- the same count,
    and every bond the length it was written at.  A file edited by
    hand fails that and is opened the old way, perceived afresh,
    rather than bonded to atoms that are not the ones meant.
    """
    from xtal.core import p1
    from xtal.core.bonding import BondRules
    from xtal.io.cif_writer import PERCEIVED_COUNT, PERCEIVED_TAGS

    ones, twos, images, lengths = columns = [
        _column(block, tag) for tag in PERCEIVED_TAGS]
    count = block.find_value(PERCEIVED_COUNT)
    if not any(columns) and count is None:
        return
    if any(columns) and len({len(c) for c in columns}) != 1:
        # A table with a column missing is not the empty graph only
        # the count alone stands for; read as one, it unbonded every
        # atom.  It is ignored, and the cell perceived as before.
        return
    cell = p1.expand(structure)
    try:
        if int(gemmi.cif.as_string(count or "")) != cell.n_atoms:
            return
        matrix = structure.lattice.matrix
        bonds = []
        for n, one in enumerate(ones):
            i, j = int(one), int(_at(twos, n))
            image = _image_of(_at(images, n))
            length = float(_at(lengths, n))
            if image is None or not (0 <= i < cell.n_atoms
                                     and 0 <= j < cell.n_atoms):
                return
            actual = float(np.linalg.norm(
                (cell.frac[j] + image - cell.frac[i]) @ matrix))
            if abs(actual - length) > PERCEIVED_SLACK:
                return
            bonds.append(CellBond(i, j, image, actual))
    except (TypeError, ValueError):
        return
    rules = BondRules.from_dict(structure.bond_rules)
    structure.set_perceived(bonds, rules.signature(), cell)


def _read_partial_charges(block, sites) -> None:
    """``_atom_site_charge``, over the type symbol's oxidation state.

    Gemmi reads the charge off ``Ti4+`` and leaves this column alone;
    it is where RASPA's CIFs and our own writer put a computed charge.
    Positional, because labels may repeat until they are renamed.
    """
    column = _column(block, "_atom_site_charge")
    if len(column) != len(sites):
        return
    for site, text in zip(sites, column, strict=True):
        try:
            site.charge = float(text)
        except ValueError:
            continue                    # "?" or "." -- no value given


def _column(block, tag) -> list[str]:
    """One column of a loop, unquoted, or ``[]`` if it is not there."""
    return [gemmi.cif.as_string(v) for v in block.find_loop(tag)]


def _at(column, n: int) -> str:
    return column[n] if n < len(column) else ""


def _symmetry_of(code: str) -> tuple[int, tuple[int, int, int]]:
    """``n_pqr`` back into (operation, lattice translation).

    ``(0, (0, 0, 0))`` -- the identity, in the same cell -- for
    anything that is not that shape, which is what a bare ``.`` in
    that column means and is also the safe reading of a code from
    some other program's conventions.
    """
    match = _SYMMETRY_CODE.match(str(code).strip())
    if not match:
        return 0, (0, 0, 0)
    n, p, q, r = match.groups()
    return int(n) - 1, (int(p) - 5, int(q) - 5, int(r) - 5)


def _image_of(text: str) -> tuple[int, int, int] | None:
    """``1,0,-1`` back into a lattice translation, or ``None``.

    Written for every bond because ``n_pqr`` runs out at four cells,
    so this is the answer whenever there is one.
    """
    parts = str(text).split(",")
    if len(parts) != 3:
        return None
    try:
        return tuple(int(p) for p in parts)
    except ValueError:
        return None


def _aniso(site) -> tuple | None:
    """The ``_atom_site_aniso_U_*`` loop for one site, or None.

    A site with no entry in that loop comes back from gemmi as six
    zeros, and zero displacement is not a measurement -- it is the
    absence of one.  Drawing it as a point-sized ellipsoid would say
    the atom was refined to be perfectly still, so it is None here and
    the viewport falls back and says so.
    """
    u = site.aniso
    values = (u.u11, u.u22, u.u33, u.u12, u.u13, u.u23)
    if not any(abs(v) > 0.0 for v in values):
        return None
    return tuple(float(v) for v in values)


def _resolve_space_group(small, block, warnings) -> SpaceGroup:
    group = _choose_space_group(small, block, warnings)
    unmatched = _unmatched_operations(block)
    if unmatched:
        # Building the group from the file's own operations is owed
        # (1.0.x); until then the file says which group stood in.
        warnings[:] = [w for w in warnings
                       if not w.startswith("no symmetry information")]
        warnings.append(
            f"the file's {unmatched} symmetry operations match no "
            f"tabulated setting and were not used; "
            f"{group.short_name} was used instead")
    return group


def _choose_space_group(small, block, warnings) -> SpaceGroup:
    from_ops = _group_from_operations(block)
    hall = block.find_value("_space_group_name_Hall") or \
        block.find_value("_symmetry_space_group_name_Hall")
    text = gemmi.cif.as_string(hall) if hall else ""
    if text:
        try:
            return SpaceGroup.from_hall(text)
        except ValueError:
            # Some depositing software writes the spaces of a Hall
            # symbol as semicolons or commas ("-F 4;2;3").  Repairing
            # that is safe: if the cleaned symbol does not parse
            # either, we fall through to the H-M symbol as before.
            repaired = re.sub(r"\s+", " ",
                              re.sub(r"[;,]+", " ", text)).strip()
            if repaired != text:
                try:
                    group = SpaceGroup.from_hall(repaired)
                except ValueError:
                    pass
                else:
                    warnings.append(
                        f"the Hall symbol {text!r} is malformed; read "
                        f"as {repaired!r}")
                    return group
            warnings.append(f"unreadable Hall symbol {text!r}, ignored")

    from_name = None
    if small.spacegroup_hm:
        try:
            from_name = SpaceGroup.from_name(small.spacegroup_hm)
        except ValueError:
            warnings.append(
                f"unknown space-group symbol {small.spacegroup_hm!r}")
    if from_name is None and small.spacegroup_number:
        try:
            from_name = SpaceGroup.from_number(small.spacegroup_number)
        except ValueError:
            pass

    if from_ops is not None and from_name is not None:
        if from_ops.order == from_name.order:
            return from_ops             # same group, unambiguous setting
        warnings.append(
            f"the symmetry operation loop ({from_ops.order} operations, "
            f"{from_ops.short_name}) disagrees with the symbol "
            f"{from_name.short_name} ({from_name.order} operations); "
            f"using the symbol")
        return from_name
    if from_ops is not None:
        return from_ops
    if from_name is not None:
        return from_name

    warnings.append("no symmetry information in the file; assuming P1")
    return SpaceGroup.p1()


_OPERATION_TAGS = ("_space_group_symop_operation_xyz",
                   "_symmetry_equiv_pos_as_xyz")


def _operations(block) -> list[str]:
    """The file's own operations, from whichever loop it wrote."""
    for tag in _OPERATION_TAGS:
        triplets = [gemmi.cif.as_string(v) for v in block.find_loop(tag)]
        if triplets:
            return triplets
    return []


def _unmatched_operations(block) -> int:
    """How many operations the file lists, when they name no group
    (and so were not used); 0 when they did, or there are none."""
    triplets = _operations(block)
    if not triplets or _group_from_operations(block) is not None:
        return 0
    return len(triplets)


def _group_from_operations(block) -> SpaceGroup | None:
    triplets = _operations(block)
    if not triplets:
        return None
    try:
        ops = gemmi.GroupOps([gemmi.Op(t) for t in triplets])
        found = gemmi.find_spacegroup_by_ops(ops)
    except (RuntimeError, ValueError):
        return None
    if found is None:
        return None
    return SpaceGroup.from_hall(found.hall)
