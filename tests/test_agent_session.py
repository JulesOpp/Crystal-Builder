"""The agent session: verbs over the command stack, and what they say.

An agent edits through the same commands a person's clicks push, so
every product rule the commands carry -- bonds only on request,
markers held back, the chemistry step never by default -- has to hold
here too.  These tests are the ones that notice when a verb reaches
around a command instead of pushing one.
"""

import json
from pathlib import Path

import numpy as np
import pytest

from xtal.agent import diagnostics
from xtal.agent.capabilities import VERBS, capabilities, help_for
from xtal.agent.session import Session
from xtal.core import bonding
from xtal.io import write_cif
from xtal.io.project import read_project


def test_adding_an_atom_does_not_perceive_bonds(quartz):
    """If this breaks, an agent's atom arrives bonded to whatever it
    happens to land near -- the rule Recalculate Bonds exists for."""
    session = Session(quartz)
    before = len(bonding.graph(session.structure).bonds)
    # Near an oxygen, where perception would certainly bond a silicon.
    oxygen = session.cell.frac[session.cell.indices_of_site(1)[0]]
    answer = session.add_atom("Si", frac=oxygen + [0.25, 0, 0])
    assert answer.ok
    graph = bonding.graph(session.structure)
    new_atoms = session.cell.indices_of_site(2)
    assert all(graph.coordination()[a] == 0 for a in new_atoms)
    assert len(graph.bonds) == before
    assert any(d.code == "BONDS_NOT_RECALCULATED"
               for d in answer.diagnostics)


def test_an_atom_added_bonded_to_an_anchor_has_that_bond_only(quartz):
    session = Session(quartz)
    silicon = int(session.cell.indices_of_site(0)[0])
    frac = session.cell.frac[silicon] + [0.0, 0.0, 0.3]
    answer = session.add_atom("H", frac=frac, bonded_to=silicon)
    assert answer.ok
    graph = bonding.graph(session.structure)
    hydrogen = [a for a in session.cell.indices_of_site(2)
                if silicon in graph.neighbors(a)]
    assert hydrogen, "the hydrogen should be bonded to its anchor"
    assert all(graph.coordination()[a] == 1 for a in hydrogen)


def test_every_verb_is_one_undo_step(rutile):
    """An agent that undoes once must get back exactly the structure
    before its last verb -- not part of it, and not two verbs."""
    session = Session(rutile)
    steps = [
        lambda: session.add_atom("O", frac=[0.5, 0.5, 0.5]),
        lambda: session.set_element([0], "Zr"),
        lambda: session.move_sites([1], frac_delta=[0.01, 0.01, 0]),
        lambda: session.set_cell(4.7, 4.7, 3.0, 90, 90, 90),
        lambda: session.supercell(1, 1, 2),
        lambda: session.slab((1, 1, 0), layers=2, vacuum=10.0),
        lambda: session.recalculate_bonds(),
        lambda: session.reduce_to_p1(),
        lambda: session.delete_sites([0]),
    ]
    for step in steps:
        before = session.structure.copy()
        depth = session.stack.depth
        answer = step()
        assert answer.ok, answer
        assert session.stack.depth == depth + 1, answer.verb
        session.undo()
        assert session.stack.depth == depth
        assert _same(session.structure, before), answer.verb
        session.redo()


def _same(a, b) -> bool:
    return (a.n_sites == b.n_sites
            and [s.element for s in a.sites] == [s.element for s in b.sites]
            and np.allclose([s.frac for s in a.sites],
                            [s.frac for s in b.sites])
            and np.allclose(a.lattice.matrix, b.lattice.matrix)
            and a.space_group.number == b.space_group.number)


def test_a_refused_operation_pushes_nothing(rutile):
    """A refusal that left a no-op on the stack would make undo appear
    to do nothing -- the thing Document.operate refuses to do too."""
    session = Session(rutile)
    answer = session.prepare(steps=["deuterium"])
    assert not answer.ok
    assert session.stack.depth == 0
    assert answer.diagnostics[0].code in ("NOTHING_TO_DO",
                                          "OPERATION_REFUSED")


