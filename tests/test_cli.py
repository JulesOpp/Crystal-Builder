"""The headless command line."""

import sys
from pathlib import Path

import pytest

from xtal.cli import main
from xtal.io import write_cif


def test_info(rutile_cif, capsys):
    assert main(["info", rutile_cif]) == 0
    out = capsys.readouterr().out
    assert "TiO2" in out
    assert "P42/mnm" in out
    assert "4.2" in out                     # density


def test_symmetry(rutile_cif, capsys):
    assert main(["symmetry", rutile_cif]) == 0
    out = capsys.readouterr().out
    assert "P4_2/mnm" in out
    assert "#136" in out
    assert "-P 4n 2n" in out                # the Hall symbol
    assert "operations     16" in out


def test_symmetry_with_wyckoff(rutile_cif, capsys):
    assert main(["symmetry", rutile_cif, "--wyckoff"]) == 0
    out = capsys.readouterr().out
    assert "wyckoff" in out
    assert "m.mm" in out                    # Ti site symmetry


def test_symmetry_reports_the_hand(quartz_cif, capsys):
    assert main(["symmetry", quartz_cif]) == 0
    out = capsys.readouterr().out
    assert "hand           chiral, enantiomorph P3121" in out


def test_symmetry_lists_the_subgroups(quartz_cif, capsys):
    assert main(["symmetry", quartz_cif, "--subgroups"]) == 0
    out = capsys.readouterr().out
    assert ("subgroups (6, 3 giving up translations, 3 on a "
            "larger cell, 5 maximal") in out
    assert "P 32" in out
    assert "2 -> 3 sites" in out            # the oxygen splits
    assert "same axes, same origin" in out
    assert "x3" in out                      # the three conjugate C2


def test_subgroups_of_p1_say_there_are_none(tmp_path, rutile, capsys):
    from xtal.core import symmetry as sym
    from xtal.io import write_cif
    path = tmp_path / "p1.cif"
    write_cif(sym.reduce_to_p1(rutile), path)
    assert main(["symmetry", str(path), "--subgroups"]) == 0
    assert "no proper subgroups" in capsys.readouterr().out


def test_symmetry_tolerance_is_exposed(tmp_path, rutile, capsys):
    """A distorted structure looks triclinic at a tight tolerance and
    tetragonal at a loose one -- from the command line too."""
    from xtal.core import symmetry as sym
    from xtal.io import write_cif
    flat = sym.reduce_to_p1(rutile)
    flat.sites[2].frac = flat.sites[2].frac + 0.004
    flat.touch()
    path = tmp_path / "bent.cif"
    write_cif(flat, path)

    main(["symmetry", str(path), "--symprec", "1e-5"])
    tight = capsys.readouterr().out
    main(["symmetry", str(path), "--symprec", "0.1"])
    loose = capsys.readouterr().out
    assert "#136" not in tight
    assert "#136" in loose


def test_symmetry_writes_a_symmetrised_file(tmp_path, rutile, capsys):
    from xtal.core import symmetry as sym
    from xtal.io import read_cif, write_cif
    flat = sym.reduce_to_p1(rutile)
    src = tmp_path / "flat.cif"
    write_cif(flat, src)
    out = tmp_path / "sym.cif"

    assert main(["symmetry", str(src), "-o", str(out)]) == 0
    assert "wrote" in capsys.readouterr().out
    back = read_cif(out)
    assert back.n_sites == 2
    assert back.space_group.number == 136


def test_convert_between_formats(rutile_cif, tmp_path, capsys):
    out = tmp_path / "out.xyz"
    assert main(["convert", rutile_cif, str(out)]) == 0
    assert out.exists()
    assert "wrote" in capsys.readouterr().out


def test_convert_applies_transforms(rutile_cif, tmp_path, capsys):
    out = tmp_path / "big.cif"
    assert main(["convert", rutile_cif, str(out), "--supercell",
                 "2", "2", "1", "--p1"]) == 0
    text = capsys.readouterr().out
    assert "24 sites" in text               # 6 atoms x 4 cells
    assert "P1" in text


