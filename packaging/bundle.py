"""
What goes in the bundle, for both platforms.

``macos.spec`` and ``windows.spec`` differ in real ways -- an
``Info.plist`` and a ``BUNDLE`` step against a version resource and a
different icon format -- but the *contents* are identical, so they are
here.  This exists so that "we forgot to collect the fragment library"
is one fix and not two.

It is not a build script.  ``pyinstaller packaging/macos.spec`` stays
the command.

**Half of this module imports PyInstaller and half of it must not.**
:func:`project_datas`, :data:`OMITTED` and :data:`EXCLUDES` are plain
data over :mod:`pathlib`, because ``tests/test_packaging.py`` runs in
the ordinary suite -- which installs ``[gui,build,test]`` and not
PyInstaller -- and asserting there that this file names every data
file the application looks for is the highest-value test in the whole
of packaging.  Everything that needs ``PyInstaller.utils.hooks`` is
behind a function the specs call and the test does not.

The layout the datas produce is not arbitrary.  Four places compute

    Path(<a module>.__file__).resolve().parent.parent / "resources" / ...

to find a file on a source checkout: :func:`xtal.analysis.rcsr.source_file`,
:func:`xtal.modules.zeopp.bundled`, :func:`xtal.ff.dftb.hsd.bundled` and
:func:`xtalapp.samples.folder`.  In a PyInstaller onedir bundle
``xtal.__file__`` is ``<bundle>/_internal/xtal/__init__.pyc``, so
``parent.parent`` is ``_internal``, which is ``sys._MEIPASS``.  **All
four keep working unchanged provided what they look for is placed at
``_internal/resources/...``**, which is what the destinations below
do.  Do not add a ``sys.frozen`` branch to any of the four and do not
flatten ``resources/`` into the package; put the tree where they
already look.
"""

from __future__ import annotations

import sys
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ICONS = HERE / "icons"

#: Subtrees of ``resources/`` that travel with the application, as
#: (relative path, why).  Both are load-bearing: File > Open Sample
#: builds its thirteen entries from :func:`xtalapp.samples.installed`, so
#: without the samples the menu greys out with a sentence about source
#: checkouts and ``--selftest`` has nothing to open; and the workspace
#: chooser, the first thing a launch shows, draws its side panel from
#: ``resources/chooser``.
#: The user manual as HTML, which the bundle job builds before it runs
#: PyInstaller (``sphinx-build -b html docs/manual build/manual/html``,
#: the manual job's own command) and which lands in ``manual/``, where
#: :mod:`xtalapp.manual` looks.  Built, not committed: 11 MB of pages
#: made from ``docs/manual`` are not worth a second copy in the tree.
#: Its equations are MathJax, fetched from a CDN when a page opens.
#: Absent, nothing is collected and ``--selftest`` fails the build.
MANUAL = ROOT / "build" / "manual" / "html"
#: What the bundle carries that is somebody else's, written by
#: ``scripts/third_party_notices.py`` in the bundle job's environment
#: just before PyInstaller, and landing at the bundle's root, where
#: :func:`xtalapp.manual.notices` looks.  Built, not committed, for the
#: manual's reason and one more: the list is the environment's.
#: Absent, nothing is collected and ``--selftest`` fails the build.
NOTICES = ROOT / "build" / "THIRD_PARTY_NOTICES.md"

RESOURCES = {
    "resources/samples":
        "File > Open Sample, and what --selftest opens.  270 KB.",
    "resources/chooser":
        "The workspace chooser's icon and framework picture, made by "
        "packaging/render_chooser_art.py.  150 KB.",
}

