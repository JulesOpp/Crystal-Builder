"""
xtal.core.kekule
================
The cell's bonds as single, double and triple ones, and the formal
charges that follow -- once, over the whole cell.

A drawing program reads a bond of order 1.5 as single, so a ring has
to be handed over as one of its Kekule structures, and an atom's
formal charge is only defined once it is.  Both are decided here on
the P1 cell's bond graph, never on one view of it: a view cuts rings
and ligands, and a choice made on what it happens to show came out
differently for each ring numbering of ZIF-8's imidazolate, and
stripped the metals of HKUST-1 while keeping their carboxylates' -1.

Nothing is perceived.  Which atoms are bonded is the stored graph's,
and how many pi bonds an atom's shape lets it carry is what
:func:`xtal.core.bonding.pi_capacity` says (or, without it, what the
stored orders imply).  Where the pi bonds go is then chosen as one
problem, not as a rule per kind of group -- each rule missed a case:

- Every atom that can carry a pi bond is a vertex (an sp atom, two),
  and every bond between two of them an edge, whatever order it was
  stored at: a ring's, a carboxylate's, a link between rings, a nitro
  group's.  A bond whose order the user set is kept, and spends its
  atoms' valence.
- Each way of leaving an atom has a cost: nothing for a neutral atom
  with its valence made up, a little for a charge the chemistry
  expects (an oxygen's -1 on a metal), more for one it does not (an
  N- held by nothing), and most for an atom left a bond short.  Only
  the order of the costs matters: the structure chosen is the
  cheapest in that order -- no atom short if any structure has none,
  then the fewest unexpected charges, and so on down.
- That is a matching with a weight on each vertex, and its greedy
  solution is exact (the vertices a matching can cover form a
  matroid).  Each vertex is covered in turn by Edmonds' search, which
  shrinks an odd cycle as it meets one, so azulene and fluoranthene
  are no special case.  How many doubles there are and what each
  charge costs do not depend on how the atoms are numbered.
- Of the structures that cost the same, the one drawn has its pi
  bonds on the bonds stored at the higher order and, among those, the
  shorter ones (:func:`_exchange`): tub cyclooctatetraene's and a
  dimerised polyacetylene's doubles on their short links.  The
  numbering or the cell chosen can still decide two things: a tie,
  structures within :data:`_BETTER` (0.02 A summed) of each other --
  benzene's two, the nitrogen of a triazolate that holds its -1, a
  chain whose links differ that little until a supercell adds them
  up; and a better structure reached only round an alternating cycle
  longer than :data:`_REACH` (12 bonds), which is not looked for.
  The number of doubles and the charges' cost never depend on it.
- The charges follow from each atom's bonds (:data:`VALENCES`,
  :data:`CHARGED`).  Two atoms are read from what they are bonded to
  as well: a lone oxygen on one metal known for a terminal oxo, and
  closer to it than any water or hydroxide, is that oxo, O2-
  (:func:`_oxo`); and a carbon on a metal whose own bonds are two,
  to nitrogens that each have three, is an N-heterocyclic (or
  diamino) carbene (:func:`_carbenes`).
- An atom's bonds are counted by how much of each partner is there
  whenever the atom is (:func:`_present`): a water with one hydrogen
  over two half sites has two, not H3O+'s three, and an ion pair at
  half occupancy is whole.  A count that is not whole is read with
  each partly occupied partner there and not (:func:`_read`); where
  the readings differ -- a hydroxide's hydrogen at half occupancy --
  the atom's charge is unknown, and none is guessed in the cell.  So
  are the charges of a pi system with an atom whose pi bonds could go
  to either of two alternatives, a nitrile N split over two sites.
- A metal's state is taken from the cell's balance only where nothing
  else is unknown: no atom a bond short, no metal with a bond drawn
  double or more (a V=O the user set, whose ligands' share of the
  charge is not the matching's to say), no hydroxide or amide on one
  metal, which an aqua or ammine whose hydrogen the file left out
  looks the same as, and no charge on a partly occupied site.

Three preferences are aromaticity, and cannot be priced atom by atom:
a five-membered ring of carbon and two-bond nitrogen holds one lone
pair on a nitrogen a metal holds (an azolate, BBTA, a metalloporphyrin,
where a perfect matching would draw a neutral quinoid); a six-membered
ring keeps its sextet by leaving a phenolate oxygen on a metal single
(DOBDC, a catecholate, which would otherwise be drawn as a quinone);
and a three-bond nitrogen in a six-membered ring is a pyridinium (a
viologen, which would otherwise be drawn reduced).

A sulfur, phosphorus or halogen centre takes the doubles to its
terminal oxygens its valence asks for first (a sulfonate's two S=O),
since its valences are not one after another and no vertex can say so.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

from xtal.core import elements as el

#: The bond-order sums an element makes when neutral.
VALENCES = {
    "H": (1,), "D": (1,), "B": (3,), "C": (4,), "Si": (4,), "N": (3,),
    "P": (3, 5), "As": (3, 5), "O": (2,), "S": (2, 4, 6),
    "Se": (2, 4, 6), "Te": (2, 4, 6), "F": (1,), "Cl": (1, 3, 5, 7),
    "Br": (1, 3, 5, 7), "I": (1, 3, 5, 7)}
#: The charged states, as bond-order sum -> formal charge.  Which of
#: them an atom may be put in is :func:`_formal`'s.
CHARGED = {
    "C": {3: -1}, "N": {4: 1, 2: -1}, "O": {3: 1, 1: -1, 0: -2},
    "S": {3: 1, 1: -1, 0: -2}, "Se": {1: -1, 0: -2}, "B": {4: -1},
    "P": {4: 1, 6: -1}, "As": {4: 1, 6: -1}, "Si": {5: -1, 6: -2},
    "F": {0: -1}, "Cl": {0: -1}, "Br": {0: -1}, "I": {0: -1}}
#: Valence electrons of the centres that take doubles to their
#: terminal oxygens before the rest is matched.
_CENTRES = {"S": 6, "Se": 6, "Te": 6, "P": 5, "As": 5, "Cl": 7,
            "Br": 7, "I": 7}
#: The atoms a metal's single bond is dative from.
DONORS = frozenset({"N", "P", "O", "S", "F", "Cl", "Br", "I"})
HALOGENS = frozenset({"F", "Cl", "Br", "I"})
#: The states each metal is found in besides its common one, for a
#: state worked out from the cell's balance.  A metal not here has
#: only its common state.
KNOWN_STATES = {
    "Ti": (2, 3, 4), "V": (2, 3, 4, 5), "Cr": (2, 3),
    "Mn": (2, 3, 4),
    "Fe": (2, 3), "Co": (2, 3), "Cu": (1, 2), "Mo": (3, 4, 5, 6),
    "W": (4, 5, 6), "Nb": (3, 4, 5), "Ru": (2, 3), "Rh": (1, 3),
    "Pd": (2, 4), "Ir": (1, 3, 4), "Pt": (2, 4), "Au": (1, 3),
    "Hg": (1, 2), "Tl": (1, 3), "In": (1, 3), "Sn": (2, 4),
    "Pb": (2, 4), "Sb": (3, 5), "Ce": (3, 4), "Eu": (2, 3),
    "Sm": (2, 3), "Yb": (2, 3), "Tb": (3, 4), "U": (4, 6)}
#: The metals a lone oxygen is found doubly bonded to, and how short
#: that bond is at most: a vanadyl's V=O is 1.59 A, its waters 2.0 A
#: and more, and a hydroxide whose hydrogen is missing over 1.85 A.
OXO_METALS = frozenset({"Ti", "V", "Cr", "Mn", "Nb", "Mo", "Tc", "Ru",
                        "Ta", "W", "Re", "Os"})
OXO_LENGTH = 1.75

#: The cost of an atom left a bond short, per bond: above any charge.
SHORT = 1000
#: What a charge the matching may choose costs, on a metal or off one.
#: A pi bond never makes the others (B-, P-, Si2-): only sigma bonds do.
_CHARGE_COST = {("N", -1): (64, 16), ("O", -1): (32, 8),
                ("S", -1): (32, 8), ("Se", -1): (32, 8),
                ("N", 1): (4, 4), ("C", -1): (128, 128),
                ("O", 1): (128, 128)}
#: The three aromatic preferences, below every charge.
_LONE_PAIR = 2         # a five-ring's lone pair on a metal-held N
_PHENOLATE = 2         # a six-ring's phenolate O on a metal, single
_PYRIDINIUM = 1        # a six-ring's three-bond N, a pyridinium
#: Among structures of one cost: a step of stored order (1 to 1.5 to
#: 2) is worth more than any difference of length, and a structure is
#: only exchanged for one whose bonds are this much better in all,
#: in Angstrom -- not for a refinement's noise.
_ORDER_SCORE = 100.0
_BETTER = 0.02
#: The longest alternating cycle an exchange looks along: a ring of
#: eight, or a naphthalene's perimeter and a little more.
_REACH = 12
_TOL = 1e-6
#: How near a whole number a count of bonds over partly occupied
#: partners must come: the tolerance :func:`_fractions` reads to.
_WHOLE = 2e-3


@dataclass
class Cell:
    """The cell's chemistry, as a drawing writes it."""

    #: Per graph bond, as written: 1.0, 2.0 or 3.0 where it is a
    #: choice, and any other bond its stored order.
    orders: np.ndarray
    #: Per graph bond, whether it is a donor's bond to a metal.
    dative: np.ndarray
    #: Per P1 atom, how many bonds that are not dative it makes.
    covalent: np.ndarray
    #: Per P1 atom: the formal charge written, or ``None``.
    charges: list
    #: Per P1 atom: its oxidation state, the file's or a metal's
    #: common one where that was kept, or ``None``.
    states: list
    #: ``(element, state)`` for each metal given a state the file did
    #: not: its common one, or the one the balance asks.
    assumed: tuple = ()
    #: The cell's charge with the guessed charges, when that was not
    #: zero and so none of them were written; else ``None``.
    unbalanced: int | float | None = None
    #: Per P1 atom, whether it is a bond short with its charge, so a
    #: drawing of it with every bond present still is.
    short: np.ndarray = field(default_factory=lambda: np.zeros(0, bool))
    #: The elements of :attr:`assumed` whose state is the one the
    #: cell's balance asks, not their common one.
    from_balance: tuple = ()
    #: Why a metal's state was not taken from the balance that would
    #: have given one, ``(why, atoms)``: ``"short"``, atoms a bond
    #: short; ``"hydroxide"``, a hydroxide or amide on one metal, as an
    #: aqua missing a hydrogen is; ``"partial"``, charges on partly
    #: occupied sites.
    withheld: tuple = ()
    #: The metals given no state because a bond of their own is drawn
    #: double or more: how much of the bond's charge is the metal's
    #: is not read from a count.
    unstated: tuple = ()
    #: How many atoms' bonds, counted by how much of each partner is
    #: there with them, do not come to a whole number: their charge
    #: is unknown, and so no charge was guessed anywhere in the cell.
    unresolved: int = 0
    #: Per P1 atom, its site's occupancy as the fraction a file writes.
    weights: np.ndarray = field(default_factory=lambda: np.ones(0))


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


