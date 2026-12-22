"""Build the likely frameworks: the linker as a block, the plan, the
trial, and the module that strings them together.

The vote is :mod:`tests.test_synthesis`'s.  Here a forecast is written
by hand -- the shares are whatever the test says -- so what is checked
is how a forecast becomes candidates and builds, not what the table
happens to vote today.  The plan needs the catalogue and no RDKit; the
linker needs RDKit; a build needs the MOF builder.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from xtal import install
from xtal.build import MISSING, installed
from xtal.modules import Job, synthesis
from xtal.modules.registry import Availability
from xtal.mof import candidates, precedent, typed_linker
from xtal.mof.candidates import Attempt, Candidate, LinkerBlock, Trial
from xtal.mof.catalog import Catalog
from xtal.mof.catalog import installed as builder_installed
from xtal.mof.precedent import Forecast, Novelty, Query, Salt, Share

needs_rdkit = pytest.mark.skipif(not installed(), reason=MISSING)
needs_builder = pytest.mark.skipif(
    not builder_installed(), reason="the MOF builder is not installed")

#: Stand-ins for a typed linker that need no RDKit: E14 is the
#: catalogue's own phenylene, which is what BDC becomes.
DITOPIC = LinkerBlock("OC(=O)c1ccc(cc1)C(=O)O", "*c1ccc(*)cc1", 2,
                      "E14")
TRITOPIC = LinkerBlock("btc", "*c1cc(*)cc(*)c1", 3, "BTC-BLOCK")


@pytest.fixture(scope="module")
def catalog():
    return Catalog.default()


def forecast(nets, nodes, metal="Zr"):
    """A vote written by hand: ``[(value, share), ...]`` for each."""
    return Forecast(
        query=Query(Salt(metal, metal), (("x", frozenset()),)),
        nodes=tuple(Share(v, s, 1) for v, s in nodes),
        nets=tuple(Share(v, s, 1) for v, s in nets),
        interpenetrated=None, neighbours=(),
        novelty=Novelty(1.0, True, True, True, 1), source="by hand")


# ---------------------------------------------------------- the linker

@needs_rdkit
@pytest.mark.parametrize("text, star, topicity", [
    ("terephthalic acid", "*c1ccc(*)cc1", 2),
    ("[O-]C(=O)c1ccc(cc1)C(=O)[O-]", "*c1ccc(*)cc1", 2),
    ("trimesic acid", "*c1cc(*)cc(*)c1", 3),
    ("fumaric acid", "*/C=C/*", 2),             # trans, still
    ("OC(=O)/C=C\\C(=O)O", "*/C=C\\*", 2),     # maleic: cis
    ("NH2-BDC", "*c1ccc(*)c(N)c1", 2),
])
def test_a_carboxylic_acid_becomes_a_connection_point_on_its_carbon(
        text, star, topicity):
    """The carboxylate is the node's in this catalogue -- N16 is
    Zn4O(CO2)6 -- so the linker keeps the carbon it hung off and
    nothing more.  Kept, a second carboxylate would double every
    joint."""
    block = candidates.linker_block(text)

    assert block.starred == star
    assert block.topicity == topicity


@needs_rdkit
def test_the_acid_and_its_anion_are_one_block():
    """Same name, so typing either finds the block the other wrote."""
    acid = candidates.linker_block("terephthalic acid")
    anion = candidates.linker_block("[O-]C(=O)c1ccc(cc1)C(=O)[O-]")

    assert acid.name == anion.name


@needs_rdkit
@pytest.mark.parametrize("text, why", [
    # An ester is not a carboxylate, and 2,2'-bipyridine chelates.
    ("COC(=O)c1ccc(cc1)C(=O)OC", "no donor"),
    ("c1ccc(nc1)-c1ccccn1", "no donor"),
    ("c1ccnnc1", "no donor"),           # pyridazine: both one way
    ("OC(=O)c1ccncc1", "two different nodes"),      # isonicotinic
    ("c1ccncc1", "joins nothing"),
    ("OC(=O)c1ccccc1", "joins nothing"),
    ("1,2,4-triazole", "azole no block"),
    # Methyls beside the nitrogens, which the catalogue's pyrazolate
    # clusters would drop without a word.
    ("Cc1n[nH]c(C)c1-c1c(C)n[nH]c1C", "azole no block"),
])
def test_a_linker_no_node_takes_is_refused_with_the_reason(text, why):
    with pytest.raises(typed_linker.LinkerError, match=why):
        candidates.linker_block(text)


BDP = "c1cc(-c2cn[nH]c2)ccc1-c1cn[nH]c1"
BDT = "c1cc(-c2nnn[nH]2)ccc1-c1nnn[nH]1"
BTDD = "c1c2c(cc3[nH]nnc13)Oc1cc3[nH]nnc3cc1O2"
TPT = "c1cc(ccn1)-c1nc(-c2ccncc2)nc(n1)-c1ccncc1"


@needs_rdkit
@pytest.mark.parametrize("text, donor, points, star", [
    ("4,4'-bipyridine", "pyridyl", 2,
     "*[n+]1ccc(-c2cc[n+](*)cc2)cc1"),
    ("pyrazine", "pyridyl", 2, "*[n+]1cc[n+](*)cc1"),
    ("DABCO", "pyridyl", 2, "*[N+]12CC[N+](*)(CC1)CC2"),
    ("c1cn(-c2ccc(-n3ccnc3)cc2)cn1", "pyridyl", 2, None),
    (TPT, "pyridyl", 3, None),          # not its triazine's three
    ("2-methylimidazole", "imidazolate", 2, "*n1cc[n+](*)c1C"),
    (BDP, "pyrazolate", 2, "*c1ccc(*)cc1"),
    (BDT, "tetrazolate", 2, "*c1ccc(*)cc1"),
    (BTDD, "triazolate", 2, None),
    # UiO-67's bipyridine: the carboxylates make the framework.
    ("O=C(O)c1ccc(nc1)-c1ccc(cn1)C(=O)O", "carboxylate", 2, None),
])
def test_a_linker_gets_its_points_where_its_donors_meet_the_metal(
        text, donor, points, star):
    """A pyridyl keeps its nitrogen and points along the lone pair; a
    pyrazolate ring is the node's, as a carboxylate is.  Swapped, the
    joint has the donor twice or not at all."""
    block = candidates.linker_block(text)

    assert (block.donor, block.topicity) == (donor, points)
    if star:
        assert block.starred == star


@needs_rdkit
def test_a_linker_that_is_all_donor_leaves_the_nodes_joined_directly(
        tmp_path):
    """4,4'-bipyrazole is its two rings and both are the nodes'."""
    block = candidates.linker_block("c1n[nH]cc1-c1cn[nH]c1")

    assert block.is_edge and block.is_nothing and block.edge == ""
    assert candidates.write_linker(block, tmp_path) is None


@needs_rdkit
def test_a_fused_triazolates_point_stands_for_two_atoms(tmp_path):
    """MFU-4l's: typed, H2BTDD is the block our library ships, atom for
    atom, each point hanging off the two carbons the node's triazolate
    is fused beside."""
    from xtal.mof.catalog import read_building_block

    typed = read_building_block(candidates.write_linker(
        candidates.linker_block(BTDD), tmp_path))
    ours = Catalog.default().building_block("MFU4l_BTDD")

    assert typed.composition == ours.composition
    assert sorted(len(m) for m in typed.members.values()) == [2, 2]
    for block in (typed, ours):
        a, b = (block.positions[x] for x in block.connections)
        assert float(((a - b) ** 2).sum() ** 0.5) == pytest.approx(
            6.3, abs=0.15)


@needs_rdkit
def test_the_written_block_has_one_point_per_carboxylate(tmp_path):
    from xtal.mof.catalog import read_building_block

    block = candidates.linker_block("trimesic acid")
    path = candidates.write_linker(block, tmp_path)
    read = read_building_block(path)

    assert read.n_connections == 3
    assert read.composition == {"C": 6, "H": 3}


# ------------------------------------------------------------ the plan

def test_a_node_formula_is_read_into_metals():
    assert candidates.node_metals("Zr6") == {"Zr": 6}
    assert candidates.node_metals("CuZn2") == {"Cu": 1, "Zn": 2}


def test_only_plain_carboxylate_clusters_are_offered(catalog):
    """A zinc porphyrin (N2) has the metal and the four connections,
    and is not what a carboxylate linker makes; it came first for
    Zn + BDC before this."""
    offered = [b.name for b in candidates.node_blocks(catalog,
                                                      {"Zn": 1}, 4)]

    assert "N2" not in offered
    assert offered and all(
        catalog.building_block(n).composition.get("C") == 4
        for n in offered)


def test_a_ditopic_linker_goes_in_the_edges(catalog):
    found, _ = candidates.plan(
        forecast([("fcu", 0.9)], [("Zr6", 0.8)]), DITOPIC, catalog)

    assert found[0] == Candidate("fcu", ((0, "N419"),), "E14", "Zr6",
                                 0.72)


def test_a_tritopic_linker_is_a_node_beside_the_metal(catalog):
    """HKUST-1 is tbo: BTC is the 3-connected node and the Cu2
    paddlewheel the 4-connected one, joined with no linker between."""
    found, _ = candidates.plan(
        forecast([("tbo", 1.0)], [("Cu2", 1.0)], "Cu"), TRITOPIC,
        catalog)

    assert found[0].nodes == ((0, "BTC-BLOCK"), (1, "N17"))
    assert found[0].edge == ""


def test_candidates_come_best_scored_first(catalog):
    found, _ = candidates.plan(
        forecast([("pcu", 0.2), ("fcu", 0.8)], [("Zr6", 1.0)]),
        DITOPIC, catalog)

    assert [c.net for c in found][:1] == ["fcu"]
    assert [c.score for c in found] == sorted(
        (c.score for c in found), reverse=True)


def test_what_cannot_be_tried_is_said_once_each(catalog):
    """A net the builder does not have, a net with no slot for the
    linker, and a node with no cluster: each a row with its reason,
    and the node once however many nets wanted it."""
    _, skipped = candidates.plan(
        forecast([("no-such-net", 0.5), ("pcu", 0.3), ("fcu", 0.2)],
                 [("Zr6", 0.6), ("Pu9", 0.4)]),
        TRITOPIC, catalog)
    why = {s.what: s.why for s in skipped}

    assert why["no-such-net"] == "not in the builder's nets"
    assert "no 3-connected node" in why["pcu"]

    _, skipped = candidates.plan(
        forecast([("pcu", 0.5), ("fcu", 0.5)], [("Pu9", 1.0)], "Pu"),
        DITOPIC, catalog)

    assert [s.what for s in skipped] == ["Pu9"]
    assert "pcu (6-c)" in skipped[0].why and "fcu (12-c)" in skipped[0].why


def test_a_candidate_spells_the_build_that_makes_it_again():
    """The report's rebuild column is parsed back into the request the
    trial built, so following it builds the same framework."""
    from xtal.mof.build import BuildRequest

    candidate = Candidate("tbo", ((0, "BTC-BLOCK"), (1, "N17")), "",
                          "Cu2", 1.0)
    params = dict(p.split("=", 1) for p in
                  candidate.spelled.replace("-p ", "").split())

    assert BuildRequest.parse(params["topology"], params["nodes"],
                              params.get("edges", "")) \
        == candidate.request()


# ------------------------------------------------ nodes of nitrogen

IMIDAZOLATE = LinkerBlock("mim", "*n1cc[n+](*)c1C", 2, "MIM",
                          "imidazolate")


def test_a_lone_metal_takes_the_shape_of_its_slot(catalog):
    """The net was voted for and the shape is what makes it: a square
    on sql and a tetrahedron on sod, whose corners are 90 and 120
    degrees.  A trigonal prism (acs) is no octahedron, and twelve
    bonds are no single metal's here."""
    def shape(net):
        return typed_linker.slot_shape(catalog.topology(net), 0)

    assert [shape(n) for n in ("sod", "zni", "dia", "sql", "pcu")] == [
        "tetrahedral", "tetrahedral", "tetrahedral", "square_planar",
        "octahedral"]
    assert shape("acs") is None and shape("fcu") is None


