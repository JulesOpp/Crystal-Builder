"""
xtal.mof.oxidation
==================
The oxidation state a metal source states, and the most a node holds.

``TiCl4`` is titanium(IV) and ``titanium`` is any titanium: a formula
or a counted name fixes the state (:func:`of_formula`,
:func:`of_name`), and a source that does not is left open.  A node
holds what its linkers, oxygens and halides can balance
(:func:`held`), and :func:`too_high` says when that is less than the
source states.

**It is a bound, and it is read one way.**  The catalogue's clusters
are cut from crystals that often have no hydrogens, so an oxygen may
be an oxide, a hydroxide or water, and is taken for the oxide; and one
counter-ion is allowed for that is not drawn -- MIL-101's Cr3O(CO2)6
carries one.  A node short of the source's charge even so is short of
it by a whole charge on every metal, or it passes.

The other way is not read.  A node that seems to ask more than the
source states is as a rule an anion with cations in its pores: on the
catalogue's 174 clusters of zinc, cadmium, zirconium and the others
with one state to be in, asking for too much is wrong 21 times and
holding too little never.  So ``TiCl4`` is kept from a titanium(III)
node, and ``TiCl3`` is not kept from a titanium(IV) one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from xtal.core import elements as el

# ======================================================================
#  WHAT A SOURCE STATES
# ======================================================================

#: The charge of each counter-ion :data:`xtal.mof.precedent.ANIONS`
#: reads.
CHARGES = {"ClO4": -1, "BF4": -1, "PF6": -1, "OTf": -1, "acac": -1,
           "OAc": -1, "NO3": -1, "SO4": -2, "CO3": -2, "OH": -1,
           "Cl": -1, "Br": -1, "I": -1, "F": -1, "O": -2}

#: Written in a formula and in no vote: alkoxides, and water, which is
#: a ligand in Cu(H2O)6(NO3)2 and not a hydrate to strip.
ALSO = {"H2O": 0, "OH2": 0, "OiPr": -1, "OPri": -1, "OnPr": -1,
        "OPr": -1, "OnBu": -1, "OtBu": -1, "OBu": -1, "OEt": -1,
        "OMe": -1}

_ALKOXIDES = ("methoxide", "ethoxide", "propoxide", "isopropoxide",
              "butoxide")

_COUNTS = {"mono": 1, "di": 2, "bis": 2, "tri": 3, "tris": 3,
           "tetra": 4, "tetrakis": 4, "penta": 5, "hexa": 6}

#: The old names, which state the element and the charge at once.
OLD_NAMES = {"ferrous": ("Fe", 2), "ferric": ("Fe", 3),
             "cuprous": ("Cu", 1), "cupric": ("Cu", 2),
             "cobaltous": ("Co", 2), "cobaltic": ("Co", 3),
             "chromous": ("Cr", 2), "chromic": ("Cr", 3),
             "manganous": ("Mn", 2), "manganic": ("Mn", 3),
             "stannous": ("Sn", 2), "stannic": ("Sn", 4),
             "cerous": ("Ce", 3), "ceric": ("Ce", 4),
             "titanous": ("Ti", 3), "titanic": ("Ti", 4),
             "vanadyl": ("V", 4), "titanyl": ("Ti", 4),
             "zirconyl": ("Zr", 4), "uranyl": ("U", 6)}

_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6}

#: ``Fe(III)``, ``Fe3+`` and ``Fe+3``, at the head of a formula.
_MARKED = re.compile(r"^([A-Z][a-z]?)(?:\((I{1,3}|IV|VI?)\)"
                     r"|\^?\(?(\d)\+\)?|\^?\(?\+(\d)\)?)")


def marked(formula: str) -> tuple[int, str] | None:
    """The state written on a formula's metal, and the formula without
    it: ``Fe(III)Cl3`` is ``(3, "FeCl3")``."""
    found = _MARKED.match(formula)
    if found is None:
        return None
    metal, roman, before, after = found.groups()
    state = _ROMAN[roman] if roman else int(before or after)
    return state, metal + formula[found.end():]


def of_formula(formula: str, spellings) -> int | None:
    """The metal's state in ``Ti(OiPr)4`` or ``ZrOCl2``; ``None`` for
    a bare metal, a mixed-valent one (Fe3O4) and anything with a part
    whose charge is not known.

    ``spellings`` is ``(text, charge)`` pairs, longest first.
    """
    head = re.match(r"([A-Z][a-z]?)(\d*)", formula)
    if head is None:
        return None
    metals = int(head.group(2) or 1)
    rest = formula[head.end():]
    total = 0
    while rest:
        for text, charge in spellings:
            found = re.match(rf"\({re.escape(text)}\)(\d*)", rest) \
                or re.match(rf"{re.escape(text)}(?![a-z])(\d*)", rest)
            if found:
                total += charge * int(found.group(1) or 1)
                rest = rest[found.end():]
                break
        else:
            return None
    if not total or -total % metals:
        return None
    return -total // metals


def of_name(name: str, spoken) -> int | None:
    """The state a name states: a numeral, an old name, or one
    counter-ion that is counted.  ``iron chloride`` states none, and
    is the reader's to leave open.

    ``spoken`` is ``(word, charge)`` pairs.
    """
    name = name.lower()
    roman = re.search(r"\(\s*([ivx]+)\s*\)", name)
    if roman and roman.group(1).upper() in _ROMAN:
        return _ROMAN[roman.group(1).upper()]
    number = re.search(r"\(\s*(?:(\d)\s*\+|\+\s*(\d))\s*\)", name)
    if number:
        return int(number.group(1) or number.group(2))
    words = re.findall(r"[a-z]+", name)
    for word in words:
        if word in OLD_NAMES:
            return OLD_NAMES[word][1]
    prefix = "|".join(sorted(_COUNTS, key=len, reverse=True))
    pairs = [*spoken, *((word, -1) for word in _ALKOXIDES)]
    text = " ".join(words)
    found = {(m.group(1), charge) for word, charge in pairs
             for m in [re.search(rf"\b({prefix}) ?{word}\b", text)] if m}
    if len(found) != 1:
        return None
    (count, charge), = found
    return -charge * _COUNTS[count]


# ======================================================================
#  WHAT A NODE HOLDS
# ======================================================================

@dataclass(frozen=True)
class Held:
    """The most charge a node's metals can carry between them."""

    metal: str
    count: int
    most: float