def of_cell(graph, orders, elements, stated, common, *, capacity=None,
            occupancy=None, lengths=None) -> Cell:
    """The whole cell's Kekule orders and formal charges.

    ``stated`` is each P1 atom's whole-number charge from the file, or
    ``None``; ``common`` maps a metal to its common oxidation state;
    ``capacity`` is how many pi bonds each atom's shape allows, and
    ``occupancy`` each atom's site occupancy, by which the balance is
    counted; ``lengths`` each graph bond's length in Angstrom, which
    decides between structures that cost the same.

    A charge the file states is written; on a covalent atom whose
    bonds say otherwise -- quartz's O2- -- it is an oxidation state
    and kept as one.  The guessed charges are decided once over the
    cell: if it is neutral they are all written, and otherwise none of
    them -- the metals' nor the ligands' -- unless one metal's state
    is all that is in question and the balance gives a known one.
    Each atom's bonds are counted by occupancy (:func:`_read`).
    """
    n = len(elements)
    orders = np.asarray(orders, float)
    dative = np.array([dative_side(elements[b.i], elements[b.j], o)
                       is not None
                       for b, o in zip(graph.bonds, orders, strict=True)],
                      bool)
    weights = (np.ones(n) if occupancy is None
               else _fractions(occupancy))
    present = _present(graph, weights)
    carbene = _carbenes(graph, elements, orders, dative, present)
    marker = [el.is_dummy(s) for s in elements]
    covalent, on_metals = np.zeros(n, int), np.zeros(n, int)
    sigma = np.zeros(n)
    held_by: dict = {}
    for k, (b, d) in enumerate(zip(graph.bonds, dative, strict=True)):
        if marker[b.i] or marker[b.j]:
            continue
        counts = on_metals if d else covalent
        counts[b.i] += 1
        counts[b.j] += 1
        if d:
            for x, y in ((b.i, b.j), (b.j, b.i)):
                held_by.setdefault(x, set()).add(y)
        else:
            np.add.at(sigma, [b.i, b.j], present[k])
    stated = list(stated)
    # The matching spends what each atom's count by occupancy allows,
    # so a C-H split over two half sites keeps its ring's double; an
    # atom whose count is not whole is matched as drawn.
    whole = np.array([_whole(s) for s in sigma], bool)
    counts = np.where(whole, np.round(sigma), covalent).astype(int)
    scale = np.where(whole[[[b.i, b.j] for b in graph.bonds]], present,
                     1.0) if graph.bonds else present
    written, pi, mixed = _kekulize(graph, orders, elements, dative,
                                   counts, held_by, stated, capacity,
                                   lengths, carbene, scale)
    own: list = [[] for _ in range(n)]
    triple, multiple = np.zeros(n, bool), np.zeros(n, bool)
    for k, (b, o, d) in enumerate(zip(graph.bonds, written, dative,
                                      strict=True)):
        if d or marker[b.i] or marker[b.j]:
            continue
        for x, y, w in ((b.i, b.j, present[k, 0]),
                        (b.j, b.i, present[k, 1])):
            own[x].append((float(o), float(w), elements[y]))
        triple[[b.i, b.j]] |= o > 2.5
        if o > 1.5 + _TOL:
            multiple[b.i] = multiple[b.j] = True

    oxo = _oxo(graph, elements, dative, covalent, held_by, lengths)
    charges, states, guessed = [None] * n, list(stated), [False] * n
    unresolved, low = np.zeros(n, bool), np.zeros(n, bool)
    unstated: set = set()
    elemental = all(is_metal(s) or marker[a]
                    for a, s in enumerate(elements))
    for atom, symbol in enumerate(elements):
        if marker[atom]:
            continue
        if is_metal(symbol):
            state = stated[atom]
            if state is None and multiple[atom]:
                unstated.add(symbol)
            elif (state is None and not elemental
                    and (on_metals[atom] or covalent[atom] == 0)
                    and common.get(symbol) is not None):
                state = states[atom] = common[symbol]
                guessed[atom] = True
            charges[atom] = state or None
            continue
        charge, low[atom] = _read(
            symbol, own[atom], atom in carbene, atom in oxo,
            on_metals[atom], bool(triple[atom]), bool(pi[atom]))
        unresolved[atom] = ((charge is _UNKNOWN or atom in mixed)
                            and stated[atom] is None)
        charge = None if charge is _UNKNOWN else charge
        if stated[atom] is not None and (covalent[atom] == 0
                                         or stated[atom] == charge):
            charge = stated[atom]
        elif charge:
            guessed[atom] = True
        charges[atom] = charge or None

    total = sum(c * w for c, w in zip(charges, weights, strict=True)
                if c)
    unknown = int(np.count_nonzero(unresolved))
    unbalanced, balance, withheld = None, (), ()
    if unknown or (abs(total) > 1e-3 and any(guessed)):
        if not (unknown or unstated):
            balance = _from_balance(elements, charges, guessed, weights,
                                    total, covalent)
        # A charge nobody knows would be handed to the metal by the
        # balance: an oxo read as nothing made a vanadyl's V(IV) a
        # V(II), an aqua with one hydrogen left out a Cr(III) a Cr(IV),
        # as a hydroxide does, and half a sulfate a Cu(II) a Cu(I).
        if balance:
            short = _short(charges, low, unresolved)
            protic = [a for a, q in enumerate(charges)
                      if q and q < 0 and elements[a] in ("O", "N", "S")
                      and len(held_by.get(a, ())) == 1
                      and {"H", "D"} & {p for _o, _w, p in own[a]}]
            halves = [a for a, q in enumerate(charges)
                      if q and weights[a] < 1 - _TOL]
            withheld = (("short", int(np.count_nonzero(short)))
                        if short.any() else
                        ("hydroxide", len(protic)) if protic else
                        ("partial", len(halves)) if halves else ())
            balance = () if withheld else balance
        for atom, state in balance:
            charges[atom] = states[atom] = state
        if not balance:
            if not unknown:
                unbalanced = (int(round(total))
                              if abs(total - round(total)) < 1e-3
                              else round(float(total), 2))
            for atom in range(n):
                if guessed[atom]:
                    charges[atom] = None
                    states[atom] = stated[atom]
    assumed = sorted({(elements[a], states[a]) for a in range(n)
                      if guessed[a] and is_metal(elements[a])
                      and states[a] is not None})
    return Cell(orders=written, dative=dative, covalent=covalent,
                charges=charges, states=states, assumed=tuple(assumed),
                unbalanced=unbalanced,
                short=_short(charges, low, unresolved),
                from_balance=tuple(sorted({elements[a]
                                           for a, _s in balance})),
                withheld=withheld if unbalanced is not None else (),
                unstated=tuple(sorted(unstated)), unresolved=unknown,
                weights=weights)