def test_a_supercell_says_how_big_it_will_be_before_building_it(
        rutile_cif, tmp_path, capsys, monkeypatch):
    """--supercell 50 50 50 on a 102-site cell is twelve million atoms
    and six minutes, and it used to spend them without a word.  The
    count is said first, so a mistyped 50 can be Ctrl+C'd in a second
    rather than noticed in a swap file."""
    from xtal.core import supercell

    said = []
    real = supercell.supercell

    def watching(*args):
        said.append(capsys.readouterr().err)
        return real(*args)

    monkeypatch.setattr(supercell, "supercell", watching)
    out = tmp_path / "big.cif"
    assert main(["convert", rutile_cif, str(out), "--supercell",
                 "3", "2", "1"]) == 0

    assert "3 x 2 x 1" in said[0]
    assert "36 atoms" in said[0]            # 6 atoms x 6 cells


def test_convert_refuses_to_write_over_its_input(rutile_cif, capsys):
    """It read the whole file first, so this was never truncation: it
    was somebody's deposited CIF replaced by this program's minimal
    rendering of it, with no prompt."""
    before = Path(rutile_cif).read_bytes()

    assert main(["convert", rutile_cif, rutile_cif]) == 1

    assert "is the input" in capsys.readouterr().err
    assert Path(rutile_cif).read_bytes() == before


def test_bonds(rutile_cif, capsys):
    assert main(["bonds", rutile_cif]) == 0
    out = capsys.readouterr().out
    assert "12 bonds" in out
    assert "framework" in out
    assert "1.9" in out                     # Ti-O distances


def test_optimize_can_relax_the_cell_and_writes_it_out(rutile_cif,
                                                       tmp_path,
                                                       capsys):
    """The same relaxation the panel runs, from a script -- including
    the lattice, which is the part a file has to carry back out."""
    from xtal.io import read_cif

    out = tmp_path / "relaxed.cif"
    main(["optimize", rutile_cif, "--relax-cell", "--max-steps", "12",
          "-o", str(out), "-q"])
    printed = capsys.readouterr().out
    assert "cell " in printed
    assert "by volume" in printed

    before = read_cif(rutile_cif).lattice.parameters
    after = read_cif(out).lattice.parameters
    assert after[0] != pytest.approx(before[0], abs=1e-6)
    # Still tetragonal: a = b, and every angle still a right one.
    assert after[1] == pytest.approx(after[0], abs=1e-6)
    assert after[3:] == pytest.approx(before[3:], abs=1e-6)


def test_optimize_leaves_the_cell_alone_unless_asked(rutile_cif,
                                                     tmp_path,
                                                     capsys):
    from xtal.io import read_cif

    out = tmp_path / "relaxed.cif"
    main(["optimize", rutile_cif, "--max-steps", "5", "-o", str(out),
          "-q"])
    assert "by volume" not in capsys.readouterr().out
    assert read_cif(out).lattice.parameters == pytest.approx(
        read_cif(rutile_cif).lattice.parameters, abs=1e-9)


def test_formats(capsys):
    assert main(["formats"]) == 0
    out = capsys.readouterr().out
    assert "cif" in out and "xyz" in out


def test_warnings_go_to_stderr(tmp_path, capsys):
    path = tmp_path / "bare.cif"
    path.write_text(
        "data_x\n_cell_length_a 4\n_cell_length_b 4\n"
        "_cell_length_c 4\n_cell_angle_alpha 90\n"
        "_cell_angle_beta 90\n_cell_angle_gamma 90\n"
        "loop_\n_atom_site_label\n_atom_site_fract_x\n"
        "_atom_site_fract_y\n_atom_site_fract_z\nNa1 0 0 0\n")
    assert main(["info", str(path)]) == 0
    captured = capsys.readouterr()
    assert "assuming P1" in captured.err
    assert "assuming P1" not in captured.out


def test_unreadable_file_fails_cleanly(tmp_path, capsys):
    bad = tmp_path / "bad.cif"
    bad.write_text("this is not a cif\n")
    assert main(["info", str(bad)]) == 1
    assert "error" in capsys.readouterr().err


