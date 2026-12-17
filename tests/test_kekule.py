"""The stored graph's aromatic bonds as single and double ones, and
the formal charges that follow, decided once over the whole cell.

What is checked is what ChemDraft flagged on a drawing: a ring oxygen
written C=O, a link between two rings written double, an imidazolate
whose carbon went without a double for half its numberings, and a
cell whose metals were stripped while its ligands kept their -1.
"""

import itertools
from pathlib import Path

import numpy as np
import pytest

from xtal import Lattice, Structure
from xtal.core import bonding, kekule, p1
from xtal.core.bonding import BondGraph
from xtal.core.structure import CellBond
from xtal.ff.charges.eqeq import CHARGE_CENTRES
from xtal.io import cdxml
from xtal.io.cif_reader import read_cif

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "resources" / "samples"


def molecule(elements, single=(), aromatic=(), stated=None,
             common=None, occupancy=None, doubles=()):
    """``(cell, graph)`` for a graph with no periodic bonds; ``doubles``
    are bonds the user set double."""
    bonds = [CellBond(i, j, (0, 0, 0), 1.0) for i, j in single]
    bonds += [CellBond(i, j, (0, 0, 0), 1.0) for i, j in aromatic]
    bonds += [CellBond(i, j, (0, 0, 0), 1.0, order=2.0, stated=True)
              for i, j in doubles]
    orders = ([1.0] * len(single) + [1.5] * len(aromatic)
              + [2.0] * len(doubles))
    graph = BondGraph(len(elements), bonds)
    cell = kekule.of_cell(graph, orders, elements,
                          stated or [None] * len(elements),
                          {} if common is None else common,
                          occupancy=occupancy)
    return cell, graph


def doubles_of(cell, graph):
    return {frozenset((b.i, b.j)) for b, o in zip(graph.bonds,
                                                  cell.orders,
                                                  strict=True)
            if o == 2.0}


def ring(atoms):
    return [(atoms[k], atoms[(k + 1) % len(atoms)])
            for k in range(len(atoms))]


def five_ring(hetero="O", substituent=None):
    """A five-membered ring with ``hetero`` at position 1, hydrogens
    on every carbon, and ``substituent`` (an element) on the
    heteroatom."""
    elements = [hetero, "C", "C", "C", "C"] + ["H"] * 4
    single = [(1, 5), (2, 6), (3, 7), (4, 8)]
    if substituent:
        elements.append(substituent)
        single.append((0, 9))
    return molecule(elements, single, ring([0, 1, 2, 3, 4]))


@pytest.mark.parametrize("hetero, substituent",
                         [("O", None), ("S", None), ("N", "C"),
                          ("N", "H")])
def test_a_two_bond_o_or_s_or_a_three_bond_n_never_takes_a_double(
        hetero, substituent):
    """Furan, thiophene, N-methylpyrrole and pyrrole: the heteroatom's
    valence is full, so the four carbons carry the two doubles and the
    ring is neutral.  MFU-4l's 24 ring oxygens came out C=O."""
    cell, graph = five_ring(hetero, substituent)
    doubled = doubles_of(cell, graph)
    assert doubled == {frozenset((1, 2)), frozenset((3, 4))}
    assert not any(cell.charges)
    assert not cell.short[:5].any()


def test_a_bond_between_two_rings_is_single():
    """Biphenyl's link is aromatic in the stored graph, and was written
    double, leaving each ring a carbon short."""
    elements = ["C"] * 12 + ["H"] * 10
    first, second = list(range(6)), list(range(6, 12))
    hydrogens = [a for a in range(12) if a not in (0, 6)]
    single = [(a, 12 + k) for k, a in enumerate(hydrogens)]
    cell, graph = molecule(elements, single,
                           ring(first) + ring(second) + [(0, 6)])
    doubled = doubles_of(cell, graph)
    assert frozenset((0, 6)) not in doubled
    assert len(doubled) == 6
    assert not cell.short.any()


IMIDAZOLATE = ("N", "C", "N", "C", "C")     # N1 C2 N3 C4 C5, in order


def zinc_imidazolate(numbering):
    """One zinc on both nitrogens of two imidazolates, the first ring's
    atoms numbered by ``numbering``.  Neutral: Zn2+ and two -1."""
    elements = ["Zn"]
    first = [1 + numbering[k] for k in range(5)]
    by_index = {first[k]: IMIDAZOLATE[k] for k in range(5)}
    elements += [by_index[1 + k] for k in range(5)]
    second = list(range(6, 11))
    elements += list(IMIDAZOLATE)
    single = [(0, first[0]), (0, first[2]), (0, second[0]),
              (0, second[2])]
    for atoms in (first, second):
        for position in (1, 3, 4):
            elements.append("H")
            single.append((atoms[position], len(elements) - 1))
    cell, graph = molecule(elements, single, ring(first) + ring(second),
                           common={"Zn": 2})
    return cell, graph, first


@pytest.mark.parametrize("numbering",
                         list(itertools.permutations(range(5))))
