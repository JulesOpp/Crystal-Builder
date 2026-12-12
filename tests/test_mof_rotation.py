"""Linkers turned by energy (``xtal/mof/rotation.py``): PORMAKE2's
``spacegroup_orbit``, given an angle that means the same thing at every
edge and the operations the placed nodes have.

As released it gives neither, and every ZIF-8 it made was P1 with its
rings 0.3 to 0.9 A apart.  So what is asserted here is the symmetry of
what comes out, beside the energy it was chosen by.
"""

import numpy as np
import pytest

from xtal.core import bonding, p1
from xtal.ff.registry import ENGINES
from xtal.mof import rotation
from xtal.mof.build import BuildRequest, SizeRefused, build
from xtal.mof.catalog import (
    Catalog,
    database_root,
    has_ase,
    pormake2_blocks,
)

pytestmark = [
    pytest.mark.skipif(
        database_root() is None or pormake2_blocks() is None
        or not has_ase(),
        reason="the MOF builder needs ase and the vendored blocks"),
    pytest.mark.filterwarnings("ignore:Optimal rotation:UserWarning"),
]

ZIF8 = ("sod", "Zn_T4", "P2E27")


@pytest.fixture(scope="module")
def catalog():
    return Catalog.default()


def _build(catalog, folder, blocks, cancel=None, engine=None,
           log=None, **kwargs):
    return build(BuildRequest.parse(*blocks, **kwargs), folder, catalog,
                 log=log, trace=lambda _line: None, engine=engine,
                 cancel=cancel)


def _group(structure) -> str:
    """The space group of the atoms, as spglib finds it."""
    import spglib

    cell = p1.expand(structure)
    kinds = sorted(set(cell.elements))
    return spglib.get_spacegroup(
        (structure.lattice.matrix, cell.frac,
         [kinds.index(e) for e in cell.elements]),
        symprec=0.05).split()[0]


def _uff(structure) -> float:
    engine = ENGINES.build("uff", structure)
    return engine.compute(engine.cell.cart,
                          structure.lattice.matrix).energy


@pytest.fixture(scope="module")
def ranked(catalog, tmp_path_factory):
    """ZIF-8 at 15 degrees, with every energy the search was given."""
    from xtal.ff import as_ase

    energies, lines = [], []
    make = as_ase.calculator

    def watched(*args, **kwargs):
        calculator = make(*args, **kwargs)
        answer = calculator.get_potential_energy

        def said(*a, **k):
            energies.append(answer(*a, **k))
            return energies[-1]

        calculator.get_potential_energy = said
        return calculator

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(as_ase, "calculator", watched)
        outcome = _build(catalog, tmp_path_factory.mktemp("ranked"),
                         ZIF8, orientation="energy", log=lines.append)
    return outcome, energies, lines


@pytest.fixture(scope="module")
def consistent(catalog, tmp_path_factory):
    return _build(catalog, tmp_path_factory.mktemp("consistent"), ZIF8)


# ---------------------------------------------------------------- ZIF-8

@pytest.mark.slow
def test_zif8_by_energy_has_more_room_than_consistent_gives_it(
        ranked, consistent):
    """The reason the option exists.  Nothing in the other two rules
    chooses the imidazolates' angle, and the rings came 1.63 A from
    one another."""
    outcome = ranked[0]

    assert outcome.closest > consistent.closest + 0.3
    assert outcome.closest > 2.0
    assert _uff(outcome.structure) < _uff(consistent.structure) - 100.0
    assert outcome.n_atoms == consistent.n_atoms
    assert np.allclose(outcome.structure.lattice.parameters,
                       consistent.structure.lattice.parameters,
                       atol=1e-6)


@pytest.mark.slow
def test_zif8_by_energy_comes_out_in_the_crystals_space_group(ranked):
    """I-43m.  Where two operations take one linker to another and
    leave it at two angles, taking the first found gave P-1."""
    outcome = ranked[0]

    assert _group(outcome.structure) == "I-43m"
    assert outcome.rotation.symmetric