def test_unknown_extension_fails_cleanly(tmp_path, capsys):
    path = tmp_path / "thing.wat"
    path.write_text("x")
    assert main(["info", str(path)]) == 1
    assert "error" in capsys.readouterr().err


def test_version_and_help():
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    with pytest.raises(SystemExit):
        main([])                            # no subcommand


# ------------------------------------------------------------ modules
#
# The registry is headless, so it is runnable from a script -- and that
# is the proof, not the convenience: a module that could only be run by
# clicking it is one whose parameters, run folder and log could not be
# tested without a display.

@pytest.fixture
def stub_module():
    from xtal.modules import MODULES, stub
    stub.register(MODULES)
    yield MODULES
    MODULES.unregister("stub")


def test_modules_lists_what_can_be_run(stub_module, capsys):
    assert main(["modules"]) == 0
    out = capsys.readouterr().out
    assert "forcefield.single-point" in out
    assert "(in the window)" in out         # the panel performs it
    assert "stub.count" in out
    assert "-p steps=5" in out              # and what it takes


def test_run_executes_a_module_against_a_file(stub_module, rutile_cif,
                                              capsys):
    assert main(["run", "stub.count", rutile_cif,
                 "-p", "steps=2", "-p", "interval=0"]) == 0
    out = capsys.readouterr().out
    assert "step 1 of 2" in out
    assert "counted to 2" in out


def test_run_writes_the_same_run_folder_the_window_does(
        stub_module, tmp_path, rutile_cif, capsys):
    root = tmp_path / "ws"
    assert main(["run", "stub.count", rutile_cif, "--workspace",
                 str(root), "-p", "steps=1", "-p", "interval=0",
                 "-q"]) == 0
    folder = root / "rutile" / "stub-count-001"
    assert (folder / "counted.txt").exists()
    log = (folder / "run.log").read_text()
    assert "module         stub.count" in log
    assert "Stub: Count here" in log


def test_run_reports_a_failed_module_with_a_status(stub_module,
                                                   rutile_cif):
    assert main(["run", "stub.count", rutile_cif, "-p", "steps=1",
                 "-p", "interval=0", "-p", "fail=true", "-q"]) == 2


def test_run_refuses_an_entry_the_window_performs(stub_module,
                                                  rutile_cif, capsys):
    assert main(["run", "forcefield.optimise", rutile_cif]) == 1
    assert "application window" in capsys.readouterr().err


def test_run_says_what_there_is_when_the_name_is_wrong(stub_module,
                                                       rutile_cif,
                                                       capsys):
    assert main(["run", "nonesuch.go", rutile_cif]) == 1
    assert "unknown module" in capsys.readouterr().err


def test_a_parameter_needs_a_value(stub_module, rutile_cif, capsys):
    assert main(["run", "stub.count", rutile_cif, "-p", "steps"]) == 1
    assert "name=value" in capsys.readouterr().err


def test_a_misspelt_param_is_refused_by_name(stub_module, rutile_cif,
                                            capsys):
    """`step=2` for `steps=2` used to run on every default and exit 0,
    having measured something other than what was asked."""
    assert main(["run", "stub.count", rutile_cif, "-p", "step=2"]) == 1

    err = capsys.readouterr().err
    assert "'step'" in err
    assert "steps" in err                   # and what it does take


def test_a_param_with_no_name_is_refused(stub_module, rutile_cif,
                                         capsys):
    assert main(["run", "stub.count", rutile_cif, "-p", "=2"]) == 1
    assert "name=value" in capsys.readouterr().err


def test_a_missing_file_is_named_not_quoted_from_the_c_library(
        tmp_path, capsys):
    """The handler that said so sat behind the OSError one and never
    ran."""
    missing = tmp_path / "nowhere.xyz"

    assert main(["info", str(missing)]) == 1

    err = capsys.readouterr().err
    assert "no such file" in err
    assert "nowhere.xyz" in err