def test_an_imidazolate_s_carbon_between_its_nitrogens_always_has_a_double(
        numbering):
    """ZIF-8's C2 went without a double, and neither nitrogen took the
    ring's -1, for about half the ways its atoms can be numbered.  The
    nitrogen left out is chosen first, then the rest matched."""
    cell, graph, first = zinc_imidazolate(numbering)
    n1, c2, n3, c4, c5 = first
    doubled = {a for pair in doubles_of(cell, graph) for a in pair}
    assert c2 in doubled and c4 in doubled and c5 in doubled
    assert sorted([cell.charges[n1], cell.charges[n3]],
                  key=lambda c: c or 0) == [-1, None]
    assert cell.charges[0] == 2 and cell.assumed == (("Zn", 2),)
    assert not cell.short.any()


def test_a_carboxylate_off_a_metal_is_one_double_and_one_minus():
    """Formate with a sodium beside it: the C-O pair alternates and the
    single-bonded oxygen carries -1 though no metal holds it."""
    cell, graph = molecule(["C", "O", "O", "H", "Na"], [(0, 3)],
                           [(0, 1), (0, 2)], common={"Na": 1})
    assert len(doubles_of(cell, graph)) == 1
    assert sorted(c or 0 for c in cell.charges[1:3]) == [-1, 0]
    assert cell.charges[4] == 1


def test_a_four_bond_nitrogen_is_plus_one():
    cell, _graph = molecule(["N", "H", "H", "H", "H", "Cl"],
                            [(0, 1), (0, 2), (0, 3), (0, 4)])
    assert cell.charges[0] == 1 and cell.charges[5] == -1


def test_a_bare_oxygen_on_one_metal_is_uncharged_and_on_two_is_oxide():
    """MIL-100's 792 terminal oxygens are waters whose hydrogens the
    file left out, and were written O2-."""
    cell, _graph = molecule(["Zn", "O", "Zn", "O"],
                            [(0, 1), (2, 1), (2, 3)],
                            stated=[1, None, 1, None])
    assert cell.charges[1] == -2 and cell.charges[3] is None
    lone, _graph = molecule(["Zn", "O"], [(0, 1)])
    assert lone.charges[1] is None


def test_a_cell_that_does_not_balance_writes_no_guessed_charge():
    """Common states and ligand charges are kept together or not at
    all: a carboxylate left -1 beside a stripped metal was HKUST-1's
    -96.  The file's own states stay."""
    cell, _graph = molecule(["Cu", "C", "O", "O", "H", "Cu"],
                            [(1, 4), (0, 2)], [(1, 2), (1, 3)],
                            common={"Cu": 2})
    assert cell.unbalanced == 3
    assert not any(cell.charges) and cell.assumed == ()
    stated, _graph = molecule(["Cu", "C", "O", "O", "H", "Cu"],
                              [(1, 4), (0, 2)], [(1, 2), (1, 3)],
                              stated=[2, None, None, None, None, 2])
    assert stated.charges[0] == 2 and stated.charges[5] == 2
    assert stated.charges[2] is None and stated.charges[3] is None


def _cell_of(path):
    structure = read_cif(path)
    graph = bonding.graph(structure)
    elements = tuple(p1.expand(structure).elements)
    stated, _partial = cdxml._charges(structure)
    return (kekule.of_cell(graph, bonding.orders(structure), elements,
                           stated, CHARGE_CENTRES), graph, elements)


@pytest.mark.parametrize("name", ["ZIF-8.cif", "MFU4l.cif", "HKUST1.cif",
                                  "UIO66.cif", "MOF-5.cif",
                                  "prepared/Co-BDP.cif",
                                  "prepared/UiO-67.cif"])
def test_a_framework_s_rings_and_charges_come_out_whole(name):
    """Every atom's valence made up with its charge, the cell neutral,
    and no ring oxygen, three-bond nitrogen or link between rings
    written double."""
    cell, graph, elements = _cell_of(SAMPLES / name)
    assert not cell.short.any()
    assert sum(c or 0 for c in cell.charges) == 0
    assert cell.unbalanced is None and cell.assumed
    full = {"B": 0, "O": 2, "S": 2, "Se": 2, "N": 3, "P": 3}
    for b, order in zip(graph.bonds, cell.orders, strict=True):
        if order == 2.0:
            assert not any(elements[x] in full
                           and cell.covalent[x] >= full[elements[x]]
                           for x in (b.i, b.j))


def test_an_azolate_nitrogen_on_co_bdp_carries_the_minus():
    """Co-BDP's pyrazolate-to-benzene link came out double, so its
    azolate had no N-."""
    cell, _graph, elements = _cell_of(SAMPLES / "prepared" / "Co-BDP.cif")
    nitrogen = [cell.charges[a] for a, s in enumerate(elements)
                if s == "N"]
    assert nitrogen.count(-1) * 2 == len(nitrogen)
    assert np.all(np.isin(cell.orders, (1.0, 2.0)))


