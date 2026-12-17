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

from xtal.core import bonding, kekule, p1
from xtal.core.bonding import BondGraph
from xtal.core.structure import CellBond
from xtal.ff.charges.eqeq import CHARGE_CENTRES
from xtal.io import cdxml
from xtal.io.cif_reader import read_cif

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "resources" / "samples"


def molecule(elements, single=(), aromatic=(), stated=None,
             common=None):
    """``(cell, graph)`` for a graph with no periodic bonds."""
    bonds = [CellBond(i, j, (0, 0, 0), 1.0) for i, j in single]
    bonds += [CellBond(i, j, (0, 0, 0), 1.0) for i, j in aromatic]
    orders = [1.0] * len(single) + [1.5] * len(aromatic)
    graph = BondGraph(len(elements), bonds)
    cell = kekule.of_cell(graph, orders, elements,
                          stated or [None] * len(elements),
                          {} if common is None else common)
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
    for b, order in zip(graph.bonds, cell.orders, strict=True):
        if order == 2.0:
            assert not any(kekule._full(elements[x],
                                        int(cell.covalent[x]))
                           for x in (b.i, b.j))


def test_an_azolate_nitrogen_on_co_bdp_carries_the_minus():
    """Co-BDP's pyrazolate-to-benzene link came out double, so its
    azolate had no N-."""
    cell, _graph, elements = _cell_of(SAMPLES / "prepared" / "Co-BDP.cif")
    nitrogen = [cell.charges[a] for a, s in enumerate(elements)
                if s == "N"]
    assert nitrogen.count(-1) * 2 == len(nitrogen)
    assert np.all(np.isin(cell.orders, (1.0, 2.0)))