#: Subtrees of ``resources/`` that deliberately do **not** travel, and
#: the reason each is refused.  The test asserts these are absent, so
#: that a future "just collect resources/" edit fails a test rather
#: than quietly adding a gigabyte and a half to the download.
OMITTED = {
    "resources/topo":
        "The uncompressed .cgd, which only `python -m "
        "xtal.analysis.rcsr build` reads.  A gzipped copy of the same "
        "file ships as package data, and `xtal.analysis.rcsr.nets` "
        "prefers it, so the shipped app draws every net without this.",
    "resources/PTBP":
        "Somebody else's Slater-Koster parameters, with their own "
        "licence and citation terms.  Gitignored, so CI could not "
        "bundle them anyway.  Preferences > Engines is how a "
        "user points at their own.",
    "resources/zeo++-0.3":
        "78 MB of somebody else's source and a binary built from it, "
        "under its own licence.  Same answer: the shipped app finds "
        "Zeo++, it does not carry it.",
    "resources/test":
        "Test fixtures, including a 14 MB structure.  Nothing the "
        "application does reads them.",
}

#: Package data, mirroring ``[tool.setuptools.package-data]`` in
#: ``pyproject.toml``.  Both are non-optional by the argument recorded
#: there: a net panel that cannot name anything and a fragment picker
#: with nothing in it are broken features, not smaller ones.  The test
#: reads pyproject and asserts this list still matches it.
#:
#: A package may have more than one pattern, which is why the values
#: are lists: ``pyproject.toml`` writes the vendored PORMAKE's four in
#: one entry, and the test that compares the two files compares them
#: literally.
PACKAGE_DATA = {
    # The RCSR index, and the nets it indexes.  The second is not a
    # duplicate of the first: the index carries invariants and a key
    # and no coordinates, so it names a net and cannot draw one, and
    # drawing one is what `xtal.build.topology` does.  331 KB.
    "xtal/analysis": ["data/*.json.gz", "data/*.cgd.gz"],
    "xtal/build/data": ["*.json"],          # the fragment library
    "xtal/ff/charges": ["data/*.csv"],      # EQeq's ionisation table
    # The script Blender runs for Export as STL, by path.
    "xtal/modules": ["data/*.py"],
    "xtal/orca": ["data/*.json"],           # ORCA's basis sets, solvents
    "xtal/fullerene": ["data/*.json"],      # the isomers' spirals
    # PORMAKE's nets and building blocks, vendored with it: 3271
    # files, 2.8 MB of bytes and about 13 MB once installed, because
    # a file that small is a 4 KB block.  The builder is broken
    # without them --
    # `xtal.mof.catalog.database_root` is what looks, and
    # `xtal.modules.mof.available` greys the entry out when it finds
    # nothing -- so this is the entry that turns "the download is
    # missing the database" into a failing test rather than a bug
    # report.  The licence has to travel with the code, and the record
    # of what was changed in it is no use if it does not.
    "xtal/mof/pormake": ["database/topologies/*.cgd",
                         "database/bbs/*.xyz",
                         "LICENSE.md", "PROVENANCE.md"],
    # PORMAKE2's code, vendored beside PORMAKE's and trimmed the same
    # way: the same reasoning about its licence and its record.
    "xtal/mof/pormake2": ["LICENSE", "PROVENANCE.md",
                          "database/bbs/*.xyz", "database/aliases.json",
                          "database/data/*.csv", "database/data/README.md",
                          "database/data/oxidation_states/*.json"],
    # The nets its random sampler may draw, asked of each once.
    "xtal/mof/pormake2/random_mof_generation": ["topology_status/*"],
    # Our own four, and they are four files rather than 3271 -- but
    # they are the only polydentate blocks anybody has, so a bundle
    # without them is one that cannot build MFU-4l at all.  Named
    # separately from PORMAKE's because they are ours and travel
    # under our licence; `xtal.mof.catalog.library_root` is what
    # looks.  The layer nets are not here: they are the RCSR's,
    # read from `xtal/analysis/data` above by
    # `xtal.mof.catalog.rcsr_layers`.
    "xtal/mof/library": ["blocks/*.xyz", "rods/*.xyz",
                         "rods/linkers/*.xyz", "topologies/*.cgd"],
    # The linker series as measured: what Suggest linkers reads; and
    # the synthesis precedents, what From a synthesis votes over.
    "xtal/mof": ["data/*.json", "data/precedents.json.gz"],
    # The AI assistant skill, which Help > Set up an AI assistant
    # copies out of the bundle: without it the entry has nothing to
    # install.
    "xtal/agent/skill": ["SKILL.md", "mcp.md", "references/*.md",
                         "prompts/*.md"],
    # The window's icon, which nothing but the application gives a
    # Linux window: see `xtalapp.application.icon_path`.
    "xtalapp": ["data/app.svg"],
}