def test_a_slab_of_a_zero_plane_is_a_refusal_not_an_exception(rutile):
    session = Session(rutile)
    answer = session.slab((0, 0, 0))
    assert not answer.ok
    assert session.stack.depth == 0
    assert answer.diagnostics[0].code == "OPERATION_REFUSED"


def test_a_marker_is_held_back_from_an_optimisation_and_said_so(
        dry_ice):
    """If the marker reached the engine UFF would refuse the crystal;
    if it moved, the force field would have changed the user's atoms."""
    session = Session(dry_ice)
    session.add_atom("X", frac=[0.5, 0.5, 0.5])
    marker = session.structure.sites[-1].frac.copy()
    answer = session.optimize(max_steps=3)
    assert answer.ok, answer
    assert np.allclose(session.structure.sites[-1].frac, marker)
    assert any(d.code == "MARKERS_PRESENT"
               for d in session.inspect().diagnostics)


def test_an_optimisation_changes_neither_atoms_nor_bonds(dry_ice):
    session = Session(dry_ice)
    session.recalculate_bonds()
    bonds = len(bonding.graph(session.structure).bonds)
    atoms = session.n_atoms
    session.optimize(max_steps=5)
    assert session.n_atoms == atoms
    assert len(bonding.graph(session.structure).bonds) == bonds


def test_an_unconverged_optimisation_says_so(dry_ice):
    answer = Session(dry_ice).optimize(max_steps=1, tolerance=1e-9)
    assert not answer.data["converged"]
    assert any(d.code == "NOT_CONVERGED" for d in answer.diagnostics)


def test_prepare_never_caps_unless_asked_and_warns_either_way(
        tmp_path):
    """The trimer step changes the chemistry: left out of the default,
    and a warning whichever way it went (prepare.CHEMISTRY)."""
    from xtal.core import prepare as core

    session = Session.open("resources/samples/MIL53.cif")
    answer = session.prepare()
    assert "cap" not in answer.data.get("steps", core.DEFAULT_STEPS)
    assert "cap" not in core.DEFAULT_STEPS
    steps = [d.where for d in answer.diagnostics
             if d.code == "PREPARE_STEP"]
    assert "cap" not in steps
    assert all(d.level != "error" for d in answer.diagnostics)


def test_a_chemistry_caution_is_a_warning_not_a_step(monkeypatch,
                                                     rutile):
    """A caution from prepare.run must reach the agent as a warning it
    has to pass on, not an info line among the steps."""
    from xtal.commands import prepare as prepare_commands
    from xtal.core import prepare as core

    changed = rutile.copy()
    changed.sites[0].element = "Zr"

    def run(structure, steps):
        return core.Outcome(changed, ["did it"],
                            ["Complete M3O trimers changes the "
                             "chemistry of the material -- ..."])

    monkeypatch.setattr(prepare_commands.core, "run", run)
    answer = Session(rutile).prepare(steps=["cap"])
    assert answer.ok
    warned = [d for d in answer.diagnostics
              if d.code == "CHEMISTRY_CHANGED"]
    assert warned and warned[0].level == "warning"


def test_a_refused_scan_is_a_diagnostic_not_an_exception(halite):
    """Every Na-Cl distance in Fm-3m is fixed by the group; the scan
    refuses before its first point, and the agent reads a code."""
    session = Session(halite)
    session.recalculate_bonds()
    answer = session.run("scan.run", axis1="distance 0, 1",
                         axis1_start=2.7, axis1_stop=2.9,
                         axis1_steps=2)
    assert not answer.ok
    assert answer.diagnostics[0].code == "MODULE_FAILED"
    assert "space group ties it" in answer.message
    assert session.stack.depth == 1       # only the recalculation