def test_a_metal_whose_common_state_does_not_balance_takes_the_balance_s():
    """Iron(III) chloride came out at -1 with iron at its common +2,
    and lost every charge.  One metal unstated, a whole state it is
    found in: that one, said to be from the balance.  Two such metals,
    or a state between two (magnetite's 8/3), are refused as before."""
    ferric, _graph = molecule(["Fe", "Cl", "Cl", "Cl"],
                              [(0, 1), (0, 2), (0, 3)], common={"Fe": 2})
    assert ferric.charges == [3, -1, -1, -1]
    assert ferric.assumed == (("Fe", 3),)
    assert ferric.from_balance == ("Fe",) and ferric.unbalanced is None
    magnetite, _graph = molecule(["Fe"] * 3 + ["O"] * 4,
                                 [(f, o) for f in range(3)
                                  for o in range(3, 7)],
                                 common={"Fe": 2})
    assert magnetite.unbalanced == -2 and not any(magnetite.charges)
    two, _graph = molecule(["Fe", "Cu", "O", "O", "O"],
                           [(m, o) for m in (0, 1) for o in (2, 3, 4)],
                           common={"Fe": 2, "Cu": 2})
    assert two.unbalanced == -2 and two.from_balance == ()


def test_a_charge_the_file_states_is_written_on_any_element():
    """Only guesses are dropped from a cell that does not balance: an
    oxygen's stated -2 stays beside a copper whose state would have to
    be +4, and an ammonium's stated +1 with nothing to balance it."""
    oxide, _graph = molecule(["Cu", "O", "O"], [(0, 1), (0, 2)],
                             stated=[None, -2, -2], common={"Cu": 2})
    assert oxide.charges == [None, -2, -2]
    assert oxide.unbalanced == -2
    ammonium, _graph = molecule(["N", "H", "H", "H", "H"],
                                [(0, 1), (0, 2), (0, 3), (0, 4)],
                                stated=[1, None, None, None, None])
    assert ammonium.charges[0] == 1 and ammonium.unbalanced is None


def test_a_cell_of_metals_alone_has_no_states_guessed():
    """Copper metal was said to come out at +8: a cell with nothing but
    metal in it is a metal or an alloy, with no states to guess."""
    copper, _graph = molecule(["Cu"] * 4, common={"Cu": 2})
    assert not any(copper.charges) and copper.unbalanced is None
    assert copper.assumed == ()


def test_a_bond_order_the_user_set_spends_its_atoms_valence():
    """A benzene with one ring bond drawn double by hand keeps it, and
    the other two doubles go where that one leaves room: no atom is a
    bond short and none has two doubles."""
    elements = ["C"] * 6 + ["H"] * 6
    bonds = [CellBond(i, j, (0, 0, 0), 1.0) for i, j in ring(range(6))]
    bonds[0] = CellBond(0, 1, (0, 0, 0), 1.0, order=2.0, stated=True)
    bonds += [CellBond(c, c + 6, (0, 0, 0), 1.0) for c in range(6)]
    orders = [2.0] + [1.5] * 5 + [1.0] * 6
    for start in range(6):
        turned = [CellBond((b.i + start) % 6 if b.i < 6 else b.i,
                           (b.j + start) % 6 if b.j < 6 else
                           6 + (b.j - 6 + start) % 6, b.image,
                           b.distance, order=b.order, stated=b.stated)
                  for b in bonds]
        cell = kekule.of_cell(BondGraph(12, turned), orders, elements,
                              [None] * 12, {})
        assert cell.orders[0] == 2.0
        assert sorted(cell.orders[:6]) == [1.0, 1.0, 1.0, 2.0, 2.0, 2.0]
        assert not cell.short.any() and not any(cell.charges)


# -- Structures that cost the same, and the bonds a chemist draws ----

def _chain(n, short, long, order, closed):
    """``(elements, bonds, lengths)``: ``n`` CH carbons whose C-C bonds
    alternate ``short`` and ``long``, as a ring or a chain through the
    cell's a face, each bond stored at ``order``."""
    elements = ["C"] * n + ["H"] * n
    bonds, lengths, orders = [], [], []
    for k in range(n):
        j = (k + 1) % n
        image = (0, 0, 0) if closed or j else (1, 0, 0)
        bonds.append(CellBond(k, j, image, 1.0))
        lengths.append(short if k % 2 == 0 else long)
        orders.append(order)
    for k in range(n):
        bonds.append(CellBond(k, n + k, (0, 0, 0), 1.0))
        lengths.append(1.09)
        orders.append(1.0)
    return elements, bonds, lengths, orders


@pytest.mark.parametrize("n, closed, order", [
    (8, True, 1.5), (8, True, 1.0), (2, False, 1.5), (4, False, 1.5),
    (12, False, 1.5), (24, False, 1.0)])