def test_a_lone_metal_is_the_catalogues_own_with_its_shape_held(
        catalog):
    """Every shape a slot can ask for has a node, so a synthesis and
    the picker name one tetrahedral zinc the same way; past six bonds
    only a metal PORMAKE2's table lets take them."""
    from xtal.build.coordination import shapes_for

    for n in range(3, 7):
        for shape in shapes_for(n):
            name = typed_linker.metal_node("Zn", shape)
            assert catalog.building_block(name).n_connections == n
    assert typed_linker.metal_node("Zn", "tetrahedral") == "Zn_T4"
    assert typed_linker.metal_node("Zn", "cubic") is None
    assert typed_linker.metal_node("Zn", None) is None


@needs_rdkit
@pytest.mark.parametrize("smiles, ends, charge", [
    ("Cc1ncc[nH]1", "donor", -1.0),
    ("c1cnccn1", "donor", 0.0),
    ("OC(=O)c1ccc(cc1)C(=O)O", "carbon", None),
    (BDP, "carbon", None),
])
def test_a_typed_linker_states_the_ends_a_joint_is_allowed_by(
        smiles, ends, charge, tmp_path):
    """Read as carbon, a 2-methylimidazole is refused on the zinc it
    binds; read as a donor, a terephthalate is refused on its
    cluster."""
    from xtal.mof.catalog import read_building_block

    block = read_building_block(typed_linker.write_linker(
        typed_linker.linker_block(smiles), tmp_path))

    assert block.ends == ends
    assert block.stated_charge == charge