def held(block, donor: str) -> Held | None:
    """What ``block`` balances with ``donor`` linkers on its
    connections, or ``None`` where it cannot be told: two kinds of
    metal, a neutral linker whose counter-ions are not drawn, or a
    ligand whose charge is not known here."""
    # Here and not above: typed_linker reads precedent, which reads
    # this module for its salts.
    from xtal.mof import typed_linker as tl

    symbols = block.symbols
    metals = {i for i, s in enumerate(symbols)
              if s != "X" and el.element(s).is_metal}
    if len({symbols[i] for i in metals}) != 1:
        return None
    metal = symbols[min(metals)]
    # A neutral linker says nothing, and the one fused triazolate node
    # is zinc's, which has no other state to be in.
    if donor in (tl.PYRIDYL, tl.TRIAZOLATE):
        return None
    if donor == tl.IMIDAZOLATE:
        # A ring between two metals, half its charge to each, and the
        # node is a bare metal with nothing left undrawn but ions.
        return Held(metal, len(metals), block.n_connections / 2)
    near: dict[int, set] = {i: set() for i in range(len(symbols))}
    for i, j in block.bond_pairs():
        near[i].add(j)
        near[j].add(i)
    # The linkers' own, and one counter-ion that is not drawn.
    most = block.n_connections + 1.0
    for i, symbol in enumerate(symbols):
        if i in metals or symbol in ("X", "C", "H"):
            continue
        around = [symbols[k] for k in near[i] if k not in metals]
        hydrogens = around.count("H")
        others = {s for s in around if s != "H"}
        if symbol == "N" and others <= {"C", "N"}:
            continue                    # the linker's own ring
        if symbol in ("F", "Cl", "Br", "I") and not around:
            most += 1
        elif symbol == "O" and others == {"C"}:
            most -= hydrogens           # a carboxylic acid's
        elif symbol == "O" and not others:
            most += max(2 - hydrogens, 0)
        else:
            return None
    return Held(metal, len(metals), most)


def too_high(state: int | None, holds: Held | None) -> int | None:
    """The highest state ``holds`` allows its metals when ``state`` is
    over it by a whole charge on every one, or ``None``."""
    if state is None or holds is None:
        return None
    # Short with the counter-ion counted, so by the whole charge on
    # every metal when it is one less than that: a node short of less
    # is mixed-valent, and one of its metals may be the salt's.
    short = state * holds.count - holds.most
    if short <= 0 or short < holds.count - 1:
        return None
    return int(holds.most // holds.count)


def clause(metal: str, most: int, text: str, state: int) -> str:
    """``holds Ti at +3 at most, and TiCl4 is +4``."""
    return (f"holds {metal} at {most:+d} at most, and {text} is "
            f"{state:+d}")


__all__ = ["ALSO", "CHARGES", "OLD_NAMES", "Held", "clause", "held",
           "marked", "of_formula", "of_name", "too_high"]
