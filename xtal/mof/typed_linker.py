"""
xtal.mof.typed_linker
=====================
A linker typed as a molecule, made into a building block by how it
meets a metal.

:mod:`xtal.mof.candidates` fills nets with blocks, and a block needs
its connection points.  Where they go depends on the donor, because
the two blocks of a joint have to agree on which of them owns it:

* **the donor is the node's** for a :data:`CARBOXYLATE`, a
  :data:`PYRAZOLATE` and a :data:`TETRAZOLATE`.  The catalogue draws
  Zn4O(CO2)6 with its carboxylates and Ni8 with its twelve pyrazolate
  rings, so the linker keeps what they hung off and nothing more;
* **the donor is the linker's** for a :data:`PYRIDYL` (and the other
  neutral nitrogens: an N-substituted imidazole's, DABCO's) and an
  :data:`IMIDAZOLATE`.  Each nitrogen meets one metal, so the linker is
  whole with a point on the lone pair, and the node is that one metal
  with its shape held (:mod:`xtal.mof.metal_nodes`);
* **the ring is shared** for a fused :data:`TRIAZOLATE`, BTDD's:
  MFU-4l's Kuratowski node holds the three nitrogens and the two
  carbons they are fused through, and one point of the linker stands
  for the two carbons next to those.

A linker whose donors are of two kinds (isonicotinic acid) is refused,
since its ends need two different nodes; so is one with a single
donor, which bridges nothing.  Two carboxylates or more are read as a
carboxylate linker whatever else is on it, as UiO-67's bipyridine is.

Needs RDKit for everything but :func:`slot_shape`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from xtal.mof import precedent

CARBOXYLATE = "carboxylate"
PYRIDYL = "pyridyl"
IMIDAZOLATE = "imidazolate"
PYRAZOLATE = "pyrazolate"
TETRAZOLATE = "tetrazolate"
TRIAZOLATE = "triazolate"

#: The donors that meet a metal one nitrogen at a time, so the node is
#: the metal alone and the linker is whole.
ONE_METAL = frozenset({PYRIDYL, IMIDAZOLATE})

#: What a point of such a linker is, in the words of PORMAKE2's own
#: block files, and the charge it brings the metal.  Written after the
#: bonds, it is what makes the block's ends ``donor`` ones
#: (:attr:`xtal.mof.catalog.BuildingBlock.ends`).  A neutral nitrogen
#: says which it is, because a pyridine's bond to its metal is sized
#: from crystals of pyridines (:data:`xtal.mof.metal_nodes.PYRIDYL_N`)
#: and an amine's or an imidazole's is not.
_STATED = {PYRIDYL: ("pyridine_N", 0.0), IMIDAZOLATE: ("azolate", -0.5)}

#: The other neutral nitrogens, named as no v2 file names them so that
#: PORMAKE2 sizes them as it did before: its table's ``chain_N`` is
#: 0.05 A shorter than what a DABCO was built with.
_NEUTRAL_ROLES = ("pyridine_N", "imidazole_N", "amine_N")

#: Each kind in the report's sentence about the block.
WHOSE = {
    CARBOXYLATE: "its carboxylates the nodes'",
    PYRAZOLATE: "its pyrazolate rings the nodes'",
    TETRAZOLATE: "its tetrazolate rings the nodes'",
    TRIAZOLATE: "its triazolate rings the nodes'",
    PYRIDYL: "whole, a point on each nitrogen that binds",
    IMIDAZOLATE: "whole, a point on each nitrogen that binds",
}


class LinkerError(ValueError):
    """The linker cannot be made into a block for this catalogue."""


@dataclass(frozen=True)
class LinkerBlock:
    """A typed linker, ready to go in a slot."""

    smiles: str             # the linker as typed, uncharged
    starred: str            # what the block is, its points as ``*``
    topicity: int
    name: str               # the block's file name, without .xyz
    donor: str = CARBOXYLATE
    #: What each point is in a v2 file's words; ``""`` where the block
    #: states nothing (a carboxylate's points are the node's).
    role: str = ""

    @property
    def is_edge(self) -> bool:
        return self.topicity == 2

    @property
    def is_nothing(self) -> bool:
        """Whether nothing is left between the nodes: 4,4'-bipyrazole
        is its two rings, both the nodes', which join directly."""
        return self.starred == "**"

    @property
    def edge(self) -> str:
        """The block an edge slot takes, ``""`` for none."""
        return self.name if self.is_edge and not self.is_nothing else ""


# ======================================================================
#  THE DONORS OF A MOLECULE
# ======================================================================

#: A carboxylic acid or carboxylate and the carbon it hangs off.
_CARBOXYL = "[#6]-[CX3](=[OX1])-[OX2H1,OX1-]"