#: What :func:`_read` returns for an atom whose readings disagree.
_UNKNOWN = object()


def _short(charges, low, unresolved) -> np.ndarray:
    """Per atom, whether it is a bond short with the charge it has."""
    return np.array([c is None for c in charges], bool) & low & ~unresolved


def _read(symbol, own, carbene, oxo, on_metals, triple, pi):
    """``(charge, low)``: the formal charge an atom's own bonds
    ``[(order, present, partner)]`` give it, 0 for none, and whether
    they are fewer than its valence asks.

    Counted by how much of each partner is there whenever the atom is.
    A count that is not whole is read with each set of its partly
    present partners there and not; where every reading is the same --
    a bond short counting as no charge, as for a hydrogen the file left
    out -- that is the charge, and where they differ :data:`_UNKNOWN`.
    A ring C-H at half occupancy is a C-H or a carbon a bond short,
    charged by nothing either way; a hydroxide's O-H at half occupancy
    is OH- or a bare oxygen, and not known."""
    sigma = sum(w for _o, w, _p in own)
    used = sum(o * w for o, w, _p in own)
    whole = [(o, p) for o, w, p in own if w > 1 - _TOL]
    part = [(o, p) for o, w, p in own if w <= 1 - _TOL]
    if _whole(sigma) and _whole(used):
        sets = [(round(used), round(sigma), [p for _o, _w, p in own])]
    elif len(part) <= 6:
        sets = [(sum(o for o, _p in b), len(b), [p for _o, p in b])
                for mask in range(1 << len(part))
                for b in [whole + [x for i, x in enumerate(part)
                                   if mask >> i & 1]]]
    else:
        return _UNKNOWN, False
    floor = 2 if carbene else min(VALENCES.get(symbol, (0,)))
    seen = {0 if carbene and used == 2 else -2 if oxo else
            _formal(symbol, used, sigma, on_metals, triple, pi,
                    partners) or 0 for used, sigma, partners in sets}
    low = symbol in VALENCES and min(u for u, _s, _p in sets) < floor
    return (seen.pop() or None, low) if len(seen) == 1 else (_UNKNOWN,
                                                              False)


