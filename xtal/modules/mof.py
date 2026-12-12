"""
xtal.modules.mof
================
PORMAKE, as a registry entry.

One action: pick a net, a node and a linker and get a framework.
Everything about the run folder, the log, the worker thread and the
Stop button is :mod:`xtal.modules.record` and the shell, written once
in Phase D; everything about topologies, building blocks and the net
that came out is :mod:`xtal.mof`.  What is here is only what is true
of PORMAKE in particular, and there are four things.

**It is not an optional extra any more, and that is the interesting
part.**  ``pip install pormake`` brings ``ase``, ``networkx``,
``pymatgen`` and ``jax[cpu]``: 44 packages and 889 MB against the four
this application installs.  So it was excluded from the bundle, and
the MOF builder was the one feature a packaged user could not have.

It is now **vendored and trimmed**, at :mod:`xtal.mof.pormake` --
``networkx`` was never imported, ``jax`` was one gradient and
``pymatgen`` was one call, and both are gone.  What is left is about
23 MB -- 3 MB of code and database, and ``ase``, which it is written
over -- it ships, and there is nothing for a user to configure.
``xtal/mof/pormake/PROVENANCE.md`` records all of it.

**Nothing here imports it even so.**  :meth:`Module.availability` is
called every time the module tree is rebuilt, and the import still
costs more than a menu should; it happens once, inside
:func:`xtal.mof.build.build`, on the worker thread.  What
:func:`available` checks is the database, which is the only half that
can now go missing.

**Its parameters are not flat, and that is what ``Action.dialog`` is
for.**  How many node slots a build has, and what coordination number
each demands, is decided by the topology -- so the generated form
cannot ask the question and a dialog is opened instead.  The ``run``
callable below still takes plain strings and is still what ``xtal
run`` invokes and what a test calls with no display; only the
*collection* of the parameters is substituted.

**It does not need a structure open, and what it makes is a new
document.**  ``needs_structure = False`` has existed since the
registry was written and this is the first module to use it.

Two of the parameters are directories rather than values, and they are
the whole of "a user's own building block is a folder, not a code
change": PORMAKE's database is a folder of ``.cgd`` nets and a folder
of ``.xyz`` blocks, a block is an XYZ whose connection points are
listed on its second line, and anything dropped in one of these two
folders appears in the picker beside the 867 that shipped.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from xtal import install
from xtal.analysis.interpenetrate import MAX_FOLD
from xtal.ff.registry import engine_choices
from xtal.modules.job import JobResult
from xtal.modules.mof_random import RANDOM
from xtal.modules.registry import (
    MODULES,
    Action,
    Availability,
    Module,
    Param,
)
from xtal.modules.report import Report, Row, Table
from xtal.mof import Catalog, MofError, database_root, has_ase
from xtal.mof.build import BuildRequest, SizeRefused, build

#: What to say when the database is not there.  It ships inside the
#: package, so this is not a missing dependency a user can install --
#: it is a broken installation, and saying so is more use than naming
#: a ``pip`` command that would not help.
MISSING = ("The PORMAKE database of nets and building blocks is "
           "missing from this installation, so there is nothing to "
           "build with")

#: And what to say when ``ase`` is not there.  This one *is* something
#: the user can act on, which is why it is a separate sentence: the
#: vendored PORMAKE is written over ``ase.Atoms`` and
#: ``ase.neighborlist``, and replacing those with this project's own
#: :class:`~xtal.core.structure.Structure` is a much larger piece of
#: work than the trim that brought the builder in.
NEEDS_ASE = Availability(False, "The MOF builder needs ase",
                         install.command("ase"))


def available() -> Availability:
    """The registry's answer, consulted every time the tree is built.

    ``find_spec`` and a directory test, and deliberately nothing more:
    this runs on every menu rebuild, and importing PORMAKE to find out
    whether the builder works would freeze the window for seconds to
    answer a question the file system already knows.

    The code is vendored, so it cannot be absent.  Two things beside
    it can be, and they are different answers rather than one wording
    with a hole in it: the nets and blocks, which
    ``packaging/bundle.py`` has to name and a wheel has to carry, and
    which a user cannot install; and ``ase``, which they can.
    """
    root = database_root()
    if root is None:
        return Availability(False, MISSING)
    if not has_ase():
        return NEEDS_ASE
    return Availability(True, str(root))


# ======================================================================
#  PARAMETERS
# ======================================================================

PARAMS = (
    Param("topology", "Topology", kind="text", default="pcu",
          help="The net to build on, by its RCSR name -- pcu, tbo, "
               "soc.  2399 of them ship with PORMAKE."),
    Param("nodes", "Node building blocks", kind="text",
          help="Which block goes in which node slot: 'N59' when the "
               "net has one kind of node, or '0=N19,1=N59' when it "
               "has more.  A block fits a slot only when it has as "
               "many connection points as the slot is coordinated.  "
               "A single metal is 'Zn_T4' with its shape held, or "
               "'M2' with its angles left to the net, and takes only "
               "a block of donor atoms."),
    Param("edges", "Linkers", kind="text",
          help="Which linker goes on which kind of edge: 'E32', or "
               "'0-0=E32,0-1=E14'.  Left empty the nodes are joined "
               "directly, which is what PORMAKE builds for a net with "
               "no linker in it.  'v2:E27' is a linker by its name in "
               "the PORMAKE2 paper, here 'P2E27'."),
    Param("repeat", "Repeat the net", kind="text", default="1x1x1",
          help="How many times to tile the net before anything is "
               "placed on it -- '2x2x2', or '2' for the same in all "
               "three.  A framework built on a repeated net is the "
               "same material in a larger cell, which is what a "
               "defect, a guest or an interpenetrated pair needs "
               "room for.  Leave it at 1x1x1 for the net itself."),
    Param("orientation", "Node orientation", kind="choice",
          default="consistent",
          choices=(("consistent", "Consistent across every joint"),
                   ("energy", "By energy (symmetric)"),
                   ("as-found", "As found by the fit")),
          help="Which way round the node blocks go.  A symmetric "
               "node fits its slot equally well two dozen ways.  By "
               "default each node is turned so that the faces at the "
               "two ends of every linker agree -- carboxylate against "
               "carboxylate, chelate against chelate -- which is what "
               "makes MOF-5's clusters alternate on a 2x2x2 net, and "
               "only where that is measurably better than what the "
               "fit chose.  'By energy' puts the nodes the same way "
               "and then turns the linkers: every angle is tried for "
               "one linker, carried to the others by the net's "
               "symmetry, and the arrangement with the lowest energy "
               "is kept -- what ZIF-8 needs, whose metals have no "
               "face to agree with.  Nothing is relaxed.  'As found' "
               "keeps whatever the fit reached first, exactly as "
               "PORMAKE builds it."),
    Param("angle_step", "Angle step", kind="float", default=15.0,
          minimum=1.0, maximum=180.0, step=5.0, decimals=1,
          suffix=" deg",
          help="By energy only: how finely each linker is turned.  "
               "The candidates are the angles to the power of how "
               "many kinds of linker turn independently, so a finer "
               "step is slow on a net with two or more.  15 reaches "
               "the 45 degrees a cubic net's linkers sit at, which "
               "30 steps over."),
    Param("engine", "Rank with", kind="choice", default="uff",
          choices=engine_choices,
          help="By energy only: the engine each candidate's energy "
               "comes from, at the geometry it is built in.  In the "
               "window it is the Force Field panel's, with its "
               "settings.  An engine that cannot run leaves the "
               "clearance between the linkers to rank them, and the "
               "report says so."),
    Param("spacing", "Interlayer spacing", kind="text",
          help="How far apart the sheets of a layer net are stacked, "
               "in Angstrom.  Left empty it is 3.4, which is where "
               "pi-stacked sheets sit -- Ni3(HITP)2 is 3.24.  Only a "
               "layer net such as hcb, hxl, sql or kgm has sheets to "
               "stack, and a spacing given for any other net is "
               "refused."),
    Param("offset", "Stacking offset", kind="text",
          help="Where each sheet sits over the one below, as two "
               "fractions of the net's own a and b -- '1/3, 2/3', or "
               "'0.5, 0'.  Left empty the sheets are eclipsed, one "
               "directly over the next.  Layer nets only, like the "
               "spacing."),
    Param("interpenetration", "Interpenetration", kind="int",
          default=1, minimum=1, maximum=MAX_FOLD,
          help="How many copies of the framework, threaded through "
               "one another -- 2 for two-fold.  The copies go where "
               "the most room is, measured by the closest contact "
               "between them, and a framework too dense for any "
               "placement is refused rather than built crowded.  "
               "Structure > Interpenetrate lists every placement."),
    Param("partition", "Partition the pores", kind="text", default="",
          help="For a trimer on acs (MIL-88): a C3 pyridyl on the "
               "channel axis in every trimer layer, bonded to the "
               "trimers' open metal sites -- the pore-space-"
               "partitioned pacs frameworks.  The partitioner sets "
               "the cell's a and the linker its c, so not every pair "
               "fits; 'Best fit' takes the one that strains the "
               "linker least, and one that cannot close the cell is "
               "refused with the reason.  Blank for none, 'auto', a "
               "shipped one (tpt, tpb, tripp, tppb, tppm, tpa, tpvb, "
               "tpeb, tppa, tppt) or one drawn into the workspace's "
               "blocks/partitioners."),
    Param("topology_dir", "Extra topologies", kind="path",
          help="A folder of your own .cgd nets, read alongside the "
               "ones PORMAKE ships"),
    Param("bb_dir", "Extra building blocks", kind="path",
          help="A folder of your own .xyz building blocks, whose "
               "connection points are listed on the second line"),
)


def catalog_for(job) -> Catalog:
    """The database this run is building out of.

    The two folders are parameters rather than a constant so that the
    same run is reproducible from a command line, and so that a saved
    parameter set records which blocks it was built from.

    **The workspace's own blocks are read as well, and that is not a
    convenience.**  A block drawn on a slot row is written into
    ``<workspace>/blocks/`` -- see
    :meth:`xtalapp.dialogs.mof_build.MofBuildDialog._draw_into` -- and
    the dialog reads it there, offers it and selects it.  The run did
    not, so pressing Build on the block you had just drawn failed with
    "no building block called ...": the one folder the answer was
    certain to be in was the one nobody looked in.  It is found by
    walking up from the run folder rather than passed in, so ``xtal
    run`` inside a workspace builds with the same blocks the window
    does, and a run with no workspace still has none to find.
    """
    blocks = []
    if job.folder is not None:
        from xtal.workspace import Workspace

        workspace = Workspace.find(job.folder.path)
        if workspace is not None:
            blocks.append(workspace.blocks)
    return Catalog.default(str(job.param("topology_dir", "") or ""),
                           str(job.param("bb_dir", "") or ""),
                           also_blocks=tuple(blocks))


# ======================================================================
#  RUNNING IT
# ======================================================================

def _prepare(job):
    """Where the CIF goes, and what to clean up afterwards.

    The same rule as Zeo++: a run with no workspace still answers,
    into a temporary directory that goes away afterwards, because the
    answer is a framework in a tab and not only a file on disk.  The
    status line says the files were not kept.
    """
    if job.folder is not None:
        return Path(job.folder.path), None
    holder = tempfile.TemporaryDirectory(prefix="pormake-")
    job.note("no workspace open, so this build is happening in a "
             "temporary folder and its CIF will not be kept")
    return Path(holder.name), holder


def build_framework(job) -> JobResult:
    """Build one framework from a net, a node and a linker.

    Cancellation is checked either side of the build, between the
    candidates of one ranked by energy, and not during a placement:
    PORMAKE places every block, relaxes the cell and returns in one
    call with nothing to poll, and a Stop that pretends to interrupt
    it would be a lie.  The builds that take long enough to want
    stopping are the ones with a thousand slots, and those are minutes
    rather than hours.
    """
    directory, holder = _prepare(job)
    try:
        request = BuildRequest.parse(job.param("topology", ""),
                                     job.param("nodes", ""),
                                     job.param("edges", ""),
                                     job.param("repeat", ""),
                                     job.param("orientation", ""),
                                     job.param("spacing", ""),
                                     job.param("offset", ""),
                                     job.param("interpenetration", 1),
                                     job.param("partition", ""),
                                     job.param("angle_step", ""))
        job.say(f"PORMAKE: building {request.title()}")
        job.check()
        # ``say`` for our own five lines, ``note`` for PORMAKE's
        # forty: the first are what somebody watching a slow build
        # wants on the status bar, the second are the trace that
        # belongs in the run folder and nowhere else.
        outcome = build(request, directory, catalog_for(job),
                        log=job.say, trace=job.note,
                        engine=_engine_of(job), cancel=job.cancel)
        if job.cancelled:
            return JobResult.stopped("stopped after the build "
                                     "finished")
        artifacts = ((outcome.cif,) if job.folder is not None
                     else ())
        report = _report(outcome)
        job.note("")
        job.note(report.as_text())
        return JobResult(
            message=f"{outcome.n_atoms} atoms; {outcome.verdict()}",
            structure=outcome.structure, report=report,
            artifacts=artifacts,
            detail="" if outcome.net_agrees else outcome.verdict(),
            warnings=((("BUILD_OVERLAP", outcome.warning()),)
                      if outcome.overlaps else ())
            + ((("BUILD_CHARGE", outcome.charge_warning()),)
               if outcome.charges else ()))
    except SizeRefused as exc:
        return JobResult(message=str(exc), ok=False,
                         warnings=(("SIZE_LIMIT", str(exc)),))
    except MofError as exc:
        # A request that does not describe a buildable framework is a
        # failed run and not a crash: it is nearly always a block in
        # a slot it does not fit, and the sentence names both.
        return JobResult.failure(str(exc))
    finally:
        if holder is not None:
            holder.cleanup()


def _engine_of(job):
    """The engine a build by energy ranks with.  Its own options come
    under one key, as a scan's do."""
    from xtal.mof.rotation import Engine

    return Engine(str(job.param("engine", "uff") or "uff"),
                  dict(job.param("engine_options", None) or {}))