def test_the_thermochemistry_verb_reports_g_and_logs_the_entry(
        tmp_path, rutile):
    """G at the asked temperature comes back as a number an agent can
    read, the run is filed in the entry, the session's structure is not
    relaxed under it, and the log names the verb rather than the
    module it runs."""
    cif = tmp_path / "rutile.cif"
    write_cif(rutile, cif)
    session = Session.open(cif, workspace=tmp_path / "ws")
    before = [site.frac.copy() for site in session.structure.sites]
    answer = session.thermochemistry(
        engine="uff", temperature=300.0, method="gamma",
        tolerance=0.05, parameter_set="uff")
    assert answer.ok, answer.message
    data = answer.data
    assert data["temperature"] == 300.0
    assert data["system"] == "crystal"
    assert data["g"] == pytest.approx(data["h"] - data["ts"])
    assert data["s"] > 0
    assert "UFF (uff)" in data["report_text"]
    assert (Path(data["run"]) / "thermo.dat").is_file()
    assert all(np.array_equal(a, site.frac) for a, site in
               zip(before, session.structure.sites, strict=True))
    assert session.stack.depth == 0
    rows = [json.loads(line) for line in
            session.log_path.read_text().splitlines()]
    assert rows[-1]["verb"] == "thermochemistry"
    assert rows[-1]["args"]["tolerance"] == 0.05


def test_imaginary_modes_are_said_by_code_and_counted_in_the_data(rutile):
    """An agent reading G off a structure that was not at a minimum is
    told so by a code it can look up, not by a sentence in a table."""
    squeezed = rutile.copy()
    squeezed.set_frac(1, squeezed.sites[1].frac * 0.9)
    answer = Session(squeezed).thermochemistry(
        relax_first=False, method="gamma")
    assert answer.ok
    assert answer.data["imaginary_modes"] > 0
    assert "IMAGINARY_MODES" in [d.code for d in answer.diagnostics]


def test_a_phonopy_supercell_over_the_limit_is_size_limit_not_a_failure(
        rutile):
    """Refused before the relaxation, by the code the supercell verb
    uses, and naming the size -- not a ``MODULE_FAILED`` to retry."""
    pytest.importorskip("phonopy")
    answer = Session(rutile).thermochemistry(method="phonopy",
                                             supercell="20 20 20")
    assert not answer.ok
    assert [d.code for d in answer.diagnostics] == ["SIZE_LIMIT"]


def test_a_thermochemistry_option_neither_run_nor_engine_has_is_a_typeerror(
        rutile):
    """Dropped silently, a misspelt ``tolerence`` would run at the
    default and hand back a G the agent thinks it asked for."""
    with pytest.raises(TypeError, match="tolerence"):
        Session(rutile).thermochemistry(tolerence=0.001)


def test_an_unknown_engine_is_refused_by_code(rutile):
    answer = Session(rutile).energy(engine="no-such-engine")
    assert not answer.ok
    assert answer.diagnostics[0].code == "ENGINE_UNAVAILABLE"


def test_a_saved_session_opens_as_the_same_structure_in_the_project_reader(
        tmp_path, quartz):
    cif = tmp_path / "quartz.cif"
    write_cif(quartz, cif)
    session = Session.open(cif, workspace=tmp_path / "ws")
    session.add_atom("H", frac=[0.1, 0.2, 0.3])
    saved = session.save()
    assert saved.suffix == ".xtalproj"
    assert saved.parent == session.entry.path
    structure, _view, _session = read_project(saved)
    assert structure.n_sites == 3
    assert not session.modified


def test_opening_copies_the_file_into_the_workspace_and_follows_it(
        tmp_path, rutile):
    cif = tmp_path / "rutile.cif"
    write_cif(rutile, cif)
    session = Session.open(cif, workspace=tmp_path / "ws")
    assert session.path.parent == session.entry.path
    assert session.path != cif
    assert session.structure.meta["source"] == str(cif)


def test_the_log_records_every_verb_as_one_json_line(tmp_path, rutile):
    cif = tmp_path / "rutile.cif"
    write_cif(rutile, cif)
    session = Session.open(cif, workspace=tmp_path / "ws")
    session.recalculate_bonds()
    session.set_element([0], "Sn")
    session.undo()
    rows = [json.loads(line) for line in
            session.log_path.read_text().splitlines()]
    assert [r["verb"] for r in rows] == ["open", "recalculate_bonds",
                                         "set_element", "undo"]


