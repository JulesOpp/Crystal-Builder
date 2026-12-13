"""
``crystal-builder --selftest``: does this build actually work?

The ordinary suite tests a source checkout and can say nothing about a
frozen one.  This runs *inside* whatever it was built into, so CI can
launch the packaged executable and get a non-zero exit rather than a
screenshot nobody looks at.

It checks the five things that break in a bundle and nowhere else:

1. **The version.**  ``pip`` writes the version into a ``dist-info``
   folder beside the code, and PyInstaller copies code and not that,
   so without ``copy_metadata`` in the spec ``version()`` raises,
   ``xtal.__init__`` catches it, and Help > About reports ``0.0.dev0``
   on every release.  Nothing else notices; About just quietly lies.
   It lies the same way when an install over an older release left
   that release's ``dist-info`` behind, so there must be exactly one.
2. **The resource lookups.**  Four places compute
   ``parent.parent / "resources" / ...``, which lands on ``_internal``
   in a onedir bundle.  Opening a sample is that path being right.  On
   macOS it is also ``.resolve()`` surviving PyInstaller's
   ``Contents/Frameworks`` to ``Contents/Resources`` symlinks, which
   is the part that could break on a point release.
3. **The package data.**  The RCSR index and the fragment library are
   read two different ways -- a filesystem join and
   ``importlib.resources`` -- and a bundle can get one right and the
   other wrong.
4. **The bundled extras.**  RDKit is collected whole and carries
   data directories, so an import can succeed
   against a build whose parameter files did not come along.
   *Preferences > Engines* promises it works; in a bundle
   the user cannot check that, so this does.
5. **The VTK OpenGL context.**  Rendering is the single largest thing
   in the bundle and the most likely to have been pruned too hard.
   Writing a PNG of the 3D view is the only honest way to ask.

**It never opens a dialog.**  A modal in a windowed build with nobody
at the keyboard is a hung CI job, not a failure, so the same bargain
as ``tests/conftest.py`` applies: reaching one is an error.
"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path

#: What ``xtal.__init__`` falls back to when the metadata is missing,
#: plus what a stale ``egg-info`` in a source tree reports.  Either
#: means the build does not know what it is.
UNKNOWN_VERSIONS = ("0.0.dev0", "0.0.0")

#: The sample opened, by its registry name.  MOF-5 rather than the
#: smallest file: it is written in P1 with 424 sites, so it exercises
#: the reader and gives the renderer something to be slow about.
SAMPLE = "mof5"


def _refuse_dialogs() -> None:
    """Turn a modal into a failure instead of a hung run.

    Not caution.  A ``--windowed`` build has no console to print to
    and no stdin to interrupt, so a message box here would block the
    CI job until the runner's own timeout killed it, twenty minutes
    later, with no output saying why.
    """
    from PySide6.QtWidgets import QDialog, QMessageBox

    def refuse(self, *args, **kwargs):
        raise AssertionError(
            f"{type(self).__name__}.exec() would wait for a click")

    QDialog.exec = refuse
    for name in ("question", "warning", "information", "critical",
                 "about"):
        def refuse_static(*args, _name=name, **kwargs):
            raise AssertionError(
                f"QMessageBox.{_name}() would wait for a click")
        setattr(QMessageBox, name, staticmethod(refuse_static))


def _settle(app, ms: int = 400) -> None:
    """Let Qt and VTK catch up.

    Not politeness: on macOS the render window has to be realised and
    its events processed before VTK initialises it, and an image
    grabbed before that is of a window that has not drawn.
    """
    from PySide6.QtCore import QDeadlineTimer, QEventLoop

    deadline = QDeadlineTimer(ms)
    while not deadline.hasExpired():
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)


def check_version(report) -> None:
    """The build knows its own version number."""
    from xtal import __version__

    report(f"version {__version__}")
    if __version__ in UNKNOWN_VERSIONS:
        raise AssertionError(
            f"version is {__version__}, which is the fallback for "
            "missing metadata.  The spec needs "
            "copy_metadata('crystal-builder'), and the tree needs a "
            "tag for setuptools-scm to read.")


def check_one_metadata(report) -> None:
    """The build carries one ``dist-info`` of its own, not two.

    An installer that copies a release over the last one and deletes
    nothing leaves ``crystal_builder-0.2.0.dist-info`` beside
    ``crystal_builder-0.4.0.dist-info``, and ``version()`` answers
    with whichever it meets first -- 0.4.0 installed on Windows said
    0.2.0 on the start window.  Anything the old release shipped and
    the new one dropped is still importable too.  A checkout may see
    two honestly (a stale ``egg-info`` in the root beside the
    installed one), so only a frozen build fails.
    """
    from importlib.metadata import distributions

    from xtalapp import extras

    found = sorted(
        dist.version for dist in distributions()
        if (dist.metadata["Name"] or "").lower().replace("_", "-")
        == "crystal-builder")
    report("crystal-builder metadata: " + ", ".join(found))
    if len(found) > 1 and extras.frozen():
        raise AssertionError(
            f"{len(found)} copies of crystal-builder's metadata "
            f"({', '.join(found)}): this build was installed over an "
            "older one without removing it, and reports whichever "
            "version it finds first")


def check_rcsr_index(report) -> None:
    """The net panel can name a topology."""
    from xtal.analysis import rcsr

    catalogue = rcsr.catalogue()
    report(f"RCSR index: {len(catalogue.entries)} nets")
    if not catalogue.entries:
        raise AssertionError(
            f"the RCSR index at {rcsr.INDEX} loaded no nets")


def check_fragment_library(report) -> None:
    """The fragment picker has something in it."""
    from xtal.build import library

    fragments = library.entries()
    report(f"fragment library: {len(fragments)} fragments")
    if not fragments:
        raise AssertionError("the fragment library loaded nothing")


def check_samples(report) -> None:
    """The structures File > Open Sample offers are present.

    This is the resource lookup of point 2, asked before a window
    exists so that a failure names the real cause rather than
    presenting as an empty tab.
    """
    from xtalapp import samples

    found = samples.installed()
    report(f"samples: {len(found)} of {len(samples.SAMPLES)} present")
    if len(found) != len(samples.SAMPLES):
        missing = [s.file for s in samples.SAMPLES if s.path is None]
        raise AssertionError(
            f"looked in {samples.folder()} and did not find: "
            f"{', '.join(missing)}")


def check_manual(report) -> None:
    """Help > User Manual has a manual to open.

    The bundle job builds the HTML and :mod:`packaging.bundle` collects
    it; a build made without that step would ship a menu entry that
    says the manual was never built, to somebody who cannot build it.
    """
    from xtalapp import extras, manual

    page = manual.index()
    if page is not None:
        report(f"manual: {page}")
        return
    if extras.frozen():
        raise AssertionError(
            f"the user manual is not in this build: looked for "
            f"{manual.root().joinpath(*manual.BUNDLED, 'index.html')}")
    report("manual: not built in this checkout, skipped")


def check_notices(report) -> None:
    """Help > About has third-party notices to link.

    Written by ``scripts/third_party_notices.py`` in the bundle job and
    collected by :mod:`packaging.bundle`: a build that skipped the step
    would ship everybody else's code without their notices, which the
    BSD and MIT licences most of it carries ask a binary to reproduce.
    """
    from xtalapp import extras, manual

    path = manual.notices()
    if path is not None:
        report(f"notices: {path}")
        return
    if extras.frozen():
        raise AssertionError(
            f"the third-party notices are not in this build: looked "
            f"for {manual.root() / manual.NOTICES}")
    report("notices: not written in this checkout, skipped")


#: The backend each platform's build is expected to carry: the system's
#: own TLS, whose trust store is the one the person's browser uses.
NATIVE_TLS = {"darwin": "securetransport", "win32": "schannel"}


def check_tls(report, platform=None, backends=None,
              supports=None) -> None:
    """Help > Check for Updates can speak HTTPS, in this build.

    Qt loads its TLS backend as a plugin, so a bundle that did not
    collect ``plugins/tls`` still imports QtNetwork and fails only
    when it connects.  ``cert-only`` reads certificates and opens no
    connection, so it does not count.  The backends are asked and the
    network never is, because a build machine may be offline.
    """
    if backends is None or supports is None:
        from PySide6.QtNetwork import QSslSocket

        backends = QSslSocket.availableBackends()
        supports = QSslSocket.supportsSsl()
    platform = platform or sys.platform
    usable = [name for name in backends if name != "cert-only"]
    native = NATIVE_TLS.get(platform, "openssl")
    if not supports or not usable:
        raise AssertionError(
            f"no TLS backend that can connect (found {backends}): "
            "Qt's plugins/tls was not collected, so Help > Check for "
            "Updates cannot reach GitHub.")
    note = "" if native in usable else f"; {native} missing"
    report(f"TLS backends {', '.join(usable)}{note}")


def check_extras(report) -> None:
    """The optional packages a packaged build promises are there.

    *Preferences > Engines* tells the user that RDKit is included
    and working -- the molecule builder and its sketcher both.  In a
    bundle the user cannot check that, so this does.  The MOF builder
    used to be the third row and the one that said "not included"; it
    is vendored now and has a check of its own below.

    RDKit is the one worth exercising rather than importing: it is
    collected wholesale with ``collect_all`` and it carries data
    directories, so an import can succeed against a build whose
    parameter files did not come along.  Embedding a SMILES actually
    uses them.
    """
    from xtal import build as build_extra

    if not build_extra.installed():
        raise AssertionError(
            "RDKit is missing, but the extras page says it is "
            "bundled.  The page is now lying to somebody who cannot "
            "check.")

    from xtal.build import chem

    # (symbols, cart, bonds, connections) -- benzene, so six carbons
    # and six hydrogens once RDKit has added them, with real
    # coordinates from a conformer rather than a parsed graph.
    symbols, cart, bonds, _connections = chem.embed("c1ccccc1")
    report(f"RDKit: benzene embedded, {len(symbols)} atoms, "
           f"{len(bonds)} bonds")
    if len(symbols) != 12 or len(cart) != 12:
        raise AssertionError(
            f"benzene embedded as {len(symbols)} atoms rather than "
            "12, which usually means RDKit's data files did not come "
            "along")


def check_module_dialogs(report) -> None:
    """Every dialog an action names resolves, in this build.

    **The check that was missing, and it cost a bundle.**  A module
    declares its parameters as data and imports no Qt, so an action
    wanting a dialog of its own can only *name* one;
    ``xtalapp.dialogs.module_dialog`` turns that name into a class
    with ``importlib.import_module``.  PyInstaller's analysis cannot
    see through that, so the first build carrying the MOF builder had
    neither ``mof_build`` nor ``build_molecule`` in it, and *Build
    MOF*, *Build molecule* and *Insert molecule* all died on
    ``ModuleNotFoundError`` the moment they were clicked.

    The MOF check below went past it because it builds through
    ``xtal.mof.build`` and never touches the dialog -- the feature
    worked and the button did not.  Resolving is enough here: the
    failure is an import, and constructing a modal dialog in a
    selftest is a different and worse idea.
    """
    from xtalapp.dialogs import dialog_actions, dialog_modules, module_dialog

    actions = dialog_actions()
    for name in actions:
        if module_dialog(name) is None:
            raise AssertionError(
                f"the action {name!r} names a dialog and nothing "
                "answered to it")
    report(f"module dialogs: {len(actions)} actions resolve to "
           f"{len(dialog_modules())} modules")


def check_mof_builder(report) -> None:
    """The MOF builder builds a framework, in this build.

    **The check the bundle exists for.**  PORMAKE was excluded from
    packaged builds for being 889 MB, which made the MOF builder the
    single feature a packaged user could not have; it is vendored and
    trimmed now (``xtal/mof/pormake``) and the whole point is that it
    ships.  ``tests/test_packaging.py`` asserts that
    ``packaging/bundle.py`` *names* the 3271 nets and blocks.  Only
    this can say they survived PyInstaller.

    Exercised rather than imported, for the same reason RDKit is
    above and a stronger one: a build with the code and no database
    imports perfectly and then greys the entry out, which is
    indistinguishable to a user from the feature having been dropped
    again.  So it builds **pcu** and asks what came out -- which
    covers the database, the vendored code, ``ase``, the SciPy
    relaxation that replaced jax's gradient, and the net
    identification, in about a second.

    Then it builds **MFU-4l** on the same net, out of two of the four
    blocks this application ships of its own, which the first build
    cannot cover: those are package data of ``xtal.mof.library`` rather than
    of the vendored package, they are four files against 3271, and
    they are the only polydentate blocks there are -- so a bundle
    that dropped them would pass every check above and still be one
    that cannot build the material the feature was written for.

    And **Ni3(HITP)2** on ``hcb``: the layer nets are the RCSR's,
    read from the gzipped ``.cgd`` in ``xtal/analysis/data``, PORMAKE
    has none, and a bundle without that file has no net to build a
    layered MOF on.
    """
    from xtal.mof import (
        Catalog,
        database_root,
        has_ase,
        library_root,
    )

    root = database_root()
    if root is None:
        raise AssertionError(
            "the PORMAKE database did not come along.  The MOF "
            "builder is in this build and has nothing to build with; "
            "see PACKAGE_DATA in packaging/bundle.py.")
    if not has_ase():
        raise AssertionError(
            "ase is missing, so the MOF builder greys out in a build "
            "that was made to carry it.  The build job installs the "
            "`ase` extra; see .github/workflows/ci.yml.")

    catalogue = Catalog.default()
    nets = catalogue.topologies()
    blocks = catalogue.building_blocks()
    report(f"MOF catalogue: {len(nets)} nets, {len(blocks)} blocks")
    if len(nets) < 2000 or len(blocks) < 800:
        raise AssertionError(
            f"the catalogue is short: {len(nets)} nets and "
            f"{len(blocks)} blocks, against 2406 and 871")

    from xtal.mof.build import BuildRequest, build

    with tempfile.TemporaryDirectory(prefix="selftest-mof-") as folder:
        outcome = build(BuildRequest.parse("pcu", "N59", "E32"),
                        folder, catalogue)
    report(f"MOF builder: pcu-N59-E32, {outcome.n_atoms} atoms, "
           f"net identified as {outcome.net_name}")
    if not outcome.net_agrees:
        raise AssertionError(
            f"built pcu and got {outcome.net_name}.  The framework is "
            "wrong, which in a bundle means the vendored PORMAKE or "
            "its database is not what the tests ran against.")

    if library_root() is None:
        raise AssertionError(
            "the four polydentate blocks did not come along.  The "
            "builder has PORMAKE's 867 and cannot build MFU-4l; see "
            "PACKAGE_DATA in packaging/bundle.py.")
    with tempfile.TemporaryDirectory(prefix="selftest-mfu4l-") as folder:
        mfu4l = build(BuildRequest.parse("pcu", "MFU4l_Kuratowski",
                                         "MFU4l_BTDD"),
                      folder, catalogue)
    report(f"MOF builder: MFU-4l, {mfu4l.n_atoms} atoms, "
           f"{mfu4l.joints} joint(s) bonded")
    if mfu4l.n_atoms != 81 or mfu4l.joints != 12:
        raise AssertionError(
            f"MFU-4l on pcu came out {mfu4l.n_atoms} atoms and "
            f"{mfu4l.joints} joints, against 81 and 12.  Twelve is "
            "the bidentate count: six at six would mean the blocks "
            "arrived with their attachments read as single atoms.")

    if not any(t.is_layer for t in nets):
        raise AssertionError(
            "the layer nets did not come along.  They are the RCSR's "
            "own, read from its gzipped .cgd, and without them the "
            "builder cannot build Ni3(HITP)2; see PACKAGE_DATA in "
            "packaging/bundle.py.")
    with tempfile.TemporaryDirectory(prefix="selftest-hitp-") as folder:
        hitp = build(BuildRequest.parse("hcb", "NiHITP_triphenylene",
                                        "NiHITP_NiN4",
                                        spacing="3.2384"),
                     folder, catalogue)
    c = hitp.structure.lattice.parameters[2]
    report(f"MOF builder: Ni3(HITP)2, {hitp.n_atoms} atoms, "
           f"c = {c:.4f} A, net identified as {hitp.net_name}")
    # To the place PORMAKE's CIF writer carries and no further: the
    # build reads its structure back from a file written ``{:.3f}``,
    # so 3.2384 asked is 3.238 got on every machine.  A 1e-4 check
    # failed all three bundles on the first run that reached them.
    if hitp.n_atoms != 75 or not hitp.net_agrees or abs(
            c - 3.2384) > 5e-4:
        raise AssertionError(
            f"Ni3(HITP)2 on hcb came out {hitp.n_atoms} atoms, "
            f"c = {c:.4f} A, net {hitp.net_name or 'unread'}, against "
            "75, 3.2384 and hcb.")


def check_powder(report) -> None:
    """The refinement workbench refines, in this build.

    rietx is collected whole (``packaging/bundle.py``): its scattering
    tables are data files found by path, its kernels are numba's, and
    numba caches them keyed on source files that a bundle carries only
    because it was told to.  Any of the three can be lost with the
    import still succeeding, so this simulates rutile's pattern -- the
    tables -- and Pawley and Rietveld fits it -- the kernels and their
    cache -- in a scratch folder, and asks whether the answers are
    rutile's: a from 4.5948 to 4.594 Å, and the oxygen from x = 0.29
    to 0.3053.  About three seconds, most of it the first compile.

    A checkout without the ``refine`` extra is not a build that
    promised it, so there it is skipped; a bundle without it fails.
    """
    from xtal import powder
    from xtalapp import extras

    if not powder.available():
        if extras.frozen():
            raise AssertionError(
                "rietx is missing, but the extras page says the "
                "refinement workbench is bundled")
        report("rietx: not installed in this checkout, skipped")
        return

    import numpy as np

    from xtal.core.lattice import Lattice
    from xtal.core.structure import Structure
    from xtal.powder import bridge
    from xtal.powder.data import PowderData, Radiation
    from xtal.powder.pawley import pawley
    from xtal.powder.rietveld import RietveldOptions, rietveld

    lattice = Lattice.from_parameters(4.594, 4.594, 2.959, 90, 90, 90)
    true = Structure.from_arrays(lattice, ["Ti", "O"],
                                 [[0, 0, 0], [0.3053, 0.3053, 0]],
                                 space_group="P4_2/mnm")
    radiation = Radiation("cu")
    two_theta = np.arange(20.0, 80.0, 0.02)
    counts = bridge.predict(true, radiation, two_theta)
    data = PowderData(two_theta, counts / counts.max() * 5000 + 100,
                      name="rutile")
    cache = os.environ.get(extras.NUMBA_CACHE_VAR) or "beside the sources"
    report(f"numba cache: {cache}")
    with tempfile.TemporaryDirectory() as folder:
        cell = pawley(data, radiation, "4.5948 4.5948 2.9572", "P42/mnm",
                      folder=Path(folder))
        if abs(cell.cell[0] - 4.594) > 1e-3:
            raise AssertionError(f"Pawley put rutile's a at "
                                 f"{cell.cell[0]:.4f} Å, not 4.594")
        report(f"Pawley: a {cell.cell[0]:.4f} Å, Rwp "
               f"{100 * cell.rwp:.2f} %")
        start = true.copy()
        start.sites[1].frac = np.array([0.29, 0.29, 0.0])
        fit = rietveld(start, data, radiation,
                       RietveldOptions(cell=False), folder=Path(folder))
        x = float(fit.structure.sites[1].frac[0])
        if abs(x - 0.3053) > 2e-3:
            raise AssertionError(f"Rietveld put rutile's oxygen at "
                                 f"x = {x:.4f}, not 0.3053")
        report(f"Rietveld: x(O) 0.29 -> {x:.4f}, Rwp "
               f"{100 * fit.rwp:.2f} %")


def check_phonons(report) -> None:
    """phonopy finds rutile's symmetry and its modes, in this build.

    Rutile under UFF, unrelaxed, in its own cell (1x1x1, a handful of
    displacements, a fraction of a second): its count is what symmetry
    buys, and its Gamma frequencies must be the ones every atom
    displaced gives -- the C or Rust kernels and spglib all have to
    be there for both.  Skipped in a checkout without the ``phonons``
    extra; a bundle without it fails.
    """
    from xtal.ff import phonons
    from xtalapp import extras

    if not phonons.installed():
        if extras.frozen():
            raise AssertionError(
                "phonopy is missing, but the extras page says phonons "
                "are bundled")
        report("phonopy: not installed in this checkout, skipped")
        return

    import numpy as np

    from xtal.core.lattice import Lattice
    from xtal.core.structure import Structure
    from xtal.ff import vibrations
    from xtal.ff.registry import ENGINES

    rutile = Structure.from_arrays(
        Lattice.from_parameters(4.594, 4.594, 2.959, 90, 90, 90),
        ["Ti", "O"], [[0, 0, 0], [0.3053, 0.3053, 0]],
        space_group="P4_2/mnm")
    found = phonons.phonopy_vibrations(
        lambda cell: ENGINES.build("uff", cell), rutile,
        supercell="1 1 1")
    every = vibrations.hessian(ENGINES.build("uff", rutile), rutile)
    worst = float(np.abs(found.frequencies - every.frequencies).max())
    report(f"phonopy: {found.evaluations} evaluations for rutile "
           f"against {every.evaluations}, Gamma within {worst:.3f} "
           f"cm-1")
    if found.evaluations >= every.evaluations or worst > 1.0:
        raise AssertionError(
            f"phonopy took {found.evaluations} evaluations and its "
            f"Gamma frequencies are {worst:.2f} cm-1 from every atom "
            f"displaced's")


def check_kpath(report) -> None:
    """A band path is read off a crystal, in this build.

    seekpath's special points are text files it opens by path, and it
    asks for spglib's installed version before anything else, so a
    build can import it and still find no path.  The core then gives
    the path of the cell's shape and says why, which is right for a
    person and is what this has to look past.
    """
    from xtal.analysis import kpath
    from xtal.core.lattice import Lattice
    from xtal.core.structure import Structure

    rutile = Structure.from_arrays(
        Lattice.from_parameters(4.594, 4.594, 2.959, 90, 90, 90),
        ["Ti", "O"], [[0, 0, 0], [0.3053, 0.3053, 0]],
        space_group="P4_2/mnm")
    path = kpath.special_path(rutile)
    if path.fallback:
        raise AssertionError(f"rutile has no path of its own: "
                             f"{' '.join(path.notes)}")
    report(f"rutile: {path.bravais}, {path.group_found}, {path.text}")


def check_carbon_builder(report) -> None:
    """The disordered-carbon builder builds, in this build.

    One dia cell, unrelaxed, about a second and a half: the net comes
    from the RCSR data, and the sheet is made by SciPy's sparse
    solvers and KD-trees, so this is the bundle's numerical stack
    exercised end to end rather than imported.  A build that comes
    back is one piece percolating in three directions with no two
    atoms on top of each other, or the check says which it was not.
    """
    from xtal.carbon import build as carbon

    built = carbon.build(carbon.Recipe(repeat=(1, 1, 1), relax="none"))
    n = len(built.structure.sites)
    report(f"dia 1x1x1: {n} atoms, {built.density:.3f} g/cm3 of "
           f"carbon, closest contact {built.closest_contact:.2f} A")
    if not n or built.pieces != 1 or built.periodicity != 3 or (
            built.closest_contact < carbon.CLOSE_CONTACT):
        raise AssertionError(
            f"the carbon came out {built.pieces} piece(s) percolating "
            f"in {built.periodicity} directions with a contact of "
            f"{built.closest_contact:.2f} A, against one piece, three "
            f"directions and {carbon.CLOSE_CONTACT} A")


def check_polymer_builder(report) -> None:
    """The polymer builder packs, in this build.

    Two polyethylene chains of five, about half a second: the monomer
    library is package data and the embedding is RDKit's, either of
    which a bundle can lose with the import still succeeding.  Skipped
    in a checkout without the ``build`` extra, as the powder check is
    without ``refine``; a bundle without it fails.
    """
    from xtal.build import installed
    from xtalapp import extras

    if not installed():
        if extras.frozen():
            raise AssertionError(
                "RDKit is missing, but the polymer builder is bundled")
        report("RDKit: not installed in this checkout, skipped")
        return

    from xtal.core import bonding
    from xtal.polymer import build, monomer, pack

    recipe = pack.Recipe(monomers=(monomer.from_library("Polyethylene"),),
                         chains=2, length=5)
    built = build.build(recipe)
    n = len(built.structure.sites)
    bonds = len(bonding.graph(built.structure).bonds)
    report(f"2 polyethylene chains of 5: {n} atoms, {bonds} bonds, "
           f"{built.density:.3f} g/cm3")
    # A chain of polyethylene is a tree: one bond fewer than its atoms.
    if n != 64 or bonds != n - recipe.chains or abs(
            built.density - recipe.density) > 0.1 * recipe.density:
        raise AssertionError(
            f"the polymer came out {n} atoms, {bonds} bonds and "
            f"{built.density:.3f} g/cm3, against 64, 62 and "
            f"{recipe.density}")


def check_launcher(executable) -> str:
    """The ``xtal`` beside the application runs, and answers.

    An AI assistant's client is configured with ``"<launcher> mcp"``,
    and in a build there is no ``pip`` to have put an ``xtal`` on
    anybody's PATH: the specs build it into the same folder as the
    window, from its own Analysis, and an Analysis can come out
    importing nothing.  So this runs it twice.  ``capabilities --json``
    imports the agent surface and every module's availability check,
    and must answer with the version; ``mcp --headless`` with stdin
    closed imports the ``mcp`` package and exits at once, and
    ``capabilities`` never touches ``mcp``.  Returns the line to
    report; a checkout's ``xtal`` is pip's, wherever pip put it, so
    there it is skipped.

    ``PYINSTALLER_RESET_ENVIRONMENT`` is PyInstaller's documented way
    for one frozen program to start another: without it the child
    reads the ``_PYI_*`` variables this process's bootloader set as
    its own.
    """
    import json
    import subprocess

    from xtal.agent.discovery import launcher_file_name

    if not getattr(sys, "frozen", False):
        return "xtal launcher: skipped: not a frozen build"
    launcher = Path(executable).with_name(launcher_file_name())
    if not launcher.is_file():
        raise AssertionError(
            f"no xtal launcher at {launcher}: the spec's second EXE did "
            "not land beside the application, and Preferences > AI "
            "assistant names a command that is not there")
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}

    finished = subprocess.run([str(launcher), "capabilities", "--json"],
                              capture_output=True, text=True,
                              timeout=60, env=env)
    if finished.returncode != 0:
        raise AssertionError(
            f"{launcher} capabilities --json exited "
            f"{finished.returncode}: {finished.stderr.strip()[-500:]}")
    try:
        version = json.loads(finished.stdout)["version"]
    except (ValueError, KeyError, TypeError) as exc:
        raise AssertionError(
            f"{launcher} capabilities --json answered no version: "
            f"{finished.stdout.strip()[:200]!r}") from exc

    served = subprocess.run([str(launcher), "mcp", "--headless"],
                            stdin=subprocess.DEVNULL,
                            capture_output=True, text=True,
                            timeout=60, env=env)
    if served.returncode != 0:
        raise AssertionError(
            f"{launcher} mcp --headless exited {served.returncode}: "
            f"{served.stderr.strip()[-500:]}")
    return (f"xtal launcher: {launcher} answers, version {version}; "
            "mcp answers")


def _frozen_linux(frozen, platform) -> bool:
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    platform = sys.platform if platform is None else platform
    return bool(frozen) and platform.startswith("linux")


def check_frozen_probe(report, frozen=None, platform=None,
                       ask=None) -> None:
    """Extras ▸ Test answers in a frozen Linux build.

    The button starts the application again with the import flag, and
    by then the window has handed its environment the user's library
    path back (:mod:`xtal.runtime`): whether the child still finds the
    bundle's libraries rests on its starting as a program of its own,
    which :func:`xtal.modules.probe.probe_for_package` asks for.  So
    the same probe is run here, for numpy, whose OpenBLAS is the
    library the loader refused once already.  ``ask`` stands in for
    :func:`xtal.modules.probe.run` in a test.  Nothing to prove off
    Linux, where no path is handed back, or in a checkout, whose
    probe is a plain interpreter.
    """
    from xtal.modules import probe

    if not _frozen_linux(frozen, platform):
        report("Test button: skipped: not a frozen Linux build")
        return
    # A minute, not the button's five seconds: the child is the whole
    # application starting, on a runner extracting it to a disk.
    asked = probe.probe_for_package(
        "numpy", frozen=True, timeout=60,
        platform=sys.platform if platform is None else platform)
    ok, sentence = (probe.run if ask is None else ask)(asked)
    if not ok:
        raise AssertionError(
            f"Extras > Test could not import numpy in this build: "
            f"{sentence}")
    report(f"Test button: {sentence}")


def _icon_draws(path: Path) -> bool:
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        from xtalapp.application import keep_siblings_non_native

        keep_siblings_non_native()
        app = QApplication([sys.argv[0]])
    return not QIcon(str(path)).pixmap(64, 64).isNull()


def check_window_icon(report, frozen=None, platform=None,
                      draws=None) -> None:
    """The window's icon draws, in a frozen Linux build.

    A Linux window has its icon from
    :func:`xtalapp.application.icon_path`, an SVG, and Qt draws an
    SVG only through its plugins: a build that lost them gives every
    window and the task bar a blank icon, and nothing says so.  macOS
    and Windows take theirs from the bundle and the ``.exe``.
    ``draws`` stands in for the drawing in a test.
    """
    from xtalapp.application import icon_path

    if not _frozen_linux(frozen, platform):
        report("window icon: skipped: not a frozen Linux build")
        return
    path = icon_path()
    if not (_icon_draws if draws is None else draws)(path):
        raise AssertionError(
            f"the window icon {path} draws nothing at 64 px: Qt's SVG "
            "plugins (iconengines/libqsvgicon.so, "
            "imageformats/libqsvg.so) are not in this build, so every "
            "window and the task bar show a blank icon")
    report(f"window icon: {path.name} draws at 64 px")


def check_window(report, shot: Path | None) -> None:
    """Build the real window, open a sample, and draw it.

    The one check that needs a display.  Everything above could run
    headless; this is the half that says the bundle's Qt plugins and
    VTK's OpenGL back end both survived being pruned.
    """
    from PySide6.QtWidgets import QApplication

    from xtalapp import samples
    from xtalapp.mainwindow import APP_NAME, MainWindow

    sample = samples.get(SAMPLE)
    if sample.path is None:
        raise AssertionError(f"{sample.file} is not in this build")

    from xtalapp.application import keep_siblings_non_native

    keep_siblings_non_native()
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("CrystalBuilder")

    window = MainWindow()
    try:
        window.show()
        _settle(app, 600)          # realise the window before VTK

        window.open_path(sample.path)
        _settle(app, 600)

        document = window.current_document()
        if document is None:
            raise AssertionError(f"{sample.file} opened no document")
        sites = len(document.structure.sites)
        report(f"opened {sample.file}: {sites} sites")
        if not sites:
            raise AssertionError(f"{sample.file} opened with no atoms")

        viewport = window.current_viewport()
        if viewport is None or not hasattr(viewport, "save_image"):
            raise AssertionError("the tab has no 3D viewport")

        if shot is not None:
            shot.parent.mkdir(parents=True, exist_ok=True)
            _settle(app, 400)
            viewport.save_image(str(shot))
            if not shot.is_file() or shot.stat().st_size == 0:
                raise AssertionError(
                    f"the viewport wrote nothing to {shot}, so VTK has "
                    "no usable OpenGL context in this build")
            report(f"viewport image: {shot} "
                   f"({shot.stat().st_size} bytes)")
    finally:
        window.close()


def import_one(package: str, out=None) -> int:
    """Import one package and print its name and version; 0 if it
    imported.

    The Test button on Preferences > Engines asks a source checkout
    with ``python -c "import rdkit"``.  A frozen build has no
    ``python`` to ask -- ``sys.executable`` is the application -- so
    it is asked through this, in a process of its own, for the same
    reason: a package whose compiled half is broken can abort whatever
    imports it, and that must not be the window somebody is using.
    """
    import importlib

    out = sys.stdout if out is None else out
    try:
        module = importlib.import_module(package)
    except Exception as exc:                        # noqa: BLE001
        print(f"{type(exc).__name__}: {exc}", file=out, flush=True)
        return 1
    print(package, getattr(module, "__version__", ""), file=out,
          flush=True)
    return 0


def run(shot: Path | None = None, out=None) -> int:
    """Every check, in order, cheapest first.  0 if all of them pass.

    Cheapest first so that a bundle missing its metadata says so in
    milliseconds rather than after building a window; and the window
    check last so that everything which could have explained a blank
    tab has already been ruled out by the time one appears.
    """
    out = sys.stdout if out is None else out

    def report(line: str) -> None:
        print(f"  {line}", file=out, flush=True)

    # Otherwise tearing down a window with unsaved edits raises the
    # quit prompt, and nothing here can answer it.
    os.environ.setdefault("XTAL_NO_CONFIRM_CLOSE", "1")
    _refuse_dialogs()

    checks = [
        ("version", check_version),
        ("one copy of the metadata", check_one_metadata),
        ("RCSR index", check_rcsr_index),
        ("fragment library", check_fragment_library),
        ("samples", check_samples),
        ("user manual", check_manual),
        ("third-party notices", check_notices),
        ("TLS for Check for Updates", check_tls),
        ("bundled extras", check_extras),
        ("module dialogs", check_module_dialogs),
        ("band path", check_kpath),
        ("MOF builder", check_mof_builder),
        ("carbon builder", check_carbon_builder),
        ("polymer builder", check_polymer_builder),
        ("xtal launcher",
         lambda r: r(check_launcher(Path(sys.executable)))),
        ("Extras > Test", check_frozen_probe),
        ("powder refinement", check_powder),
        ("phonons", check_phonons),
        ("window and 3D view", lambda r: check_window(r, shot)),
        # After the window, whose QApplication it draws with: made
        # here first, it would be made without the attribute the
        # window check sets before making one.
        ("window icon", check_window_icon),
    ]

    failures = 0
    for name, check in checks:
        print(f"{name}...", file=out, flush=True)
        try:
            check(report)
        except Exception:
            failures += 1
            traceback.print_exc(file=out)
            print(f"  FAILED: {name}", file=out, flush=True)

    if failures:
        print(f"\nselftest FAILED ({failures} of {len(checks)})",
              file=out, flush=True)
        return 1
    print("\nselftest passed", file=out, flush=True)
    return 0