def _report(outcome) -> Report:
    """What was built, and whether it is what was asked for."""
    topology, nodes, edges = outcome.request.spelled()
    structure = outcome.structure
    a, b, c, alpha, beta, gamma = structure.lattice.parameters
    what = Table(
        title="What was built",
        rows=(
            Row("Topology", topology, "", outcome.asked),
            Row("Node blocks", nodes or "none"),
            Row("Linkers", edges or "none -- nodes joined directly"),
            Row("Net repeated", "x".join(
                str(n) for n in outcome.request.repeat), "",
                "how many times the net was tiled before anything "
                "was placed on it"),
            Row("Interpenetration",
                f"{outcome.request.interpenetration}-fold"
                if outcome.request.interpenetration > 1 else "none",
                "", "how many copies of the framework thread through "
                    "one another"),
            Row("Node orientation", outcome.request.orientation, "",
                "the nodes as consistent puts them, and the linkers "
                "turned as the rows below say"
                if outcome.rotation is not None else
                "which way round a symmetric node was turned -- see "
                "the MOF builder's own settings" if not outcome.metals
                else "a lone metal has no face, so there is nothing to "
                     "turn at one under either rule.  Each linker is "
                     "drawn the way round it was written, and turned "
                     "about its own axis only where its atoms had no "
                     "room"),
            Row("Atoms", str(outcome.n_atoms)),
            Row("Joints bonded", str(outcome.joints), "",
                "the node-to-linker and node-to-node joins, stored as "
                "bonds -- a join can be longer than any distance "
                "criterion would draw"),
            Row("Cell", f"{a:.3f} x {b:.3f} x {c:.3f} A",
                "", f"{alpha:.2f}, {beta:.2f}, {gamma:.2f} deg"),
        ) + _rotation_rows(outcome.rotation) + _metal_rows(outcome)
        + _charge_rows(outcome))
    # Appended rather than always present: a build of single-point
    # blocks has one bond per joint and nothing to choose between, so
    # it never measures this and a row reading 0.000 A would be a
    # measurement nobody made.
    joint_row = (
        (Row.number("Longest joint", outcome.longest_joint, "A",
                    "the longest bond a joint made -- a connection "
                    "point may stand for several atoms, and each of "
                    "them is bonded, so this says whether the two "
                    "ends of a joint actually met.  The RMSDs above "
                    "do not: a block can sit perfectly on its own "
                    "slot and still present the wrong face to its "
                    "neighbour", "", decimals=3),)
        if outcome.longest_joint else ())
    # Likewise only when a rule scored something: no row means no node
    # had a face, not that every joint agreed.
    if outcome.twist is not None:
        cost, edges = outcome.twist
        joint_row += (Row.number(
            "Joint twist left", cost, "",
            f"over {edges} edge(s): how far the faces at the two ends "
            f"of each edge still disagree once the nodes were turned "
            f"-- 0 where they agree, 2 an edge at a quarter turn.  A "
            f"net with one node slot cannot alternate, so MOF-5 on "
            f"pcu is 6.0 over 3 and needs a 2x2x2 repeat to reach 0",
            "", decimals=3),)
    fit = Table(
        title="How well the blocks fit the net",
        rows=(
            Row.number("Largest RMSD", outcome.max_rmsd, "A",
                       "how far one block's connection points sit "
                       "from the directions the net asked for -- the "
                       "worst slot in the framework", "", decimals=4),
            Row.number("Mean RMSD", outcome.mean_rmsd, "A", "", "",
                       decimals=4),
            Row.number("Cell relaxation", outcome.objective, "", "",
                       "", decimals=4),
            Row.number("Closest contact", outcome.closest, "A",
                       "the shortest distance between two atoms that "
                       "are not bonded -- every framework in "
                       "resources/samples sits between 1.996 and "
                       "2.170 A, and blocks that do not fit their net "
                       "come out below that", "", decimals=3),
        ) + joint_row + _overlap_rows(outcome),
        note="The first three are PORMAKE's own numbers and say "
             "whether the geometry is strained; the fourth is ours "
             "and says whether atoms ended up on top of one another.  "
             "None of them says anything about the net, which is the "
             "next table.")
    return Report(
        title=f"{outcome.request.title()}",
        blocks=(what, fit) + _partition(outcome) + (_check(outcome),),
        note=outcome.verdict())