@needs_rdkit
@pytest.mark.parametrize("smiles, role", [
    ("c1cnccn1", "pyridine_N"),
    ("C1CN2CCN1CC2", "amine_N"),
    ("c1cn(cn1)-c1ccc(cc1)-n1ccnc1", "imidazole_N"),
    ("Cc1ncc[nH]1", "azolate"),
])
def test_a_neutral_nitrogen_says_which_kind_it_is(smiles, role,
                                                  tmp_path):
    """Only a pyridine's bond to its metal is sized from crystals of
    pyridines; a DABCO stated as one would be built 0.1 A long on
    zinc."""
    from xtal.mof.catalog import read_building_block

    block = read_building_block(typed_linker.write_linker(
        typed_linker.linker_block(smiles), tmp_path))

    assert set(block.endpoint_metadata["x_roles"]) == {role}


def test_a_lone_metal_is_the_one_typed_not_the_precedents(catalog):
    """ZIF-67 from a cobalt salt: its nearest precedents are ZIF-8's,
    and came out as zinc."""
    found, _ = candidates.plan(
        forecast([("sod", 1.0)], [("Zn", 0.9), ("Co", 0.1)], "Co"),
        IMIDAZOLATE, catalog)

    assert [(c.nodes, c.node, c.score) for c in found] == [
        (((0, "Co_T4"),), "Co", 1.0)]


def test_a_cluster_is_not_offered_to_a_linker_that_takes_one_metal(
        catalog):
    _, skipped = candidates.plan(
        forecast([("pcu", 1.0)], [("Zn4", 1.0)], "Zn"), IMIDAZOLATE,
        catalog)

    assert [s.what for s in skipped] == ["Zn4"]
    assert "one bare metal" in skipped[0].why


def test_each_azolate_finds_the_clusters_that_carry_its_ring(catalog):
    """By the ring the point hangs off, not the count of atoms: N234
    is a zinc with two pyridines and N89 four, and neither is a
    tetrazolate's."""
    def names(metals, n, donor):
        return [b.name for b in candidates.node_blocks(
            catalog, metals, n, donor)]

    assert names({"Ni": 8}, 12, "pyrazolate") == ["N439", "N706"]
    assert names({"Mn": 4}, 8, "tetrazolate") == ["N26", "N642"]
    assert names({"Zn": 5}, 6, "triazolate") == ["MFU4l_Kuratowski"]
    assert names({"Ni": 8}, 12, "carboxylate") == []
    # N708 is cobalt with four imidazoles: a pyrazole's atoms, C3N2
    # each, hung from the wrong carbon.
    assert "N708" not in names({"Co": 1}, 4, "pyrazolate")


def test_a_triazolate_node_has_two_atoms_to_a_point(catalog):
    """A drawing of the Kuratowski node with each point on one carbon
    has the same atoms, and would leave half of every joint unbonded."""
    from dataclasses import replace

    node = catalog.building_block("MFU4l_Kuratowski")
    seen, bonds = set(), []
    for bond in node.bonds:
        point = set(bond[:2]) & set(node.connections)
        if not point & seen:
            bonds.append(bond)
        seen |= point

    assert candidates.is_plain(node, "triazolate")
    assert not candidates.is_plain(replace(node, bonds=tuple(bonds)),
                                   "triazolate")


def test_a_lone_metal_voted_for_an_azolate_is_any_cluster_of_it(catalog):
    """MOFid takes a cluster held together by azolates apart -- MFU-4l
    is ``Cl[Zn]`` and ``[Zn]`` in the table -- so its own synthesis
    voted Zn, and no single zinc has six triazolates."""
    found, _ = candidates.plan(
        forecast([("pcu", 1.0)], [("Zn", 1.0)], "Zn"),
        LinkerBlock("btdd", "", 2, "MFU4l_BTDD", "triazolate"), catalog)

    assert [(c.nodes, c.edge, c.node) for c in found] == [
        (((0, "MFU4l_Kuratowski"),), "MFU4l_BTDD", "Zn5")]


# ----------------------------------------------------------- the trial

def test_the_best_build_is_the_net_asked_for_with_nothing_overlapping():
    def tried(net, confirmed, overlaps=0):
        return Attempt(Candidate(net, (), "", "", 0), built=True,
                       confirmed=confirmed, overlaps=overlaps)

    crowded, other, clean = (tried("a", True, 3), tried("b", False),
                             tried("c", True))

    assert Trial([crowded, other, clean], [], []).best is clean
    assert Trial([crowded, other], [], []).best is None
    assert Trial([other], [], []).best is None