#: Imported for their side effect and not for a name, or reached only
#: at run time.  VTK's rendering back end registers factory overrides
#: when it is imported and is then never referred to again, which is
#: exactly the shape static analysis misses.
#:
#: :func:`dialog_imports` adds the other shape of the same problem and
#: is kept separate because it is *derived* rather than listed.
HIDDEN_IMPORTS = [
    "vtkmodules.vtkRenderingOpenGL2",
    "vtkmodules.vtkRenderingFreeType",
    "vtkmodules.vtkRenderingUI",
    "vtkmodules.vtkInteractionStyle",
    "vtkmodules.qt.QVTKRenderWindowInteractor",
    "vtkmodules.util.numpy_support",
    # matplotlib's Qt back end, named for the same reason the four
    # VTK entries above are: `xtalapp/dialogs/pattern.py` imports it
    # inside a function, so that the module can be imported -- and
    # `installed()` asked -- on a machine with no matplotlib.
    # `collect_all` below should find it as a submodule; this is the
    # belt to that brace, and it costs a line.
    "matplotlib.backends.backend_qtagg",
    # Help > Check for Updates imports it inside a method, and its
    # hook is what collects plugins/tls; without a backend the build
    # starts, and fails only when somebody asks it to connect.
    "PySide6.QtNetwork",
]