def _partition(outcome) -> tuple:
    """The partitioner, and the cell it was predicted to make against
    the cell built -- a table only when the build partitioned."""
    fit = outcome.partition
    if fit is None:
        return ()
    from xtal.mof.partition import DRAWN_NAME, measured_dative, partitioner

    a, _b, c = outcome.structure.lattice.parameters[:3]
    try:
        full_name = partitioner(fit.partitioner).full_name
    except KeyError:
        full_name = DRAWN_NAME
    rows = (
        Row("Partitioner", fit.partitioner, "", full_name),
        Row.number("Predicted a", fit.a, "A",
                   "the partitioner's donor radius, the dative bond "
                   "and the trimer, laid out from the channel axis",
                   "", decimals=2),
        Row.number("Built a", a, "A", "", "", decimals=2),
        Row.number("Predicted c", fit.c, "A",
                   "the linker's reach from one trimer layer to the "
                   "next", "", decimals=2),
        Row.number("Built c", c, "A", "", "", decimals=2),
        Row.number("Linker elevation", fit.phi, "deg",
                   "how far the linker climbs out of the trimer "
                   "plane; the deposited pacs frameworks are 34-47",
                   "", decimals=1),
    )
    lengths = measured_dative(outcome.structure)
    if lengths:
        rows += (Row("Metal-N as built",
                     f"{min(lengths):.2f}-{max(lengths):.2f}", "A",
                     f"{len(lengths)} dative bond(s) to the "
                     f"partitioner"),)
    return (Table(
        title="Pore-space partition", rows=rows,
        note="The prediction is arithmetic on the blocks; the build "
             "is PORMAKE's cell relaxation.  Relax the framework "
             "before reading the cell as a material's."),)