@pytest.mark.slow
def test_energy_orientation_is_the_minimum_over_pm2s_candidates(ranked):
    outcome, energies, lines = ranked
    choice = outcome.rotation
    in_kcal = np.array(energies) * 23.060547830619026

    assert choice.candidates == 48          # 24 angles, carried 2 ways
    assert len(energies) == choice.candidates - choice.overlapping
    assert choice.energy == pytest.approx(in_kcal.min())
    assert choice.energy == pytest.approx(_uff(outcome.structure),
                                          abs=1.0)
    further = in_kcal[in_kcal > in_kcal.min()
                      + rotation.TIE * outcome.n_atoms]
    assert choice.gap == pytest.approx(further.min() - in_kcal.min())
    assert "candidate 1 of 48" in lines
    assert "candidate 48 of 48" in lines


@pytest.mark.slow
def test_a_build_by_energy_bonds_what_any_other_does(ranked, consistent):
    """A force field never changes the bonding: the energies are of
    the bonds the builder stated, and so is what is handed over."""
    def pairs(structure):
        cell = p1.expand(structure)
        return sorted(
            tuple(sorted((b.i, b.j)))
            for b in bonding.graph(structure).bonds), cell.elements

    assert pairs(ranked[0].structure) == pairs(consistent.structure)
    assert ranked[0].joints == consistent.joints


@pytest.mark.slow
def test_the_report_names_the_engine_the_count_the_angle_and_the_gap(
        ranked):
    from xtal.modules.mof import _report

    rows = {row.label: row for block in _report(ranked[0]).blocks
            for row in getattr(block, "rows", ())}

    assert rows["Linkers ranked by"].value == "UFF (uff4mof)"
    assert rows["Candidates"].value == "48"
    assert "24 linker(s)" in rows["P2E27 turned"].note
    assert rows["Energy"].unit == "kcal/mol"
    assert rows["Next arrangement"].unit == "kcal/mol"
    assert "Symmetric" not in rows


# ---------------------------------------------------------------- MOF-5

@pytest.mark.slow
def test_symmetry_related_linkers_get_the_mapped_angle(catalog,
                                                       tmp_path):
    """MOF-5, 2x2x2, with ordinary PORMAKE blocks.  The clusters
    alternate, so the net's own translations are not the framework's:
    carried by those, half the linkers lay across their carboxylates
    at every angle.  Fm-3m needs all 24 right at once, and is what
    ``consistent`` builds another way."""
    blocks = ("pcu", "N16", "E14")
    turned = _build(catalog, tmp_path, blocks, repeat="2x2x2",
                    orientation="energy")
    default = _build(catalog, tmp_path, blocks, repeat="2x2x2")

    assert _group(turned.structure) == "Fm-3m"
    assert _uff(turned.structure) == pytest.approx(
        _uff(default.structure), abs=1.0)
    # E14 is the same after half a turn, so half the angles are asked.
    assert turned.rotation.candidates == 12
    (turn,) = turned.rotation.turns
    assert (turn.linker, turn.edges) == ("E14", 24)
    assert turn.angle % 90 == pytest.approx(45.0)


def test_a_net_that_does_not_settle_its_linkers_says_so(catalog,
                                                        tmp_path):
    """On ``dia`` three operations turn a linker about its own axis,
    so no angle is the symmetric one.  The energies are still right
    and the framework is not symmetric, which the report must say: it
    is 40 kcal/mol above what ``consistent`` builds there."""
    outcome = _build(catalog, tmp_path, ("dia", "Zn_T4", "P2E27"),
                     orientation="energy", angle_step="60")

    assert not outcome.rotation.symmetric
    assert "not symmetric" in outcome.rotation.sentence()


# ------------------------------------------------- what else may happen

@pytest.mark.slow
def test_no_engine_falls_back_to_clearance_and_says_so(catalog, tmp_path):
    """MACE without its extra, say.  PORMAKE2 has a ranking that needs
    no engine, and a build that quietly used it would be read as an
    energy."""
    from xtal.ff.registry import Engine
    from xtal.modules.mof import _rotation_rows
    from xtal.params import Availability

    ENGINES.register(Engine(
        "absent", "Absent", "", lambda *_a, **_k: None,
        check=lambda **_o: Availability(False, "Absent needs a file")))
    try:
        outcome = _build(catalog, tmp_path, ZIF8, orientation="energy",
                         angle_step="90",
                         engine=rotation.Engine("absent"))
    finally:
        ENGINES.unregister("absent")
    choice = outcome.rotation

    assert choice.engine == "" and choice.energy is None
    assert choice.why == "Absent needs a file"
    assert "Absent needs a file" in _rotation_rows(choice)[0].note
    assert outcome.closest > 2.0