def _present(graph, weights) -> np.ndarray:
    """Per bond, how much of each end's partner is there whenever that
    end is: ``min(1, partner's occupancy / its own)``.  A half hydrogen
    is wholly there for a half-occupied oxygen, and half there for a
    whole one, so a water whose hydrogen is split over two half sites
    has two bonds, not three."""
    out = np.ones((len(graph.bonds), 2))
    for k, b in enumerate(graph.bonds):
        wi, wj = float(weights[b.i]), float(weights[b.j])
        out[k] = (min(1.0, wj / wi) if wi > 0 else 1.0,
                  min(1.0, wi / wj) if wj > 0 else 1.0)
    return out


def _whole(count) -> bool:
    return abs(count - round(count)) < _WHOLE


def _carbenes(graph, elements, orders, dative, present) -> set:
    """The carbons that are an N-heterocyclic carbene's on a metal,
    their metal bonds then made dative.  Such a carbon has two bonds of
    its own, both to a nitrogen with three of its own (substituted, or
    an N-H), and gives a lone pair to the metal; read as a carbon with
    three bonds, it took a C=N and made its ring an imidazolium.  A
    nitrogen with two is an aryl's ring nitrogen: a pyrimidin-2-yl's or
    an imidazol-2-yl's carbon on mercury is the metal's own bond.  A
    nitrogen's bonds are counted by how much of each partner is there
    with it: an N-H split over two half sites is one."""
    near: dict = {}
    for k, b in enumerate(graph.bonds):
        for x, y, w in ((b.i, b.j, present[k, 0]),
                        (b.j, b.i, present[k, 1])):
            near.setdefault(x, []).append((elements[y], k, y, w))
    out = set()
    for atom, bonds in near.items():
        metals = [k for s, k, _y, _w in bonds if is_metal(s)
                  and abs(float(orders[k]) - 1.0) < _TOL]
        rest = [y for s, _k, y, _w in bonds if not is_metal(s)]
        if (elements[atom] == "C" and metals
                and [elements[y] for y in rest] == ["N", "N"]
                and all(abs(sum(w for s, _k, _z, w in near[y]
                                if not is_metal(s)) - 3) < _WHOLE
                        for y in rest)):
            out.add(atom)
            dative[metals] = True
    return out


def _oxo(graph, elements, dative, covalent, held_by, lengths) -> set:
    """The lone oxygens on one metal that are its terminal oxo, O2-:
    the metal one known for it (:data:`OXO_METALS`) and the bond
    shorter than :data:`OXO_LENGTH`, well under any water's or
    hydroxide's on it.  Without lengths, none."""
    if lengths is None:
        return set()
    out = set()
    for k, b in enumerate(graph.bonds):
        for o, m in ((b.i, b.j), (b.j, b.i)):
            if (dative[k] and elements[o] == "O" and covalent[o] == 0
                    and len(held_by.get(o, ())) == 1
                    and elements[m] in OXO_METALS
                    and float(lengths[k]) < OXO_LENGTH):
                out.add(o)
    return out