def _rotation_rows(choice) -> tuple:
    """How the linkers were turned, for a build by energy."""
    if choice is None:
        return ()
    ranked = "energy at the geometry built, nothing relaxed"
    if not choice.engine:
        ranked = (f"not by energy, because {choice.why}: the fewest "
                  f"clashes between linkers, then the most room")
    elif choice.overlapping:
        ranked += (f"; {choice.overlapping} candidate(s) with atoms "
                   f"overlapping were not given one")
    rows = [Row("Linkers ranked by", choice.ranked_by, "", ranked),
            Row("Candidates", str(choice.candidates), "",
                f"every {choice.step:g} degrees for each kind of "
                f"linker, the others turned with it by the net's "
                f"symmetry")]
    rows += [Row.number(
        f"{turn.linker} turned", turn.angle, "deg",
        f"{turn.edges} linker(s) together, measured about the axis "
        f"from the net's own frame at the first of them", "",
        decimals=1) for turn in choice.turns]
    if choice.energy is not None:
        rows.append(Row.number(
            "Energy", choice.energy, "kcal/mol",
            "of the cell as built, to set beside another orientation's "
            "and not a formation energy", "", decimals=1))
    if choice.gap is not None:
        rows.append(Row.number(
            "Next arrangement", choice.gap,
            "kcal/mol" if choice.energy is not None else "A",
            "how far behind the next different one is; a small gap is "
            "a choice the ranking hardly made", "", decimals=2))
    if not choice.symmetric:
        rows.append(Row(
            "Symmetric", "no", "",
            "the net's symmetry does not say which way each linker "
            "goes here, so the angles are coupled and the framework "
            "is not symmetric -- another orientation may be lower in "
            "energy"))
    return tuple(rows)