#: Collected whole, data files and all.  These are the extras SHELL.md
#: 3 decided to bundle: RDKit buys two entire features (build from
#: SMILES, and the sketcher, which is our own widget over it).  It is
#: reached through ``find_spec``
#: and then imported inside a function, so the *feature gate* is
#: invisible to static analysis even though the import itself is not,
#: and RDKit carries data directories that no amount of import
#: scanning would find.
#:
#: ``matplotlib`` is the fourth, and it is the newest: PXRD's overlay
#: window wants axes that pan, zoom and pick and a vector export whose
#: text is still text, which is the case `docs/PLAN.md` section 2 had
#: named in advance as the one that would reverse "no plotting
#: library".  It is collected whole rather than traced because the Qt
#: back end is chosen at run time and ``mpl-data`` -- the fonts and
#: the style sheets -- is found by path, so a traced build imports and
#: then fails to draw.
#:
#: ``ase`` was a fourth entry here and is not one any more, which is
#: PACKAGING.md 4's "build the exclude list empirically" doing its
#: job.  It went on conservatively -- the vendored PORMAKE imports it
#: statically, so most of it would be traced anyway, but ``ase.io``'s
#: format registry imports its readers through ``importlib`` at call
#: time, and the MOF builder was the one feature that could not be
#: exercised until a bundle existed.  A bundle exists now, and three
#: measurements agree that the caution bought nothing:
#:
#: * ``ase.io`` is imported by the vendored ``utils.py`` and never
#:   called.  Nothing here reads or writes through ase --
#:   ``framework.py`` formats its own CIF -- so there is no format
#:   lookup to fail.
#: * Static tracing finds 200 of ase's 1218 modules, and every one of
#:   the 65 the MOF tests actually import is among them.
#: * ase's 106 non-Python files are all ``ase.gui`` translations,
#:   ``ase.db`` templates, ``spacegroup.dat`` and the molecule
#:   collections.  With every one of them renamed away, the MOF tests
#:   still pass; ``ase.spacegroup`` is imported but never constructs a
#:   ``Spacegroup``, which is the only thing that reads the ``.dat``.
#:
#: Off the list, ``--selftest`` still builds pcu inside the bundle,
#: and the ``.app`` is 16 MB smaller.
#:
#: ``rietx`` is the powder workbench's physics (ROADMAP 11, phase 9):
#: collected whole for its ``data/`` -- the f0 and f'f'' tables every
#: calculated pattern reads by path -- and its submodules, which its
#: plans and engines import by name.  Its sources go in as files as
#: well as bytecode (:data:`MODULE_COLLECTION_MODE`).
#:
#: ``mcp`` and ``uvicorn`` are an AI assistant's connection, the
#: ``mcp`` extra, which every build carries: the window serves the
#: agent verbs over HTTP and the ``xtal`` launcher serves them over
#: stdio.
#: ``mcp`` is collected for its metadata as much as its code --
#: ``mcp.server.fastmcp`` asks ``importlib.metadata.version("mcp")``
#: as it is imported, and a traced build without the ``dist-info``
#: raises there.  ``uvicorn`` picks its loop, protocol and lifespan
#: modules from strings in its ``Config``; pyinstaller-hooks-contrib's
#: own hook already collects its submodules, and naming it here keeps
#: that from resting on a third party's hook.  The rest of the extra
#: is traced: ``sse_starlette`` and ``httpx_sse`` are imported by
#: ``mcp`` at the top of the modules that use them, and ``anyio``'s
#: back ends, imported by name, are the contrib hook for ``anyio``.
#:
#: ``phonopy`` is the ``phonons`` extra, and ``phonors`` its Rust
#: kernels (phonopy 4).  Collected whole rather than left to tracing:
#: phonopy tries its C and Rust kernels inside ``try: import`` and
#: falls back without a word (``phonopy/_lang.py``), so a bundle that
#: lost one would still run, on a slower path nobody chose.  The
#: selftest's phonon check runs phonopy end to end.
#:
#: ``seekpath`` is a core dependency and imported inside a function:
#: its special points are text files beside its code
#: (``hpkot/band_path_data``), which no import scanning finds.
COLLECT = ["rdkit", "matplotlib", "rietx",
           "mcp", "uvicorn", "phonopy", "phonors", "seekpath"]

#: Packages something in the build asks ``importlib.metadata`` about
#: as it runs, besides our own.  seekpath looks spglib's version up
#: before every path, and without the ``dist-info`` it raises.
METADATA = ["spglib"]

#: Entries of :data:`COLLECT` collected for their submodules and
#: metadata only, less the subpackages named.  ``mcp.cli`` is the SDK's
#: own command line, which we never ship, and it does not raise when
#: ``typer`` -- its ``cli`` extra, which we do not install -- is
#: missing: it prints a line and calls ``sys.exit(1)``.
#: ``collect_all`` imports every submodule in a child process to list
#: them, so that exit killed the child and both bundle jobs failed at
#: "Build".  The SDK carries no data files the application reads, so
#: the ``dist-info`` -- which ``mcp.server.fastmcp`` asks for its
#: version on import -- is the only data kept.
COLLECT_WITHOUT = {"mcp": ("mcp.cli",)}

#: PyInstaller's ``module_collection_mode``: packages whose ``.py``
#: files must exist on disk in the bundle.  numba's kernel cache is
#: keyed on the source file's path and modification time, and a
#: kernel whose module exists only inside the PYZ archive has no file
#: to key on -- ``cache=True`` then fails at the first refinement.
#: The cache itself is written where
#: :func:`xtalapp.extras.writable_numba_cache` points it, never into
#: the signed bundle.
MODULE_COLLECTION_MODE = {"rietx": "pyz+py"}

#: Bundled with nothing to collect: the import analysis finds them,
#: for the reason given for ``ase`` above.  Named so that what
#: Preferences > Engines promises a build carries can be checked
#: against the two lists together.
TRACED = ["ase"]