def test_a_project_keeps_the_view_it_was_opened_with(tmp_path, rutile):
    """An agent that opens and saves somebody's project must not reset
    the way they were looking at it."""
    from xtal.io.project import write_project
    path = tmp_path / "ws" / "r" / "r.xtalproj"
    path.parent.mkdir(parents=True)
    write_project(rutile, path, view={"style": "spacefill"},
                  session={"selection": [0]})
    session = Session.open(path)
    session.save()
    _structure, view, saved = read_project(path)
    assert view == {"style": "spacefill"}
    assert saved["selection"] == [0]


def test_every_diagnostic_code_has_a_suggestion():
    for code, known in diagnostics.CODES.items():
        assert known.level in ("info", "warning", "error"), code
        assert known.suggestion.strip(), code


def test_an_unknown_diagnostic_code_cannot_be_raised():
    with pytest.raises(KeyError):
        diagnostics.Diagnostic("NOT_A_CODE", "anything")


def test_capabilities_names_the_extra_a_missing_engine_needs(
        monkeypatch):
    from xtal.ff import ENGINES
    from xtal.params import Availability

    engine = ENGINES.get("mace")
    monkeypatch.setattr(type(engine), "availability",
                        lambda self, **_: Availability(
                            False, "pip install crystal-builder[mace]"),
                        raising=False)
    found = {e["name"]: e for e in capabilities()["engines"]}
    assert not found["mace"]["available"]
    assert "mace" in found["mace"]["reason"]


def test_every_verb_capabilities_names_is_a_method_with_help():
    for verb in VERBS:
        assert hasattr(Session, verb), verb
        assert help_for(verb).startswith(f"Session.{verb}(")


def test_the_log_summary_counts_steps_and_warnings_not_opens_and_saves(
        tmp_path, dry_ice):
    from xtal.agent.session import summarise_log

    cif = tmp_path / "dry_ice.cif"
    write_cif(dry_ice, cif)
    session = Session.open(cif, workspace=tmp_path / "ws")
    session.recalculate_bonds()
    session.optimize(max_steps=1, tolerance=1e-9)    # NOT_CONVERGED
    session.save()
    steps, warnings = summarise_log(session.log_path)
    assert steps == 2
    assert warnings >= 1
    assert summarise_log(tmp_path / "nothing.jsonl") is None


def test_reopening_the_cif_after_a_save_points_at_the_project(
        tmp_path, rutile):
    """An agent that runs one script per step and reopens the CIF each
    time redoes everything before it -- seen end to end: six opens and
    six prepares for one prepared structure."""
    cif = tmp_path / "rutile.cif"
    write_cif(rutile, cif)
    first = Session.open(cif, workspace=tmp_path / "ws")
    first.set_element([0], "Sn")
    project = first.save()

    again = Session.open(first.entry.path / "rutile.cif")
    codes = [d.code for d in again.opened.diagnostics]
    assert codes == ["PROJECT_EXISTS"]
    assert again.opened.diagnostics[0].where == str(project)

    resumed = Session.open(project)
    assert resumed.opened.diagnostics == []
    assert resumed.structure.sites[0].element == "Sn"


def test_fill_pores_puts_one_ion_beside_each_named_atom(tmp_path):
    """A script gets the counter-ion mode through the same command the
    dialog pushes: one undo step, one ion per atom, none bonded."""
    from pathlib import Path

    sample = (Path(__file__).resolve().parents[1] / "resources"
              / "samples" / "MOF-5.cif")
    s = Session.open(sample, workspace=tmp_path / "ws")
    s.reduce_to_p1()
    graph = bonding.graph(s.structure)
    oxygens = [i for i, e in enumerate(s.cell.elements)
               if e == "O" and any(s.cell.elements[j] == "C"
                                   for j in graph.neighbors(i))][:4]
    before = s.n_atoms

    answer = s.fill_pores("Na", beside=oxygens, seed=1)

    assert answer.ok, answer.message
    assert answer.data == {"placed": 4, "missed": []}
    assert s.n_atoms == before + 4
    ions = range(before, s.n_atoms)
    assert all(bonding.graph(s.structure).neighbors(i) == []
               for i in ions)
    s.undo()
    assert s.n_atoms == before