def _metal_rows(outcome) -> tuple:
    """A row per kind of single-metal node: its bonds, and the angles
    the fit's RMSD does not say."""
    return tuple(
        Row(f"{metal.block} ({metal.shape})", metal.bonds_said(), "",
            f"{metal.nodes} node(s), {metal.angles[0]:.0f} to "
            f"{metal.angles[1]:.0f} deg between the donors -- placed by "
            f"PORMAKE2, the distance from the covalent radii and the "
            f"cell sized to it")
        for metal in outcome.metals)


def _charge_rows(outcome) -> tuple:
    """A row per thing PORMAKE2's tables say against a single metal.
    Only when there is one, like the overlaps."""
    rows = []
    for check in outcome.charges:
        if check.asked is not None:
            rows.append(Row(
                f"{check.metal} charge", f"{check.asked:+g}"
                if check.asked else "0", "",
                f"what the linkers leave each {check.metal} of "
                f"{check.block}, from the charges their files state; "
                f"PORMAKE2's table allows {check.allowed}.  A screen "
                f"from occurrence statistics (at least 1 %) that counts "
                f"no counter-ions, not proof the framework cannot exist"))
        if check.donors is not None:
            rows.append(Row(
                f"{check.metal} donor atoms", f"{check.donors:g}", "",
                f"round each {check.metal} of {check.block}, where "
                f"PORMAKE2's table stops at {check.limit} -- a screen, "
                f"not proof the framework cannot exist"))
    return tuple(rows)


