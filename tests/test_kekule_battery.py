"""116 species whose Lewis structure is known, drawn as their SMILES.

Each entry of ``data/kekule_battery.json`` is a SMILES, in the ionic
form a crystal's chemistry is written in (metals as cations, dative
bonds left out), and the P1 graph Crystal Builder perceived when the
species was embedded in a 30 A cell: atoms, bonds with the order
:func:`xtal.core.bonding.orders` gave each, in SMILES' symbols (``-``,
``:`` aromatic, ``=``, ``#``), and the pi bonds
:func:`xtal.core.bonding.pi_capacity` let each atom carry.
``symmetry`` numbers each atom's class in the bare graph (elements and
bonds, the metals' included), and
``resonance`` every way of writing the SMILES' charges that RDKit's
resonance enumeration finds with the same elements charged: the
charged atoms by class, and the double and triple bonds.  Atoms of
one class are interchangeable, so a sulfonate's -1 may be on any of
its three oxygens.

A drawing is one of the resonance forms when its charges are one
form's and its bonds a Lewis structure with those charges: every
atom's bonds to non-metals add up to a valence its charge allows
(:data:`LEWIS`, a chemist's table, not the code's).  So a double
moved onto another bond -- a C=O onto a C-H, one of benzene's onto
the bond beside it -- fails, though the count of doubles is the same.

Which of a species' resonance forms is drawn may change with the
numbering -- a triazolate's -1 on its middle nitrogen or on an end
one, an imidazolate's on the nitrogen of either silver -- since they
cost the same and any one of them is the right structure.  What may
not change is what every form agrees on: the number of double and
triple bonds, and the charge on each set of atoms the forms pass a
charge between, and on each conjugated system.
The entries were made by a script with RDKit, which the suite does not
need; the SMILES are there for a reader to check them by.

What broke before: a fused azolate drawn as a neutral quinoid, a
porphyrin's meso carbons a bond short or its four nitrogens -1, a
nitro group's lone N+ dropping every charge in the cell, a sulfonate's
oxygens all single, azulene two carbons short, and answers that
changed with the numbering of the atoms.
"""

import json
import random
from pathlib import Path

import numpy as np
import pytest

from xtal.core import kekule
from xtal.core.bonding import BondGraph
from xtal.core.structure import CellBond
from xtal.ff.charges.eqeq import CHARGE_CENTRES

BATTERY = json.loads((Path(__file__).parent / "data"
                      / "kekule_battery.json").read_text())
ORDER = {"-": 1.0, ":": 1.5, "=": 2.0, "#": 3.0}
#: Relabellings of atoms and bonds each species must come through.
SHUFFLES = 50
#: The bond-order sums an atom makes, by element and formal charge.
LEWIS = {
    ("H", 0): (1,), ("B", 0): (3,), ("B", -1): (4,), ("C", 0): (4,),
    ("C", -1): (3,), ("N", 0): (3,), ("N", 1): (4,), ("N", -1): (2,),
    ("O", 0): (2,), ("O", 1): (3,), ("O", -1): (1,), ("O", -2): (0,),
    ("S", 0): (2, 4, 6), ("S", -1): (1,), ("P", 0): (3, 5),
    ("P", -1): (6,), ("Si", 0): (4,), ("Si", -2): (6,), ("F", 0): (1,),
    ("F", -1): (0,), ("Cl", 0): (1, 3, 5, 7), ("Cl", -1): (0,)}


def parsed(entry):
    """``(elements, [(i, j, order)], capacity)``."""
    bonds = []
    for token in entry["bonds"].split():
        symbol = next(c for c in token if c in ORDER)
        i, j = (int(x) for x in token.split(symbol))
        bonds.append((i, j, ORDER[symbol]))
    return (entry["atoms"].split(), bonds,
            [int(c) for c in entry["capacity"]])


def chemistry(elements, bonds, capacity, images=None):
    images = images or [(0, 0, 0)] * len(bonds)
    graph = BondGraph(len(elements), [
        CellBond(i, j, image, 1.0)
        for (i, j, _o), image in zip(bonds, images, strict=True)])
    return kekule.of_cell(graph, [o for _i, _j, o in bonds], elements,
                          [None] * len(elements), CHARGE_CENTRES,
                          capacity=capacity)


def answer(cell, elements, bonds, symmetry, old=None):
    """``(charges, doubles, triples)`` as the battery writes them --
    the charges by symmetry class, ``old`` mapping each atom to its
    number in the battery -- and which atoms are a bond short."""
    old = old or {a: a for a in range(len(elements))}
    metal = [kekule.is_metal(s) for s in elements]
    written = [float(o) for o, (i, j, _o) in zip(cell.orders, bonds,
                                                 strict=True)
               if not (metal[i] or metal[j])]
    charged = " ".join(f"{c}:{q:+d}" for c, q in sorted(
        (symmetry[old[a]], q) for a, q in enumerate(cell.charges) if q))
    return ((charged, written.count(2.0), written.count(3.0)),
            [f"{elements[a]}{a}" for a in np.flatnonzero(cell.short)])