def _formal(symbol, used, covalent, on_metals, triple, pi, partners):
    """The formal charge an atom's bonds give it, 0 when neutral, or
    ``None`` when they give it none it can be in here.

    A lone pair's -1 needs a reason to be there rather than a missing
    hydrogen: a metal, a conjugated system, or a partner that is not
    carbon or hydrogen (a sulfonate's S, a nitro or N-oxide N).  A
    bare oxygen bridging metals is an oxide, and on one metal is a
    water or hydroxide whose hydrogens the file left out.  A carbon is
    an anion only as a cyanide's or an isocyanide's, and an oxygen a
    cation as a carbon monoxide's or with three bonds (H3O+).
    """
    if symbol not in VALENCES:
        return None
    if abs(used - round(used)) > _TOL:
        return None
    used = int(round(used))
    if used in VALENCES[symbol]:
        return 0
    charge = CHARGED.get(symbol, {}).get(used)
    if charge is None:
        return None
    if symbol in HALOGENS:
        return charge if (on_metals or covalent == 0) else None
    if used == 0:
        return charge if on_metals >= 2 else None
    if symbol == "C" or (symbol == "O" and charge > 0):
        # A cyanide's C-, a carbon monoxide's O+; and an oxygen with
        # three bonds of its own to H or C, a hydronium's or an
        # oxonium's -- not a disorder's waters drawn over each other.
        three = (symbol == "O" and covalent == 3
                 and all(p in ("H", "D", "C") for p in partners))
        return charge if triple or three else None
    if charge < 0 and symbol in ("N", "O", "S", "Se"):
        home = (on_metals or pi
                or any(p not in ("C", "H", "D") for p in partners))
        return charge if home else None
    return charge


def _fractions(occupancy) -> np.ndarray:
    """Occupancies as the fractions a file writes to three places --
    0.167 as 1/6, 0.333 as 1/3 -- so that 48 chlorides at 0.167 are
    the eight they are, not 8.016."""
    occupancy = np.asarray(occupancy, float)
    whole = np.round(occupancy * 24) / 24
    return np.where(np.abs(whole - occupancy) < 2e-3, whole, occupancy)


def _from_balance(elements, charges, guessed, weights, total,
                  covalent) -> list:
    """``[(atom, state)]`` for the one metal whose state the balance
    settles, or ``[]``.

    Only when every other charge is settled -- the file's, a ligand's,
    a metal found in one state only -- and the one metal left is
    found in the whole state that makes the cell neutral, counted by
    occupancy; never for a metal with a bond of its own (to carbon),
    whose charge on the page is not its oxidation state: PhHgCl came
    out Hg(I).
    """
    if any(g and is_metal(elements[a]) and covalent[a]
           for a, g in enumerate(guessed)):
        return []
    open_ = {elements[a] for a, g in enumerate(guessed)
             if g and is_metal(elements[a])
             and len(KNOWN_STATES.get(elements[a], ())) > 1}
    if len(open_) != 1:
        return []
    (metal,) = open_
    atoms = [a for a, g in enumerate(guessed)
             if g and elements[a] == metal]
    state = charges[atoms[0]] - total / sum(weights[a] for a in atoms)
    if (abs(state - round(state)) > 1e-6
            or int(round(state)) not in KNOWN_STATES[metal]):
        return []
    return [(a, int(round(state))) for a in atoms]


# ----------------------------------------------------------------------
#  KEKULE
# ----------------------------------------------------------------------

def _kekulize(graph, orders, elements, dative, covalent, held_by,
              stated, capacity, lengths, carbene, scale):
    """``(orders, pi, mixed)``: the bond orders as written, per atom
    whether it is part of a pi system -- see the module's account --
    and the atoms of a pi system with split alternatives in it.
    ``covalent`` is each atom's count of bonds of its own and ``scale``
    per bond how much each end counts it, by occupancy."""
    n = len(elements)
    on_metals = [len(held_by.get(a, ())) for a in range(n)]
    out = np.ones(len(orders))
    fixed = np.zeros(len(orders), bool)
    for k, b in enumerate(graph.bonds):
        if dative[k] or _stated(b):
            out[k] = orders[k]
            fixed[k] = True
    cap = _capacity(graph, orders, elements, dative, capacity)
    centres, unsure = _centres(graph, elements, covalent, on_metals,
                               dative, fixed, out, scale)
    base, spent = np.zeros(n), np.zeros(n)
    for k, b in enumerate(graph.bonds):
        if not dative[k]:
            np.add.at(base, [b.i, b.j], out[k] * scale[k])
            if fixed[k]:
                np.add.at(spent, [b.i, b.j],
                          max(0.0, out[k] - 1.0) * scale[k])
    slots = np.maximum(cap - np.round(spent).astype(int), 0)
    slots[centres] = 0
    slots[sorted(carbene)] = 0
    takes = np.array([s not in ("H", "D") and not is_metal(s)
                      and not el.is_dummy(s) for s in elements], bool)
    near: dict = {}
    for k, b in enumerate(graph.bonds):
        if (fixed[k] or b.i == b.j or not (slots[b.i] and slots[b.j])
                or not (takes[b.i] and takes[b.j])):
            continue
        t = tuple(int(v) for v in b.image)
        near.setdefault(b.i, []).append((b.j, k, t))
        near.setdefault(b.j, []).append((b.i, k, tuple(-v for v in t)))
    costs = {a: _costs(elements[a], int(covalent[a]), round(base[a]),
                       int(slots[a]), on_metals[a], stated[a])
             for a in near}
    near = {a: [e for e in edges if costs[e[0]]]
            for a, edges in near.items() if costs[a]}
    near = {a: edges for a, edges in near.items() if edges}
    pi = np.zeros(n, bool)
    pi[list(near)] = True
    score = _scores(graph, orders, elements, lengths)
    # An atom with two partners there only part of the time it is -- a
    # nitrile N split over two half sites -- has its pi bonds in either
    # alternative, and a matching gives one to each: neither.  Its
    # system's charges are not known.
    split = {a for a, edges in near.items()
             if sum(scale[k][int(graph.bonds[k].i != a)] < 1 - _TOL
                    for _o, k, _t in edges) > 1}
    mixed: set = set(unsure)
    for members in _components(near):
        if split.intersection(members):
            mixed.update(members)
        for k, extra in _match(members, near, costs, elements, covalent,
                               held_by, stated, score).items():
            out[k] += extra
    return out, pi, mixed