#: A neutral nitrogen with its lone pair free.  A pyridine's has a CH
#: on both sides, as :mod:`xtal.mof.donors` asks: a triazine's, between
#: two arms, and 2,2'-bipyridine's, which chelate, are not points, nor
#: are pyridazine's two, which point the same way.  Then N3 of an
#: imidazole substituted on N1, and a cage amine's.
_NEUTRAL = (
    "[nX2;H0;r6;$(n(:[cH]):[cH])]",
    "[nX2;H0;r5;$(n1cn(-[#6])cc1)]",
    "[NX3;H0;x3;$(N(-[CH2])(-[CH2])-[CH2])]",
)


@dataclass(frozen=True)
class _Donor:
    """One donor: its kind, the atom a point stands at or on, and the
    atoms that are the node's and go."""

    kind: str
    at: tuple[int, ...]
    gone: tuple[int, ...] = ()
    role: str = ""


def _donors(molecule) -> list[_Donor]:
    """Every donor of an uncharged molecule, in atom order."""
    from rdkit import Chem

    def matches(smarts):
        return molecule.GetSubstructMatches(Chem.MolFromSmarts(smarts))

    found = [_Donor(CARBOXYLATE, (carbon,), (oxo, hydroxyl))
             for _, carbon, oxo, hydroxyl in matches(_CARBOXYL)]
    for ring in molecule.GetRingInfo().AtomRings():
        if precedent.is_azole(molecule, ring):
            found.append(_azolate(molecule, ring))
    for smarts, role in zip(_NEUTRAL, _NEUTRAL_ROLES, strict=True):
        found += [_Donor(PYRIDYL, (n,), role=role)
                  for (n,) in matches(smarts)]
    return sorted(found, key=lambda d: d.at)


def _azolate(molecule, ring) -> _Donor:
    """What an azole ring with a proton to lose binds as, by where its
    nitrogens are and where the linker hangs off it.

    The kind is ``""`` for a ring no block here is drawn for: a
    1,2,4-triazolate, a 1,2,3-triazolate not fused to its linker, a
    pyrazolate with anything beside its nitrogens -- the catalogue's
    clusters have hydrogens there, and a methyl dropped in silence
    would be another linker.
    """
    symbols = [molecule.GetAtomWithIdx(i).GetSymbol() for i in ring]
    # Round from wherever makes the nitrogens come first.
    turned = max(("".join(symbols[(k + s * j) % 5] for j in range(5)),
                  tuple(ring[(k + s * j) % 5] for j in range(5)))
                 for k in range(5) for s in (1, -1))
    pattern, atoms = turned
    degree = [molecule.GetAtomWithIdx(i).GetDegree() for i in atoms]
    if pattern == "NCNCC":                  # 1,3: each on its own metal
        return _Donor(IMIDAZOLATE, tuple(sorted((atoms[0], atoms[2]))))
    if pattern == "NNNNC" and degree[4] == 3:
        return _Donor(TETRAZOLATE, (atoms[4],), atoms[:4])
    if pattern == "NNCCC" and degree[2:] == [2, 3, 2]:
        return _Donor(PYRAZOLATE, (atoms[3],),
                      tuple(a for a in atoms if a != atoms[3]))
    if pattern == "NNNCC" and degree[3:] == [3, 3]:
        beside = tuple(
            n.GetIdx() for c in atoms[3:]
            for n in molecule.GetAtomWithIdx(c).GetNeighbors()
            if n.GetIdx() not in atoms)
        info = molecule.GetRingInfo()
        if info.NumBondRings(molecule.GetBondBetweenAtoms(
                atoms[3], atoms[4]).GetIdx()) == 2:
            return _Donor(TRIAZOLATE, beside, atoms)
    return _Donor("", atoms)


def _read(smiles: str):
    """The molecule, its kind and the donors of that kind; or a
    :class:`LinkerError` saying why there is no block to make."""
    from rdkit import Chem

    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None:
        raise LinkerError(f"{smiles!r} is not a molecule")
    found = _donors(molecule)
    carboxylates = [d for d in found if d.kind == CARBOXYLATE]
    if len(carboxylates) >= 2:
        return molecule, CARBOXYLATE, carboxylates
    kinds = sorted({d.kind for d in found})
    if not found:
        raise LinkerError(
            f"{smiles} has no donor this can build with: a "
            f"carboxylate, a pyridyl or other free ring nitrogen, an "
            f"imidazolate, a pyrazolate, a tetrazolate or a fused "
            f"triazolate")
    if "" in kinds:
        raise LinkerError(
            f"{smiles} has an azole no block here is drawn for: a "
            f"pyrazole is built with hydrogens beside its nitrogens "
            f"and the linker opposite them, a 1,2,3-triazole fused to "
            f"its linker, and a 1,2,4-triazole not at all")
    if len(kinds) > 1:
        raise LinkerError(
            f"{smiles} binds through a {' and a '.join(kinds)}, whose "
            f"two ends need two different nodes; only a linker with "
            f"one kind of donor is built for now")
    kind = kinds[0]
    if sum(len(d.at) if kind == IMIDAZOLATE else 1 for d in found) < 2:
        raise LinkerError(
            f"{smiles} has a single {kind}, which caps a node and "
            f"joins nothing")
    return molecule, kind, found