def test_a_module_that_builds_a_structure_runs_with_no_file(capsys):
    """FILE is what the action needs, not what the parser demands.

    ``needs_structure = False`` has meant "a module that fetches or
    builds one" since the registry was written, and such a module has
    nothing to be given.  Checked against the MOF builder's own
    availability so that it says the same thing on every machine.
    """
    from xtal.modules.mof import available

    code = main(["run", "mof.build", "-p", "topology=", "-q"])
    said = "".join(capsys.readouterr()).lower()
    # It got as far as the module's own refusal rather than being
    # stopped by the parser for a file it was never going to read.
    # Which refusal it is depends on the machine: a build with no net
    # named when the builder works, and otherwise whatever
    # `available` gives as the reason -- a missing database, or a
    # missing ase.  All three are the module's own.
    assert code != 0
    assert "needs a structure" not in said
    availability = available()
    expected = ("topology" if availability.ok
                else availability.reason.lower())
    assert expected in said


def test_a_module_that_needs_a_structure_still_asks_for_one(
        stub_module, capsys):
    assert main(["run", "stub.count"]) == 1
    assert "needs a structure" in capsys.readouterr().err


@pytest.fixture
def builder_module(rutile):
    """A module that builds a structure from nothing, as PORMAKE does:
    by writing a CIF of its own into the run folder and reading it."""
    from xtal.modules import MODULES, Action, JobResult, Module

    def build(job):
        built = rutile.copy()
        built.meta["title"] = "built-thing"
        artifacts = ()
        if job.folder is not None:
            own = job.folder.path / "pormake-style.cif"
            write_cif(built, own)
            artifacts = (own,)
        return JobResult(message="built", structure=built,
                         artifacts=artifacts)

    module = MODULES.register(Module(
        name="_builder", label="Builder", actions=(
            Action(name="go", label="Go", run=build,
                   needs_structure=False),)))
    yield module
    MODULES.unregister(module.name)


def test_a_cli_build_is_filed_like_the_windows(builder_module,
                                                tmp_path, capsys):
    """``xtal run`` used to leave a build under an entry named after
    the module, beside the run's own poorer copy of it."""
    root = tmp_path / "ws"
    assert main(["run", "_builder.go", "--workspace", str(root),
                 "-q"]) == 0

    entry = root / "built-thing"
    assert sorted(p.name for p in entry.iterdir()) == [
        "builder-go-001", "built-thing.cif"]
    run = entry / "builder-go-001"
    assert (run / "run.log").exists()
    assert not (run / "pormake-style.cif").exists()
    assert not (root / "Builder").exists()
    assert str(run) in capsys.readouterr().out


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_terminated_run_stops_its_program_and_says_so(tmp_path):
    """SIGTERM is how a batch scheduler ends a job at its time limit.
    It killed the interpreter outright: nothing in the run log, and the
    program it had started -- in a session of its own -- ran on.  It is
    now the command line's Stop button, like Ctrl+C, with the exit
    status a terminated program has."""
    import os
    import signal
    import subprocess
    import time

    source = Path(__file__).parent.parent / "resources/samples/MOF-5.cif"
    env = dict(os.environ, XTAL_STUB_MODULE="1")
    cli = subprocess.Popen(
        [sys.executable, "-m", "xtal.cli", "run", "stub.subprocess",
         str(source), "--workspace", str(tmp_path / "ws"),
         "-p", "steps=3", "-p", "interval=30"],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True)
    seen = []
    for line in cli.stdout:
        seen.append(line)
        if "step 1 of 3" in line:
            break
    children = subprocess.run(["pgrep", "-P", str(cli.pid)],
                              capture_output=True, text=True).stdout.split()

    cli.send_signal(signal.SIGTERM)
    rest, _ = cli.communicate(timeout=30)

    assert cli.returncode == 128 + signal.SIGTERM
    assert "terminated" in rest
    log = next((tmp_path / "ws").glob("*/stub-subprocess-*/run.log"))
    assert "the run failed: terminated" in log.read_text()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and any(
            subprocess.run(["ps", "-p", pid], capture_output=True)
            .returncode == 0 for pid in children):
        time.sleep(0.05)
    assert children
    assert not any(subprocess.run(["ps", "-p", pid],
                                  capture_output=True).returncode == 0
                   for pid in children)