#: Not bundled, and each line is a decision rather than an oversight.
EXCLUDES = [
    # `pormake` is NOT excluded any more, and its absence from this
    # list is the point.  It used to be: 44 packages and ~889 MB,
    # jax and pymatgen for one dialog, which made the MOF builder the
    # single feature a packaged user could not have.  It is now
    # vendored inside `xtal.mof.pormake`, trimmed of all three, and it
    # ships -- see `xtal/mof/pormake/PROVENANCE.md`.  Excluding the
    # name here would now exclude part of `xtal` itself.
    #
    # `ase` is not excluded any more either, for the same reason:
    # the vendored PORMAKE uses `ase.Atoms`, `ase.neighborlist` and
    # `ase.io` throughout, so the 26 MB now buys the MOF builder
    # rather than nothing.  Replacing it with
    # `xtal.core.structure.Structure` is a much larger piece of work
    # and is not a packaging decision.
    #
    # The three that came with them are still excluded, because
    # nothing imports them now:
    "jax",
    "jaxlib",
    "pymatgen",
    "networkx",
    # The ML engines, and the PyTorch every one of them brings, which
    # is larger than the rest of the application put together.  They
    # were out of every build only because the build environment had
    # none installed: PyInstaller follows an import inside a function
    # as readily as one at the top, so a build made in an environment
    # with mace in it would have carried gigabytes and still said "not
    # included in this build" on Preferences > Engines.
    "mace",
    "orb_models",
    "mattersim",
    "torch",
    # `matplotlib` is NOT excluded any more, and its absence from
    # this list is the point.  It used to be, because the plots this
    # application drew were a hundred lines of QPainter each and the
    # only matplotlib in the environment arrived as a dependency of
    # rdkit's drawing code, which is not used.  PXRD changed that: an
    # overlay of a measured pattern on a calculated one wants axes
    # that pan, zoom and pick, and a vector export whose text is
    # still text -- see `xtalapp/dialogs/pattern.py`.  It is in
    # COLLECT above, because the backend and `mpl-data` are found at
    # run time and are invisible to the import analysis.
    #
    # The panels are still QPainter, and that is what makes this a
    # bounded decision rather than a slide: `xtalapp/plot.py`,
    # `xtalapp/histogram.py` and `xtalapp/curve.py` draw with nothing
    # installed, so a build that failed to collect matplotlib loses
    # one window and no answers.
    "tkinter",
    # `import vtkmodules.all` would pull in every one of the ~180
    # modules in a 592 MB package.  xtalapp/viewport imports thirteen
    # by name, which is the form a frozen build can prune; this makes
    # sure nothing quietly undoes that.
    "vtkmodules.all",
    "vtk",
    # The application uses exactly four Qt modules: QtCore, QtGui,
    # QtWidgets and QtSvgWidgets.  Everything below is the rest of a
    # very large framework.
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQml",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DExtras",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtBluetooth",
    "PySide6.QtPositioning",
    "PySide6.QtSerialPort",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtDesigner",
    "PySide6.QtUiTools",
    # Test and build machinery, which a shipped application has no
    # use for and which drags in more than it looks.
    "pytest",
    "pytest_qt",
    "setuptools",
    "pip",
    "IPython",
]


