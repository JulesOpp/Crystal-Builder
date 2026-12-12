"""
xtal.modules.mof_random
=======================
Frameworks at random: ``xtal run mof.random -p count=20 -p seed=1
--workspace DIR``.

The names come from PORMAKE2's own sampler, vendored in
:mod:`xtal.mof.pormake2.random_mof_generation`: a net, a node that fits
each of its node slots and a linker for each kind of edge, kept only
when the metal can carry the charge and the donors its linkers bring.
Each one is then built by :func:`xtal.mof.build.build`, the same build
the MOF builder does, so its bonds are stated, its two ends meet and
its warnings are the ones a build by hand gives.

**The same seed names the same frameworks**, on any machine, and a
larger ``count`` with that seed names the same ones first.  That is
why a framework that fails is a row and is *not* replaced by another
name: what is in the folder would otherwise depend on which builds
failed, and not on the seed alone.

**It is an entry of the command line only** (``listed=False``, the
same as the refinement workbench's steps): what it makes is a folder
of structures, and no tab is opened for any of them.

Everything is written as it is made: the names before the first build,
then a CIF, a line of ``generation_status.csv`` and a JSON record as
each framework finishes.  Stop, a crash or a full disk leaves what was
built.  A build that has started is not interrupted, for the reason
:func:`xtal.modules.mof.build_framework` gives.
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path

from xtal.core import limits
from xtal.ff.registry import engine_choices
from xtal.modules.job import Cancelled, JobResult
from xtal.modules.registry import Action, Param
from xtal.modules.report import REPORT_NAME, Report, Row, Table
from xtal.modules.report import save as save_report

#: The names, one a line, in the paper's spelling.  PORMAKE2 writes the
#: settings they were drawn with beside it, as ``.metadata.json``.
NAMES = "mof_names.txt"

#: What is said of each framework in ``generation_status.csv``, after
#: PORMAKE2's own columns.
COLUMNS = ("framework", "atoms", "a", "b", "c", "alpha", "beta", "gamma",
           "closest_contact", "max_rmsd", "verdict", "warnings", "seconds")

PARAMS = (
    Param("count", "How many", kind="int", default=5, minimum=1,
          maximum=10_000,
          help="How many frameworks to name.  Each name is built once; "
               "one that cannot be built is a row in the table with "
               "its reason, and is not replaced by another."),
    Param("seed", "Seed", kind="int", default=1, minimum=0,
          maximum=2**31 - 1,
          help="The same seed names the same frameworks, on any "
               "machine, and a larger count names the same ones "
               "first."),
    Param("mode", "Draw from", kind="choice", default="metal",
          choices=(("metal", "Single metals and donor linkers "
                             "(PORMAKE2)"),
                   ("v1", "Clusters and carbon linkers (PORMAKE)")),
          help="'metal' puts PORMAKE2's single metals (M1-M88) on the "
               "nodes and its linkers on the edges, and keeps only a "
               "metal that can carry the charge and the donors they "
               "bring.  'v1' uses PORMAKE's own clusters and linkers, "
               "which state no charge, so nothing is screened but the "
               "fit and the size."),
    Param("max_atoms", "Atoms at most", kind="int", default=300,
          minimum=10, maximum=20_000,
          help="The largest framework to name, in atoms per cell."),
    Param("max_angle_orbits", "Kinds of linker at most", kind="int",
          default=2, minimum=0, maximum=100,
          help="Skip a net with more kinds of edge than this, which "
               "is also how many linkers turn independently.  0 is no "
               "limit."),
    Param("orientation", "Node orientation", kind="choice",
          default="consistent",
          choices=(("consistent", "Consistent across every joint"),
                   ("energy", "By energy (symmetric)"),
                   ("as-found", "As found by the fit")),
          help="As the MOF builder's.  'By energy' is how the "
               "PORMAKE2 paper turns its linkers, and is slower."),
    Param("angle_step", "Angle step", kind="float", default=15.0,
          minimum=1.0, maximum=180.0, step=5.0, decimals=1,
          suffix=" deg",
          help="By energy only: how finely each linker is turned."),
    Param("engine", "Rank with", kind="choice", default="uff",
          choices=engine_choices,
          help="By energy only: the engine each candidate's energy "
               "comes from."),
)

#: Tries per name before the sampler gives up, each of up to 300 nets.
#: PORMAKE2's own floor is 10 000 whatever the count, which on settings
#: nothing satisfies is hours with nothing said.
ATTEMPTS = 20


def run_random(job) -> JobResult:
    """Name ``count`` frameworks, and build each one."""
    if job.folder is None:
        return JobResult.failure(
            "random frameworks are written to a folder and opened "
            "nowhere, so this needs a workspace to write them in: add "
            "--workspace DIR")
    count = int(job.param("count", 5))
    size = int(job.param("max_atoms", 300))
    verdict = limits.check_random(count, size)
    if verdict.refused:
        return JobResult(message=verdict.sentence, ok=False,
                         warnings=(("SIZE_LIMIT", verdict.sentence),))
    if verdict.warned:
        job.say(verdict.sentence)

    run = _Run(job)
    try:
        names = run.name(count, size)
        job.say(f"named {len(names)} framework(s); building them")
        run.build()
    except Cancelled:
        return run.result(stopped=True)
    except RuntimeError as exc:
        # The sampler's own: it ran out of tries.
        return JobResult.failure(str(exc))
    return run.result()


class _Run:
    """One run's names, its builds and the rows they came to."""

    def __init__(self, job):
        from xtal.mof import Catalog
        from xtal.mof.build import import_pormake, import_pormake2

        # In this order: PORMAKE2 loads PORMAKE's topology reader, and
        # PORMAKE loaded that way keeps its log on the console.
        import_pormake()
        import_pormake2()
        self.job = job
        self.folder = Path(job.folder.path)
        self.mode = str(job.param("mode", "metal"))
        self.names: list[str] = []
        self.rows: list[dict] = []
        self.codes: dict[str, int] = {}
        # Nothing but what ships: the names are drawn from that, and a
        # block of the workspace's with the same name would be another
        # framework.
        self.catalog = Catalog.default()

    def name(self, count: int, size: int) -> list[str]:
        from xtal.mof.pormake2.random_mof_generation.mof_names import (
            generate_names,
        )

        orbits = int(self.job.param("max_angle_orbits", 2))
        self.job.say(f"drawing {count} name(s) with seed "
                     f"{self.job.param('seed', 1)}")
        self.names = generate_names(
            mode=self.mode, count=count, max_atoms=size,
            max_angle_orbits=orbits or None,
            seed=int(self.job.param("seed", 1)),
            out_file=self.folder / NAMES, overwrite=True,
            max_attempts=ATTEMPTS * count,
            say=self.job.note, check=self.job.check)
        return self.names

    def build(self) -> None:
        from xtal.mof.pormake2.random_mof_generation.mof_generation import (
            run_generation,
        )

        run_generation(
            names_file=self.folder / NAMES, output_dir=self.folder,
            mode=self.mode, build=self._one, columns=COLUMNS,
            settings={key: self.job.param(key) for key in
                      ("seed", "orientation", "angle_step", "engine")},
            say=self.job.say, check=self.job.check,
            on_row=self.rows.append)

    def _one(self, index, name, topology, nodes, edges) -> dict:
        """Build the framework one name stands for, write its CIF and
        say what it came to.  Raises for one that cannot be built."""
        from xtal.io import FORMATS
        from xtal.mof import MofError
        from xtal.mof.build import BuildRequest, build
        from xtal.mof.pormake2.random_mof_generation._common import (
            estimate_atom_count,
        )
        from xtal.mof.rotation import Engine

        started = time.monotonic()
        self.job.say(f"{index + 1} of {len(self.names)}: {name}")
        atoms = limits.check_framework(
            estimate_atom_count(topology, nodes, edges))
        if atoms.refused:
            raise MofError(atoms.sentence)
        # The blocks' names and not the ones in ``name``: PORMAKE2's
        # E40 is P2E40 here, and E40 is PORMAKE's.
        request = BuildRequest(
            topology=topology.name,
            nodes={int(t): block.name for t, block in nodes.items()},
            edges={tuple(sorted(int(t) for t in pair)): block.name
                   for pair, block in edges.items() if block is not None},
            orientation=str(self.job.param("orientation", "consistent")),
            angle_step=self.job.param("angle_step", 15.0))
        with tempfile.TemporaryDirectory(prefix="pormake-") as scratch:
            outcome = build(
                request, scratch, self.catalog, log=self.job.note,
                trace=_quiet, cancel=self.job.cancel,
                engine=Engine(str(self.job.param("engine", "uff"))))
        structure = outcome.structure
        path = self.folder / f"{outcome.cif.stem}.cif"
        # With its graph, as `Workspace.adopt_build` files a build: one
        # without it is perceived by distance when it is opened.
        FORMATS.write(structure, path, perception=True)
        said = []
        if outcome.overlaps:
            self._count("BUILD_OVERLAP")
            said.append(f"{len(outcome.overlaps)} pair(s) of atoms "
                        f"overlap, the closest "
                        f"{outcome.overlaps[0][0]:.2f} A apart")
        if outcome.charges:
            self._count("BUILD_CHARGE")
            said += [check.brief() for check in outcome.charges]
        return {
            "framework": request.title(), "cif_path": path.name,
            "atoms": int(outcome.n_atoms),
            **{key: round(float(value), 4) for key, value in zip(
                ("a", "b", "c", "alpha", "beta", "gamma"),
                structure.lattice.parameters, strict=True)},
            "closest_contact": round(float(outcome.closest), 3),
            "max_rmsd": round(float(outcome.max_rmsd), 4),
            "verdict": outcome.net_verdict().removeprefix(
                "the framework is "),
            "warnings": "; ".join(said),
            "seconds": round(time.monotonic() - started, 2)}

    def _count(self, code: str) -> None:
        self.codes[code] = self.codes.get(code, 0) + 1

    # -- what comes back ---------------------------------------------

    def result(self, stopped: bool = False) -> JobResult:
        built = [r for r in self.rows if r["status"] == "OK"]
        failed = len(self.rows) - len(built)
        message = (f"built {len(built)} of {len(self.names)} "
                   f"framework(s)")
        if failed:
            message += f"; {failed} could not be, and the table says why"
        if stopped:
            message = (f"stopped: {message}" if self.names else
                       "stopped while the names were being drawn")
        if not self.rows:
            return JobResult.stopped(message)
        report = self._report(len(built), failed)
        save_report(report, self.folder / REPORT_NAME)
        self.job.note("")
        self.job.note(report.as_text())
        return JobResult(
            message=message, ok=bool(built), cancelled=stopped,
            report=report, answer=tuple(self.rows),
            artifacts=tuple(self.folder / r["cif_path"] for r in built),
            warnings=tuple(
                (code, f"{n} of the {len(built)} frameworks "
                       f"{_WARNED[code]}; the table says which")
                for code, n in self.codes.items()))

    def _report(self, built: int, failed: int) -> Report:
        table = Table(
            title=f"Frameworks drawn with seed "
                  f"{self.job.param('seed', 1)}",
            columns=("Framework", "Atoms", "Cell (A, deg)",
                     "Closest (A)", "Verdict", "Warnings"),
            rows=tuple(_row(row) for row in self.rows),
            note=f"{built} built and {failed} failed.  A name that "
                 f"cannot be built is not replaced, so the same seed is "
                 f"always the same list; ask for a larger count to have "
                 f"more.")
        return Report(
            title="Random frameworks", blocks=(table,),
            note=f"The names are PORMAKE2's, in {NAMES}"
                 + (", where E40 is this application's P2E40"
                    if self.mode != "v1" else "")
                 + ".  Nothing is relaxed: each is the geometry its "
                   "blocks and its net make.")