@needs_builder
def test_a_candidate_that_fails_is_a_row_and_the_next_is_still_tried(
        catalog):
    """PORMAKE raises what it raises on a block that will not go; the
    trial is a list of candidates, and one bad one must not lose the
    rest."""
    wrong = Candidate("pcu", ((0, "N17"),), "E14", "Cu2", 0.9)   # 4-c
    right = Candidate("pcu", ((0, "N16"),), "E14", "Zn4", 0.5)
    attempts, untried = candidates.attempt([wrong, right], catalog)

    assert [a.status for a in attempts] == ["did not build", "built"]
    assert "4 connection point" in attempts[0].verdict
    assert attempts[1].structure is not None and untried == []


def test_an_assertion_inside_pormake_is_one_failed_row(monkeypatch):
    """PORMAKE's locator asserts, and indexes past the end, on a block
    it cannot place -- not a MofError, and not a ValueError either.
    Caught as one, the first such candidate ended the whole trial."""
    import importlib

    # By path: xtal.mof exports a function called build, which shadows
    # the module of that name in a `from xtal.mof import build`.
    build_module = importlib.import_module("xtal.mof.build")

    def build(request, directory, catalog):
        raise AssertionError

    monkeypatch.setattr(build_module, "build", build)
    two = [Candidate("pcu", ((0, "N16"),), "E14", "Zn4", 0.5),
           Candidate("pcu", ((0, "N197"),), "E14", "Zn4", 0.4)]
    attempts, _ = candidates.attempt(two, catalog=None)

    assert [a.status for a in attempts] == ["did not build"] * 2
    assert attempts[0].verdict == "AssertionError"


class _Built:
    """What :func:`xtal.mof.build.build` hands back, as far as the
    trial reads it."""

    def __init__(self, request, agrees=True, overlaps=()):
        self.net_agrees = agrees
        self.overlaps = overlaps
        self.charges = ()
        self.n_atoms = 10
        self.structure = request

    def verdict(self):
        return "fine"


@pytest.fixture
def fake_builds(monkeypatch):
    """Every build succeeds instantly, except the ones the test lists
    as overlapping; the structure is the request, so a test can tell
    which candidate a build was."""
    import importlib

    build_module = importlib.import_module("xtal.mof.build")
    crowded = set()
    made = []

    def build(request, directory, catalog):
        made.append(request)
        return _Built(request, overlaps=((0.5, "C1 (A)", "C2 (B)"),)
                      if str(request) in crowded
                      else ())

    monkeypatch.setattr(build_module, "build", build)
    return crowded, made


def _three():
    return [Candidate("fcu", ((0, "N14"),), "E14", "Zr6", 0.6),
            Candidate("fcu", ((0, "N15"),), "E14", "Zr6", 0.5),
            Candidate("pcu", ((0, "N16"),), "E14", "Zn4", 0.3)]


def test_asking_for_one_build_stops_at_the_first_clean_one(fake_builds):
    """Building the rest only to open the first was most of the 30 s
    a run took."""
    _, made = fake_builds
    first, second, third = _three()
    attempts, untried = candidates.attempt([first, second, third],
                                           catalog=None, wanted=1)
    trial = Trial(attempts, untried, [], wanted=1)

    assert len(made) == 1
    assert trial.chosen(1) == attempts
    assert trial.why_untried(third) == "not tried: one built as asked"


def test_the_top_two_are_two_frameworks_not_one_cluster_drawn_twice(
        fake_builds):
    """N14 and N15 are both Zr6(CO2)6: the second is passed over, not
    built and opened as a second framework."""
    _, made = fake_builds
    first, second, third = _three()
    attempts, untried = candidates.attempt([first, second, third],
                                           catalog=None, wanted=2)
    trial = Trial(attempts, untried, [], wanted=2)

    assert [a.candidate for a in trial.chosen(2)] == [first, third]
    assert untried == [second]
    assert trial.why_untried(second) == \
        "not tried: fcu with Zr6 already built"


def test_an_overlapping_build_is_never_opened_even_with_too_few_clean(
        fake_builds):
    """Jules's sql on a Zn paddlewheel, Zn 0.53 A from Zn: a tab of
    that is no starting geometry, so five asked for is four opened and
    the fifth a row saying why."""
    crowded, _ = fake_builds
    first, _, third = _three()
    crowded.add(str(first.request()))
    attempts, untried = candidates.attempt([first, third],
                                           catalog=None, wanted=2)
    trial = Trial(attempts, untried, [], wanted=2)

    assert [a.candidate for a in trial.chosen(1)] == [third]
    assert [a.candidate for a in trial.chosen(2)] == [third]


def test_a_crowded_row_names_the_atoms_that_collided():
    tried = Attempt(Candidate("sql", ((0, "N153"),), "E14", "Zn2", 0.1),
                    built=True, confirmed=True, overlaps=2,
                    closest=(0.5327, "Zn12 (N153)", "Zn13 (N153)"))

    assert tried.status == "built, not opened: Zn 0.53 A from Zn"


def test_a_crowded_drawing_is_not_opened_beside_a_clean_one_of_it(
        fake_builds):
    """N14 overlaps, so N15 is still tried and comes out clean; asked
    for three with two frameworks to give, the crowded drawing of the
    first is not made up into a third tab of the same thing."""
    crowded, _ = fake_builds
    first, second, third = _three()
    crowded.add(str(first.request()))
    attempts, untried = candidates.attempt([first, second, third],
                                           catalog=None, wanted=3)
    trial = Trial(attempts, untried, [], wanted=3)

    assert len(attempts) == 3
    assert [a.candidate for a in trial.chosen(3)] == [second, third]


def test_fewer_built_than_asked_for_is_said_not_padded(fake_builds):
    first, *_ = _three()
    attempts, untried = candidates.attempt([first], catalog=None,
                                           wanted=3)
    trial = Trial(attempts, untried, [], wanted=3)

    assert len(trial.chosen(3)) == 1


@needs_builder
def test_once_the_time_is_spent_the_rest_are_listed_untried(catalog):
    """At least one is always built -- a budget of nothing would
    otherwise answer nothing -- and the rest are said, not lost."""
    first = Candidate("pcu", ((0, "N16"),), "E14", "Zn4", 0.5)
    second = Candidate("pcu", ((0, "N197"),), "E14", "Zn4", 0.4)
    attempts, untried = candidates.attempt([first, second], catalog,
                                           budget=0.0)

    assert [a.candidate for a in attempts] == [first]
    assert untried == [second]