def test_fill_pores_refuses_a_guest_it_cannot_read(rutile):
    """Neither an element nor a file is a refusal with a sentence, not
    an exception and not sodium."""
    s = Session(rutile)
    answer = s.fill_pores("Nax", count=3)

    assert not answer.ok
    assert "neither an element nor a file" in answer.message
    assert s.stack.is_clean


def test_place_molecule_at_a_point_is_one_logged_step(tmp_path,
                                                      dry_ice):
    """The molecule from one file at a point in another's cell, through
    the command the dialog pushes: one undo step, logged, and a crowded
    point placed with the contact named rather than refused."""
    from xtal import Lattice, Structure

    solvent = tmp_path / "co2.cif"
    write_cif(dry_ice, solvent)
    host = tmp_path / "host.cif"
    write_cif(Structure.from_arrays(Lattice.cubic(14.0), ["Na"],
                                    [[0.0, 0.0, 0.0]],
                                    space_group="Fm-3m"), host)
    s = Session.open(host, workspace=tmp_path / "ws")
    before = s.n_atoms

    answer = s.place_molecule(str(solvent), [0.3, 0.2, 0.1])

    assert answer.ok, answer.message
    assert answer.message == "placed CO2 at (0.3000, 0.2000, 0.1000)"
    assert s.n_atoms == before + 3
    assert s.structure.space_group.is_p1
    assert answer.data["contact"]["of"] == "host"
    codes = [d.code for d in answer.diagnostics]
    assert "SYMMETRY_NOTE" in codes and "CLOSE_CONTACT" not in codes
    log = (s.entry.path / "agent-session.jsonl").read_text()
    assert "place_molecule" in log

    crowded = s.place_molecule(str(solvent), [0.0, 0.0, 0.0])
    assert crowded.ok
    assert "CLOSE_CONTACT" in [d.code for d in crowded.diagnostics]

    s.undo()
    s.undo()
    assert s.n_atoms == before


def test_substitute_turns_mof5_into_irmof3_in_one_step(tmp_path):
    """The same command the dialog pushes: one amine per ring, and the
    edit is one undo step with nothing to report."""
    from collections import Counter
    from pathlib import Path

    from xtal.build import installed as rdkit_installed

    if not rdkit_installed():
        pytest.skip("the build extra")
    sample = (Path(__file__).resolve().parents[1] / "resources"
              / "samples" / "MOF-5.cif")
    s = Session.open(sample, workspace=tmp_path / "ws")

    answer = s.substitute("NH2", per_ring=True)

    assert answer.ok, answer.message
    assert Counter(s.cell.elements)["N"] == 24
    assert s.history()[-1] == "Substitute rings with Amino"
    s.undo()
    assert "N" not in s.cell.elements


def test_substitute_refuses_what_is_not_a_group(rutile):
    s = Session(rutile)
    answer = s.substitute("[*]C[*]", per_ring=True)

    assert not answer.ok
    assert "is not a group" in answer.message
    assert s.stack.is_clean


def test_select_answers_with_atoms_and_pushes_nothing(rutile):
    """A selection is a question, not an edit: an agent that got one
    onto the undo stack would undo its last real change by asking."""
    session = Session(rutile)
    answer = session.select("coordination", element="Ti", op="=", n=6)
    assert answer.ok and answer.data["atoms"] == [0, 1]
    assert session.history() == []
    shell = session.select("neighbours", atoms=[0])
    assert 0 not in shell.data["atoms"] and shell.data["atoms"]
    bonds = session.select("bonds", first="Ti", second="O",
                           longest=1.96)
    assert len(bonds.data["bonds"]) == 8 and not bonds.data["atoms"]
    assert session.select("label", pattern="Zn*").message == \
        "nothing matched"
    with pytest.raises(ValueError):
        session.select("colour")


