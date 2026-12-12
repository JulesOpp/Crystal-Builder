"""A single metal as a node, both ways PORMAKE2 places one.

``M2`` is PORMAKE2's own, with its angles taken from the net;
``Zn_T4`` is ours, a rigid block whose shape is held
(``xtal/mof/metal_nodes.py``).  Both go through the vendored PORMAKE2
with two changes of ours, the metal's reach and PORMAKE 0.2.3's
re-fit, and ``as_published`` is both of them off.
"""

import logging
import warnings

import numpy as np
import pytest

from xtal.core import bonding
from xtal.core.bonding import BondRules
from xtal.mof.build import BuildRequest, build, needs_pormake2
from xtal.mof.catalog import (
    Catalog,
    database_root,
    has_ase,
    pormake2_blocks,
)
from xtal.mof.metal_nodes import CODES, ELEMENTS, named, templates

pytestmark = [
    pytest.mark.skipif(
        database_root() is None or pormake2_blocks() is None
        or not has_ase(),
        reason="the MOF builder needs ase and the vendored blocks"),
    pytest.mark.filterwarnings("ignore:Optimal rotation:UserWarning"),
]

#: ZIF-8's cubic cell, Park et al., PNAS 2006.
ZIF8 = 16.99


@pytest.fixture(scope="module")
def catalog():
    return Catalog.default()


def _built(catalog, folder, net, node, edge="", **kwargs):
    lines = []
    outcome = build(BuildRequest.parse(net, node, edge, **kwargs), folder,
                    catalog, log=lines.append)
    return outcome, lines


@pytest.fixture(scope="module")
def held(catalog, tmp_path_factory):
    return _built(catalog, tmp_path_factory.mktemp("held"),
                  "sod", "Zn_T4", "P2E27")


@pytest.fixture(scope="module")
def by_net(catalog, tmp_path_factory):
    return _built(catalog, tmp_path_factory.mktemp("net"),
                  "sod", "M2", "P2E27")


def _direct(net, node, edge, **kwargs):
    """PORMAKE2's own builder, with nothing of ours after it."""
    import xtal.mof.pormake2 as pm

    root = database_root()
    topology = pm.Topology(str(root / "topologies" / f"{net}.cgd"))
    nodes = {t: pm.BuildingBlock(str(path))
             for t, path in zip(topology.unique_node_types, node,
                                strict=True)}
    edges = {tuple(t): pm.BuildingBlock(str(edge))
             for t in topology.unique_edge_types}
    return pm.Builder().build_by_type(
        topology, nodes, edges, rotation_mode="no_rotation",
        verbose=False, **kwargs)


# ------------------------------------------------------- the templates

def test_every_shape_held_metal_points_where_its_polyhedron_does(catalog):
    """A template is written from ``coordination.SHAPES``; one listed
    with the wrong count would be offered to the wrong slot."""
    from xtal.build.coordination import SHAPES

    for block in templates():
        vectors = SHAPES[CODES[block.name.rpartition("_")[2]]][1]
        assert block.ends == "metal"
        assert block.n_connections == len(vectors)
        assert np.allclose(block.positions[1:], 0.9 * vectors)
    names = {b.name for b in catalog.building_blocks()}
    assert {b.name for b in templates()} <= names


def test_seven_and_eight_donors_are_offered_only_where_allowed(catalog):
    """PORMAKE2's table stops zinc at six; a cubic zinc in the picker
    is a framework nobody has made."""
    large = {b.name.split("_")[0] for b in templates()
             if b.n_connections > 6}

    assert large == {"Dy", "La", "Na", "Nd", "U", "Zr"}
    assert named("Zn_CUB8") is None
    assert named("Zr_CUB8") is not None


def test_the_listed_metals_are_pormake2s(catalog):
    theirs = {b.body_symbols[0] for b in catalog.building_blocks()
              if b.ends == "metal" and not b.text}

    assert theirs == set(ELEMENTS)


