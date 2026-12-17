"""
xtal.core.kekule
================
The stored graph's aromatic bonds as single and double ones, and the
formal charges that follow -- once, over the whole cell.

A drawing program reads a bond of order 1.5 as single, so a ring has
to be handed over as one of its Kekule structures, and an atom's
formal charge is only defined once it is.  Both are decided here on
the P1 cell's bond graph, never on one view of it: a view cuts rings
and ligands, and a choice made on what it happens to show came out
differently for each ring numbering of ZIF-8's imidazolate, and
stripped the metals of HKUST-1 while keeping their carboxylates' -1.

Nothing is perceived.  Which bonds are aromatic is the stored graph's
(:func:`xtal.core.bonding.orders`), and a ring is a primitive ring of
it (:mod:`xtal.core.rings`); this only chooses which of a ring's bonds
are written double.  It is a standard kekulization:

- Only a bond *inside* an aromatic ring alternates, and a carboxylate's
  C-O pair.  A bond between two rings -- biphenyl's, the pyrazolate to
  benzene of Co-BDP -- is single.
- An atom whose valence is already full never takes a double: an O or
  S with two bonds, an N with three (N-H, N-R), and boron.  A bond to
  a metal from a donor is dative and does not count, so a pyridine or
  imidazolate nitrogen on a metal still can.
- An odd ring has one atom without a double.  It is chosen first --
  an azolate's nitrogen, the one with a lone pair or the charge -- and
  the rest must then be perfectly matched.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

from xtal.core import bonding, rings
from xtal.core import elements as el

#: The bonds each element makes when neutral, for what can take a
#: double and what a bond short or over is a charge on.
VALENCE = {"C": 4, "Si": 4, "N": 3, "P": 3, "B": 3, "O": 2, "S": 2,
           "Se": 2, "F": 1, "Cl": 1, "Br": 1, "I": 1, "H": 1, "D": 1}
#: The atoms a metal's single bond is dative from.
DONORS = frozenset({"N", "P", "O", "S", "F", "Cl", "Br", "I"})
HALOGENS = frozenset({"F", "Cl", "Br", "I"})
#: The largest ring a bond may be in and alternate.  An aromatic ring
#: is five- to seven-membered; eight leaves room for cyclooctatetraene
#: and keeps a framework's large cycles through its links out.
RING_SIZE = 8
#: How many atoms of an odd component are tried as the one left
#: without a double before the best found is taken.
_TRIES = 12
_TOL = 1e-6


@dataclass
class Cell:
    """The cell's chemistry, as a drawing writes it."""

    #: Per graph bond: 1.0 or 2.0 for an aromatic one, as written; any
    #: other bond its stored order.
    orders: np.ndarray
    #: Per graph bond, whether it is a donor's bond to a metal.
    dative: np.ndarray
    #: Per P1 atom, how many bonds that are not dative it makes.
    covalent: np.ndarray
    #: Per P1 atom: the formal charge written, or ``None``.
    charges: list
    #: Per P1 atom: its oxidation state, the file's or a metal's common
    #: one where that was kept, or ``None``.
    states: list
    #: ``(element, state)`` for each metal given its common state, the
    #: file stating none.
    assumed: tuple = ()
    #: The cell's charge with the guessed charges, when that was not
    #: zero and so none of them were written; else ``None``.
    unbalanced: int | None = None
    #: Per P1 atom, whether it is a bond short with its charge, so a
    #: drawing of it with every bond present still is.
    short: np.ndarray = field(default_factory=lambda: np.zeros(0, bool))


def is_metal(symbol) -> bool:
    return bool(el.element(symbol).is_metal)


def dative_side(first, second, order) -> int | None:
    """Which of the two symbols is the donor, 0 or 1, when a bond of
    ``order`` between them is a coordination bond; else ``None``.  A
    metal to carbon or to hydride is an organometallic's own bond."""
    if abs(order - 1.0) > _TOL:
        return None
    if is_metal(first) and second in DONORS:
        return 1
    if is_metal(second) and first in DONORS:
        return 0
    return None


