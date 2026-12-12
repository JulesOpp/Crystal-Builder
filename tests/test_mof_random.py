"""``xtal run mof.random``: frameworks named by PORMAKE2's sampler and
built by ours, into one run folder.

The sampler is upstream's
(``xtal/mof/pormake2/random_mof_generation``), so what is held here is
what we changed under it and what we promise about it: that a seed
means the same names everywhere, that its names reach *our* blocks,
and that one bad build costs one row.
"""

import csv
import importlib
import importlib.util
import json
import random
import warnings
from pathlib import Path

import pytest

from xtal import cli
from xtal.core import limits
from xtal.io import FORMATS
from xtal.modules import MODULES, Job
from xtal.modules import record as module_record
from xtal.modules.mof_random import NAMES
from xtal.mof.catalog import database_root, has_ase, pormake2_blocks
from xtal.workspace import Workspace

pytestmark = [
    pytest.mark.skipif(
        database_root() is None or pormake2_blocks() is None
        or not has_ase(),
        reason="the MOF builder needs ase and the vendored blocks"),
    pytest.mark.filterwarnings("ignore:Optimal rotation:UserWarning"),
]

#: Three small metal frameworks, in upstream's spelling: ``E27`` is the
#: imidazolate here called ``P2E27``, and is another linker in PORMAKE.
METAL = ["dia+M2+E27", "sod+M2+E27", "dia+M18+E27"]


def _generator():
    """The vendored sampler's two modules.  Imported here: everything in
    this file that does not use them should not load the builder."""
    from xtal.mof.build import import_pormake, import_pormake2

    import_pormake()
    import_pormake2()
    from xtal.mof.pormake2.random_mof_generation import _common, mof_names

    return _common, mof_names


def _names(folder, mode="metal", **kwargs):
    _common, mof_names = _generator()
    return mof_names.generate_names(
        mode=mode, out_file=Path(folder) / "names.txt", overwrite=True,
        say=lambda _text: None,
        **{"count": 4, "seed": 1, "max_atoms": 300, **kwargs})


def _run(tmp_path, **params):
    """The run, and its folder, as ``xtal run --workspace`` makes it."""
    module, action = MODULES.find("mof.random")
    params = action.coerce(params)
    folder = module_record.open_run(
        Workspace.create(tmp_path / "ws").add_document(module.label),
        module, action, params)
    job = Job(params=params, folder=folder, label="mof.random")
    return job, action


@pytest.fixture
def named(monkeypatch):
    """Put these names in place of the sampler's: the builds are what
    is tested, and the sampler may draw three hundred atoms."""
    _common, mof_names = _generator()

    def draw(names):
        def generate(out_file, **_kwargs):
            out_file.write_text("\n".join(names) + "\n", encoding="utf-8")
            return list(names)
        monkeypatch.setattr(mof_names, "generate_names", generate)
    return draw


def _status(folder):
    path = Path(folder) / "generation_status.csv"
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


# ------------------------------------------------------------ the names

@pytest.fixture
def few_nets(monkeypatch):
    """Draw from nets that load in milliseconds: every draw and screen
    is the same, and most of the RCSR is a quarter of a second each."""
    _common, mof_names = _generator()
    monkeypatch.setattr(
        mof_names, "valid_topology_names",
        lambda _nets: ["cds", "dia", "lon", "nbo", "pcu", "pts", "qtz",
                       "sod", "sql", "srs", "ths"])


@pytest.mark.slow
def test_the_same_seed_names_the_same_frameworks(tmp_path, few_nets):
    """And a larger count starts with the same ones, which is what lets
    a run be extended."""
    first = _names(tmp_path, count=6)
    assert len(set(first)) == 6
    assert _names(tmp_path, count=6) == first
    assert _names(tmp_path, count=2) == first[:2]
    assert _names(tmp_path, count=6, seed=2) != first


@pytest.mark.slow
def test_a_seed_names_these_frameworks_on_every_machine(tmp_path):
    """Drawn from the whole list of nets.  Nothing in ``metal`` mode
    rests on a fit, so nothing here may differ by platform: a change
    means every seed anybody wrote down now means something else."""
    assert _names(tmp_path, count=2) == ["dia+M42+E94", "pbz+M9+E120"]


@pytest.mark.slow
def test_every_sampled_name_passes_pm2s_screens(tmp_path, few_nets):
    """Asked again of the finished names, with upstream's own checker
    and count: a screen that stopped being applied would otherwise show
    only as odd frameworks."""
    common, _mof_names = _generator()
    from xtal.mof.pormake2.random_mof_generation.mof_generation import (
        _load_name,
    )

    nets, blocks = common.make_databases("metal")
    checker = common.make_checker("metal")
    for name in _names(tmp_path, count=12, max_atoms=200):
        net, nodes, edges, _line = _load_name(name, nets, blocks)
        assert checker.check(net, nodes, edges) == (True, "ok"), name
        assert common.estimate_atom_count(net, nodes, edges) <= 200, name
        assert common.count_edge_angle_orbits(net) <= 2, name
        for slot in net.node_indices:
            assert nodes[net.node_types[slot]].n_connection_points \
                == net.cn[slot], name