def linker_block(text: str) -> LinkerBlock:
    """A linker by name or SMILES, as a block to be written."""
    smiles, _ = precedent.linker_key(text)
    molecule, kind, donors = _read(smiles)
    if kind == TRIAZOLATE:
        # Two atoms to a point, which no SMILES star can say; the
        # block is cut from the whole molecule's coordinates.
        star, topicity = smiles, len(donors)
    elif kind in ONE_METAL:
        star, topicity = _pointed(molecule, donors)
    else:
        star, topicity = _cut(molecule, donors)
    # What the file states is in its name, because a block that exists
    # is kept: one written before its ends were stated would go on
    # being read as carbon-ended, and refused by every lone metal.
    role = _role(kind, donors)
    said = f"{smiles} {role}" if role else smiles
    digest = hashlib.sha1(said.encode("utf-8")).hexdigest()[:8]
    return LinkerBlock(smiles, star, topicity, f"SYN-{digest}", kind,
                       role)


def _role(kind: str, donors) -> str:
    """What the block's file says its points are: one word for all of
    them, ``n_donor`` where its neutral nitrogens are of two kinds."""
    if kind not in ONE_METAL:
        return ""
    if kind == IMIDAZOLATE:
        return _STATED[kind][0]
    roles = sorted({d.role for d in donors})
    return roles[0] if len(roles) == 1 else "n_donor"


def _cut(molecule, donors) -> tuple[str, int]:
    """The linker with each donor that is the node's swapped for
    ``*``: ``OC(=O)c1ccc(cc1)C(=O)O`` is ``*c1ccc(*)cc1``, 2."""
    from rdkit import Chem

    # The donor's attaching carbon *becomes* the point rather than a
    # new atom standing in for a deleted one: a double bond's E or Z
    # is stored against its neighbours, and deleting them took
    # fumarate's trans with it -- *C=C*, which embeds as maleate as
    # readily.
    editable = Chem.RWMol(molecule)
    for donor in donors:
        atom = editable.GetAtomWithIdx(donor.at[0])
        atom.SetAtomicNum(0)
        atom.SetFormalCharge(0)
        atom.SetNoImplicit(True)
        atom.SetNumExplicitHs(0)
        atom.SetIsAromatic(False)
    for index in sorted({a for d in donors for a in d.gone},
                        reverse=True):
        editable.RemoveAtom(index)
    result = editable.GetMol()
    Chem.SanitizeMol(result)
    return Chem.MolToSmiles(result), len(donors)


def _pointed(molecule, donors) -> tuple[str, int]:
    """The whole linker with a ``*`` on each binding nitrogen's lone
    pair: pyrazine is ``*[n+]1cc[n+](*)cc1``, 2.  The charges are how
    a SMILES spells a fourth bond, and no block has charges."""
    from rdkit import Chem

    editable = Chem.RWMol(molecule)
    nitrogens = [n for d in donors for n in d.at]
    for n in nitrogens:
        atom = editable.GetAtomWithIdx(n)
        if atom.GetTotalNumHs():
            atom.SetNumExplicitHs(0)
        else:
            atom.SetFormalCharge(1)
        atom.SetNoImplicit(True)
        point = editable.AddAtom(Chem.Atom(0))
        editable.AddBond(n, point, Chem.BondType.SINGLE)
    result = editable.GetMol()
    Chem.SanitizeMol(result)
    return Chem.MolToSmiles(result), len(nitrogens)


def write_linker(linker: LinkerBlock, folder) -> Path | None:
    """Embed the linker arms-out and write it as ``<name>.xyz``;
    ``None`` when there is nothing between the nodes to write.

    The same embedding the isoreticular series uses
    (:func:`xtal.mof.linkers.embed_extended`), so a typed BDC is the
    shape a drawn one is.  Needs RDKit.
    """
    from xtal.io.atomic import write_text
    from xtal.mof.block import block_string
    from xtal.mof.linkers import embed_extended

    if linker.is_nothing:
        return None
    path = Path(folder) / f"{linker.name}.xyz"
    if not path.is_file():
        if linker.donor == TRIAZOLATE:
            text = _without_triazolates(linker.smiles).text()
        else:
            molecule = embed_extended(linker.starred, name=linker.name)
            text = block_string(molecule.to_structure())
            if linker.donor in ONE_METAL:
                text = _stating(text, linker)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text(path, text)
    return path