def _overlap_rows(outcome) -> tuple:
    """A row per overlapping pair, the closest first, when there are
    any.  Appended rather than always there, like the joint rows: no
    row is no overlap, and a table reading "0 overlaps" on every clean
    build is a row nobody would read the one time it mattered."""
    return tuple(
        Row.number("Atoms overlap", distance, "A",
                   f"{first} and {second}, not bonded -- a build's "
                   f"bonds are its blocks' own and its joints, so "
                   f"atoms on top of one another stay apart in the "
                   f"graph and are said here instead", "", decimals=3)
        for distance, first, second in outcome.overlaps[:5])


def _check(outcome) -> Table:
    """The net read back off the framework, named against the RCSR.

    This is the row the roadmap is really after: the build is asked
    for a net by name and the answer is computed from the bonds that
    ended up in the structure, by the same two functions the Net panel
    uses.  A build that says *tbo* and produces something that is not
    tbo says so here.
    """
    identified = outcome.identified
    rows = [Row("Asked for", outcome.asked, "",
                "the topology PORMAKE was given"),
            Row("Built", identified.headline() if identified
                else "could not be read", "",
                "the net drawn on the framework, identified against "
                "the RCSR")]
    if identified and identified.parts:
        for line in identified.parts[0].invariant_lines():
            label, _, value = line.partition("  ")
            rows.append(Row(label.strip(), value.strip()))
    return Table(
        title="The net that came out",
        rows=tuple(rows),
        note="The framework arrives with its net already drawn, so "
             "the Net panel names it without anything being clicked "
             "-- and so this check is over the bonds in the file "
             "rather than over anything PORMAKE said.")


# ======================================================================
#  RODS
# ======================================================================

#: The ``blocks`` folder of the workspace the window has open, whose
#: saved rods (Structure > Building blocks > Save rod as a block) the
#: form offers beside the shipped ones.  Set by the window as it opens
#: a workspace (:func:`offer_saved_rods`): the form has no workspace of
#: its own to ask, and the run finds the same rods through its folder.
_SAVED_RODS: list = []


def offer_saved_rods(blocks) -> None:
    """Offer the rods saved under ``blocks`` (``None``: none)."""
    _SAVED_RODS[:] = [] if blocks is None else [Path(blocks)]


def _rod_choices() -> tuple:
    from xtal.mof.rod import label, saved, shipped

    choices = [(name, label(name)) for name in shipped()]
    for folder in _SAVED_RODS:
        choices += [(name, f"{name} (this workspace)")
                    for name in saved(folder)]
    return tuple(choices)