def of_cell(graph, orders, elements, stated, common) -> Cell:
    """The whole cell's Kekule orders and formal charges.

    ``stated`` is each P1 atom's whole-number charge from the file, or
    ``None``; ``common`` maps a metal to its common oxidation state.
    The charges are decided once over the cell: with every metal the
    file gives no state at its common one, if the cell is neutral they
    are all written, and otherwise none of the guessed ones are -- the
    metals' nor the ligands' -- and the file's own states still are.
    """
    n = len(elements)
    orders = np.asarray(orders, float)
    dative = np.array([dative_side(elements[b.i], elements[b.j], o)
                       is not None
                       for b, o in zip(graph.bonds, orders, strict=True)],
                      bool)
    covalent = np.zeros(n, int)
    on_metals = np.zeros(n, int)
    for b, d in zip(graph.bonds, dative, strict=True):
        if d:
            on_metals[b.i] += 1
            on_metals[b.j] += 1
        else:
            covalent[b.i] += 1
            covalent[b.j] += 1
    written, conjugated = kekulize(graph, orders, elements, dative,
                                   covalent)
    used = np.zeros(n)
    for b, o, d in zip(graph.bonds, written, dative, strict=True):
        if not d:
            used[b.i] += o
            used[b.j] += o

    charges, states = [None] * n, [None] * n
    guessed, kept = [False] * n, {}
    for atom, symbol in enumerate(elements):
        states[atom] = stated[atom]
        if is_metal(symbol):
            if not (on_metals[atom] or covalent[atom] == 0):
                continue
            state = stated[atom]
            if state is None and common.get(symbol) is not None:
                state = states[atom] = common[symbol]
                guessed[atom] = True
                kept[symbol] = state
            charges[atom] = state or None
            continue
        charge = _ligand_charge(symbol, used[atom], covalent[atom],
                                on_metals[atom], conjugated[atom])
        if charge:
            charges[atom] = charge
            guessed[atom] = True

    total = sum(c for c in charges if c)
    unbalanced = None
    if total and any(guessed):
        unbalanced = int(total)
        for atom in range(n):
            if guessed[atom]:
                charges[atom] = None
                if is_metal(elements[atom]):
                    states[atom] = stated[atom]
        kept = {}

    short = np.zeros(n, bool)
    for atom, symbol in enumerate(elements):
        valence = VALENCE.get(symbol)
        if valence is None or is_metal(symbol):
            continue
        needed = valence + (charges[atom] or 0)
        short[atom] = used[atom] < needed - _TOL
    return Cell(orders=written, dative=dative, covalent=covalent,
                charges=charges, states=states,
                assumed=tuple(sorted(kept.items())),
                unbalanced=unbalanced, short=short)


def _ligand_charge(symbol, used, covalent, on_metals, conjugated):
    """The formal charge of a non-metal from its written bonds, or
    ``None``.

    A donor on a metal carries the bonds the dative one does not count
    (Cl-, a carboxylate's O-, a bridging oxo's O2-); an azolate's
    nitrogen and a carboxylate's oxygen carry it on or off a metal; an
    N with four bonds is +1.  A bare oxygen on one metal is a water or
    hydroxide whose hydrogens the file left out, and is not an oxide.
    """
    if symbol == "N" and abs(used - 4) < _TOL:
        return 1
    valence = VALENCE.get(symbol)
    if symbol not in DONORS or valence is None:
        return None
    short = valence - used
    if short < _TOL or abs(short - round(short)) > _TOL:
        return None
    short = int(round(short))
    if covalent == 0 and symbol in ("O", "S"):
        return -short if on_metals >= 2 else None
    if symbol in HALOGENS:
        return -short if (on_metals or covalent == 0) else None
    if on_metals or conjugated:
        return -short if short <= 3 else None
    return None


# ----------------------------------------------------------------------
#  KEKULE
# ----------------------------------------------------------------------

def kekulize(graph, orders, elements, dative, covalent):
    """``(orders, conjugated)``: each aromatic bond made 1.0 or 2.0 --
    see the module's rules -- and per atom whether it is on a bond that
    alternates."""
    n = len(elements)
    out = np.array(orders, float)
    conjugated = np.zeros(n, bool)
    aromatic = [k for k, o in enumerate(out)
                if abs(o - bonding.AROMATIC_ORDER) < _TOL
                and not dative[k]]
    if not aromatic:
        return out, conjugated
    out[aromatic] = 1.0
    eligible = (_ring_bonds(graph, aromatic, elements, dative)
                | _carboxylates(graph, aromatic, elements, covalent))
    full = np.array([_full(s, int(c)) for s, c in zip(elements, covalent,
                                                     strict=True)], bool)
    near: dict = {}
    for k in sorted(eligible):
        b = graph.bonds[k]
        conjugated[b.i] = conjugated[b.j] = True
        if full[b.i] or full[b.j] or b.i == b.j:
            continue
        near.setdefault(b.i, []).append((b.j, k))
        near.setdefault(b.j, []).append((b.i, k))
    for members in _components(near):
        mate = _match_component(members, near, elements, covalent)
        for _other, k in mate.values():
            out[k] = 2.0
    return out, conjugated


