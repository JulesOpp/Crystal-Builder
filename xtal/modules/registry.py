"""
xtal.modules.registry
=====================
What can be run, as data rather than as menu items.

The menu bar had ``Calculate``, holding a single point, an
optimisation and a panel toggle -- three entries that were all UFF, in
a menu whose name promised everything that computes.  Every engine
after it (DFTB+, Zeo++, PXRD) would have gone into the same flat list,
and each would have arrived as a new menu item, a new dialog and a new
worker written by hand.

So a module is a registry entry::

    MODULES.register(Module(
        name="zeopp", label="Zeo++",
        actions=(Action(name="pore-diameter", label="Pore diameter...",
                        params=(Param("radii", "Radii file",
                                      kind="path"),),
                        run=zeo.pore_diameter),),
        check=lambda: NETWORK.availability()))

and the menu, the dock, the parameter form, the worker thread, the run
folder and the cancel button are all built from that.  Adding an engine
touches no existing file, which is the whole point of Phase D.

Four decisions hold this up.

**A module declares, it does not draw.**  Nothing here imports Qt, and
:class:`Param` describes a value rather than a widget -- so the same
declaration renders into a Qt form, prints as ``--help``, and is
checked by a headless test.  What a ``float`` looks like on screen is
the shell's business.

**The declaration is deliberately small.**  Three modules is not
enough to know what the fourth needs: there is no layout, no
conditional enabling, no validation language and no result schema
beyond "a message, and optionally a structure".  Each of those is
cheap to add against a real module that wants it and expensive to
remove once something depends on the shape.

**An action is what appears in the tree**, not a module.  ``Forcefield``
is one module with three entries because those three entries are what
a user picks between; a module with one action shows one leaf.

**A module runs something and leaves artefacts behind.**  That is the
line between this registry and the ``Symmetry``, ``Cell`` and
``Structure`` menus, which edit the structure in place and stay where
they are.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from xtal.params import (
    KINDS,
    Availability,
    Param,
    ParamError,
    Registry,
    coerce,
    defaults,
)

#: Parameters and availability are declared in :mod:`xtal.params`,
#: which is in neither package: DFTB+ is an *engine* rather than a
#: module and needs the same declarations, and two of everything --
#: two kinds of ``Param``, two form builders, two coercion rules --
#: was the alternative.  They are re-exported here because this is
#: where every module author looks for them.
#:
#: ``ModuleError`` is :class:`xtal.params.ParamError` under its old
#: name, so code that has always caught one goes on catching both.
ModuleError = ParamError


@dataclass(frozen=True)
class Action:
    """One entry under a module: the thing a user actually picks.

    ``run`` is a callable taking a :class:`~xtal.modules.job.Job` and
    returning a :class:`~xtal.modules.job.JobResult`.  It runs on a
    worker thread, knows nothing about the window, and is the same
    callable the CLI invokes -- which is what keeps a module testable
    without a display.

    ``shell`` is the exception, and it exists for exactly one reason:
    the Force Field panel predates this registry and does things a
    generic runner cannot (a live plot, a preview that moves the
    atoms, one undoable command at the end).  An action with a
    ``shell`` name is performed by the window's action of that name,
    so those three entries moved into the Modules menu unchanged
    rather than being rewritten to fit.  A new module has no business
    using it.
    """

    name: str                       # "single-point", unique per module
    label: str                      # "Single point energy"
    tip: str = ""
    shortcut: Any = None            # a key, or a list of equivalents
    params: tuple[Param, ...] = ()
    run: Callable | None = None     # (Job) -> JobResult
    shell: str = ""                 # the window performs it instead
    #: A dialog the shell opens *instead of* the generated form,
    #: named rather than imported so that nothing here needs Qt.  It
    #: hands back the same ``values`` dict the form would, so ``run``
    #: stays headless and the CLI is unaffected.
    #:
    #: It is not a second ``shell``.  ``shell`` gives the whole action
    #: away and with it the run folder, the worker thread and Stop;
    #: this substitutes the *collection of the parameters* and nothing
    #: else.  That is the difference PORMAKE needed: a topology
    #: decides how many node slots there are and what coordination
    #: number each demands, so the parameters are neither flat nor
    #: static and :class:`Param` is deliberately both.
    dialog: str = ""
    #: Whether the run folder is opened before ``run`` is called.  A
    #: module that only reads (a validity check, a table) has nothing
    #: to leave behind and should not litter the workspace with empty
    #: folders.
    writes_run_folder: bool = True
    #: The middle word of the run folder's name, when it is not the
    #: action's own.
    kind: str = ""
    #: Whether it needs a structure open.  Everything does today; a
    #: module that fetches or builds one would not.
    needs_structure: bool = True
    #: Whether the dummy atoms are handed over with the structure.  No,
    #: for everything that reasons chemically -- see
    #: :func:`xtal.modules.job.without_dummies`.  Yes for an action
    #: that only *reads the bonding* and drops the markers itself:
    #: taking marker sites out renumbers the stored bonds and
    #: invalidates the perceived graph, so what it read would be the
    #: bonding perceived afresh rather than the document's.  Export as
    #: STL is the one, and :func:`xtal.core.cellcut.cut_cell` is where
    #: the markers are left out.
    keeps_markers: bool = False
    #: Whether *this entry* can run, over and above its module --
    #: for an entry that needs an extra the rest of the module does
    #: not.  A band structure needs ASE to know where the special
    #: points are; DFTB+'s single point does not, and greying the
    #: whole module for it would hide what works.  ``find_spec``, not
    #: an import: it is asked every time the menu is refreshed.
    check: Callable[[], Availability] | None = None
    #: Whether it appears in the Modules menu and panel.  No, for a
    #: step of a window that runs it -- the refinement workbench's
    #: peak fit, indexing and Pawley are entries so that ``xtal run``
    #: and the run folder, log and worker come with them, but a form
    #: in a menu is the wrong way in to a step whose input is the one
    #: before it.  ``xtal modules`` and Help still list it.
    listed: bool = True
    #: The papers and programs behind the entry, as
    #: :class:`xtal.references.Reference` -- what its dialog links,
    #: for an entry that hands its work to somebody else's program.
    references: tuple = ()
    #: Rewrites values given under a parameter's old name into its
    #: new one, ``(dict) -> dict``, before anything reads them: a
    #: remembered form, an old log line and an old command line name
    #: what the entry took when they were written, and ``coerce``
    #: would drop the old name in silence.
    upgrade: Callable[[dict], dict] | None = None

    def availability(self) -> Availability:
        if self.check is None:
            return Availability(True)
        try:
            return self.check()
        except Exception as exc:                    # noqa: BLE001
            return Availability(False, str(exc))

    def __post_init__(self):
        if self.run is None and not self.shell:
            raise ModuleError(
                f"{self.name}: an action needs either a run callable "
                f"or the name of a shell action to defer to")

    @property
    def run_kind(self) -> str:
        return self.kind or self.name

    def defaults(self) -> dict:
        return defaults(self.params)

    def upgraded(self, values: dict | None) -> dict:
        values = dict(values or {})
        return self.upgrade(values) if self.upgrade else values

    def coerce(self, values: dict | None) -> dict:
        return coerce(self.params, self.upgraded(values))


@dataclass(frozen=True)
class Module:
    """One thing that can be run, and everything about it."""

    name: str                       # "forcefield"
    label: str                      # "Forcefield"
    description: str = ""
    actions: tuple[Action, ...] = ()
    #: What to check before offering it -- typically that a binary is
    #: installed.  Called every time the tree is rebuilt, so it has to
    #: be cheap; ``shutil.which`` is the intended cost.
    check: Callable[[], Availability] | None = None
    #: Where it sits in the tree.  Each group has its decade -- energy
    #: 10s, builders 20s, characterisation 30s, export 80s -- because
    #: orders chosen one module at a time had put Energy scan among
    #: the builders and PXRD between two of them.
    order: int = 100
    #: What kind of thing it is.  The menu draws a separator where the
    #: group changes, so a plugin joins a group, or starts its own,
    #: without the menu knowing its name.  A separator and not a
    #: submenu: every module already is one, and a third level would
    #: put every entry a click further away for nothing.
    group: str = ""
    #: The title of a submenu this module shares with others of the
    #: same title -- "Carbon builder" holds the fullerene, nanotube,
    #: graphene and disordered-carbon builders, one entry each.  It
    #: moves only how the menu and the Modules panel show the entries:
    #: the module keeps its name, so ``xtal run nanotube.build`` and a
    #: saved shortcut still find it.  It is not a third level either:
    #: the shared submenu stands where the module's own would have.
    menu: str = ""
    provides: frozenset = field(default_factory=frozenset)

    def availability(self) -> Availability:
        if self.check is None:
            return Availability(True)
        try:
            return self.check()
        except Exception as exc:                    # noqa: BLE001
            # A broken check must not take the menu with it: the
            # module is simply unavailable, and says why.
            return Availability(False, str(exc))

    @property
    def listed(self) -> bool:
        """Whether it has anything to show in the Modules menu and
        panel.  Blender has not: both its entries are exports, and
        File is where they are, so a Blender submenu would hold two
        doors to rooms File already opens."""
        return any(action.listed for action in self.actions)

    def blocked(self) -> Availability:
        """What is greyed under this module, and why: the module's own
        reason, or else the first entry's that cannot run, or a yes.

        Porosity is the case that needs the second: its Zeo++ entries
        want the binary and its grid entries want nothing, so the check
        lives on the entries and the module itself always runs.  The
        reason row in the panel still has to say what is missing.
        """
        available = self.availability()
        if not available:
            return available
        for action in self.actions:
            if not action.listed:
                continue                # its window says, not the tree
            entry = action.availability()
            if not entry:
                return entry
        return Availability(True)

    def action(self, name: str) -> Action:
        for action in self.actions:
            if action.name == name:
                return action
        raise ModuleError(
            f"{self.name} has no action {name!r}; have "
            f"{', '.join(a.name for a in self.actions) or 'none'}")

    def __contains__(self, name: str) -> bool:
        return any(a.name == name for a in self.actions)

    def __iter__(self):
        return iter(self.actions)


class ModuleRegistry(Registry):
    """Name -> :class:`Module`, in the order the tree shows them."""

    noun = "module"
    error = ModuleError
    sorted = True

    def find(self, path: str) -> tuple[Module, Action]:
        """``"forcefield.optimise"`` -> the module and the action.

        One string names an action everywhere: in the CLI, in a saved
        session, in a keyboard shortcut and in a test.
        """
        module_name, _, action_name = str(path).partition(".")
        module = self.get(module_name)
        if not action_name:
            raise ModuleError(
                f"{path!r} names a module but not one of its actions "
                f"({', '.join(a.name for a in module.actions)})")
        return module, module.action(action_name)

    def paths(self) -> list[str]:
        """Every ``module.action`` there is, for a help message."""
        return [f"{m.name}.{a.name}" for m in self for a in m.actions]


MODULES = ModuleRegistry()


__all__ = ["MODULES", "Action", "Availability", "KINDS", "Module",
           "ModuleError", "ModuleRegistry", "Param", "ParamError",
           "coerce", "defaults"]