class _PullsCarbonAndOxygenApart:
    """A calculator whose minimum puts every oxygen of dry ice
    ``length`` A from its carbon: 2.0 A is 1.44 x the sum of their
    covalent radii, where perception (1.15 x) no longer bonds them."""

    name = "pull"
    provides_forces = True
    provides_stress = False
    warnings = []

    def __init__(self, structure, length=2.0):
        self.length = length
        from xtal.core import p1

        cell = p1.expand(structure)
        self._n = cell.n_atoms
        carbons = [i for i, e in enumerate(cell.elements) if e == "C"]
        cart = cell.cart
        matrix = structure.lattice.matrix
        self._pairs = []
        for o, element in enumerate(cell.elements):
            if element != "O":
                continue
            nearest = min(carbons, key=lambda c: np.linalg.norm(
                _nearest_image(cart[o] - cart[c], matrix)))
            self._pairs.append((o, nearest))

    @property
    def n_atoms(self):
        return self._n

    def summary(self):
        return "pulls C-O apart"

    def stop_with(self, cancel):
        pass

    def compute(self, positions, matrix):
        from xtal.ff.api import Result

        positions = np.asarray(positions, dtype=float)
        forces = np.zeros_like(positions)
        energy = 0.0
        for o, c in self._pairs:
            d = _nearest_image(positions[o] - positions[c], matrix)
            r = float(np.linalg.norm(d))
            energy += (r - self.length) ** 2
            push = -2.0 * (r - self.length) * d / r
            forces[o] += push
            forces[c] -= push
        return Result(energy, forces, {"pull": energy})


def _nearest_image(delta, matrix):
    matrix = np.asarray(matrix, dtype=float)
    frac = delta @ np.linalg.inv(matrix)
    return (frac - np.round(frac)) @ matrix


def test_a_relaxation_that_would_change_the_bonding_says_so(
        monkeypatch, dry_ice):
    """If this breaks, an agent relaxes a structure apart and reports
    it as fine: the drawn bonds never follow the atoms, so nothing
    else in the answer says that a C-O bond now spans 2 A."""
    session = Session(dry_ice)
    bonds = len(bonding.perceive(session.structure))
    calculator = _PullsCarbonAndOxygenApart(session.structure)
    monkeypatch.setattr(session, "_calculator",
                        lambda engine, options: (calculator, None))
    answer = session.optimize(engine="pull", max_steps=200)
    assert answer.ok, answer
    assert answer.data["max_displacement"] > 0.5
    warned = [d for d in answer.diagnostics
              if d.code == "BONDING_WOULD_CHANGE"]
    assert len(warned) == 1 and warned[0].level == "warning"
    assert warned[0].message == (
        "the relaxation moved 0 bond(s) into and 8 out of bonding "
        "distance; bonds were left as they were")
    assert len(bonding.perceive(session.structure)) == bonds
    assert len(session.history()) == 1


def test_bonds_left_stale_by_a_move_are_not_blamed_on_the_relaxation(
        monkeypatch, dry_ice):
    """A move leaves the drawn C-O bonds spanning 2.0 A; relaxing on to
    2.1 A changes nothing perception bonds.  If this breaks, the agent
    is told its relaxation broke bonds that its own move broke."""
    session = Session(dry_ice)
    drawn = len(bonding.perceive(session.structure))
    x = 2.0 / (np.sqrt(3) * 5.624)
    assert session.move_sites([1], to=[x, x, x]).ok
    calculator = _PullsCarbonAndOxygenApart(session.structure, 2.1)
    monkeypatch.setattr(session, "_calculator",
                        lambda engine, options: (calculator, None))
    answer = session.optimize(engine="pull", max_steps=200)
    assert answer.ok, answer
    assert answer.data["max_displacement"] > 0.05
    assert len(bonding.perceive(session.structure)) == drawn
    assert not any(d.code == "BONDING_WOULD_CHANGE"
                   for d in answer.diagnostics)


def test_the_bonding_check_steps_aside_when_the_cell_changed_its_atom_count(
        dry_ice):
    """An oxygen moved onto 4b (1/2, 1/2, 1/2) merges its orbit of
    eight into four.  If this breaks, the check raises after the
    relaxation was already applied, and the agent gets a traceback
    for a step that happened."""
    from xtal.agent.session import _bonding_would_change
    from xtal.core import p1

    merged = dry_ice.copy()
    merged.sites[1].frac = np.array([0.5, 0.5, 0.5])
    assert p1.expand(merged).n_atoms != p1.expand(dry_ice).n_atoms
    assert _bonding_would_change(dry_ice, merged) is None