def test_a_metal_the_list_leaves_out_is_found_by_name(catalog):
    assert catalog.building_block("Pd_SP4").body_symbols == ("Pd",)
    assert "Pd_SP4" not in {b.name for b in catalog.building_blocks()}


def test_a_held_manganese_is_not_taken_for_one_of_pormake2s(
        catalog, tmp_path):
    """PORMAKE2 lets the net decide the angles of any one-metal block
    whose *file name* starts with M, so ``Mn_T4.xyz`` would lose its
    tetrahedron with nothing saying so."""
    for element in ("Mn", "Mg", "Mo"):
        path = catalog.building_block(f"{element}_T4").on_disk(
            tmp_path).path
        assert path.is_file()
        assert not path.name.startswith("M")


# --------------------------------------------------------------- ZIF-8

@pytest.mark.slow
def test_zif8_shape_held_comes_within_two_percent_of_its_cell(held):
    outcome, _lines = held
    a, b, c, *angles = outcome.structure.lattice.parameters

    assert (a, b, c) == pytest.approx((ZIF8,) * 3, rel=0.02)
    assert angles == pytest.approx([90.0] * 3, abs=0.1)
    assert outcome.net_agrees


@pytest.mark.slow
def test_zif8_on_m2_is_built_as_pormake2_places_it_with_our_reach(by_net):
    """As published the zinc's points and the linker's are 0.9 A each
    and the bond 1.7 to 1.8; the reach is what makes it a Zn-N bond."""
    outcome, _lines = by_net
    (zinc,) = outcome.metals

    assert zinc.shape == "angles from the net"
    assert 1.89 < zinc.lengths[0] <= zinc.lengths[1] < 2.05
    assert outcome.structure.lattice.parameters[0] == pytest.approx(
        ZIF8, rel=0.02)


@pytest.mark.slow
def test_a_held_tetrahedron_stays_nearer_one_than_the_nets_angles(
        held, by_net):
    """What holding the shape is for.  sod's own angles are 90 and 120,
    and the donors sit off the points, so neither is ideal."""
    ours, theirs = held[0].metals[0], by_net[0].metals[0]

    assert ours.shape == "tetrahedral, held"
    assert ours.angles[0] > theirs.angles[0] + 5.0
    assert ours.angles[1] < theirs.angles[1]


@pytest.mark.slow
def test_every_zinc_imidazolate_joint_is_one_stated_zn_n_bond(held):
    """Twelve zincs, four bonds each, all of them the joints' own.
    Perceived, a short contact would be a bond as well, and a long
    joint would be none."""
    structure = held[0].structure
    stated = [b for b in structure.bonds if b.kind == "explicit"]
    ends = [{structure.sites[b.i].element, structure.sites[b.j].element}
            for b in stated]
    cell_bonds = bonding.graph(
        structure, BondRules.from_dict(structure.bond_rules)).bonds
    zinc = {i for i, s in enumerate(structure.sites) if s.element == "Zn"}

    assert ends == [{"Zn", "N"}] * 48
    assert held[0].joints == 48
    assert sum(b.i in zinc or b.j in zinc for b in cell_bonds) == 48


@pytest.mark.slow
def test_a_repeated_zif8_states_four_bonds_a_zinc(catalog, tmp_path):
    """The joints are found through the net's neighbour lists, which a
    repeat rebuilds: 2x2x1 is 48 zincs and 192 bonds."""
    outcome, _lines = _built(catalog, tmp_path, "sod", "Zn_T4", "P2E27",
                             repeat="2x2x1")

    assert outcome.joints == 192
    assert outcome.metals[0].nodes == 48


@pytest.mark.slow
def test_a_single_metal_build_says_who_placed_it(held, by_net):
    """PORMAKE2's log goes to the run's, and the bonds and angles at
    the metal are said: its fit is 0 A whatever the net's angles are."""
    _outcome, lines = held
    text = "\n".join(lines)
    logger = logging.getLogger("pormake2")

    assert "loading PORMAKE2" in text
    assert "pormake2: " in text
    assert not any(type(h) is logging.StreamHandler
                   for h in logger.handlers)
    assert by_net[0].max_rmsd == 0.0
    assert "48 Zn-N bond(s)" in by_net[0].verdict()