@needs_builder
def test_stop_leaves_the_rest_untried(catalog):
    first = Candidate("pcu", ((0, "N16"),), "E14", "Zn4", 0.5)
    second = Candidate("pcu", ((0, "N197"),), "E14", "Zn4", 0.4)
    _, untried = candidates.attempt([first, second], catalog,
                                    cancelled=lambda: True)

    assert untried == [second]


# ---------------------------------------------------------- the module

def test_without_ase_a_build_is_a_failed_run_saying_how_to_vote(
        monkeypatch):
    """The entry is no longer greyed for want of the MOF builder --
    the vote alone needs RDKit only -- so a build without ase must say
    why it did not build and how to get the vote anyway."""
    monkeypatch.setattr(synthesis, "_builder",
                        lambda: Availability(False, "needs ase."))
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(params=action.coerce({
        "metal": "Zr", "linkers": "BDC"})))

    assert not result.ok
    assert result.message.startswith("needs ase.")
    assert "Untick Build the likely frameworks" in result.message


def test_without_rdkit_the_entry_names_the_extra(monkeypatch):
    monkeypatch.setattr(synthesis, "installed", lambda: False)
    available = synthesis.SYNTHESIS.availability()

    assert not available
    assert install.command("build") in available.reason


def test_the_vote_and_the_build_are_one_listed_entry():
    """Jules's ask: one form with a box, not two entries asking the
    same five questions.  The vote alone stays, for the command line,
    unlisted."""
    listed = [a.name for a in synthesis.SYNTHESIS.actions if a.listed]
    build = synthesis.SYNTHESIS.action("build")

    assert listed == ["build"]
    assert build.label == "From a synthesis..."
    assert build.defaults()["build"] is True
    assert build.defaults()["top"] == 1
    assert not synthesis.SYNTHESIS.action("forecast").listed


def test_it_shares_the_mof_builder_submenu():
    from xtal.modules import MODULES

    assert synthesis.SYNTHESIS.menu == "MOF builder"
    assert MODULES.get("mof").menu == "MOF builder"


def test_unticked_the_entry_is_the_vote_and_never_reaches_the_builder(
        monkeypatch):
    import sys

    monkeypatch.delitem(sys.modules, "xtal.mof.candidates",
                        raising=False)
    monkeypatch.setattr(synthesis, "_builder", lambda: pytest.fail(
        "the builder was asked for with Build unticked"))
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(params=action.coerce({
        "metal": "Zr", "linkers": "", "build": False})))

    assert not result.ok and "linker" in result.message
    assert "xtal.mof.candidates" not in sys.modules


@needs_rdkit
def test_a_linker_that_cannot_be_built_with_fails_before_any_vote():
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(params=action.coerce({
        "metal": "Zn", "linkers": "1,2,4-triazole"})))

    assert not result.ok
    assert "azole no block" in result.message


@needs_rdkit
@needs_builder
@pytest.mark.slow
@pytest.mark.parametrize("metal, linker, net, node, pair, length", [
    ("zinc nitrate", "2-methylimidazole", "sod", "Zn_T4",
     ("N", "Zn"), 2.0),
    ("cobalt nitrate", "2-methylimidazole", "sod", "Co_T4",
     ("Co", "N"), 2.0),
    ("copper nitrate", "pyrazine", "sql", "Cu_SP4",
     ("Cu", "N"), 2.04),
    ("nickel acetate", BDP, "fcu", "N439", ("C", "C"), 1.5),
    ("zinc chloride", BTDD, "pcu", "MFU4l_Kuratowski", ("N", "Zn"),
     2.1),
])
def test_a_framework_of_nitrogen_donors_is_built_from_its_synthesis(
        metal, linker, net, node, pair, length):
    """ZIF-8, ZIF-67, copper pyrazine, Ni8(BDP)6 and MFU-4l: the net
    and node each is known for, with every metal bonded at the length
    it should be and nothing overlapping.  Within 0.15 A: an
    imidazolate is bent and a net's edge is straight, so ZIF-8 comes
    out at 1.89 to 1.94 and its cell 2 % short.  Copper's pyrazine is
    the crystals' 2.04 (``metal_nodes.PYRIDYL_N``), not the radii's
    2.13, to the hundredth."""
    from xtal.core import bonding, p1

    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(params=action.coerce({
        "metal": metal, "linkers": linker, "solvents": "DMF",
        "budget": 30.0})))

    assert result.ok, result.message
    title = result.structure.meta["title"]
    assert title.startswith(f"{net}-{node}")
    cell = p1.expand(result.structure)
    lengths = [b.distance for b in
               bonding.graph(result.structure).bonds
               if tuple(sorted((cell.elements[b.i],
                                cell.elements[b.j]))) == pair]
    assert min(abs(x - length) for x in lengths) < 0.15
    if node in ("Zn_T4", "Co_T4", "Cu_SP4"):
        assert max(abs(x - length) for x in lengths) < 0.15
    if node == "Cu_SP4":
        assert lengths == pytest.approx([length] * len(lengths),
                                        abs=0.01)


@needs_rdkit
@needs_builder
@pytest.mark.slow
def test_a_linker_kept_before_blocks_stated_their_donors_is_not_reused(
        tmp_path):
    """``SYN-04927bf5`` is what 2-methylimidazole was called when its
    file said nothing of its ends, and a block that exists is kept: a
    workspace holding one had every row fail to build."""
    from xtal.workspace import Workspace

    workspace = Workspace.create(tmp_path / "ws")
    entry = workspace.add_document("synthesis")
    kept = typed_linker.write_linker(
        typed_linker.linker_block("Cc1ncc[nH]1"), tmp_path)
    old = workspace.blocks / "SYN-04927bf5.xyz"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text("".join(
        line for line in kept.read_text().splitlines(True)
        if not line.startswith("#")))
    before = old.read_text()
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(
        params=action.coerce({"metal": "Zn(NO3)2",
                              "linkers": "2-methylimidazole"}),
        folder=entry.next_run("synthesis", "build")))

    assert result.structure is not None, result.message
    assert result.structure.meta["title"].startswith("sod-Zn_T4")
    assert old.read_text() == before