def test_a_relaxation_that_keeps_the_bonding_says_nothing(dry_ice):
    session = Session(dry_ice)
    answer = session.optimize(max_steps=5)
    assert answer.ok, answer
    assert answer.data["max_displacement"] > 0
    assert not any(d.code == "BONDING_WOULD_CHANGE"
                   for d in answer.diagnostics)


def _scan_that_runs_nothing(monkeypatch, run=None):
    """The real scan's parameters over a run that relaxes nothing:
    the count is read from the parameters, before the run."""
    import dataclasses

    from xtal.modules import MODULES
    from xtal.modules.job import JobResult
    from xtal.modules.scan import SCAN

    action = dataclasses.replace(
        SCAN.actions[0], run=run or (lambda job: JobResult("scanned")))
    module = dataclasses.replace(SCAN, actions=(action,))
    monkeypatch.setattr(MODULES, "find", lambda name: (module, action))


@pytest.mark.parametrize("direction, points",
                         [("forward", 5), ("both", 10)])
def test_a_scan_of_many_points_says_how_many(monkeypatch, rutile,
                                             direction, points):
    """If this breaks, an agent starts a grid of hours without the
    person hearing how big it is.  The empty second axis is not
    walked, so its default step count is not multiplied in."""
    _scan_that_runs_nothing(monkeypatch)
    answer = Session(rutile).run("scan.run", axis1="a",
                                 axis1_start=4.5, axis1_stop=4.7,
                                 axis1_steps="5", direction=direction)
    assert answer.ok, answer
    sized = [d for d in answer.diagnostics if d.code == "SCAN_SIZE"]
    assert len(sized) == 1 and sized[0].level == "info"
    assert sized[0].message == (f"{points} points, each a relaxation, "
                                f"written as it finishes")


def test_a_scan_that_raises_still_says_how_big_it_was(monkeypatch,
                                                      rutile):
    """The size is said before the run; a run that raises must not
    take it away with the answer it could not give."""
    def run(job):
        raise RuntimeError("the engine died at the first point")

    _scan_that_runs_nothing(monkeypatch, run)
    answer = Session(rutile).run("scan.run", axis1="a",
                                 axis1_start=4.5, axis1_stop=4.7,
                                 axis1_steps=3, direction="both")
    assert not answer.ok
    assert [d.code for d in answer.diagnostics] == ["MODULE_FAILED",
                                                    "SCAN_SIZE"]
    assert answer.diagnostics[1].message.startswith("6 points")


def test_a_single_point_scan_says_nothing(monkeypatch, rutile):
    _scan_that_runs_nothing(monkeypatch)
    answer = Session(rutile).run("scan.run", axis1="a",
                                 axis1_start=4.6, axis1_stop=4.6,
                                 axis1_steps=1, direction="forward")
    assert answer.ok, answer
    assert not any(d.code == "SCAN_SIZE" for d in answer.diagnostics)


def test_opening_into_another_workspace_says_the_file_stayed_where_it_was(
        tmp_path, rutile):
    """If this breaks, an agent that named a workspace believes its
    work is filed there, and looks for it in the wrong folder."""
    cif = tmp_path / "rutile.cif"
    write_cif(rutile, cif)
    first = Session.open(cif, workspace=tmp_path / "first")
    second = Session.open(first.path, workspace=tmp_path / "second")
    assert second.path == first.path
    ignored = [d for d in second.opened.diagnostics
               if d.code == "WORKSPACE_IGNORED"]
    assert len(ignored) == 1 and ignored[0].level == "info"
    assert ignored[0].message == (
        f"{first.path} already belongs to the workspace at "
        f"{(tmp_path / 'first').resolve()}; {tmp_path / 'second'} was "
        f"not used")
    again = Session.open(first.path, workspace=tmp_path / "first")
    assert not any(d.code == "WORKSPACE_IGNORED"
                   for d in again.opened.diagnostics)