def test_doubles_lie_on_the_short_bonds_however_numbered_and_however_big(
        n, closed, order):
    """Tub cyclooctatetraene (1.33 / 1.47 A) and dimerised
    polyacetylene, in its two-carbon cell and in supercells up to
    twelvefold, have two structures that cost the same.  Which was
    drawn followed the numbering: four doubles on the long links of
    one COT numbering, the primitive chain's doubles on its long bond
    and the supercell's on its short ones.  Whatever the numbering,
    the doubles are on the short bonds."""
    elements, bonds, lengths, orders = _chain(n, 1.33, 1.47, order,
                                              closed)
    capacity = [1 if s == "C" else 0 for s in elements]
    rng = np.random.default_rng(n)
    for _ in range(40):
        new = rng.permutation(len(elements))
        old = np.argsort(new)
        turn = rng.permutation(len(bonds))
        moved = [CellBond(int(new[bonds[k].i]), int(new[bonds[k].j]),
                          bonds[k].image, 1.0) for k in turn]
        cell = kekule.of_cell(
            BondGraph(len(elements), moved), [orders[k] for k in turn],
            [elements[a] for a in old], [None] * len(elements), {},
            capacity=[capacity[a] for a in old],
            lengths=[lengths[k] for k in turn])
        doubles = [lengths[k] for k, o in zip(turn, cell.orders,
                                              strict=True) if o == 2.0]
        assert doubles == [1.33] * (n // 2)
        assert not cell.short.any()


def test_a_ring_s_shortest_bond_is_double_however_numbered():
    """A six-ring of 1.30, 1.40, 1.40, 1.35, 1.40, 1.40 A: the greedy
    start takes the 1.30 and 1.35 A bonds, which no perfect matching
    holds together, and the search that then covers the ring dropped
    the shortest bond in half the numberings.  The exchange moves it
    back: the doubles are the 1.30 A bond and the two opposite it."""
    n = 6
    elements = ["C"] * n + ["H"] * n
    bonds = ([CellBond(k, (k + 1) % n, (0, 0, 0), 1.0) for k in range(n)]
             + [CellBond(k, n + k, (0, 0, 0), 1.0) for k in range(n)])
    lengths = [1.30, 1.40, 1.40, 1.35, 1.40, 1.40] + [1.09] * n
    for order in (1.5, 1.0):
        orders = [order] * n + [1.0] * n
        rng = np.random.default_rng(6)
        for _ in range(40):
            new = rng.permutation(2 * n)
            old = np.argsort(new)
            turn = rng.permutation(len(bonds))
            moved = [CellBond(int(new[bonds[k].i]), int(new[bonds[k].j]),
                              (0, 0, 0), 1.0) for k in turn]
            cell = kekule.of_cell(
                BondGraph(2 * n, moved), [orders[k] for k in turn],
                [elements[a] for a in old], [None] * 2 * n, {},
                capacity=[1 if elements[a] == "C" else 0 for a in old],
                lengths=[lengths[k] for k in turn])
            assert sorted(int(turn[i]) for i, o in enumerate(cell.orders)
                          if o == 2.0) == [0, 2, 4]


def test_a_dimerised_chain_read_from_a_file_keeps_its_doubles_short():
    """The same through the reader and perception: polyacetylene's
    primitive cell and its 2x and 3x cells, from two origins."""
    for repeats in (1, 2, 3):
        for shift in (0.1, 1.5):
            a = 2.45 * repeats
            rows, frac = [], []
            for m in range(repeats):
                for e, x, y in (("C", 0.0, 10.0), ("C", 1.14, 10.67),
                                ("H", 0.0, 8.92), ("H", 1.14, 11.75)):
                    rows.append(e)
                    frac.append((((m * 2.45 + x + shift) % a) / a,
                                 y / 30, 1 / 3))
            structure = Structure.from_arrays(
                Lattice.from_parameters(a, 30, 30, 90, 90, 90), rows,
                frac, space_group="P1")
            graph = bonding.graph(structure)
            cell = cdxml.cell_chemistry(structure)
            long = bonding.lengths(structure, graph.bonds)
            doubles = sorted(round(float(x), 2) for x, o in zip(
                long, cell.orders, strict=True) if o == 2.0)
            assert doubles == [1.32] * repeats, (repeats, shift)


# -- A metal's state from the balance, and what holds it back --------

def _vanadyl(oxo):
    """[VO(H2O)5]SO4 with its V-O ``oxo`` A long."""
    tetra = np.array([[1, 1, 1], [-1, -1, 1], [1, -1, -1],
                      [-1, 1, -1]]) / np.sqrt(3)
    v, s = np.array([7.0, 7, 7]), np.array([17.0, 17, 17])
    rows = [("V", v), ("O", v + [0, 0, oxo]), ("S", s)]
    rows += [("O", s + d * 1.47) for d in tetra]
    for d in ([1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, -1]):
        d = np.array(d, float)
        side, o = np.roll(d, 1), v + d * 2.08
        rows += [("O", o), ("H", o + 0.59 * d + 0.76 * side),
                 ("H", o + 0.59 * d - 0.76 * side)]
    return Structure.from_arrays(Lattice.cubic(30), [e for e, _x in rows],
                                 [x / 30 for _e, x in rows],
                                 space_group="P1")


def test_a_vanadyl_s_short_oxo_is_oxide_and_its_vanadium_iv():
    """A 1.59 A V=O on its own is the oxo, O2-: with it read as
    nothing the balance handed its charge to the metal, and vanadyl
    sulfate came out V(II)."""
    structure = _vanadyl(1.59)
    cell = cdxml.cell_chemistry(structure)
    elements = cdxml.structure_elements(structure)
    assert cell.charges[0] == 4 and cell.charges[1] == -2
    assert not cell.short.any() and cell.unbalanced is None
    assert sorted(q for q, s in zip(cell.charges, elements, strict=True)
                  if q and s == "O") == [-2, -1, -1]


def test_an_atom_a_bond_short_keeps_a_metal_state_from_the_balance():
    """At 1.95 A the oxygen could be a hydroxide whose hydrogen was
    left out, and is a bond short; what it should carry is part of
    the balance, so no state is taken from it -- and any short atom
    does the same, a nitrogen as much as an oxygen."""
    cell = cdxml.cell_chemistry(_vanadyl(1.95))
    assert cell.short[1] and cell.from_balance == ()
    assert cell.unbalanced is not None and cell.withheld == ("short", 1)
    assert not any(cell.charges)
    amide, _graph = molecule(["Fe", "Cl", "Cl", "Cl", "N", "C", "H",
                              "H", "H"],
                             [(0, 1), (0, 2), (0, 3), (4, 5), (5, 6),
                              (5, 7), (5, 8)], common={"Fe": 2})
    assert amide.short[4] and amide.from_balance == ()
    assert amide.withheld == ("short", 1) and amide.unbalanced == -1


# -- Oxonium, and a carbene on a metal -------------------------------

def test_an_oxygen_with_three_bonds_is_plus_one():
    """Perchloric acid monohydrate is H3O+ ClO4-.  A three-bond oxygen
    was only O+ with a triple bond (carbon monoxide's), so a stated +1
    became an oxidation state and the perchlorate's -1 was refused."""
    elements = ["O", "H", "H", "H", "Cl", "O", "O", "O", "O"]
    single = [(0, 1), (0, 2), (0, 3), (4, 5), (4, 6), (4, 7), (4, 8)]
    for stated in (None, 1):
        cell, _graph = molecule(elements, single,
                                stated=[stated] + [None] * 8)
        assert cell.charges[0] == 1 and cell.unbalanced is None
        assert sorted(q or 0 for q in cell.charges[5:]) == [-1, 0, 0, 0]


def test_a_carbene_on_copper_is_neutral_with_one_c_c_double():
    """An imidazol-2-ylidene on CuCl: the carbon gives the copper its
    lone pair and has two bonds of its own.  Read as a carbon with
    three, it took a C=N and made the ring an imidazolium, the copper
    Cu(II) and the cell +2."""
    elements = ["C", "N", "C", "C", "N", "H", "H", "H", "H", "Cu", "Cl"]
    single = [(1, 5), (4, 6), (2, 7), (3, 8), (0, 9), (9, 10)]
    aromatic = ring([0, 1, 2, 3, 4])
    cell, graph = molecule(elements, single, aromatic,
                           common={"Cu": 2})
    assert doubles_of(cell, graph) == {frozenset((2, 3))}
    assert not any(cell.charges[:9]) and not cell.short.any()
    assert cell.charges[9] == 1 and cell.charges[10] == -1
    assert cell.from_balance == ("Cu",)
    assert cell.dative[[k for k, b in enumerate(graph.bonds)
                        if {b.i, b.j} == {0, 9}][0]]


def _metal_aryl(ring_elements, substituted, metal="Hg"):
    """A ring through ``ring_elements`` whose atom 0 is bonded to
    ``metal`` and that metal to a chloride; ``substituted`` ring atoms
    carry a hydrogen."""
    n = len(ring_elements)
    elements = list(ring_elements) + ["H"] * len(substituted)
    elements += [metal, "Cl"]
    single = [(a, n + k) for k, a in enumerate(substituted)]
    metal_at = len(elements) - 2
    single += [(0, metal_at), (metal_at, metal_at + 1)]
    return molecule(elements, single, ring(list(range(n))),
                    common={metal: 2, "Au": 1, "Cu": 2})


@pytest.mark.parametrize("name, ring_elements, substituted, carbene, q", [
    ("pyrimidin-2-yl", "CNCCCN", [2, 3, 4], False, 0),
    ("imidazol-2-yl, its N bare", "CNCCN", [2, 3], False, -1),
    ("1-methylimidazol-2-yl", "CNCCN", [2, 3, 4], False, 0),
    ("1-methyl-1,2,4-triazol-5-yl", "CNCNN", [2, 4], False, 0),
    ("protic imidazol-2-ylidene", "CNCCN", [1, 2, 3, 4], True, 0),
    ("1,4-disubstituted triazol-5-ylidene", "CNCNN", [1, 2, 4], True,
     0)])
def test_only_a_carbon_between_two_three_bond_nitrogens_is_a_carbene(
        name, ring_elements, substituted, carbene, q):
    """A pyrimidin-2-yl on mercury was read as a carbene: its C-Hg
    bond made dative, Hg2+, and an N- in each ring that lost its C=N.
    A carbene's nitrogens each have three bonds of their own; an aryl's
    ring nitrogens two, and its bond to the metal is its own."""
    cell, graph = _metal_aryl(ring_elements, substituted)
    metal = len(cell.charges) - 2
    bond = [k for k, b in enumerate(graph.bonds)
            if {b.i, b.j} == {0, metal}][0]
    assert bool(cell.dative[bond]) is carbene, name
    ring_ = range(len(ring_elements))
    assert sum(cell.charges[a] or 0 for a in ring_) == q, name
    assert not cell.short[list(ring_)].any(), name


def test_a_mercury_aryl_is_drawn_neutral_with_its_own_bond():
    """Bis(pyrimidin-2-yl)mercury: three doubles in each ring, no
    charge, and the Hg-C bonds the metal's own."""
    ring_ = ["C", "N", "C", "C", "C", "N"]
    elements = ring_ * 2 + ["H"] * 6 + ["Hg"]
    single = [(a, 12 + k) for k, a in enumerate([2, 3, 4, 8, 9, 10])]
    single += [(0, 18), (6, 18)]
    aromatic = ring(list(range(6))) + ring(list(range(6, 12)))
    cell, graph = molecule(elements, single, aromatic, common={"Hg": 2})
    assert len(doubles_of(cell, graph)) == 6
    assert not any(cell.charges) and not cell.short.any()
    assert not cell.dative.any()


def test_a_bond_to_the_atom_s_own_image_counts_at_both_ends():
    """A sulfur chain whose S-S links are each to the next cell's copy
    of the same atom, with an oxygen on every sulfur: each sulfur has
    three bonds and is S=O.  Counted once, the link left it two, and
    the oxygen O- on a sulfur a bond short."""
    graph = BondGraph(2, [CellBond(0, 0, (1, 0, 0), 1.0),
                          CellBond(0, 1, (0, 0, 0), 1.0)])
    cell = kekule.of_cell(graph, [1.0, 1.0], ["S", "O"], [None, None],
                          {}, occupancy=[1.0, 1.0])
    assert list(cell.orders) == [1.0, 2.0]
    assert not any(cell.charges) and cell.unbalanced is None


def test_a_sulfonate_whose_methyl_is_split_keeps_its_two_s_o_doubles():
    """Sodium methanesulfonate with the methyl split over two half
    sites: counted whole, the sulfur had five bonds and took one S=O,
    and the cell came out at -1.  Each half methyl is half a bond."""
    elements = ["S", "O", "O", "O", "C", "C"] + ["H"] * 6 + ["Na"]
    single = [(0, 1), (0, 2), (0, 3), (0, 4), (0, 5), (4, 6), (4, 7),
              (4, 8), (5, 9), (5, 10), (5, 11)]
    cell, graph = molecule(elements, single, common={"Na": 1},
                           occupancy=[1] * 4 + [0.5] * 8 + [1])
    assert len(doubles_of(cell, graph)) == 2
    assert sorted(q for q in cell.charges if q) == [-1, 1]


def test_a_water_with_a_hydrogen_over_two_half_sites_is_not_hydronium():
    """ZnCl2.2H2O with one water hydrogen split over two half sites:
    counted as three bonds the oxygen was H3O+, the cell +1, and the
    zinc and chlorides lost their charges.  Each half hydrogen is half
    there whenever the oxygen is, so it has two bonds and is a water;
    a split ammine hydrogen leaves its nitrogen three, not N+."""
    elements = ["Zn", "Cl", "Cl", "O", "H", "H", "H", "O", "H", "H"]
    single = [(0, 1), (0, 2), (0, 3), (0, 7), (3, 4), (3, 5), (3, 6),
              (7, 8), (7, 9)]
    occupancy = [1, 1, 1, 1, 1, 0.5, 0.5, 1, 1, 1]
    graph = BondGraph(len(elements), [CellBond(i, j, (0, 0, 0), 1.0)
                                      for i, j in single])
    cell = kekule.of_cell(graph, [1.0] * len(single), elements,
                          [None] * len(elements), {"Zn": 2},
                          occupancy=occupancy)
    assert cell.charges[:3] == [2, -1, -1] and cell.charges[3] is None
    assert cell.unbalanced is None
    ammine = ["Zn", "Cl", "Cl", "N", "H", "H", "H", "H"]
    single = [(0, 1), (0, 2), (0, 3), (3, 4), (3, 5), (3, 6), (3, 7)]
    graph = BondGraph(len(ammine), [CellBond(i, j, (0, 0, 0), 1.0)
                                    for i, j in single])
    cell = kekule.of_cell(graph, [1.0] * len(single), ammine,
                          [None] * len(ammine), {"Zn": 2},
                          occupancy=[1, 1, 1, 1, 1, 1, 0.5, 0.5])
    assert cell.charges[:4] == [2, -1, -1, None]


def _aqua(metal, hydrogens, chlorides):
    """``(elements, single)``: ``metal`` with an oxygen per entry of
    ``hydrogens``, each with that many hydrogens, and ``chlorides``
    chlorides on their own."""
    elements, single = [metal], []
    for count in hydrogens:
        oxygen = len(elements)
        elements.append("O")
        single.append((0, oxygen))
        for _ in range(count):
            single.append((oxygen, len(elements)))
            elements.append("H")
    return elements + ["Cl"] * chlorides, single


def test_a_hydroxide_on_one_metal_takes_no_state_from_the_balance():
    """[Co(H2O)6]Cl2 with one water hydrogen left out reads as
    [Co(OH)(H2O)5]Cl2, and the balance made the cobalt Co(III).  An
    aqua whose hydrogen was not located looks the same, so no state is
    taken from the balance beside a hydroxide on one metal, and the
    cell says why.  A hydroxide bridging two metals is MIL-53's and is
    no such water: chromium(III) comes from the balance there."""
    elements, single = _aqua("Co", [1] + [2] * 5, 2)
    cell, _graph = molecule(elements, single, common={"Co": 2})
    assert cell.withheld == ("hydroxide", 1) and cell.unbalanced == -1
    assert cell.from_balance == () and not any(cell.charges)
    elements, single = _aqua("Cr", [2] * 5, 5)
    bridge = len(elements)
    elements += ["Cr", "O", "H"] + ["O", "H", "H"] * 5
    single += [(0, bridge + 1), (bridge, bridge + 1), (bridge + 1,
                                                       bridge + 2)]
    for k in range(5):
        oxygen = bridge + 3 + 3 * k
        single += [(bridge, oxygen), (oxygen, oxygen + 1),
                   (oxygen, oxygen + 2)]
    bridged, _graph = molecule(elements, single, common={"Cr": 2})
    assert bridged.from_balance == ("Cr",) and bridged.charges[0] == 3


def test_a_hydroxide_hydrogen_at_half_occupancy_leaves_every_charge_out():
    """[Cr(OH)(H2O)5]Cl2 with the hydroxide's hydrogen at half
    occupancy is half the time OH- and half a bare oxygen; with its
    charge set aside the cell balanced as Cr(II).  The oxygen's charge
    is unknown, so no charge is guessed anywhere; NH4Cl with one
    hydrogen at half occupancy (NH4+ or NH3) the same."""
    elements, single = _aqua("Cr", [1] + [2] * 5, 2)
    occupancy = [1.0] * len(elements)
    occupancy[2] = 0.5
    cell, _graph = molecule(elements, single, common={"Cr": 2},
                            occupancy=occupancy)
    assert cell.unresolved == 1 and cell.unbalanced is None
    assert not any(cell.charges) and not cell.short[1]
    salt, _graph = molecule(["N", "H", "H", "H", "H", "Cl"],
                            [(0, 1), (0, 2), (0, 3), (0, 4)],
                            occupancy=[1, 0.5, 1, 1, 1, 1])
    assert salt.unresolved == 1 and not any(salt.charges)


def test_an_ion_pair_at_half_occupancy_keeps_its_charges():
    """NH4Cl with every site at half occupancy: each hydrogen is there
    whenever its nitrogen is, so the nitrogen has four bonds, and the
    pair balances counted by occupancy.  Set aside as partly occupied,
    it lost both charges."""
    salt, _graph = molecule(["N", "H", "H", "H", "H", "Cl"],
                            [(0, 1), (0, 2), (0, 3), (0, 4)],
                            occupancy=[0.5] * 6)
    assert salt.charges[0] == 1 and salt.charges[5] == -1
    assert salt.unbalanced is None and salt.unresolved == 0


def test_a_carbene_s_n_h_split_over_two_half_sites_is_one():
    """The protic carbene on CuCl with one N-H split over two half
    sites: counted whole, that nitrogen had four bonds, the carbon was
    no carbene, and its bond to the copper was the metal's own."""
    elements = ["C", "N", "C", "C", "N", "H", "H", "H", "H", "Cu", "Cl",
                "H"]
    single = [(1, 5), (4, 6), (2, 7), (3, 8), (0, 9), (9, 10), (1, 11)]
    occupancy = [1.0] * 12
    occupancy[5] = occupancy[11] = 0.5
    cell, graph = molecule(elements, single, ring([0, 1, 2, 3, 4]),
                           common={"Cu": 2}, occupancy=occupancy)
    assert cell.dative[[k for k, b in enumerate(graph.bonds)
                        if {b.i, b.j} == {0, 9}][0]]
    assert cell.charges[9] == 1 and cell.from_balance == ("Cu",)


def test_no_state_is_taken_from_the_balance_over_a_half_occupied_ion():
    """[Cu(H2O)6]SO4 with the sulfate at half occupancy is half an
    anion short, and the balance made the copper Cu(I): a charge on a
    partly occupied site is not one the balance can hand on."""
    elements, single = _aqua("Cu", [2] * 6, 0)
    sulfur = len(elements)
    elements += ["S", "O", "O", "O", "O"]
    single += [(sulfur, sulfur + k) for k in range(1, 5)]
    occupancy = [1.0] * sulfur + [0.5] * 5
    cell, _graph = molecule(elements, single, common={"Cu": 2},
                            occupancy=occupancy)
    assert cell.withheld == ("partial", 2) and cell.unbalanced == 1
    assert cell.from_balance == () and not any(cell.charges)


def test_a_double_drawn_on_one_metal_keeps_the_balance_from_another():
    """A vanadyl whose V=O the user set, beside two cobalt(II) aquas and
    three sulfates: the vanadium has no state, and the balance handed
    its share to the cobalt, Co(III).  No state is taken from the
    balance while any metal has none."""
    elements, single = _aqua("V", [2] * 5, 0)
    oxo = len(elements)
    elements.append("O")
    for _ in range(2):
        more, bonds = _aqua("Co", [2] * 6, 0)
        single += [(i + len(elements), j + len(elements)) for i, j in bonds]
        elements += more
    for _ in range(3):
        sulfur = len(elements)
        elements += ["S", "O", "O", "O", "O"]
        single += [(sulfur, sulfur + k) for k in range(1, 5)]
    cell, _graph = molecule(elements, single, common={"Co": 2, "V": 4},
                            doubles=[(0, oxo)])
    assert cell.unstated == ("V",) and cell.from_balance == ()
    assert cell.unbalanced == -2 and not any(cell.charges)


def test_a_metal_with_a_bond_drawn_double_is_given_no_state():
    """A vanadyl whose V=O the user set double: the oxygen is neutral
    with its two bonds, and the balance handed the oxo's charge to the
    metal, V(II).  The metal gets no state, and the cell's guesses are
    then dropped as for any cell that does not balance."""
    structure = _vanadyl(1.59)
    from xtal.core.structure import Bond
    structure.add_bond(Bond(0, 1, (0, 0, 0), 2.0, stated=True))
    structure.touch()
    cell = cdxml.cell_chemistry(structure)
    assert cell.unstated == ("V",) and cell.charges[0] is None
    assert cell.from_balance == () and cell.unbalanced == -2


def test_chromium_vi_is_never_taken_from_the_balance():
    """K2CrO4's four 1.64 A Cr-O are oxo, O2-, and the balance asks
    Cr(VI).  So does a chromium(III) aqua salt with three of its water
    hydrogens left out, and that is the commoner file: the balance
    offers Cr no state above III, and chromate is refused."""
    tetra = np.array([[1, 1, 1], [-1, -1, 1], [1, -1, -1],
                      [-1, 1, -1]]) / np.sqrt(3)
    cr = np.array([15.0, 15, 15])
    rows = ([("Cr", cr)] + [("O", cr + 1.64 * d) for d in tetra]
            + [("K", np.array([5.0, 5, 5])), ("K", np.array([25.0, 25, 5]))])
    structure = Structure.from_arrays(
        Lattice.cubic(30), [e for e, _x in rows], [x / 30 for _e, x in rows],
        space_group="P1")
    cell = cdxml.cell_chemistry(structure)
    assert cell.charges[0] is None and cell.from_balance == ()
    assert cell.unbalanced == -4


def test_a_metal_bonded_to_carbon_takes_no_state_from_the_balance():
    """Phenylmercury chloride: the Hg-C bond is the metal's own, so its
    charge on the page is not its oxidation state, and the balance
    called it Hg(I).  It is refused, as a cell that does not balance."""
    elements = ["C"] * 6 + ["H"] * 5 + ["Hg", "Cl"]
    single = [(k, 5 + k) for k in range(1, 6)] + [(0, 11), (11, 12)]
    cell, _graph = molecule(elements, single, ring(list(range(6))),
                            common={"Hg": 2})
    assert cell.from_balance == () and cell.unbalanced == 1
    assert not any(cell.charges)


def test_a_short_atom_is_blamed_only_where_the_balance_had_a_state():
    """Nickel has one state, so the balance could never settle it: an
    atom a bond short is not what kept it from doing so."""
    amide, _graph = molecule(["Ni", "Cl", "Cl", "Cl", "N", "C", "H",
                              "H", "H"],
                             [(0, 1), (0, 2), (0, 3), (4, 5), (5, 6),
                              (5, 7), (5, 8)], common={"Ni": 2})
    assert amide.short[4] and amide.withheld == ()
    assert amide.unbalanced == -1