@needs_rdkit
def test_a_linker_that_is_the_nodes_keeps_the_name_it_had():
    """Only the files that changed are renamed: a workspace's
    terephthalate is still the block its rows name."""
    assert typed_linker.linker_block("BDC").name == "SYN-0276586c"


@needs_rdkit
@needs_builder
@pytest.mark.slow
@pytest.mark.parametrize("metal, linker, said", [
    ("silver nitrate", "2-methylimidazole",
     "Ag left at +2 where +1 is allowed"),
    ("zinc nitrate", "2-methylimidazole", ""),
    ("copper nitrate", "pyrazine", ""),
])
def test_a_row_says_when_the_metal_cannot_carry_the_linkers_charge(
        metal, linker, said):
    """A warning and not a refusal: the framework still opens.  A
    neutral linker leaves every metal at 0, which the table's own note
    on counter-ions covers, and a row each would say nothing."""
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(params=action.coerce({
        "metal": metal, "linkers": linker, "budget": 30.0})))
    rows = [r.texts[4] for r in result.report.tables[0].rows]
    opened = next(r for r in rows if "opened" in r)

    assert result.structure is not None
    assert opened == "built, opened" + (f"; {said}" if said else "")


@needs_rdkit
@needs_builder
@pytest.mark.slow
def test_a_row_of_a_lone_metal_rebuilds_from_its_parameters(tmp_path):
    """Its linker is in no catalogue but the workspace's own blocks,
    and read from there it still has to say its ends are donors."""
    from xtal.mof.build import BuildRequest, build
    from xtal.workspace import Workspace

    workspace = Workspace.create(tmp_path / "ws")
    entry = workspace.add_document("synthesis")
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(
        params=action.coerce({"metal": "Zn(NO3)2",
                              "linkers": "2-methylimidazole"}),
        folder=entry.next_run("synthesis", "build")))
    row = result.report.tables[0].rows[0].texts
    again, *given = row[6].replace("-p ", "").split()
    params = dict(p.split("=", 1) for p in given)

    assert again == "mof.build"
    again = build(
        BuildRequest.parse(params["topology"], params["nodes"],
                           params["edges"]), tmp_path,
        Catalog.default(also_blocks=(str(workspace.blocks),)))

    assert again.n_atoms == int(row[5])
    assert "counter-ions" in result.report.tables[0].note


@needs_rdkit
@needs_builder
@pytest.mark.slow
def test_uio_66_is_built_from_its_synthesis_into_the_workspace(tmp_path):
    """The whole of it, headless: the vote, the BDC block written into
    the workspace, fcu with the Zr6 cluster first, and the structure
    handed back to open."""
    from xtal.workspace import Workspace

    workspace = Workspace.create(tmp_path / "ws")
    entry = workspace.add_document("synthesis")
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(
        params=action.coerce({"metal": "ZrCl4", "linkers": "BDC",
                              "solvents": "DMF", "budget": 2.0}),
        folder=entry.next_run("synthesis", "build")))

    assert result.ok, result.message
    assert result.structure.meta["title"].startswith("fcu-N419-SYN-")
    assert result.message.startswith("Built fcu with N419")
    assert len(list(workspace.blocks.glob("SYN-*.xyz"))) == 1
    tried = result.report.tables[0]
    assert tried.title == "Frameworks tried"
    assert tried.rows[0].texts[4] == "built, opened"


@needs_rdkit
@needs_builder
@pytest.mark.slow
def test_the_top_two_from_uio_66s_synthesis_are_two_frameworks(
        tmp_path):
    """fcu with Zr6 first and a second framework after it, each a
    structure of its own, and the report says which rows opened."""
    from xtal.workspace import Workspace

    workspace = Workspace.create(tmp_path / "ws")
    entry = workspace.add_document("synthesis")
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(
        params=action.coerce({"metal": "ZrCl4", "linkers": "BDC",
                              "solvents": "DMF", "top": 2,
                              "budget": 60.0}),
        folder=entry.next_run("synthesis", "build")))

    assert result.ok, result.message
    assert result.structure.meta["title"].startswith("fcu-N419-SYN-")
    assert len(result.more) == 1
    second = result.more[0].meta["title"]
    assert not second.startswith("fcu-N419")
    assert "and 1 more:" in result.message
    opened = [r for r in result.report.tables[0].rows
              if r.texts[4].endswith(", opened")]
    assert len(opened) == 2


@needs_rdkit
@needs_builder
@pytest.mark.slow
def test_hkust_1_is_built_with_btc_as_the_three_connected_node():
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(params=action.coerce({
        "metal": "Cu(NO3)2·3H2O", "linkers": "trimesic acid",
        "solvents": "DMF, EtOH, water", "budget": 2.0})))

    assert result.ok, result.message
    assert result.structure.meta["title"].startswith("tbo-SYN-")
    assert "N17" in result.structure.meta["title"]


def test_only_nodes_of_the_typed_metal_are_tried(catalog):
    """TiCl4 with BDC opened a zinc framework and HfCl4 a zirconium
    one: a metal seldom met with a linker is voted for by the
    precedents of others.  And those no longer crowd its own cluster
    out of the first five."""
    found, skipped = candidates.plan(
        forecast([("bcu", 1.0)],
                 [("Zr6", 0.3), ("U", 0.2), ("Ce", 0.2), ("Th", 0.1),
                  ("Th6", 0.1), ("Hf6", 0.1)], "Hf"),
        DITOPIC, catalog)

    assert found and {c.node for c in found} == {"Hf6"}
    assert [(s.what, s.why) for s in skipped] == [
        ("Zr6, U, Ce, Th, Th6",
         "no Hf in it: voted by precedents of another metal")]


def _hafnium(nets):
    return forecast([(n, 1 / len(nets)) for n in nets],
                    [("Hf6", 0.6), ("Hf", 0.4)], "Hf")