def _scores(graph, orders, elements, lengths) -> np.ndarray:
    """Per bond, how much a pi bond is wanted on it, among structures
    that cost the same: first by the order it was stored at (2 over
    1.5 over 1), then by how short it is against its atoms' covalent
    radii.  Tub cyclooctatetraene and a dimerised polyacetylene are
    each two structures of one cost, and without this which one was
    drawn followed the numbering -- the doubles on the long bonds for
    one of them, and on the short ones in a supercell."""
    out = np.zeros(len(graph.bonds))
    for k, b in enumerate(graph.bonds):
        out[k] = _ORDER_SCORE * min(2.0 * (float(orders[k]) - 1.0), 4.0)
        if lengths is not None:
            out[k] -= float(lengths[k]) - (
                el.covalent_radius(elements[b.i])
                + el.covalent_radius(elements[b.j]))
    return out


def _stated(bond) -> bool:
    """Whether the user set this bond's order -- kept as it is -- and
    not to aromatic, which still asks where its doubles go."""
    order = float(bond.order)
    said = bond.stated or (bond.explicit and abs(order - 1.0) > _TOL)
    return said and abs(order - 1.5) > _TOL


def _capacity(graph, orders, elements, dative, capacity) -> np.ndarray:
    """Pi bonds per atom: what its shape allows, and at least what its
    stored orders already spend -- an order held from an earlier
    geometry, an aromatic bond the user drew."""
    shape = (np.zeros(len(elements), int) if capacity is None
             else np.asarray(capacity, int))
    spent = np.zeros(len(elements), int)
    for k, b in enumerate(graph.bonds):
        o = float(orders[k])
        if dative[k] or o < 1 + _TOL:
            continue
        step = 1 if abs(o - 1.5) < _TOL else int(round(o)) - 1
        for a in (b.i, b.j):
            spent[a] = (max(spent[a], 1) if step == 1 and o < 2
                        else spent[a] + step)
    return np.maximum(shape, np.minimum(spent, 2))


def _centres(graph, elements, covalent, on_metals, dative, fixed,
             out, scale) -> list:
    """Give each S, P or halogen centre with three or more bonds the
    doubles to its terminal oxygens that make its bonds and lone pairs
    a tetrahedron -- a sulfonate's two S=O, a phosphate's P=O, a
    perchlorate's three Cl=O -- and fix them.  An oxygen a metal holds
    is left the single one when there is a choice.  A bond counts by
    how much of its partner is there whenever the centre is, as in
    :func:`_present`: a methyl split over two half sites is one bond
    of a phosphonate's, not two.  A terminal atom there only part of
    the time its centre is -- a sulfate O split over two half sites --
    leaves which of them hold the doubles unread: no double is given,
    and the centre and its terminal atoms are returned as unresolved.
    ``(centres, unresolved)``."""
    ends: dict = {}
    used: dict = {}
    split: set = set()
    for k, b in enumerate(graph.bonds):
        if dative[k]:
            continue
        for side, (x, t) in enumerate(((b.i, b.j), (b.j, b.i))):
            if elements[x] not in _CENTRES or covalent[x] < 3:
                continue
            used[x] = used.get(x, 0.0) + (out[k] if fixed[k] else
                                          1.0) * scale[k][side]
            if elements[t] not in ("O", "S", "Se") or covalent[t] != 1:
                continue
            if scale[k][side] < 1 - _TOL:
                split.add(x)
            if not fixed[k]:
                ends.setdefault(x, []).append((on_metals[t] > 0, t, k))
    unsure: set = set()
    for x, terminal in ends.items():
        if x in split:
            unsure.update([x] + [t for _h, t, _k in terminal])
            continue
        wanted = round(_CENTRES[elements[x]]
                       - 2 * max(0, 4 - int(covalent[x])) - used[x])
        for rank, (_held, _t, k) in enumerate(sorted(terminal)):
            out[k] = 2.0 if rank < wanted else 1.0
            fixed[k] = True
    return list(used), unsure


def _costs(symbol, sigma, base, slots, on_metals, stated) -> list:
    """What leaving the atom with 0, 1, ... pi bonds costs, as far as
    each further one is worth less than the last -- ``[]`` for an atom
    that takes none: an O or S with two bonds, a three-bond B, a
    four-bond N or C.  A charge the file states is the one its bonds
    are made to give it, where they can."""
    reach = range(base, base + slots + 1)
    wanted = [u for u in reach
              if stated is not None and _formal_of(symbol, u) == stated]
    out = []
    for used in reach:
        out.append(SHORT * min(abs(used - u) for u in wanted) if wanted
                   else _cost(symbol, sigma, used, on_metals))
    while len(out) > 1 and out[-1] >= SHORT and out[-1] > out[-2]:
        out.pop()
    gains = [out[s] - out[s + 1] for s in range(len(out) - 1)]
    for s in range(1, len(gains)):
        if gains[s] > gains[s - 1]:
            out = out[:s + 1]
            break
    return out if len(out) > 1 else []


def _formal_of(symbol, used) -> int | None:
    if used in VALENCES.get(symbol, ()):
        return 0
    return CHARGED.get(symbol, {}).get(used)


def _cost(symbol, sigma, used, on_metals) -> int:
    """What an atom with ``used`` bonds costs: nothing neutral, a
    charge's cost, or :data:`SHORT` for each bond it is from a state
    it can be in.  A carbon's -1 and an oxygen's +1 are a cyanide's
    and a carbon monoxide's: only on an atom with one other bond."""
    def possible(q):
        if (symbol, q) not in _CHARGE_COST:
            return False
        return sigma == 1 or not (symbol == "C" or symbol == "O" and q > 0)

    allowed = {u: q for u, q in CHARGED.get(symbol, {}).items()
               if possible(q)}
    if used in VALENCES.get(symbol, ()):
        return 0
    if used in allowed:
        return _CHARGE_COST[(symbol, allowed[used])][1 if on_metals
                                                     else 0]
    valid = list(VALENCES.get(symbol, ())) + list(allowed)
    return SHORT * (min(abs(used - u) for u in valid) if valid else 1)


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
            for other, _k, _t in near[atom]:
                if other not in seen:
                    seen.add(other)
                    queue.append(other)
        out.append(sorted(members))
    return out