# The second program in the build: ``xtal``, the headless CLI, with a
# console, built by both specs from ``xtal/cli.py`` into the same
# folder as the window.  An AI assistant's client runs ``xtal mcp``;
# a packaged install has no ``pip`` to have put an ``xtal`` on PATH,
# so the build carries its own.  Its name is
# :data:`xtal.agent.discovery.LAUNCHER_NAME`.
def launcher_path(executable: Path) -> Path:
    """Where the ``xtal`` launcher lands: beside the application's own
    ``executable`` -- ``Contents/MacOS/xtal`` inside the ``.app``,
    ``xtal.exe`` beside ``Crystal Builder.exe`` on Windows, ``xtal``
    beside ``crystal-builder`` in the Linux folder
    (``usr/lib/crystal-builder/`` inside the AppImage).  The same rule
    as :func:`xtal.agent.discovery.launcher` in a frozen build, which
    is what the Preferences page shows -- except in an AppImage, where
    it names the ``.AppImage`` file instead
    (:func:`~xtal.agent.discovery.launcher_command`)."""
    from xtal.agent.discovery import LAUNCHER_NAME

    name = (f"{LAUNCHER_NAME}.exe" if sys.platform == "win32"
            else LAUNCHER_NAME)
    return Path(executable).with_name(name)


def dialog_imports() -> list[str]:
    """The dialogs an action can only *name*.

    ``xtalapp.dialogs.module_dialog`` turns a module's declared dialog
    name into a class with ``importlib.import_module``, because a
    module declares its parameters as data and imports no Qt.  Nothing
    static can see through that, so the first bundle to carry the MOF
    builder shipped without ``xtalapp.dialogs.mof_build`` **or**
    ``xtalapp.dialogs.build_molecule`` in it, and all three actions
    that use them died on ``ModuleNotFoundError`` at the click:

        File "xtalapp/dialogs/__init__.py", line 55, in module_dialog
        ModuleNotFoundError: No module named 'xtalapp.dialogs.mof_build'

    A source checkout imports these perfectly, so no test in the suite
    could have caught it and ``--selftest`` did not either -- it built
    a framework through ``xtal.mof.build`` and never went near the
    dialog a person actually clicks.  It checks the resolution now.

    Pure, and asked of ``xtalapp.dialogs`` rather than repeated here:
    that module holds nothing and imports no Qt, and a list copied
    into this file is a list that goes stale the next time somebody
    adds a dialog.
    """
    from xtalapp.dialogs import dialog_modules

    return dialog_modules()


def project_datas() -> list[tuple[str, str]]:
    """Every file this project owns that the bundle needs, as
    PyInstaller ``(source, destination directory)`` pairs.

    Pure: paths and globs, no PyInstaller.  This is the half
    ``tests/test_packaging.py`` checks.
    """
    datas: list[tuple[str, str]] = []

    for relative in sorted(RESOURCES):
        folder = ROOT / relative
        # Down every subdirectory, each file landing in its own: the
        # COD samples are ``resources/samples/cod``, and a flat walk
        # left them out of the bundle with nothing failing to say so.
        for path in sorted(folder.rglob("*")):
            if path.is_file() and not any(
                    part.startswith(".")
                    for part in path.relative_to(folder).parts):
                destination = path.parent.relative_to(ROOT)
                datas.append((str(path), destination.as_posix()))

    if MANUAL.is_dir():
        for path in sorted(MANUAL.rglob("*")):
            relative = path.relative_to(MANUAL)
            # Not `.doctrees` or `.buildinfo`: Sphinx's own bookkeeping
            # for the next incremental build, which no page links to.
            if path.is_file() and not any(
                    part.startswith(".") for part in relative.parts):
                destination = PurePosixPath("manual", *relative.parent.parts)
                datas.append((str(path), destination.as_posix()))

    if NOTICES.is_file():
        datas.append((str(NOTICES), "."))

    for package, patterns in sorted(PACKAGE_DATA.items()):
        folder = ROOT / package
        for pattern in patterns:
            for path in sorted(folder.glob(pattern)):
                # From the file's own parent, so a pattern that
                # reaches down a subdirectory -- as the vendored
                # database's two do -- lands where it was found.
                # `as_posix`, because a destination is a path *inside*
                # the bundle and not one on the machine building it:
                # `str()` here spells it `xtal\build\data` on
                # Windows, which is not what the entries above, or
                # PyInstaller, or the bundle's own layout use.
                destination = path.parent.relative_to(ROOT)
                datas.append((str(path), destination.as_posix()))

    return datas