def test_render_reads_a_parenthesised_view_as_a_plane(
        rutile_cif, tmp_path, monkeypatch):
    """``--view "(1,1,0)"`` is the plane, as the notation says; bare
    ``1,1,0`` stays the direction it always was."""
    import importlib

    from xtal.agent.answers import VerbResult

    # The module, not the function the package exports under its name.
    render_module = importlib.import_module("xtal.agent.render")

    views = []

    def drawn(structure, path, view, **kwargs):
        views.append(view)
        return VerbResult("render", True, "drawn")

    monkeypatch.setattr(render_module, "render", drawn)
    for view in ("(1,1,0)", "(1 -1 2)", "1,1,0", "c"):
        assert main(["render", rutile_cif, str(tmp_path / "x.png"),
                     "--view", view]) == 0
    assert views == [{"hkl": [1, 1, 0]}, {"hkl": [1, -1, 2]},
                     [1.0, 1.0, 0.0], "c"]


def test_render_writes_cdxml_without_a_subprocess(
        tmp_path, dry_ice, monkeypatch, capsys):
    """``xtal render FILE x.cdxml`` is the view as ChemDraw chemistry,
    and needs no GL: were it sent to the snapshot subprocess like a
    PNG, a machine with no OpenGL -- every CI runner -- could not
    write one."""
    import importlib

    render_module = importlib.import_module("xtal.agent.render")

    def never(*args, **kwargs):
        raise AssertionError("a CDXML render started a subprocess")

    monkeypatch.setattr(render_module.subprocess, "run", never)
    source = tmp_path / "dry_ice.cif"
    write_cif(dry_ice, source)
    out = tmp_path / "dry_ice.cdxml"
    assert main(["render", str(source), str(out), "--view", "c"]) == 0
    text = out.read_text()
    assert text.startswith("<?xml") and "<CDXML" in text
    assert "atoms" in capsys.readouterr().out


def _cdxml_as_the_cli_draws_it(structure, view, options=None):
    """The CDXML ``xtal render FILE x.cdxml --view VIEW`` should write,
    made from the writer directly: the CLI's ball-and-stick scene seen
    along ``view`` at its default size."""
    from xtal.agent.render import settings_for
    from xtal.io import cdxml
    from xtal.view.builder import build_scene
    from xtal.view.projection import direction_for, projection_along

    settings = settings_for(None, {"style": "ball_stick"})
    model = build_scene(structure, settings,
                        view_direction=direction_for(structure.lattice,
                                                     view))
    projection = projection_along(model, structure.lattice, view,
                                  (800, 600))
    return cdxml.cdxml_string(model, projection, structure,
                              options=options)


def test_render_draws_a_cdxml_in_the_style_it_is_asked_for(
        tmp_path, dry_ice):
    """``--draw-style skeletal`` is the dialog's Skeletal: the file is
    the writer's with ``SKELETAL`` options, byte for byte, and not the
    ACS file with a flag beside it."""
    from xtal.cli import _load
    from xtal.io import cdxml

    source = tmp_path / "dry_ice.cif"
    write_cif(dry_ice, source)
    out = tmp_path / "dry_ice.cdxml"
    assert main(["render", str(source), str(out), "--view", "c",
                 "--draw-style", "skeletal"]) == 0
    expected = _cdxml_as_the_cli_draws_it(
        _load(str(source)), "c", cdxml.DrawOptions(style=cdxml.SKELETAL))
    assert out.read_text() == expected
    assert out.read_text() != _cdxml_as_the_cli_draws_it(
        _load(str(source)), "c")


def test_a_cdxml_render_asked_for_nothing_is_the_file_it_always_was(
        tmp_path, dry_ice):
    """No drawing option is the ACS file written before there was a
    choice -- what every script that already calls ``xtal render``
    gets."""
    from xtal.cli import _load

    source = tmp_path / "dry_ice.cif"
    write_cif(dry_ice, source)
    out = tmp_path / "dry_ice.cdxml"
    assert main(["render", str(source), str(out), "--view", "c"]) == 0
    assert out.read_text() == _cdxml_as_the_cli_draws_it(
        _load(str(source)), "c")