def test_upstreams_names_reach_our_blocks_and_never_pormakes():
    """Upstream's ``E40`` is our ``P2E40``; PORMAKE has an ``E40`` of
    its own, and a framework built with that one would be a different
    material under the right name."""
    common, _mof_names = _generator()
    ours = common.V2
    _nets, v2 = common.make_databases("metal_nonmetal")
    for name, file in (("E40", "P2E40"), ("N12", "P2N12"), ("M2", "M2")):
        assert v2.get_bb(name).name == file
        assert v2.bb_index[name] == ours / f"{file}.xyz"
    _nets, v1 = common.make_databases("v1")
    assert v1.get_bb("E40").name == "E40"
    assert v1.bb_index["E40"].parent == database_root() / "bbs"

    drawn = common.edge_candidates("metal")["metal"]
    assert len(drawn) == 227 and all(n[0] == "E" for n in drawn)
    assert len(common.node_candidates("metal")["metal"]) == 88
    assert set(common.node_candidates("v1")) == {"cluster"}


def test_the_names_do_not_depend_on_the_order_files_are_listed_in(
        tmp_path, few_nets, monkeypatch):
    """A directory lists in whatever order its file system keeps."""
    first = _names(tmp_path, count=6)
    glob = Path.glob
    monkeypatch.setattr(
        Path, "glob", lambda self, pattern: iter(
            sorted(glob(self, pattern), reverse=True)))
    assert _names(tmp_path, count=6) == first


def test_rounding_does_not_decide_which_of_two_perfect_nodes_is_drawn(
        monkeypatch):
    """PORMAKE2 draws from the nodes within 1e-8 A of the best fit, and
    a perfect fit comes out anywhere under about 1e-7: the same seed
    named another framework on another machine."""
    _generator()
    from xtal.mof import pormake2 as pm
    from xtal.mof.pormake2.node_selection import NodeSelector

    root = database_root()
    db = pm.Database(topo_dir=root / "topologies", bb_dir=root / "bbs")
    net = db.get_topology("srs")
    selector = NodeSelector(db, node_names=["N440", "N495", "N639", "N20"])
    fit = selector.locator.calculate_rmsd

    def draws(sign):
        monkeypatch.setattr(
            selector.locator, "calculate_rmsd",
            lambda target, bb: fit(target, bb)
            + sign * 1e-7 * (len(bb.name) + bb.n_atoms % 7))
        return [selector.choose_for_slot(
            net, 0, rng=random.Random(seed), kind="cluster")
            for seed in range(8)]

    assert draws(0) == draws(1) == draws(-1)
    assert len(set(draws(0))) > 1