ROD_PARAMS = (
    Param("rod", "Rod", kind="choice", default="MIL-53_Cr",
          choices=_rod_choices,
          help="The 1-periodic building unit, cut from a crystal with "
               "its points of extension and the shape they make along "
               "it.  Metals other than the crystal's are swapped in "
               "unrelaxed.  A rod saved from a structure in this "
               "workspace is listed too, and builds with its own "
               "linker."),
    Param("pattern", "Rod pattern", kind="choice", default="sql",
          choices=(("sql", "sql -- square or rhombic"),
                   ("hcb", "hcb -- honeycomb"),
                   ("hxl", "hxl -- triangular"),
                   ("kgm", "kgm -- kagome")),
          help="Where the rods cross a plane across them.  MIL-53, "
               "MOF-303 and Zn(BDP) sit on sql, MOF-74 and Ni2Cl2BTDD "
               "on hcb."),
    Param("linker", "Linker", kind="text",
          help="Left empty, the linker cut from the rod's own crystal: "
               "BDC, dobdc, BTDD, pzdc or BDP.  Otherwise any of those, "
               "a two-ended block of PORMAKE's or your workspace's, or "
               "a file."),
    Param("hands", "Hands", kind="choice", default="auto",
          choices=(("auto", "As in the crystal"),
                   ("same", "All one hand"),
                   ("alternating", "Alternating")),
          help="Which hand each helical rod is.  It decides the net: "
               "three-fold helices joined in threes are etb when "
               "neighbours alternate and eta when all are one hand.  "
               "As in the crystal is the rod's own crystal's: MOF-74's "
               "alternate, Zn(BDP)'s are all one hand.  "
               "Alternating needs a pattern with no triangles (sql, "
               "hcb), and a rod with no hand (MIL-53, MOF-303) has "
               "none to choose."),
    Param("angle", "Rhombus angle", kind="text",
          help="sql's angle, in degrees -- the coordinate MIL-53 "
               "breathes along.  Left empty, it is the one the rod's "
               "points of extension fit best, and the report says "
               "so."),
    Param("repeat", "Repeat", kind="text", default="1x1x1",
          help="How many cells, '1x1x2' for two along the rods."),
)


def build_rod_framework(job) -> JobResult:
    """Build a rod MOF: rods on a pattern, a linker on every joint."""
    from xtal.mof.rodbuild import RodBuildError, RodRequest
    from xtal.mof.rodbuild import build as build_rods

    directory, holder = _prepare(job)
    try:
        request = RodRequest.parse(job.param("rod", ""),
                                   job.param("pattern", ""),
                                   job.param("linker", ""),
                                   job.param("hands", ""),
                                   job.param("angle", ""),
                                   job.param("repeat", ""))
        folders = ()
        if job.folder is not None:
            from xtal.workspace import Workspace

            workspace = Workspace.find(job.folder.path)
            if workspace is not None:
                folders = (workspace.blocks,)
        request = request.resolved(folders)
        job.say(f"rods: building {request.title()}")
        job.check()
        outcome = build_rods(request, directory, log=job.say,
                             folders=folders)
        if job.cancelled:
            return JobResult.stopped("stopped after the build "
                                     "finished")
        report = _rod_report(outcome)
        job.note("")
        job.note(report.as_text())
        return JobResult(
            message=f"{outcome.n_atoms} atoms; {outcome.verdict()}",
            structure=outcome.structure, report=report,
            artifacts=((outcome.cif,) if job.folder is not None
                       and outcome.cif is not None else ()),
            warnings=((("BUILD_OVERLAP", outcome.warning()),)
                      if outcome.overlaps else ()))
    except RodBuildError as exc:
        return JobResult.failure(str(exc))
    finally:
        if holder is not None:
            holder.cleanup()