def _match(members, near, costs, elements, covalent, held_by,
           stated, score) -> dict:
    """``{bond: pi bonds}`` for one pi system: its cheapest structure.

    Each atom is one vertex per pi bond it may take, weighted by what
    covering it saves (the steps of its costs).  A step that costs
    instead -- a three-bond N made N+ -- is a vertex that must be
    covered, with a partner of its own of that weight: covered by the
    partner, the atom stays as it was.  A ring's lone pair is one
    partner shared by the nitrogens that may hold it.  Of the
    structures that cost the least, the one whose pi bonds lie on the
    bonds ``score`` prefers is taken (:func:`_exchange`).
    """
    weight, adj = [], []

    def vertex(w):
        weight.append(w)
        adj.append([])
        return len(weight) - 1

    def join(u, v, bond=-1):
        adj[u].append((v, bond))
        adj[v].append((u, bond))

    costs = dict(costs)
    lone = _aromatic(members, near, costs, elements, covalent,
                     held_by, stated)
    slots: dict = {}
    for atom in members:
        steps = costs[atom]
        slots[atom] = []
        for gain in sorted((steps[s] - steps[s + 1]
                            for s in range(len(steps) - 1)),
                           reverse=True):
            slots[atom].append(vertex(gain if gain > 0 else SHORT))
            if gain <= 0:
                join(slots[atom][-1], vertex(max(-gain, 1)))
    for atoms, pairs in lone:
        for _ in range(pairs):
            pair = vertex(_LONE_PAIR)
            for atom in atoms:
                weight[slots[atom][0]] = SHORT
                join(slots[atom][0], pair)
    for atom in members:
        for other, k, _t in near[atom]:
            if atom < other:
                for u in slots[atom]:
                    for v in slots[other]:
                        join(u, v, k)

    def value(k):
        return float(score[k]) if k >= 0 else 0.0

    mate = _cheapest(weight, adj, value)
    _exchange(adj, mate, value)
    extra: dict = {}
    for v, m in enumerate(mate):
        if m is not None and m[1] >= 0 and v < m[0]:
            extra[m[1]] = extra.get(m[1], 0) + 1
    return extra


def _aromatic(members, near, costs, elements, covalent, held_by,
              stated) -> list:
    """The three aromatic preferences.  A three-bond N in a six-ring
    has its N+ made free and its neutral state cost a little, and a
    phenolate O on a metal the reverse.  Returned, ``[(nitrogens,
    lone pairs)]``: the metal-held two-bond nitrogens of each five-ring
    of C and two-bond N, and how many lone pairs they may hold.

    One per ring, except round a metal three or more of them chelate
    -- a porphyrin, a phthalocyanine, a corrole.  There the aromatic
    ring is the macrocycle through them, and it holds the lone pairs
    that make its count 4n + 2: a porphyrin's 16 atoms take two, a
    corrole's 15 three.  One per pyrrole would draw a porphyrin -4,
    its meso carbons doubled out to its aryl rings."""
    def ring_atom(a):
        return elements[a] == "C" or (elements[a] == "N"
                                      and covalent[a] == 2)

    def any_ring(a):
        return bool(_rings(a, 6, near, lambda _x: True))

    rings: dict = {}
    for a in members:
        if len(costs[a]) != 2 or stated[a] is not None:
            continue
        if elements[a] == "N" and covalent[a] == 2 and held_by.get(a):
            for ring in _rings(a, 5, near, ring_atom):
                rings.setdefault(ring, []).append(a)
        elif elements[a] == "N" and covalent[a] == 3 and any_ring(a):
            costs[a] = [_PYRIDINIUM, 0]
        elif (elements[a] in ("O", "S") and covalent[a] == 1
              and held_by.get(a)
              and any(any_ring(c) for c, _k, _t in near[a])):
            costs[a] = [0, _PHENOLATE]
    chelated: dict = {}
    for ring in rings:
        for a in rings[ring]:
            for metal in held_by[a]:
                chelated.setdefault(metal, set()).add(a)
    lone, taken = [], set()
    for metal in sorted(chelated):
        atoms = sorted(chelated[metal] - taken)
        if len(atoms) >= 3:
            taken.update(atoms)
            size = _macrocycle(atoms, near)
            lone.append((atoms, (2 - size) % 4))
    for ring in sorted(rings, key=sorted):
        atoms = sorted(set(rings[ring]) - taken)
        if atoms:
            lone.append((atoms, 1))
    return lone


def _macrocycle(atoms, near) -> int:
    """How many atoms the ring through ``atoms`` has, each joined to
    its two nearest by the shortest path between them in the pi
    system: a porphyrin's N4C12, 16."""
    paths = 0
    for a in atoms:
        far = {a: 0}
        queue = deque([a])
        while queue:
            x = queue.popleft()
            for y, _k, _t in near[x]:
                if y not in far:
                    far[y] = far[x] + 1
                    queue.append(y)
        nearest = sorted(far.get(b, 0) for b in atoms if b != a)[:2]
        paths += sum(nearest)
    return paths // 2