def test_the_recorded_nets_are_what_the_reader_makes_of_them():
    """``scripts/pormake2_topologies.py`` asked every net once, so that
    the first name does not wait ten minutes for all of them."""
    common, _mof_names = _generator()
    path = (Path(__file__).resolve().parents[1] / "scripts"
            / "pormake2_topologies.py")
    spec = importlib.util.spec_from_file_location("pm2_topologies", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    nets, _blocks = common.make_databases("metal")
    recorded = common.recorded_edge_orbits(nets)
    valid = common.valid_topology_names(nets)
    assert valid == sorted(recorded) == list(recorded)
    assert set(valid) <= set(nets.topology_list)
    for name in ("pcu", "sod", "tbo", "xbn"):
        assert script.read(name) == (name, recorded.get(name))
    assert "xbn" not in recorded


# ----------------------------------------------------------- the builds

@pytest.mark.slow
def test_random_builds_land_in_one_run_folder(tmp_path, named):
    named(METAL)
    job, action = _run(tmp_path, count=3)
    result = action.run(job)
    assert result.ok and result.structure is None
    folder = job.folder.path

    assert sorted(p.name for p in folder.glob("*.cif")) == [
        "dia-M18-P2E27.cif", "dia-M2-P2E27.cif", "sod-M2-P2E27.cif"]
    assert (folder / NAMES).read_text().split() == METAL
    assert (folder / "report.json").is_file()
    rows = _status(folder)
    assert [r["name"] for r in rows] == METAL
    assert {r["status"] for r in rows} == {"OK"}
    record = json.loads((folder / "metadata" / "dia+M2+E27.json")
                        .read_text(encoding="utf-8"))
    assert record["seed"] == 1 and record["framework"] == "dia-M2-P2E27"

    table = result.report.tables[0]
    assert [row.cells[0] for row in table.rows] == [
        "dia-M2-P2E27", "sod-M2-P2E27", "dia-M18-P2E27"]
    # Nothing is filed but the run: no entry, and so no tab, of its own.
    assert [p.name for p in (tmp_path / "ws").iterdir()
            if p.is_dir() and not p.name.startswith(".")] == ["MOF_builder"]

    for row in rows:
        structure = FORMATS.read(folder / row["cif_path"])
        assert structure.n_sites == int(row["atoms"])
        # Read, not perceived: the file carries its graph.
        assert structure.perceived is not None
    # Silver at +2, which the sampler would never have drawn.
    assert "Ag left at +2" in rows[2]["warnings"]
    assert "Zn left" not in rows[0]["warnings"] + rows[1]["warnings"]
    assert "BUILD_CHARGE" in dict(result.warnings)


def test_a_failed_build_is_a_row_and_leaves_the_others(
        tmp_path, named, monkeypatch):
    """One in a hundred must not cost the other ninety-nine."""
    building = importlib.import_module("xtal.mof.build")

    made = building.build

    def build(request, *args, **kwargs):
        if request.topology == "sod":
            raise building.MofError("no room for it")
        return made(request, *args, **kwargs)

    monkeypatch.setattr(building, "build", build)
    named(["sod+M2+E27", "dia+M2+E27"])
    job, action = _run(tmp_path, count=2)
    result = action.run(job)

    assert result.ok
    assert result.message.startswith("built 1 of 2")
    failed, built = _status(job.folder.path)
    assert (failed["status"], failed["error"]) == ("FAIL", "no room for it")
    assert built["status"] == "OK"
    cells = result.report.tables[0].rows[0].cells
    assert cells[0] == "sod+M2+E27" and cells[-1] == "no room for it"
    assert "not replaced" in result.report.tables[0].note
    assert (job.folder.path / "dia-M2-P2E27.cif").is_file()


def test_stop_between_builds_keeps_what_was_made(
        tmp_path, named, monkeypatch):
    building = importlib.import_module("xtal.mof.build")

    made = building.build

    def build(*args, **kwargs):
        outcome = made(*args, **kwargs)
        job.cancel.cancel()
        return outcome

    monkeypatch.setattr(building, "build", build)
    named(["dia+M2+E27", "sod+M2+E27"])
    job, action = _run(tmp_path, count=2)
    result = action.run(job)

    assert result.cancelled
    assert result.message.startswith("stopped: built 1 of 2")
    assert [r["status"] for r in _status(job.folder.path)] == ["OK"]
    assert [p.name for p in job.folder.path.glob("*.cif")] == [
        "dia-M2-P2E27.cif"]


# ------------------------------------------------------------ its limits

def test_too_much_to_build_is_refused_before_a_name_is_drawn(tmp_path):
    job, action = _run(tmp_path, count=10_000, max_atoms=20_000)
    result = action.run(job)
    assert not result.ok
    assert result.warnings[0][0] == "SIZE_LIMIT"
    assert "15 of that size fit" in result.message
    assert not (job.folder.path / NAMES).exists()


def test_a_framework_over_the_limit_is_a_row_and_never_built(
        tmp_path, named, monkeypatch):
    building = importlib.import_module("xtal.mof.build")

    monkeypatch.setitem(limits.BUDGETS, "supercell", (5, 10))
    monkeypatch.setattr(building, "build", None)
    named(["dia+M2+E27"])
    job, action = _run(tmp_path, count=1)
    result = action.run(job)
    assert not result.ok
    assert "this framework would have" in \
        _status(job.folder.path)[0]["error"]


def test_settings_nothing_satisfies_give_up_and_say_so(
        tmp_path, monkeypatch):
    """Upstream's floor is ten thousand tries of three hundred nets
    each, whatever was asked for."""
    common, mof_names = _generator()
    monkeypatch.setattr(mof_names, "sample_one", lambda *a, **k: None)
    job, action = _run(tmp_path, count=2)
    result = action.run(job)
    assert not result.ok
    assert "requested=2, generated=0" in result.message


# ---------------------------------------------- where it is and is not

def test_without_a_workspace_it_says_what_to_add(capsys):
    """It opens nothing, so with nowhere to write it would be an hour's
    work thrown away."""
    assert cli.main(["run", "mof.random"]) == 2
    assert "--workspace" in capsys.readouterr().out


def test_random_frameworks_are_for_the_command_line_only(capsys):
    module, action = MODULES.find("mof.random")
    assert module.name == "mof" and not action.listed
    assert action.run is not None and not action.dialog
    cli.main(["modules"])
    assert "mof.random" in capsys.readouterr().out


def test_the_sampler_is_silent_about_what_it_skips(tmp_path, capsys):
    """Upstream prints; a run's words go to its log."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        _names(tmp_path, count=0)
    assert capsys.readouterr().out == ""