def test_the_report_gives_the_metal_its_own_row(by_net):
    from xtal.modules.mof import _report

    rows = {row.label: row for row in _report(by_net[0]).blocks[0].rows}

    assert "M2 (angles from the net)" in rows
    assert "no face" in rows["Node orientation"].note


# ---------------------------------------------------------- the joints

@pytest.mark.slow
def test_a_chelating_carboxylate_bonds_both_oxygens_to_its_metal(
        catalog, tmp_path):
    """The linker's point stands for both oxygens, and the metal is met
    at their middle: each Zn-O is a bond's length, not the middle's."""
    outcome, _lines = _built(catalog, tmp_path, "pcu", "Zn_OC6", "P2E1")
    (zinc,) = outcome.metals

    assert (zinc.donor, zinc.nodes, zinc.bonds) == ("O", 1, 12)
    assert zinc.lengths == pytest.approx((1.98, 1.98), abs=0.02)


def test_only_pormake2s_blocks_are_sent_to_pormake2(catalog):
    """Routing a PORMAKE block would move every linker of a build
    people already have."""
    def routed(node, edge):
        return needs_pormake2({0: catalog.building_block(node)},
                              {(0, 0): catalog.building_block(edge)})

    assert routed("M2", "P2E27")
    assert routed("Zn_T4", "P2E27")
    assert not routed("N16", "E14")
    assert not any(needs_pormake2({0: b}, {})
                   for b in catalog.building_blocks()
                   if b.path is not None
                   and b.path.parent == database_root() / "bbs")


# --------------------------------------------- our changes to PORMAKE2

def test_the_reach_patch_is_off_as_published():
    """``as_published`` is what a comparison with upstream builds
    through.  These are the numbers of the assembler as first vendored
    (commit 6f9e083a), read before it was changed."""
    v2 = pormake2_blocks()
    blocks = [v2 / "M2.xyz"], v2 / "P2E27.xyz"
    published = _direct("sod", *blocks, as_published=True)
    ours = _direct("sod", *blocks)

    assert published.atoms.cell.lengths() == pytest.approx(
        [15.640, 15.639, 15.640], abs=2e-3)
    assert _zn_n(published) == pytest.approx((1.680, 1.682), abs=2e-3)
    assert _zn_n(ours) == pytest.approx((1.899, 1.902), abs=2e-3)


def _zn_n(framework):
    atoms = framework.atoms
    symbols = np.array(atoms.get_chemical_symbols())
    found = [atoms.get_distance(int(i), int(j), mic=True)
             for i, j in framework.bonds
             if {symbols[i], symbols[j]} == {"Zn", "N"}]
    return min(found), max(found)


@pytest.mark.slow
def test_pormake2_builds_tbo_with_pormakes_cell():
    """Without 0.2.3's re-fit one of the two nodes settles for a worse
    way round and the cubic 61.96 A cell comes out 51.67, 66.07,
    66.07."""
    import xtal.mof.pormake as pm1

    root = database_root() / "bbs"
    nodes = [root / "N10.xyz", root / "N12.xyz"]
    edge = root / "E14.xyz"
    topology = pm1.Topology(str(database_root() / "topologies"
                                / "tbo.cgd"))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        first = pm1.Builder().build_by_type(
            topology=topology,
            node_bbs={t: pm1.BuildingBlock(str(path)) for t, path in
                      zip(topology.unique_node_types, nodes,
                          strict=True)},
            edge_bbs={tuple(t): pm1.BuildingBlock(str(edge))
                      for t in topology.unique_edge_types})
        ported = _direct("tbo", nodes, edge)

    assert ported.atoms.cell.cellpar() == pytest.approx(
        first.atoms.cell.cellpar(), abs=0.02)
    assert ported.info["max_rmsd"] == pytest.approx(
        first.info["max_rmsd"], abs=1e-3)