# ----------------------------------------------------------------------
#  band_path
# ----------------------------------------------------------------------

def test_band_path_names_the_cell_its_points_belong_to(halite):
    """An assistant hands the numbers on into an input file: without
    the cell beside them it has no way to know whose they are."""
    s = Session(halite)
    answer = s.band_path()
    assert answer.ok
    assert answer.data["path"] == "GXU,KGLWX"
    assert answer.data["basis"] == "cell"
    assert answer.data["points"]["X"] == [0, 1, 0]
    assert answer.data["cell"]["a"] == pytest.approx(5.64, abs=0.01)
    assert answer.data["bravais"] == "cF2"
    assert "Hinuma" in answer.data["cite"]
    assert [d.code for d in answer.diagnostics] == ["FOLDED_CELL"]

    other = s.band_path(basis="primitive")
    assert other.data["points"]["X"] == [0.5, 0, 0.5]
    assert other.data["cell"]["a"] == pytest.approx(3.99, abs=0.01)
    assert not other.diagnostics
    assert [row["label"] for row in other.data["vertices"]] == [
        "G", "X", "U", "K", "G", "L", "W", "X"]
    assert not s.history()


@pytest.mark.slow
def test_the_folded_cells_remedy_unfolds_it():
    """The remedy names the tolerance the folding was counted at.  At
    spglib's own, MFU-4l's four decimals hide the centring, and an
    assistant that followed it would be told the same again."""
    s = Session.open("resources/samples/MFU4l.cif")
    assert "FOLDED_CELL" in [d.code for d in s.band_path().diagnostics]
    assert s.standardize(symprec=0.05, to_primitive=True).ok
    assert "FOLDED_CELL" not in [
        d.code for d in s.band_path().diagnostics]


def test_band_path_says_when_the_atoms_could_not_be_read():
    """The path is then of the cell's shape, which for a centred
    crystal is the wrong one, and is not the convention's."""
    pytest.importorskip("ase")
    s = Session.open("resources/samples/CFA1.cif")
    answer = s.band_path(basis="primitive")
    assert answer.ok
    assert [d.code for d in answer.diagnostics] == ["SYMMETRY_UNREADABLE"]
    assert answer.data["basis"] == "cell"
    assert answer.data["convention"] == "setyawan-curtarolo"


def test_band_path_refuses_what_it_does_not_have(halite, monkeypatch):
    from xtal.analysis import kpath
    s = Session(halite)
    refused = s.band_path(convention="bradley")
    assert not refused.ok and "hpkot" in refused.message
    assert not s.band_path(basis="reciprocal").ok
    assert not s.band_path(density=0).ok
    monkeypatch.setattr(kpath, "installed", lambda: False)
    missing = s.band_path(convention="setyawan-curtarolo")
    assert [d.code for d in missing.diagnostics] == ["MODULE_UNAVAILABLE"]


def test_band_path_of_a_layer_stays_in_its_plane_and_says_it_is_one(
        graphene, halite):
    """An assistant asked for graphene's bands is handed Gamma, M, K,
    Gamma without having to know to ask; the plane is in the data."""
    s = Session(graphene)
    answer = s.band_path()
    assert answer.ok and answer.data["path"] == "GMKG"
    assert answer.data["layer"]["plane"] == [0, 0, 1]
    assert answer.data["layer"]["vacuum"]
    assert answer.data["convention"] == "layer"
    assert not answer.diagnostics
    assert s.band_path(convention="hpkot").data["path"] \
        == "GMKGALHA,LM,HK"
    refused = Session(halite).band_path(convention="layer")
    assert not refused.ok and "not a layer" in refused.message


def test_band_path_of_a_stack_names_the_sheets_it_could_be_asked_for():
    s = Session.open("resources/samples/NiHITP.cif")
    usual = s.band_path()
    assert usual.data["path"] == "GMKGALHA,LM,HK"
    assert usual.data["layer"]["vacuum"] is False
    sheet = s.band_path(convention="layer")
    assert sheet.data["path"] == "GMKG"
    assert [d.code for d in sheet.diagnostics] == ["SYMMETRY_NOTE"]