def test_hafnium_stands_in_zirconiums_cluster_where_it_has_none(
        catalog, tmp_path):
    """The catalogue's Hf6 clusters are 8- and 10-connected, so
    UiO-66(Hf) had no node.  Where hafnium has its own, that is the
    one used and nothing is written."""
    voted = _hafnium(["fcu", "bcu"])
    written = candidates.write_analogues(voted, DITOPIC, catalog,
                                         tmp_path)

    assert [p.stem for p in written] == ["Hf-N419"]
    found, _ = candidates.plan(
        voted, DITOPIC, Catalog.default(also_blocks=(tmp_path,)))
    assert [(c.net, c.nodes[0][1], c.swapped) for c in found] == [
        ("bcu", "N625", ""),
        ("fcu", "Hf-N419",
         "hypothetical node, Hf in place of N419's Zr")]


def test_a_swapped_cluster_is_the_same_but_for_its_metal(
        catalog, tmp_path):
    from xtal.mof.analogue import write_swapped
    from xtal.mof.catalog import read_building_block

    source = catalog.building_block("N419")
    made = read_building_block(write_swapped(source, "Hf", tmp_path))

    assert [s.replace("Hf", "Zr") for s in made.symbols] \
        == list(source.symbols)
    assert made.composition["Hf"] == 6 and "Zr" not in made.composition
    assert made.positions == pytest.approx(source.positions)
    assert made.bond_pairs() == source.bond_pairs()
    assert made.n_connections == source.n_connections


def test_no_other_metal_borrows_a_cluster(catalog, tmp_path):
    """Cerium is 0.3 A longer to oxygen than zirconium: its Ce6 on
    zirconium's coordinates would be a wrong structure, not a
    hypothetical one."""
    voted = forecast([("fcu", 1.0)], [("Ce6", 1.0)], "Ce")

    assert candidates.write_analogues(voted, DITOPIC, catalog,
                                      tmp_path) == []
    assert list(tmp_path.iterdir()) == []


@needs_rdkit
@needs_builder
@pytest.mark.slow
def test_uio_66_of_hafnium_is_built_and_called_hypothetical():
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(params=action.coerce({
        "metal": "HfCl4", "linkers": "BDC"})))

    assert result.structure.meta["title"].startswith("fcu-Hf-N419")
    assert any("hypothetical" in w
               for w in result.structure.meta["warnings"])
    tried = next(b for b in result.report.blocks
                 if b.title == "Frameworks tried")
    assert "hypothetical node" in tried.rows[0].cells[4]


def test_a_cluster_of_two_metals_is_one_of_either(catalog):
    """Zn2Cd is a node a zinc salt goes into."""
    found, _ = candidates.plan(
        forecast([("pcu", 1.0)], [("CdZn2", 1.0)], "Zn"),
        DITOPIC, catalog)

    assert [c.nodes for c in found] == [((0, "N453"),)]


@needs_rdkit
@needs_builder
@pytest.mark.slow
def test_a_metal_with_no_node_to_build_says_so():
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(params=action.coerce({
        "metal": "titanium", "linkers": "BTC"})))

    assert result.structure is None
    assert "the catalogue has no Ti node" in result.message


def test_a_twelve_connected_cluster_no_net_fits_goes_on_fcu(catalog):
    """TiCl4 with BDC is MIL-125's recipe, Ti8 on fcu, and built
    nothing: it is not among the precedents, so no fcu was voted.
    After whatever the vote does name, and with no score, since there
    is no net share to multiply."""
    found, _ = candidates.plan(
        forecast([("pcu", 0.6), ("sql", 0.4)],
                 [("Ti", 0.5), ("Ti8", 0.3)], "Ti"),
        DITOPIC, catalog)

    assert [(c.net, c.nodes, c.score) for c in found] == [
        ("fcu", ((0, "N95"),), None)]
    assert found[0].basis == \
        "on fcu for Ti8's 12 connections and not by the vote"

    found, _ = candidates.plan(
        forecast([("bcu", 1.0)], [("Zr6", 0.6), ("Zr12", 0.4)]),
        DITOPIC, catalog)
    voted = [c.score is not None for c in found]
    assert voted == sorted(voted, reverse=True) and voted[0]


def test_a_cluster_that_fits_a_voted_net_is_not_put_on_fcu(catalog):
    """Zr6 on bcu is what the vote said; fcu is for what it left with
    nowhere to go."""
    found, _ = candidates.plan(
        forecast([("bcu", 1.0)], [("Zr6", 1.0)]), DITOPIC, catalog)

    assert {c.net for c in found} == {"bcu"}


PYRAZOLATE = LinkerBlock("bdp", "*c1ccc(*)cc1", 2, "E14",
                         typed_linker.PYRAZOLATE)


@pytest.mark.parametrize("metal, nodes, linker, rods", [
    ("Zn", [("Zn", 0.6), ("Ni8", 0.4)], PYRAZOLATE, ["MBDP_Zn"]),
    # ZIF-style, the lone metal is the typed one.
    ("Co", [("Zn", 0.6), ("Ni8", 0.4)], PYRAZOLATE, ["MBDP_Co"]),
    ("Ni", [("Ni", 1.0)], PYRAZOLATE, []),          # no such rod
    ("Zn", [("Zn4", 0.6), ("Zn", 0.4)], PYRAZOLATE, []),
    ("Zn", [("Zn", 1.0)], DITOPIC, []),             # a carboxylate
    ("Zn", [("Zn", 1.0)],                           # rings alone
     LinkerBlock("bipz", "**", 2, "NONE", typed_linker.PYRAZOLATE), []),
])
def test_a_pyrazolate_and_a_lone_metal_make_a_rod(
        catalog, metal, nodes, linker, rods):
    """Zn(BDP) is a chain, which MOFid writes as single zincs on dmd:
    no voted net builds it.  First, where a rod is shipped and a lone
    metal is the likeliest node, and nowhere else."""
    found, _ = candidates.plan(
        forecast([("dmd", 0.6), ("pcu", 0.4)], nodes, metal),
        linker, catalog)

    assert [c.rod for c in found if c.rod] == rods
    assert not rods or found[0].rod == rods[0]