#: What an agent is told once for the whole run, by code.
_WARNED = {"BUILD_OVERLAP": "have atoms overlapping",
           "BUILD_CHARGE": "have a metal whose charge or donor count "
                           "PORMAKE2's tables do not allow"}


def _quiet(_text) -> None:
    """The builders' own trace: forty lines a framework, which in a
    log of a hundred frameworks hides ours."""


def _row(row: dict) -> Row:
    if row["status"] != "OK":
        return Row(cells=(row["name"], "", "", "", "not built",
                          row["error"]))
    angles = [row[k] for k in ("alpha", "beta", "gamma")]
    cell = " ".join(f"{row[k]:.2f}" for k in "abc")
    if any(abs(angle - 90.0) > 0.05 for angle in angles):
        cell += " / " + " ".join(f"{a:.1f}" for a in angles)
    return Row(cells=(row["framework"], str(row["atoms"]), cell,
                      f"{row['closest_contact']:.2f}", row["verdict"],
                      row["warnings"]))


#: Not listed: the window has no form for it, by decision.  ``xtal
#: modules``, ``xtal run`` and Help still have it.
RANDOM = Action(
    name="random", label="Random frameworks",
    tip="Draw nets, nodes and linkers at random and build each one "
        "into a folder -- from the command line only",
    kind="random", needs_structure=False, listed=False,
    params=PARAMS, run=run_random)


__all__ = ["COLUMNS", "NAMES", "PARAMS", "RANDOM", "run_random"]