def datas() -> list[tuple[str, str]]:
    """:func:`project_datas`, plus what PyInstaller has to be asked
    for.  Needs PyInstaller; called from the specs only.

    ``copy_metadata`` is the one that is invisible until it is
    missing.  ``pip`` writes ``crystal_builder-<version>.dist-info/``
    beside the code, holding the version and the entry points, and
    PyInstaller copies code and not that.  Without this,
    :func:`xtal.__init__.version` raises ``PackageNotFoundError``, its
    ``except`` catches it, and **Help > About reports 0.0.dev0 on
    every release** -- which is worse than showing nothing, because it
    looks like a real number and a bug report quoting it is useless.

    The other half of that metadata is ``xtal.plugins.load``, which
    calls ``entry_points(group=...)``.  That works again with this
    line, but honestly: a frozen app has no pip and therefore nowhere
    to install a plugin *to*.  The shipped build supports in-tree
    modules only, plus whatever a user has put in the folder
    :mod:`xtalapp.extras` prepends to ``sys.path``.
    """
    from PyInstaller.utils.hooks import copy_metadata

    collected = list(project_datas())
    for package in ("crystal-builder", *METADATA):
        collected += copy_metadata(package)
    for package in COLLECT:
        package_datas, _binaries, _hidden = _collect(package)
        collected += package_datas
    return collected


def _collect(package: str) -> tuple[list, list, list[str]]:
    """``collect_all(package)``, or for an entry of
    :data:`COLLECT_WITHOUT` its submodules less the ones refused and
    its metadata, as the same ``(datas, binaries, hiddenimports)``."""
    from PyInstaller.utils.hooks import (
        collect_all,
        collect_submodules,
        copy_metadata,
    )

    if package not in COLLECT_WITHOUT:
        return collect_all(package)
    refused = COLLECT_WITHOUT[package]
    hidden = collect_submodules(
        package, filter=lambda name: not any(
            name == prefix or name.startswith(prefix + ".")
            for prefix in refused))
    return copy_metadata(package), [], hidden


def hiddenimports() -> list[str]:
    """:data:`HIDDEN_IMPORTS`, plus :func:`dialog_imports` and the
    modules ``collect_all`` finds inside the bundled extras."""
    found = list(HIDDEN_IMPORTS) + dialog_imports()
    for package in COLLECT:
        _datas, _binaries, hidden = _collect(package)
        found += hidden
    return found


def binaries() -> list[tuple[str, str]]:
    """Shared libraries the extras carry.

    No third-party *programs*: Zeo++'s ``network`` and DFTB+ are never
    bundled.  They carry their own licences and citation obligations,
    they are gitignored so CI could not bundle them anyway, and
    ``Program.locate`` plus the preference, the environment variable
    and PATH already give three ways to point at a local copy, with a
    greyed-out module entry naming which.  The shipped app finds
    these; it does not carry them.
    """
    found: list[tuple[str, str]] = []
    for package in COLLECT:
        _datas, package_binaries, _hidden = _collect(package)
        found += package_binaries
    return found


def version() -> str:
    """The number the build carries, from the installed metadata and
    therefore from the git tag ``setuptools-scm`` read.

    With no tag anywhere in the repository this is a ``0.1.devN``
    string rather than a release number, which is correct and is
    visible: a build made off an untagged tree should not claim to be
    one that was tagged.
    """
    from importlib.metadata import version as installed

    return installed("crystal-builder")


def windows_version() -> tuple[int, int, int, int]:
    """The version as Windows' four-part integer tuple.

    A version resource cannot hold ``0.1.dev70+gaebc1f5cf``, so the
    dev and local parts are dropped and the fourth field is zero.  The
    string fields in the resource keep the full version, so the
    properties dialog still shows what was actually built.
    """
    head = version().split("+")[0]
    parts: list[int] = []
    for piece in head.split(".")[:3]:
        digits = "".join(c for c in piece if c.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2], 0)