def _cheapest(weight, adj, value) -> list:
    """``mate[v]``, ``(partner, bond)`` or ``None``: a matching whose
    covered vertices weigh the most, ``adj[v]`` being ``(u, bond)``.

    Greedy, heaviest vertex first, and exact: the sets of vertices a
    matching covers are a matroid (Edmonds and Fulkerson), so a vertex
    is kept covered if some matching covers it with every one kept
    before it -- which :func:`_cover` finds, or proves there is none.
    Only the order of the weights matters, so the matching chosen is
    the best in that order, and the number covered of each weight is
    the same however the vertices are numbered.  It starts from the
    edges ``value`` prefers, taken best first, so that a chain whose
    bonds alternate in length starts out as it is drawn.
    """
    mate: list = [None] * len(weight)
    order = sorted(range(len(weight)), key=lambda v: (-weight[v], v))
    edges = sorted(((v, u, k) for v in range(len(weight))
                    for u, k in adj[v] if v < u),
                   key=lambda e: (-value(e[2]), e))
    for v, u, k in edges:
        if mate[v] is None and mate[u] is None:
            mate[v], mate[u] = (u, k), (v, k)
    held = [False] * len(weight)
    for v in order:
        held[v] = mate[v] is not None or _cover(v, adj, mate, held)
    return mate


def _exchange(adj, mate, value) -> None:
    """Among the matchings that cover the same vertices as ``mate``,
    move it towards the one whose edges ``value`` prefers.

    Two such matchings differ by alternating cycles.  Each is looked
    for to :data:`_REACH` edges, starting only where an edge not in the
    matching is worth more than the matched one after it -- an
    improving cycle has such a place, so starting nowhere else misses
    none -- and the best are flipped first, until none is better by
    :data:`_BETTER`.  Every flip gains, so it ends.
    """
    while True:
        found: list = []
        for v0, m in enumerate(mate):
            if m is None:
                continue
            for a, k in adj[v0]:
                if (mate[a] is not None and m != (a, k)
                        and value(k) > value(mate[a][1])):
                    _cycles(v0, a, k, adj, mate, value, found)
        if not found:
            return
        found.sort(key=lambda f: (-f[0], f[1]))
        touched: set = set()
        for _gain, path, edges in found:
            if touched.isdisjoint(path):
                touched.update(path)
                for step, k in enumerate(edges):
                    u, w = path[2 * step], path[2 * step + 1]
                    mate[u], mate[w] = (w, k), (u, k)


def _cycles(v0, a1, k1, adj, mate, value, found) -> None:
    """Every alternating cycle that leaves ``v0`` along ``(a1, k1)``
    and comes back along ``v0``'s own matched edge, gaining more than
    :data:`_BETTER`; appended to ``found`` as ``(gain, (v0, a1, b1,
    a2, ...), edges to take between v0-a1, b1-a2, ...)``.  A bond
    parallel to the matched one -- a chain through its own image in a
    two-atom cell -- is a cycle of two."""
    closing = mate[v0][0]
    stack = [(a1, [v0], [k1], value(k1))]
    while stack:
        a, path, edges, gain = stack.pop()
        b, km = mate[a]
        gain -= value(km)
        if a == closing:
            if gain > _BETTER:
                found.append((gain, tuple(path + [a]), tuple(edges)))
            continue
        path = path + [a, b]
        if b in path[:-1] or len(path) > _REACH:
            continue
        for c, kc in adj[b]:
            if c != a and mate[c] is not None and (c == closing
                                                   or c not in path):
                stack.append((c, path, edges + [kc], gain + value(kc)))


def _rings(start, size, near, allowed) -> list:
    """The rings of ``size`` atoms through ``start`` in the pi system,
    every atom ``allowed``, closing with no lattice translation; each
    as a frozenset of atoms."""
    found = set()

    def walk(path, shift):
        for other, _k, image in near[path[-1]]:
            moved = tuple(s + t for s, t in zip(shift, image,
                                                strict=True))
            if len(path) == size:
                if other == start and not any(moved):
                    found.add(frozenset(path))
            elif other not in path and allowed(other):
                walk(path + [other], moved)

    if allowed(start):
        walk([start], (0, 0, 0))
    return list(found)


def _cover(root, adj, mate, held) -> bool:
    """Cover ``root``: flip an alternating path from it to a free
    vertex, or to a covered one that need not stay covered (not
    ``held``, which is then left free).  Edmonds' search: an odd cycle
    met on the way is shrunk to its base."""
    parent: dict = {}               # vertex -> (vertex, bond) reached by
    base: dict = {}
    outer = {root}
    queue = deque([root])

    def at(v):
        return base.get(v, v)

    def lca(a, b):
        seen = set()
        while True:
            a = at(a)
            seen.add(a)
            if mate[a] is None:
                break
            a = parent[mate[a][0]][0]
        while True:
            b = at(b)
            if b in seen:
                return b
            b = parent[mate[b][0]][0]

    def mark(v, top, child, bond, blossom):
        while at(v) != top:
            m = mate[v][0]
            blossom.update((at(v), at(m)))
            parent[v] = (child, bond)
            child = m
            v, bond = parent[m]

    while queue:
        v = queue.popleft()
        if v != root and not held[v]:
            w = mate[v][0]
            mate[v] = None
            _flip(w, parent, mate)
            return True
        for to, k in adj[v]:
            if at(v) == at(to) or (mate[v] is not None
                                   and mate[v][0] == to):
                continue
            if to == root or (mate[to] is not None
                              and mate[to][0] in parent):
                top = lca(v, to)
                blossom: set = set()
                mark(v, top, to, k, blossom)
                mark(to, top, v, k, blossom)
                for x in list(outer) + list(parent):
                    if at(x) in blossom:
                        base[x] = top
                        if x not in outer:
                            outer.add(x)
                            queue.append(x)
            elif to not in parent:
                parent[to] = (v, k)
                if mate[to] is None:
                    _flip(to, parent, mate)
                    return True
                m = mate[to][0]
                outer.add(m)
                queue.append(m)
    return False


def _flip(v, parent, mate) -> None:
    """Flip the alternating path that ends at ``v`` back to the
    search's root."""
    while v is not None:
        u, k = parent[v]
        after = mate[u][0] if mate[u] is not None else None
        mate[v], mate[u] = (u, k), (v, k)
        v = after
