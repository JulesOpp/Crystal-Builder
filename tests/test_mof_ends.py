"""Which blocks may meet: one rule for the build and for the picker.

The stubs carry a name and an end and nothing else, because the rule
asks for nothing else.
"""

from itertools import product
from types import SimpleNamespace

import pytest

from xtal.mof.catalog import (
    Catalog,
    Slot,
    database_root,
    matches_search,
)
from xtal.mof.ends import ENDS, JOINS, barred, meet, refusal

needs_database = pytest.mark.skipif(
    database_root() is None, reason="PORMAKE's database is not here")


def _block(ends):
    return (SimpleNamespace(name=f"a {ends} block", ends=ends)
            if ends else None)


def _net(n_nodes, *edges):
    return (tuple(Slot("node", i, 4) for i in range(n_nodes))
            + tuple(Slot("edge", e, 2) for e in edges))


NETS = {
    "one node to itself": _net(1, (0, 0)),
    "two nodes": _net(2, (0, 1)),
    "two nodes, one to itself": _net(2, (0, 0), (0, 1)),
    "three in a ring": _net(3, (0, 1), (0, 2), (1, 2)),
}
LINKERS = ("carbon", "donor")


def _refused(slots, nodes, edges) -> bool:
    return bool(refusal("net", slots,
                        {k: _block(e) for k, e in nodes.items()},
                        {k: _block(e) for k, e in edges.items() if e}))


def test_carbon_meets_carbon_and_donors_meet_a_metal_and_nothing_else():
    assert {frozenset(p) for p in product(ENDS, repeat=2)
            if meet(*p)} == set(JOINS)


@pytest.mark.parametrize("net", NETS)
def test_a_linker_is_barred_exactly_when_the_build_refuses_it(net):
    """Told apart, the picker offers what Build turns down."""
    slots = NETS[net]
    keys = [s.key for s in slots if not s.is_edge]
    for ends in product(ENDS, repeat=len(keys)):
        nodes = dict(zip(keys, ends, strict=True))
        for edge in (s for s in slots if s.is_edge):
            why = barred(edge, slots,
                         {k: _block(e) for k, e in nodes.items()})
            for kind in ("", *ENDS):
                assert (kind in why) == _refused(
                    (edge,), nodes, {edge.key: kind}), (nodes, kind)


@pytest.mark.parametrize("net", NETS)
def test_every_framework_that_builds_is_reached_from_any_other(net):
    """Picked from the top row down, over whatever was there before,
    nothing needed is ever greyed."""
    slots = NETS[net]
    keys = [s.key for s in slots if not s.is_edge]
    joins = [s.key for s in slots if s.is_edge]
    everything = [
        (dict(zip(keys, n, strict=True)), dict(zip(joins, e, strict=True)))
        for n in product(ENDS, repeat=len(keys))
        for e in product(("", *LINKERS), repeat=len(joins))]
    builds = [c for c in everything if not _refused(slots, *c)]
    assert builds
    for before, _edges in everything:
        for nodes, edges in builds:
            now = dict(before)
            for slot in slots:
                want = (edges if slot.is_edge else nodes)[slot.key]
                why = barred(slot, slots,
                             {k: _block(e) for k, e in now.items()},
                             LINKERS)
                assert want not in why, (before, nodes, edges, slot)
                if not slot.is_edge:
                    now[slot.key] = want


def test_a_node_is_barred_by_the_nodes_above_it_and_not_below():
    """Barred both ways, two carbon nodes hold each other there."""
    slots = NETS["two nodes"]
    nodes = {0: _block("carbon"), 1: _block("carbon")}
    assert barred(slots[0], slots, nodes, LINKERS) == {}
    why = barred(slots[1], slots, nodes, LINKERS)
    assert set(why) == {"metal", "donor"}
    assert "a carbon block on node 1" in why["metal"]


def test_a_net_of_one_node_bars_the_donor_nodes():
    """Two donor ends would need a metal as the linker between them."""
    slots = NETS["one node to itself"]
    assert set(barred(slots[0], slots, {}, LINKERS)) == {"donor"}


# ------------------------------------------------- finding a block

@pytest.fixture(scope="module")
def catalog():
    return Catalog.default()


def _found(catalog, query):
    return {b.name for b in catalog.building_blocks()
            if matches_search(b, query)}


@needs_database
def test_a_block_is_found_by_the_papers_name(catalog):
    assert _found(catalog, "v2:E40") == {"P2E40"}
    assert _found(catalog, "v2:M42") == _found(catalog, "M42") == {"M42"}


@needs_database
@pytest.mark.parametrize("one, other", [("azolate", "azole"),
                                        ("pyridine", "pyridine_N")])
def test_either_spelling_of_a_role_finds_both(catalog, one, other):
    """The files say azolate and pyridine_N, and PORMAKE2's inference
    azole and pyridine: half the blocks were missed by either."""
    # bistriazolate_benzene is found by its name, as it always was.
    found = {n for n in _found(catalog, one) if one not in n}
    assert found == _found(catalog, other)
    stated = {r for n in found for r in catalog.building_block(n).roles}
    assert {"azolate": {"azolate", "azole"},
            "pyridine": {"pyridine", "pyridine_N"}}[one] <= stated


@needs_database
def test_a_role_and_a_composition_narrow_together(catalog):
    found = _found(catalog, "azolate 3C")
    assert "P2E27" in found
    assert all(catalog.building_block(n).composition["C"] == 3
               for n in found)


@needs_database
def test_a_metal_is_found_by_its_shape(catalog):
    assert _found(catalog, "Zn tetrahedral") == {"Zn_T4"}