@pytest.mark.slow
def test_an_engine_that_refuses_the_framework_falls_back_too(
        catalog, tmp_path, monkeypatch):
    """An element the force field has no parameters for is found out
    at the first candidate, not by asking whether it is installed."""
    from xtal.ff import as_ase
    from xtal.ff.api import CalculatorError

    def refuses(*_args, **_kwargs):
        raise CalculatorError("no parameters for Zn")

    monkeypatch.setattr(as_ase, "calculator", refuses)
    choice = _build(catalog, tmp_path, ZIF8, orientation="energy",
                    angle_step="90").rotation

    assert choice.engine == ""
    assert choice.why == "no parameters for Zn"


@pytest.mark.slow
def test_too_many_candidates_is_refused_before_the_first_energy(
        catalog, tmp_path, monkeypatch):
    """Two kinds of linker at one degree are 260 000 frameworks, and
    the sentence names the step that fits."""
    from xtal.ff import as_ase

    def asked(*_args, **_kwargs):
        raise AssertionError("an energy was asked for")

    monkeypatch.setattr(as_ase, "calculator", asked)
    with pytest.raises(SizeRefused, match="angle step of .* fits"):
        _build(catalog, tmp_path, ZIF8, repeat="2x1x1",
               orientation="energy", angle_step="1")


@pytest.mark.slow
def test_an_assistant_is_told_a_refused_search_by_its_code(tmp_path):
    from xtal.agent.session import BuildFailed, Session

    with pytest.raises(BuildFailed) as refused:
        Session.build("mof.build", tmp_path / "ws", topology="sod",
                      nodes="Zn_T4", edges="P2E27", repeat="2x1x1",
                      orientation="energy", angle_step=1)

    assert [d.code for d in refused.value.result.diagnostics] \
        == ["SIZE_LIMIT"]


def test_stop_is_honoured_between_candidates(catalog, tmp_path):
    from xtal.modules.job import Cancellation, Cancelled

    cancel, lines = Cancellation(), []

    def log(line):
        lines.append(line)
        if line.startswith("candidate 3 "):
            cancel.cancel()

    with pytest.raises(Cancelled):
        _build(catalog, tmp_path, ZIF8, orientation="energy",
               cancel=cancel, log=log)

    assert lines[-1].startswith("candidate 3 of")


def test_a_framework_with_no_linker_has_no_turn_to_choose(catalog,
                                                          tmp_path):
    lines = []
    outcome = _build(catalog, tmp_path, ("pcu", "N59", ""),
                     orientation="energy", log=lines.append)

    assert outcome.rotation is None
    assert any("no turn to choose" in line for line in lines)


@pytest.mark.slow
def test_the_other_orientations_never_search_for_an_energy(
        catalog, tmp_path, monkeypatch):
    """``consistent`` is still the default, and neither rule's build
    may change because a third one exists."""
    def searched(*_args, **_kwargs):
        raise AssertionError("searched for an energy")

    monkeypatch.setattr(rotation, "by_energy", searched)
    outcome = _build(catalog, tmp_path, ZIF8)
    found = _build(catalog, tmp_path, ZIF8, orientation="as-found")

    assert outcome.request.orientation == "consistent"
    assert outcome.rotation is None and found.rotation is None
    assert outcome.closest == pytest.approx(1.63, abs=0.02)


# ----------------------------------------------------------- the halves

def test_every_half_of_the_cubic_point_group_is_found():
    """m-3m has three subgroups of index two: 432, m-3 and -43m.  The
    last is the one ZIF-8 needs, and missing it would leave the
    crystal's own arrangement out of the search."""
    import itertools

    rotations = np.array([
        np.diag(signs)[list(order)]
        for order in itertools.permutations(range(3))
        for signs in itertools.product((1, -1), repeat=3)], dtype=int)
    halves = rotation._halves((rotations, np.zeros((48, 3))))

    assert [len(r) for r, _t in halves] == [24, 24, 24]
    proper = [np.linalg.det(r) > 0 for r, _t in halves]
    inverted = [any(np.array_equal(m, -np.eye(3)) for m in r)
                for r, _t in halves]
    assert sorted((int(p.sum()), i) for p, i in zip(
        proper, inverted, strict=True)) \
        == [(12, False), (12, True), (24, False)]