def _rod_report(outcome) -> Report:
    """What was built, where each rod went, and the net read back."""
    request, placed = outcome.request, outcome.placement
    a, b, c, alpha, beta, gamma = outcome.structure.lattice.parameters
    what = Table(
        title="What was built",
        rows=(
            Row("Rod", request.rod),
            Row("Linker", request.linker_name),
            Row("Pattern", request.pattern, "",
                f"{placed.net.nodes} rod(s) a cell"),
            Row("Hands", placed.net.hands, "",
                "; ".join(note for note in (
                    "every other rod turned over" if placed.turned_over
                    else "", outcome.other_hands) if note)),
            Row.number("Pattern angle", placed.gamma, "deg",
                       placed.angle_from, "", decimals=1),
            Row.number("Rod spacing", placed.spacing, "A",
                       f"the rods' reach of {placed.reach:.2f} A each "
                       f"and the linker's span of "
                       f"{placed.linker.span:.2f} A", "", decimals=3),
            Row("Repeat", "x".join(str(n) for n in request.repeat)),
            Row("Atoms", str(outcome.n_atoms)),
            Row("Cell", f"{a:.3f} x {b:.3f} x {c:.3f} A", "",
                f"{alpha:.2f}, {beta:.2f}, {gamma:.2f} deg"),
        ))
    rods = Table(
        title="Each rod",
        rows=tuple(Row(f"Rod {node}", hand, "",
                       f"turned {turn:.1f} deg, raised {rise:.3f} A")
                   for node, hand, turn, rise in outcome.rods))
    fit = Table(
        title="How well it closed",
        rows=(
            Row.number("Worst joint", placed.worst, "A",
                       "how far a linker's far end is from where its "
                       "rod's partner face sits", "", decimals=3),
            Row.number("Longest joint bond", outcome.longest_joint, "A",
                       "", "", decimals=3),
            Row("Joint bonds", str(outcome.joints)),
            Row.number("Closest contact", outcome.closest, "A",
                       "the shortest distance between two atoms that "
                       "are not bonded, the rods' own included", "",
                       decimals=3),
        ) + _overlap_rows(outcome))
    identified = outcome.identified
    net = Table(
        title="The net that came out",
        rows=(Row("Points of extension", identified.headline()
                  if identified else "could not be read", "",
                  "each rod's points of extension, its stated shape "
                  "along it, and each linker's own skeleton, named "
                  "against the RCSR"),),
        note="The net is drawn on the framework, so the Net panel "
             "names it too.")
    return Report(title=request.title(), blocks=(what, rods, fit, net),
                  note=outcome.verdict())


# ======================================================================
#  THE MODULE
# ======================================================================

PORMAKE = Module(
    name="mof",
    label="MOF builder",
    description="Build a framework from a topology, a metal node and "
                "a linker, with PORMAKE.  The result opens in a new "
                "tab with its net already drawn.",
    order=20, group="build", menu="MOF builder",
    check=available,
    provides=frozenset({"structure", "table"}),
    actions=(
        Action(name="build", label="Build a framework (MOF)...",
               tip="Pick a net, a node and a linker; the framework "
                   "opens in a new tab",
               kind="build",
               needs_structure=False,
               dialog="mof-build",
               params=PARAMS,
               run=build_framework),
        Action(name="pacs",
               label="Build a pore-partitioned MOF (pacs)...",
               tip="An M3O trimer and a linker on acs, with a pyridyl "
                   "partitioner across its channels: the pacs MOFs, "
                   "nia-d",
               kind="build",
               needs_structure=False,
               dialog="mof-pacs",
               params=PARAMS,
               run=build_framework),
        Action(name="supertetrahedra",
               label="Build a supertetrahedral MOF...",
               tip="Any 4-connected net built of supertetrahedra -- "
                   "four trimers and a tritopic face each, as MIL-100 "
                   "and the sod-ZMOFs -- with its windows filled or "
                   "left open",
               kind="build",
               needs_structure=False,
               dialog="mof-st",
               params=PARAMS,
               run=build_framework),
        Action(name="sets",
               label="Build a mixed-linker MOF (merged net)...",
               tip="A net with more than one kind of edge round one "
                   "cluster -- sph, a merged net -- and a set of "
                   "linkers that closes every edge at one scale",
               kind="build",
               needs_structure=False,
               dialog="mof-sets",
               params=PARAMS,
               run=build_framework),
        Action(name="rod", label="Build a rod framework...",
               tip="Parallel rods (MIL-53, MOF-74, Ni2Cl2BTDD, MOF-303, "
                   "Zn(BDP)) "
                   "on a pattern, joined by a linker; the net of the "
                   "points of extension is read back",
               kind="build",
               needs_structure=False,
               dialog="mof-rod",
               params=ROD_PARAMS,
               run=build_rod_framework),
        RANDOM,
    ),
)


def register(registry=MODULES) -> Module:
    return registry.register(PORMAKE)