def _full(symbol, covalent) -> bool:
    """Whether the atom has no valence left for a double bond."""
    if symbol == "B":
        return True
    if symbol in ("O", "S", "Se"):
        return covalent >= 2
    if symbol in ("N", "P"):
        return covalent >= 3
    return False


def _ring_bonds(graph, aromatic, elements, dative) -> set:
    """The aromatic bonds inside a primitive ring of the covalent graph
    of the non-metals."""
    skip = {i for i, s in enumerate(elements)
            if is_metal(s) or s in ("H", "D") or el.is_dummy(s)}
    index = {b.key(): k for k, b in enumerate(graph.bonds)}
    adjacency: dict = {}
    for k, b in enumerate(graph.bonds):
        if dative[k] or b.i in skip or b.j in skip:
            continue
        t = tuple(int(v) for v in b.image)
        adjacency.setdefault(b.i, []).append((b.j, t))
        adjacency.setdefault(b.j, []).append((b.i, tuple(-v for v in t)))
    try:
        found = rings.of_adjacency(adjacency, RING_SIZE)
    except rings.TooDense:
        return set(aromatic)
    inside = set()
    for ring in found:
        for (a, ta), (b, tb) in zip(ring, ring[1:] + ring[:1],
                                    strict=True):
            image = tuple(int(y - x) for x, y in zip(ta, tb, strict=True))
            k = index.get(_key(a, b, image))
            if k is not None:
                inside.add(k)
    return inside & set(aromatic)


def _key(i, j, image) -> tuple:
    if (j, image) < (i, tuple(-v for v in image)):
        return (j, i, tuple(-v for v in image))
    return (i, j, image)


def _carboxylates(graph, aromatic, elements, covalent) -> set:
    """The aromatic C-O bonds of a carbon holding two such oxygens,
    each with no other bond."""
    by_carbon: dict = {}
    for k in aromatic:
        b = graph.bonds[k]
        for c, o in ((b.i, b.j), (b.j, b.i)):
            if (elements[c] == "C" and elements[o] == "O"
                    and covalent[o] == 1):
                by_carbon.setdefault(c, []).append(k)
    return {k for ks in by_carbon.values() if len(ks) == 2 for k in ks}


def _components(near) -> list:
    seen, out = set(), []
    for start in sorted(near):
        if start in seen:
            continue
        seen.add(start)
        members, queue = [], deque([start])
        while queue:
            atom = queue.popleft()
            members.append(atom)
            for other, _k in near[atom]:
                if other not in seen:
                    seen.add(other)
                    queue.append(other)
        out.append(sorted(members))
    return out


def _match_component(members, near, elements, covalent) -> dict:
    """A matching of one component: perfect if there is one, and in an
    odd one perfect but for an atom chosen first."""
    if len(members) % 2 == 0:
        mate = _matching(members, near, skip=None)
        return mate
    lone = [a for a in members
            if elements[a] in ("N", "P") and covalent[a] == 2]
    rest = [a for a in members if a not in set(lone)]
    best: dict = {}
    for skip in (lone + rest)[:_TRIES]:
        mate = _matching(members, near, skip=skip)
        if len(mate) == len(members) - 1:
            return mate
        if len(mate) > len(best):
            best = mate
    return best


def _matching(members, near, skip) -> dict:
    """``atom -> (partner, bond)``: greedily, then grown by alternating
    paths, searched breadth first.  Without blossoms, so exact where
    the component less ``skip`` has no odd cycle, which is every
    aromatic system but a few like azulene."""
    mate: dict = {}
    for atom in members:
        if atom == skip or atom in mate:
            continue
        for other, k in near[atom]:
            if other != skip and other not in mate and other != atom:
                mate[atom], mate[other] = (other, k), (atom, k)
                break
    for atom in members:
        if atom != skip and atom not in mate:
            _augment(atom, near, mate, skip)
    return mate


def _augment(root, near, mate, skip) -> bool:
    """Match ``root`` by flipping an alternating path from it to a
    free atom, if one is found."""
    via: dict = {}                  # odd atom -> (even atom, bond)
    even = {root}
    queue = deque([root])
    while queue:
        atom = queue.popleft()
        for other, k in near[atom]:
            if other == skip or other in even or other in via:
                continue
            via[other] = (atom, k)
            if other not in mate:
                x, bond, y = other, k, atom
                while True:
                    old = mate.get(y)
                    mate[x], mate[y] = (y, bond), (x, bond)
                    if old is None:
                        return True
                    x = old[0]
                    y, bond = via[x]
            beyond = mate[other][0]
            if beyond not in even:
                even.add(beyond)
                queue.append(beyond)
    return False