def test_render_takes_every_option_of_the_chemdraw_dialog(
        tmp_path, dry_ice, monkeypatch):
    """Each flag reaches the ``DrawOptions`` the file is written with:
    a depth cue's three numbers, colours, wedges off, no cell and the
    hydrogens drawn."""
    from xtal.io import cdxml

    written = []
    real = cdxml.write

    def write(*args, options=None, **kwargs):
        written.append(options)
        return real(*args, options=options, **kwargs)

    monkeypatch.setattr(cdxml, "write", write)
    source = tmp_path / "dry_ice.cif"
    write_cif(dry_ice, source)
    out = tmp_path / "dry_ice.cdxml"
    assert main(["render", str(source), str(out),
                 "--depth-cue=0.2,0.9,0.5", "--color-by-element",
                 "--no-wedges", "--no-cell",
                 "--explicit-hydrogens", "--oxidation-states"]) == 0
    options = written[-1]
    assert options.depth_cue == pytest.approx((0.2, 0.9, 0.5))
    assert options.color_by_element and options.wedges is False
    assert not options.cell and not options.fold_hydrogens
    assert options.oxidation_states
    assert options.style is cdxml.ACS
    assert options.color_of("O") == options.element_colors["O"]

    assert main(["render", str(source), str(out), "--depth-cue"]) == 0
    from xtal.view.settings import ViewSettings
    view = ViewSettings()
    assert written[-1].depth_cue == pytest.approx(
        (view.depth_cue_start, view.depth_cue_end,
         view.depth_cue_strength))


def test_render_refuses_the_chemdraw_options_for_a_png(
        tmp_path, rutile, monkeypatch, capsys):
    """A PNG is the view as drawn: a Skeletal or depth-cued picture
    asked of one is refused before anything renders, never drawn in
    the view's style while the caller believes otherwise."""
    import importlib

    render_module = importlib.import_module("xtal.agent.render")

    def never(*args, **kwargs):
        raise AssertionError("a refused render started a subprocess")

    monkeypatch.setattr(render_module.subprocess, "run", never)
    source = tmp_path / "rutile.cif"
    write_cif(rutile, source)
    for flags in (["--draw-style", "skeletal"], ["--depth-cue"],
                  ["--no-cell"], ["--wedges"]):
        assert main(["render", str(source), str(tmp_path / "x.png"),
                     *flags]) != 0
        assert ".cdxml" in capsys.readouterr().err
    assert not (tmp_path / "x.png").exists()


# ----------------------------------------------------------------------
#  xtal kpath
# ----------------------------------------------------------------------

@pytest.fixture
def halite_cif(tmp_path, halite):
    path = tmp_path / "halite.cif"
    write_cif(halite, path)
    return str(path)


def test_xtal_kpath_prints_the_vertices_and_the_basis_they_are_in(
        halite_cif, capsys):
    """The same X is (0, 1, 0) in this cell and (1/2, 0, 1/2) in the
    primitive one, so a table that did not say which it was of would
    be read into the wrong calculation."""
    assert main(["kpath", halite_cif]) == 0
    out = capsys.readouterr().out
    assert "the cell as given, a=5.64" in out
    assert "folded 4 times" in " ".join(out.split())
    assert "Cite Y. Hinuma" in out
    assert "-0.0000" not in out
    rows = [line.split() for line in out.splitlines()]
    assert ["X", "0", "1", "0"] in [row[:4] for row in rows]
    assert ["GAMMA", "0", "0", "0"] in [row[:4] for row in rows]

    assert main(["kpath", halite_cif, "--basis", "primitive"]) == 0
    out = capsys.readouterr().out
    assert "the standard primitive cell, a=3.98" in " ".join(out.split())
    assert "folded" not in out
    rows = [line.split() for line in out.splitlines()]
    assert ["X", "0.5", "0", "0.5"] in [row[:4] for row in rows]
    out.encode("ascii")