def test_a_salt_over_plus_two_is_not_put_in_a_pyrazolate_rod(catalog):
    """M(pz)2 is a metal at +2, so CoF3's row says why it was left."""
    voted = forecast([("dmd", 1.0)], [("Co", 1.0)], "Co")
    voted = replace(voted, query=replace(
        voted.query, salt=Salt("CoF3", "Co", ("F",), 3)))
    found, _ = candidates.plan(voted, PYRAZOLATE, catalog)

    assert found[0].mismatch == \
        "holds Co at +2 at most, and CoF3 is +3"


def _tried_first(metal, linkers):
    action = synthesis.SYNTHESIS.action("build")
    result = action.run(Job(params=action.coerce({
        "metal": metal, "linkers": linkers})))
    table = next(b for b in result.report.blocks
                 if b.title == "Frameworks tried")
    return result, table.rows[0].cells


@needs_rdkit
@needs_builder
@pytest.mark.slow
def test_zinc_and_h2bdp_open_the_chain_structure():
    """Jules's case, which opened a nickel cluster on fcu and then
    nothing: Zn(BDP), in the cell
    the shipped rod and linker build."""
    result, row = _tried_first(
        "zinc nitrate", "c1cc(-c2cn[nH]c2)ccc1-c1cn[nH]c1")

    assert result.structure.meta["title"].startswith("MBDP_Zn-sql")
    assert result.structure.lattice.parameters[:3] == pytest.approx(
        (13.27, 13.27, 14.35), abs=0.03)
    assert row[1] == "rod=MBDP_Zn" and row[3] == "--"
    assert "a rod" in row[4] and "a rod" in \
        result.structure.meta["warnings"][0]


@needs_rdkit
@needs_builder
@pytest.mark.slow
def test_a_rods_row_rebuilds_it_from_the_workspace(tmp_path):
    """The rebuild line names another action than a net's, and the
    linker block it needs is in the workspace's ``blocks/``."""
    from xtal.modules import MODULES
    from xtal.mof import rodbuild

    linker = typed_linker.linker_block(
        "c1cc(-c2cn[nH]c2)ccc1-c1cn[nH]c1")
    typed_linker.write_linker(linker, tmp_path)
    found, _ = candidates.plan(
        forecast([("dmd", 1.0)], [("Zn", 1.0)], "Zn"), linker,
        Catalog.default(also_blocks=(tmp_path,)))
    _, action = MODULES.find(found[0].action)
    given = dict(part.split("=", 1) for part in
                 found[0].spelled.replace("-p ", "").split())

    assert set(given) <= {p.name for p in action.params}
    request = rodbuild.RodRequest.parse(**given)
    assert request == found[0].request()
    assert rodbuild.build(request, folders=(tmp_path,)).net_name \
        == candidates.ROD_NET


@needs_rdkit
@needs_builder
@pytest.mark.slow
def test_titanium_chloride_and_bdc_open_mil_125s_net():
    """And the tab says the cell needs relaxing: the builder draws the
    Ti8 rings 12.9 A apart along their axis, for the crystal's 18.1."""
    result, row = _tried_first("TiCl4", "BDC")

    assert result.structure.meta["title"].startswith("fcu-N95")
    assert "not by the vote" in row[4]
    assert "relax it" in result.structure.meta["warnings"][0]


def _iron(text):
    """A vote for Fe3 on acs, where the catalogue has an iron(II)
    node (N334) and an oxo one that iron(III) fits (N481)."""
    voted = forecast([("acs", 0.5)], [("Fe3", 1.0)], "Fe")
    return replace(voted, query=replace(
        voted.query, salt=precedent.read_salt(text)))


def test_a_node_that_cannot_hold_the_salts_state_goes_last(catalog):
    """FeCl3 opened the iron(II) node, which sorts first by name."""
    def order(text):
        found, _ = candidates.plan(_iron(text), DITOPIC, catalog)
        return [(c.nodes[0][1], c.mismatch) for c in found]

    assert order("iron") == [("N334", ""), ("N481", "")]
    assert order("FeCl2") == [("N334", ""), ("N481", "")]
    assert order("FeCl3") == [
        ("N481", ""),
        ("N334", "holds Fe at +2 at most, and FeCl3 is +3")]


def test_a_node_that_cannot_hold_the_state_is_listed_and_not_built(
        monkeypatch, catalog):
    """Even first in line, and even with time to spare."""
    import importlib

    # Not ``from xtal.mof import build``, which is the function.
    builder = importlib.import_module("xtal.mof.build")
    monkeypatch.setattr(builder, "build", lambda *a, **k: pytest.fail(
        "built a node the salt's metal cannot be in"))
    held = Candidate("acs", ((0, "N334"),), "E14", "Fe3", 0.5,
                     mismatch="holds Fe at +2 at most, and FeCl3 is +3")
    attempts, untried = candidates.attempt([held], catalog)
    trial = Trial(attempts, untried, [])

    assert attempts == [] and untried == [held]
    assert trial.why_untried(held) == (
        "not tried: the node holds Fe at +2 at most, and FeCl3 is +3")


@needs_rdkit
@needs_builder
@pytest.mark.slow
def test_a_salt_no_voted_node_can_hold_opens_nothing_and_says_why():
    """Titanium(IV) and 2-methylimidazole: every node the vote names
    is a bare metal its linkers leave at +2 or less.  The metal alone
    still builds."""
    action = synthesis.SYNTHESIS.action("build")

    def run(metal):
        return action.run(Job(params=action.coerce({
            "metal": metal, "linkers": "2-methylimidazole"})))

    refused = run("TiCl4")
    assert refused.structure is None
    assert "can hold the salt's Ti (+4)" in refused.message
    assert run("titanium").structure is not None


def test_a_query_that_only_reads_never_reaches_the_builder(monkeypatch):
    """The vote alone stays the quick entry: it must not import the
    candidate module, whose builds are the slow half."""
    import sys

    monkeypatch.delitem(sys.modules, "xtal.mof.candidates",
                        raising=False)
    action = synthesis.SYNTHESIS.action("forecast")
    action.run(Job(params=action.coerce({"metal": "", "linkers": ""})))

    assert "xtal.mof.candidates" not in sys.modules
    assert precedent.NEIGHBOURS == action.defaults()["neighbours"]
