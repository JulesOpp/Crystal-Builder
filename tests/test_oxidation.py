"""The oxidation state a metal source states, and the most a node
holds: what keeps TiCl4 out of a titanium(III) framework."""

from __future__ import annotations

import pytest

from xtal.mof import candidates, oxidation, precedent
from xtal.mof import typed_linker as tl
from xtal.mof.catalog import Catalog

#: Metals with one state to be in, in a framework: every cluster of
#: one is known to hold it.
ONE_STATE = {
    **dict.fromkeys(("Zn", "Cd", "Mg", "Ca", "Be"), 2),
    **dict.fromkeys(("In", "Ga", "Sc", "Al", "Y", "La", "Pr", "Nd",
                     "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb", "Lu",
                     "Bi", "Sm"), 3),
    "Zr": 4, "Hf": 4}


@pytest.fixture(scope="module")
def catalog():
    return Catalog.default()


@pytest.mark.parametrize("text, metal, state", [
    ("TiCl4", "Ti", 4),
    ("TiCl3", "Ti", 3),
    ("titanium tetrachloride", "Ti", 4),
    ("titanium(IV) isopropoxide", "Ti", 4),
    ("titanium tetraisopropoxide", "Ti", 4),
    ("Ti(OiPr)4", "Ti", 4),
    ("FeCl2·4H2O", "Fe", 2),
    ("Fe2(SO4)3", "Fe", 3),
    ("ferric chloride hexahydrate", "Fe", 3),
    ("ferrous sulfate heptahydrate", "Fe", 2),
    ("Fe3+", "Fe", 3),
    ("ZrOCl2·8H2O", "Zr", 4),
    ("VO(acac)2", "V", 4),
    ("vanadyl sulfate", "V", 4),
    ("Cu(H2O)6(NO3)2", "Cu", 2),
    ("Cu(ClO4)2", "Cu", 2),
    ("Cu2O", "Cu", 1),
    ("Zn4O(OAc)6", "Zn", 2),
    ("chromium trioxide", "Cr", 6),
])
def test_a_source_that_fixes_the_state_is_read_for_it(
        text, metal, state):
    salt = precedent.read_salt(text)

    assert (salt.metal, salt.oxidation) == (metal, state)


@pytest.mark.parametrize("text", [
    "titanium", "Ti", "iron chloride", "copper nitrate hexahydrate",
    "silver tetrafluoroborate",     # the anion's four, not silver's
    "copper triflate",              # not three of anything
    "Fe3O4",                        # two states at once
    "K2PtCl4",                      # potassium is not the metal
])
def test_a_source_that_does_not_fix_the_state_leaves_it_open(text):
    """Guessed, a state would keep back frameworks the salt makes."""
    assert precedent.read_salt(text).oxidation is None


def test_a_numeral_on_a_formula_is_not_iodide():
    salt = precedent.read_salt("Fe(III)Cl3")

    assert salt.anions == ("Cl",)
    assert salt.oxidation == 3


def test_no_cluster_is_said_to_hold_less_than_its_metal_has(catalog):
    """The bound against every plain cluster whose metal has one state
    to be in: one told it cannot hold zinc(II) would keep a real node
    from its own salt."""
    judged, wrong = 0, []
    for block in catalog.building_blocks():
        if not block.has_metal or block.ends == "metal":
            continue
        for donor in (tl.CARBOXYLATE, tl.PYRAZOLATE, tl.TETRAZOLATE):
            if not candidates.is_plain(block, donor):
                continue
            holds = oxidation.held(block, donor)
            if holds is None or holds.metal not in ONE_STATE:
                continue
            judged += 1
            if oxidation.too_high(ONE_STATE[holds.metal], holds) \
                    is not None:
                wrong.append(block.name)

    assert judged > 150
    assert wrong == []


@pytest.mark.parametrize("name, state, most", [
    ("N334", 3, 2),         # Fe3(CO2)6: iron(II)
    ("N334", 2, None),
    ("N481", 3, None),      # Fe3O(CO2)6 and the anion not drawn
    ("N355", 3, 2),         # the Fe2 paddlewheel
    ("N536", 6, 3),         # MIL-101's Cr3O, from CrO3
    ("N95", 4, None),       # MIL-125's Ti8
    ("N409", 1, None),      # asks more than copper(I): not judged
])
def test_a_cluster_holds_what_its_ligands_balance(
        catalog, name, state, most):
    holds = oxidation.held(catalog.building_block(name),
                           tl.CARBOXYLATE)

    assert oxidation.too_high(state, holds) == most


def test_a_neutral_linkers_metal_is_not_judged(catalog):
    """Its counter-ions are never drawn, so every salt would be too
    high for it."""
    block = catalog.building_block("Cu_SP4")

    assert oxidation.held(block, tl.PYRIDYL) is None
    assert oxidation.too_high(4, oxidation.held(
        block, tl.IMIDAZOLATE)) == 2