def _stating(text: str, linker: LinkerBlock) -> str:
    """A block's text with what its points are, as a v2 file says it:
    one role, oxidation state and donor count each, then the charge."""
    state = _STATED[linker.donor][1]
    role = linker.role or _STATED[linker.donor][0]
    n = linker.topicity
    return text.rstrip("\n") + "\n" + "\n".join((
        f"# x_roles = {','.join([role] * n)}",
        f"# x_oxidation_states = {','.join([f'{state:g}'] * n)}",
        f"# x_donor_counts = {','.join(['1'] * n)}",
        f"# charge = {state * n:g}")) + "\n"


def _without_triazolates(smiles: str):
    """The linker's atoms with each fused triazolate ring taken off and
    one point left for the two atoms it was fused beside, as
    ``MFU4l_BTDD`` in our own library is drawn."""
    from rdkit import Chem

    from xtal.build.molecule import from_smiles
    from xtal.mof.block import CONNECTION_DISTANCE
    from xtal.mof.donors import whole
    from xtal.mof.trimer import Block

    read = whole(from_smiles(smiles))
    donors = [d for d in _donors(Chem.MolFromSmiles(smiles))
              if d.kind == TRIAZOLATE]
    near = {i: set(read.neighbours(i)) for i in range(len(read.symbols))}
    gone = {a for d in donors for a in d.gone}
    gone |= {h for a in gone for h in near[a] if read.symbols[h] == "H"}
    keep = [i for i in range(len(read.symbols)) if i not in gone]
    new = {a: k for k, a in enumerate(keep)}
    symbols = [read.symbols[i] for i in keep]
    positions = [read.positions[i] for i in keep]
    bonds = [(new[i], new[j], letter) for i, j, letter in read.bonds
             if i in new and j in new]
    points = []
    for donor in donors:
        middle = read.positions[list(donor.at)].mean(axis=0)
        out = read.positions[list(donor.gone)].mean(axis=0) - middle
        points.append(len(symbols))
        symbols.append("X")
        positions.append(middle + CONNECTION_DISTANCE * out
                         / np.linalg.norm(out))
        bonds += [(new[a], points[-1], "S") for a in donor.at]
    return Block(symbols, np.array(positions), bonds, points)


# ======================================================================
#  ONE METAL AS A NODE
# ======================================================================

#: How far a slot's angles may be from a shape's, in degrees, root
#: mean square.  A net is drawn at its highest symmetry and not as any
#: framework holds it: sod's corners are 14 out of a tetrahedron, and
#: zni's, zinc imidazolate's own, 25.  acs's trigonal prism is 30 from
#: an octahedron, which put there has three bonds pointing between the
#: linkers.
SHAPE_SLACK = 28.0


def slot_shape(topology, key: int) -> str | None:
    """The coordination shape nearest a node slot's own, or ``None``
    when none has that many bonds or is within :data:`SHAPE_SLACK`.

    By the angles between its edges as the net is drawn, so ``sql``'s
    metal is square planar and ``dia``'s a tetrahedron whichever the
    element prefers: the net was voted for, and the shape is what
    makes it.
    """
    from xtal.build.coordination import SHAPES, shapes_for

    n = topology.coordinations[key]
    shapes = shapes_for(n)
    if not shapes:
        return None
    net, frac = topology.placement()
    frac = np.asarray(frac, dtype=float)
    matrix = np.asarray(topology.lattice().matrix, dtype=float)
    vertex = list(net.orbits).index(key)
    out = []
    for edge in net.edges:
        step = frac[edge.j] + np.asarray(edge.image) - frac[edge.i]
        if edge.i == vertex:
            out.append(step @ matrix)
        if edge.j == vertex:
            out.append(-step @ matrix)
    asked = _angles(np.array(out))
    away = {s: float(np.sqrt(((_angles(SHAPES[s][1]) - asked) ** 2)
                             .mean())) for s in shapes}
    best = min(shapes, key=away.get)
    return best if away[best] <= np.radians(SHAPE_SLACK) else None


def metal_node(metal: str, shape: str | None) -> str | None:
    """The catalogue's name for one ``metal`` held to ``shape``,
    ``Zn_T4``, or ``None`` where it lists no such node."""
    from xtal.mof.metal_nodes import CODES, named

    for code, known in CODES.items():
        if known == shape:
            block = named(f"{metal}_{code}")
            return block.name if block is not None else None
    return None


def _angles(vectors) -> np.ndarray:
    """Every angle between two of the vectors, sorted: the same for a
    shape however it is turned and its corners numbered."""
    unit = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
    i, j = np.triu_indices(len(unit), 1)
    return np.sort(np.arccos(np.clip((unit @ unit.T)[i, j], -1, 1)))