def test_xtal_kpath_writes_quantum_espresso_crystal_b(
        halite_cif, tmp_path, capsys):
    """In the primitive basis the cell goes with it: these fractions
    in the 8-atom cell are other points, and pw.x would not object."""
    out = tmp_path / "out"
    assert main(["kpath", halite_cif, "--format", "qe", "--basis",
                 "primitive", "--out", str(out)]) == 0
    text = (out / "halite_kpath.in").read_text()
    assert "K_POINTS crystal_b\n8\n" in text
    assert "standard primitive cell" in text
    from xtal.io import read_cif
    cell = read_cif(out / "halite_primitive.cif")
    assert cell.lattice.volume == pytest.approx(5.6402 ** 3 / 4, rel=1e-2)
    said = capsys.readouterr().out
    assert "halite_kpath.in" in said and "halite_primitive.cif" in said


def test_xtal_kpath_prints_a_format_when_no_folder_is_given(halite_cif,
                                                            capsys):
    """To pipe into an input -- in this cell's basis only, because
    there is nowhere to put the other cell."""
    assert main(["kpath", halite_cif, "--format", "dftb"]) == 0
    assert "Klines {" in capsys.readouterr().out
    assert main(["kpath", halite_cif, "--format", "dftb", "--basis",
                 "primitive"]) == 1
    assert "--out" in capsys.readouterr().err


def test_xtal_kpath_does_not_replace_a_file_it_named_itself(
        halite_cif, tmp_path, capsys):
    """Nobody typed the name, so nobody has said it may be written
    over: an edited path would be lost to a second run."""
    command = ["kpath", halite_cif, "--format", "qe", "--out",
               str(tmp_path)]
    assert main(command) == 0
    mine = tmp_path / "halite_kpath.in"
    mine.write_text("mine")
    assert main(command) == 1
    assert "halite_kpath.in" in capsys.readouterr().err
    assert mine.read_text() == "mine"
    assert main([*command, "--force"]) == 0
    assert "crystal_b" in mine.read_text()


def test_xtal_kpath_takes_the_other_convention(halite_cif, capsys):
    pytest.importorskip("ase")
    import json
    assert main(["kpath", halite_cif, "--convention",
                 "setyawan-curtarolo", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    assert found["path"] == "GXWKGLUWLK,UX"
    assert found["convention"] == "setyawan-curtarolo"
    assert found["cell"]["a"] == pytest.approx(5.64, abs=0.01)
    assert found["folds"] == 4


def test_xtal_kpath_writes_no_primitive_cell_it_could_not_find(
        tmp_path, capsys):
    """CFA-1's atoms cannot be read, so the only cell is the file's.
    A copy of that called _primitive would be taken for one."""
    pytest.importorskip("ase")
    assert main(["kpath", "resources/samples/CFA1.cif", "--format", "qe",
                 "--basis", "primitive", "--out", str(tmp_path)]) == 0
    assert [p.name for p in tmp_path.iterdir()] == ["CFA1_kpath.in"]
    assert "No symmetry could be read" in capsys.readouterr().err


def test_xtal_kpath_gives_a_layer_the_path_in_its_plane(
        graphene, tmp_path, capsys):
    cif = tmp_path / "graphene.cif"
    write_cif(graphene, cif)
    assert main(["kpath", str(cif)]) == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "Layer, in its plane (HPKOT); plane (0 0 1), 15.00 A" in out
    assert "M 0.5 0 0" in out and "K 0.333333 0.333333 0" in out
    assert main(["kpath", str(cif), "--convention", "hpkot"]) == 0
    assert "\nH " in capsys.readouterr().out


def test_xtal_kpath_takes_a_sheet_out_of_a_stack_and_not_out_of_a_crystal(
        halite_cif, capsys):
    stack = "resources/samples/NiHITP.cif"
    assert main(["kpath", stack]) == 0
    assert "\nH " in capsys.readouterr().out
    assert main(["kpath", stack, "--convention", "layer"]) == 0
    out = capsys.readouterr().out
    assert "\nH " not in out and "stacked 3.24 A apart" in out
    assert main(["kpath", halite_cif, "--convention", "layer"]) == 1
    assert "not a layer" in capsys.readouterr().err