def relabelled(elements, bonds, capacity, rng, wrap):
    """The same species with its atoms renumbered, its bonds in another
    order and, with ``wrap``, each atom moved into a cell of its own --
    the bonds then cross cell faces, as a molecule's do when it wraps.
    Returns the new data and the old number of each new atom."""
    n = len(elements)
    new = list(range(n))
    rng.shuffle(new)
    old = {b: a for a, b in enumerate(new)}
    shift = [tuple(rng.choice((-1, 0, 1)) for _ in range(3)) if wrap
             else (0, 0, 0) for _ in range(n)]
    moved = []
    for i, j, o in bonds:
        image = tuple(b - a for a, b in zip(shift[i], shift[j],
                                            strict=True))
        a, b = new[i], new[j]
        if rng.random() < 0.5:
            a, b, image = b, a, tuple(-x for x in image)
        moved.append((a, b, o, image))
    rng.shuffle(moved)
    return ([elements[old[a]] for a in range(n)],
            [(a, b, o) for a, b, o, _t in moved],
            [capacity[old[a]] for a in range(n)],
            [t for _a, _b, _o, t in moved], old)


def not_lewis(cell, elements, bonds) -> list:
    """The atoms whose written bonds to non-metals do not add up to a
    valence their written charge allows."""
    metal = [kekule.is_metal(s) for s in elements]
    used = [0.0] * len(elements)
    for o, (i, j, _o) in zip(cell.orders, bonds, strict=True):
        if not (metal[i] or metal[j]):
            used[i] += float(o)
            used[j] += float(o)
    return [f"{s}{a}:{u:g}"
            for a, (s, u) in enumerate(zip(elements, used, strict=True))
            if not metal[a] and u not in LEWIS.get(
                (s, cell.charges[a] or 0), ())]


def by_class(charged) -> dict:
    out: dict = {}
    for token in charged.split():
        c, q = token.split(":")
        out[int(c)] = out.get(int(c), 0) + int(q)
    return out


def resonance_sets(entry) -> list:
    """The sets of symmetry classes the SMILES' resonance forms pass a
    charge between: every class whose charge differs from one form to
    another joins one set with the others that do."""
    forms = [by_class(c) for c, _d, _t in entry["resonance"]]
    sets: list = []
    for f in forms:
        for g in forms:
            moved = {c for c in set(f) | set(g)
                     if f.get(c, 0) != g.get(c, 0)}
            touching = [s for s in sets if s & moved]
            for s in touching:
                sets.remove(s)
                moved |= s
            if moved:
                sets.append(moved)
    return sets


def invariant(got, sets, cell, elements, bonds, capacity, old):
    """What every resonance form agrees on: the double and triple
    bonds, the charge on each set of classes the forms pass one
    between and on every class outside them, and each conjugated
    system's charge, its atoms named by their number in the battery."""
    charged, doubles, triples = got
    classes = by_class(charged)
    moved = set().union(*sets) if sets else set()
    on_sets = sorted((sorted(s), sum(classes.get(c, 0) for c in s))
                     for s in sets)
    alone = sorted((c, q) for c, q in classes.items() if c not in moved)
    near: dict = {}
    for i, j, _o in bonds:
        if capacity[i] and capacity[j]:
            near.setdefault(i, []).append(j)
            near.setdefault(j, []).append(i)
    systems, seen = [], set()
    for start in near:
        if start in seen:
            continue
        seen.add(start)
        members, stack = [], [start]
        while stack:
            a = stack.pop()
            members.append(a)
            for b in near[a]:
                if b not in seen:
                    seen.add(b)
                    stack.append(b)
        systems.append((sorted(old[a] for a in members),
                        sum(cell.charges[a] or 0 for a in members)))
    return doubles, triples, on_sets, alone, sorted(systems)


@pytest.mark.parametrize("name", sorted(BATTERY))
def test_a_known_species_is_drawn_as_its_smiles_however_numbered(name):
    """Its double and triple bonds and every atom's charge are one of
    the SMILES' resonance forms -- the charges one form's, and every
    atom's bonds the valence its charge allows -- no atom is a bond
    short, and the same
    holds through fifty renumberings of the cell and fifty more of a
    cell the species wraps across -- the same form, or another with
    the same bonds and the same charge on everything the forms agree
    on."""
    entry = BATTERY[name]
    allowed = {(c, d, t) for c, d, t in entry["resonance"]}
    sets = resonance_sets(entry)
    symmetry = [int(c) for c in entry["symmetry"].split()]
    elements, bonds, capacity = parsed(entry)
    cell = chemistry(elements, bonds, capacity)
    got, short = answer(cell, elements, bonds, symmetry)
    assert got in allowed and not short, (entry["smiles"], got, short)
    assert not not_lewis(cell, elements, bonds), not_lewis(
        cell, elements, bonds)
    agreed = invariant(got, sets, cell, elements, bonds, capacity,
                       list(range(len(elements))))
    rng = random.Random(name)
    for wrap in (False, True):
        for _ in range(SHUFFLES):
            els, bds, cap, images, old = relabelled(elements, bonds,
                                                    capacity, rng, wrap)
            cell = chemistry(els, bds, cap, images)
            again, short = answer(cell, els, bds, symmetry, old)
            assert again in allowed and not short, (wrap, again, short)
            assert not not_lewis(cell, els, bds), (wrap, not_lewis(
                cell, els, bds))
            assert invariant(again, sets, cell, els, bds, cap,
                             old) == agreed, (wrap, again)
