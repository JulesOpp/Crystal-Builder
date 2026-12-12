"""
xtal.mof.rotation
=================
Every linker's turn about its own axis, chosen by energy.

The third orientation, beside *consistent* and *as found*, and the one
PORMAKE2 was vendored for (Lee et al., Chem. Mater. 2026): the edges of
a net fall into orbits under its symmetry, one angle is sampled for
each orbit and carried to the rest of it, and every combination is
built and ranked.  The search, the mapping and the ranking are
PORMAKE2's own ``spacegroup_orbit`` (``pormake2/builder.py``), run
through a subclass.  What is here is what it is *given*, because as
released it does not produce a symmetric framework:

**Where an angle is measured from.**  PORMAKE2 turns a linker by its
angle from wherever the fit put it, and the fit of two opposite
directions leaves that turn undetermined (:mod:`xtal.mof.orient`), so
each edge had a zero of its own.  Every one of ZIF-8's twelve 30
degree candidates was P1, with rings 0.3 to 0.9 A from one another.
Here an angle is measured in the frame ``map_angle`` maps between.

**Which operations carry it.**  Those that also map the *placed nodes*
onto one another: on MOF-5 the net alone maps a linker onto its
neighbour by a translation that the alternating clusters do not have,
and no angle then matches both of its carboxylates.

**And which of several.**  Where two operations take one linker to
another and leave it at two different angles, PORMAKE2 takes the first
it finds, and different linkers took different ones.  Keeping the half
of the group in which the choice does not arise makes every candidate
symmetric; there may be more than one such half, and each is searched.
ZIF-8 comes out in I-43m, which is the crystal's.

The nodes are placed first, the way *consistent* places them, and are
not moved here.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np

from xtal.ff.api import CalculatorError, CalculatorStopped
from xtal.mof.build import OVERLAP, SizeRefused, _say

#: The angle step a build uses when none is given, in degrees.
#: PORMAKE2's own is 30, which never lands on the 45 a linker of a
#: cubic net needs: MOF-5's best is then 70 kcal/mol a cell above the
#: crystal's and R-3.  15 has both 30 and 45 in it.
DEFAULT_STEP = 15.0

#: How far, in Angstrom, an operation may leave a placed node's atom
#: from another of its element and still count as a symmetry of the
#: nodes.  A shape-held tetrahedron on a net of 90 and 120 degrees is
#: not quite the slot's shape.
NODE_TOL = 0.3

#: Two arrangements within this many kcal/mol *an atom* are one
#: arrangement said twice -- the same crystal turned over -- so the
#: gap to the next is measured past them.
TIE = 1e-3

#: Nearer the axis than this, in Angstrom, an atom does not say which
#: way round a linker is.
_ON_AXIS = 0.1


@dataclass(frozen=True)
class Engine:
    """Which engine to rank with: its registry name and its options,
    as the Force Field panel has them."""

    name: str = "uff"
    options: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Turn:
    """What one orbit of edges came out at."""

    linker: str
    edges: int
    #: Degrees about the axis, from the net's own frame at the first
    #: edge of the orbit.
    angle: float


@dataclass(frozen=True)
class Choice:
    """What the search did, for the report."""

    #: The engine's label, or empty when the linkers' clearance ranked.
    engine: str
    #: Why no engine ranked, where none did.
    why: str
    step: float
    candidates: int
    turns: tuple[Turn, ...]
    #: Of the chosen arrangement, kcal/mol a cell; ``None`` by
    #: clearance.
    energy: float | None = None
    #: To the next arrangement that is not the same one again, in
    #: kcal/mol a cell, or in Angstrom of clearance.  ``None`` where
    #: there is no other.
    gap: float | None = None
    #: How many candidates were not given an energy, because atoms
    #: that are not bonded overlap in them or the engine refused them.
    overlapping: int = 0
    #: Whether the net's operations really do relate the linkers of
    #: each orbit as built.  Where several operations take one linker
    #: to another and disagree about its angle, and no half of the
    #: group settles it, they need not: ZIF-8's blocks on ``dia``.
    symmetric: bool = True

    @property
    def ranked_by(self) -> str:
        return self.engine or "the clearance between linkers"

    def sentence(self) -> str:
        said = (f"linkers turned by symmetry: {self.candidates} "
                f"candidate(s) at {self.step:g} deg, ranked by "
                f"{self.ranked_by}")
        if self.why:
            said += f" because {self.why}"
        if self.energy is not None:
            said += f"; {self.energy:.1f} kcal/mol a cell"
        if self.gap is not None:
            unit = "kcal/mol" if self.energy is not None else "A"
            said += f", the next {self.gap:.2f} {unit} behind"
        if not self.symmetric:
            said += ("; the net's symmetry does not settle these "
                     "linkers, so the framework is not symmetric and "
                     "another orientation may be lower")
        return said


def _first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0].rstrip(
        ".")


# ======================================================================
#  THE OPERATIONS
# ======================================================================

def operations(manager, framework) -> list[tuple]:
    """``[(rotations, translations), ...]``: each set of the net's
    operations worth searching with -- see the module's docstring.

    ``manager`` is PORMAKE2's ``EdgeSymmetryManager`` and
    ``framework`` the build whose nodes are to be kept.
    """
    net = (np.asarray(manager._rotations, dtype=int),
           np.asarray(manager._translations, dtype=float))
    orbits = len(_orbits(manager, net))
    keep = _kept(framework, net, framework.info["topology"].node_indices)
    nodes = (net[0][keep], net[1][keep])
    if not keep.any() or len(_orbits(manager, nodes)) != orbits:
        # Nodes that keep too little of the net to relate its edges:
        # a block cut from a crystal of another shape.  The net's own
        # operations still couple the angles, and the energy still
        # ranks whatever that gives.
        nodes = net
    if _settles(manager, nodes):
        return [nodes]
    halves = [half for half in _halves(nodes)
              if len(_orbits(manager, half)) == orbits
              and _settles(manager, half)]
    return halves or [nodes]


def _use(manager, operations) -> None:
    """Make ``operations`` the ones this manager maps with."""
    manager._rotations, manager._translations = operations
    manager._op_cache.clear()
    manager._angle_relation_cache.clear()


def _orbits(manager, operations) -> list:
    _use(manager, operations)
    return manager._compute_edge_orbits()


def _kept(framework, operations, slots) -> np.ndarray:
    """Which operations map the atoms placed on ``slots`` onto one
    another."""
    from scipy.spatial import cKDTree

    topology = framework.info["topology"]
    cell = np.asarray(topology.atoms.cell, dtype=float)
    placed = [framework.info["located_bbs"][int(i)].atoms
              for i in slots]
    numbers = np.concatenate([a.numbers for a in placed])
    frac = np.concatenate([a.positions for a in placed]) \
        @ np.linalg.inv(cell)
    real = np.concatenate([np.array(a.get_chemical_symbols()) != "X"
                           for a in placed])
    numbers, frac = numbers[real], frac[real] % 1.0
    kinds = []
    for number in np.unique(numbers):
        mine = frac[numbers == number]
        # One cell of margin is a whole copy of the cell in every
        # direction; what can match is within NODE_TOL of a face.
        reach = NODE_TOL / np.abs(np.linalg.det(cell)) * np.array([
            np.linalg.norm(np.cross(cell[(k + 1) % 3], cell[(k + 2) % 3]))
            for k in range(3)])
        shifts = np.stack(np.meshgrid(*[(-1, 0, 1)] * 3,
                                      indexing="ij"), -1).reshape(-1, 3)
        every = (mine[None] + shifts[:, None]).reshape(-1, 3)
        near = np.all((every > -reach) & (every < 1 + reach), axis=1)
        kinds.append((mine, cKDTree(every[near] @ cell)))
    keep = []
    for rotation, translation in zip(*operations, strict=True):
        keep.append(all(
            np.all(tree.query(
                ((mine @ rotation.T + translation) % 1.0) @ cell,
                distance_upper_bound=NODE_TOL)[0] < NODE_TOL)
            for mine, tree in kinds))
    return np.array(keep, dtype=bool)


def _settles(manager, operations) -> bool:
    """Whether an angle at one edge of an orbit says the angle at every
    other, whichever operation is asked: whether nothing that puts an
    edge back on itself turns what lies across it."""
    for group in _orbits(manager, operations):
        edge = int(manager.topology.edge_indices[group[0]])
        start, end = manager._edge_endpoint_fracs(edge)
        _axis, u, v = manager._frame_from_endpoints(
            *manager._edge_endpoint_carts(edge))
        for rotation, translation in zip(*operations, strict=True):
            there = [manager._map_frac_unwrapped(
                rotation, translation, p) for p in (start, end)]
            if not (manager._pair_close_same_lattice_shift(
                        *there, start, end)
                    or manager._pair_close_same_lattice_shift(
                        *there, end, start)):
                continue
            turn = manager._frac_rotation_to_cart_row_matrix(rotation)
            if not (np.allclose(u @ turn, u, atol=1e-3)
                    and np.allclose(v @ turn, v, atol=1e-3)):
                return False
    return True


def _halves(operations) -> list[tuple]:
    """Every subgroup of index two, as operations.

    Each is the kernel of a homomorphism onto +-1, and every such
    homomorphism is +1 on every square.  So the group over the
    subgroup its squares generate is a vector space over GF(2), and
    the halves are its non-zero linear functionals.
    """
    rotations, translations = operations
    n = len(rotations)

    def key(rotation, translation):
        return (rotation.tobytes(),
                tuple(np.rint(translation * 1000).astype(int) % 1000))

    index = {key(r, t): i for i, (r, t) in enumerate(
        zip(rotations, translations, strict=True))}

    def times(i, j):
        return index[key(rotations[i] @ rotations[j],
                         rotations[i] @ translations[j]
                         + translations[i])]

    try:
        identity = index[key(np.eye(3, dtype=rotations.dtype),
                             np.zeros(3))]
        squares, generators = {identity}, []
        for i in range(n):
            square = times(i, i)
            if square in squares:
                continue
            generators.append(square)
            fresh = list(squares)
            while fresh:
                fresh = [p for p in {times(a, g) for a in fresh
                                     for g in generators}
                         if p not in squares]
                squares.update(fresh)
        coordinates = np.full(n, -1)
        coordinates[list(squares)] = 0
        bit = 1
        while (coordinates < 0).any():
            outside = int(np.argmax(coordinates < 0))
            for i in np.flatnonzero(coordinates >= 0):
                coordinates[times(outside, int(i))] = \
                    coordinates[i] | bit
            bit <<= 1
    except KeyError:
        # Not a closed set: a tolerance let in an operation whose
        # products it left out.  There is then nothing to halve.
        return []
    out = []
    for functional in range(1, bit):
        mine = np.array([(int(c) & functional).bit_count() % 2 == 0
                         for c in coordinates])
        out.append((rotations[mine], translations[mine]))
    return out


# ======================================================================
#  THE SEARCH
# ======================================================================

def by_energy(framework, topology, engine: Engine, step: float,
              structure_of, log=None, cancel=None):
    """``framework`` with its linkers turned to the lowest energy.

    ``framework`` is a PORMAKE2 build whose nodes are settled,
    ``topology`` the net it was built on (before its cell was scaled),
    and ``structure_of(framework)`` the
    :class:`~xtal.core.structure.Structure` of one, bonds stated.
    What was chosen is left in ``info["rotation"]``, and there is
    nothing there for a framework with no linker to turn.
    """
    from xtal.mof import orient

    blocks = list(framework.info["drawn_bbs"])
    orient.substitute_mirrored(blocks, framework)
    permutations = framework.info["permutations"]
    keep = {int(slot): permutations[int(slot)]
            for slot in topology.node_indices}

    builder = _searcher()(topology, blocks, structure_of, log, cancel)
    if not builder.turned:
        _say(log, "no linker here has an atom off its own axis, so "
                  "there is no turn to choose; keeping the fit")
        return framework
    manager = builder.manager()
    every = operations(manager, framework)
    orbits = len(builder.orbits(manager, every[0]))
    turn = 180.0 if builder.two_fold() else 360.0
    n_atoms = len(framework.atoms)
    cap = check(step, turn, orbits, len(every), n_atoms, log)
    values = _count(step, turn)
    builder.total = len(every) * values ** orbits
    _say(log, f"{orbits} orbit(s) of linkers, {values} angle(s) each"
              + (f", {len(every)} ways to carry them"
                 if len(every) > 1 else "")
              + f": {builder.total} candidate(s) of {n_atoms} atoms")

    label, why = builder.use(engine)
    results = builder.search(every, turn, step, cap, keep)
    if label and not any(math.isfinite(record.energy)
                         for result, _ops in results
                         for record in result.candidates):
        why = builder.refused or ("atoms overlap in every candidate")
        label, builder.engine = "", None
        _say(log, f"no candidate has an energy ({why}); ranking by the "
                  f"clearance between linkers")
        results = builder.search(every, turn, step, cap, keep)
    key = "energy" if label else "score"
    best, used = min(results, key=lambda pair: getattr(
        pair[0].best, key))
    records = [record for result, _ops in results
               for record in result.candidates]
    turned = best.framework
    turned.info["drawn_bbs"] = framework.info["drawn_bbs"]
    if "joint_twist" in framework.info:
        turned.info["joint_twist"] = framework.info["joint_twist"]
    linkers = _kept(turned, every[0], sorted(builder.turned))
    related = tuple(part[linkers] for part in every[0])
    symmetric = bool(linkers.any()) and \
        len(builder.orbits(manager, related)) == orbits
    turned.info["rotation"] = Choice(
        symmetric=symmetric,
        engine=label, why=why, step=step, candidates=len(records),
        turns=tuple(
            Turn(blocks[group[0]].name, len(group),
                 float(best.best.angles[group[0]]) % turn)
            for group in builder.orbits(manager, used)),
        **_margin(best.best, records, label, n_atoms))
    _say(log, turned.info["rotation"].sentence())
    return turned


def _margin(best, records, label: str, n_atoms: int) -> dict:
    """The chosen energy, and how far behind the next one is."""
    from xtal.ff.ase_engine import KCAL_PER_EV

    if not label:
        # PORMAKE2's score: a clash is a million, less the gap.
        behind = [r.score - best.score for r in records]
        behind = [d for d in behind if 1e-3 < d < 1e5]
        return {"gap": min(behind, default=None)}
    energies = np.array([r.energy for r in records]) * KCAL_PER_EV
    energy = float(best.energy * KCAL_PER_EV)
    behind = energies[np.isfinite(energies)] - energy
    behind = behind[behind > TIE * n_atoms]
    return {"energy": energy,
            "gap": float(behind.min()) if len(behind) else None,
            "overlapping": int(np.sum(~np.isfinite(energies)))}


def _count(step: float, turn: float) -> int:
    return len(np.arange(0.0, turn, step))


def check(step, turn, orbits, ways, n_atoms, log=None) -> int:
    """Size the search before its first energy, and refuse one that is
    too big by naming the step that fits.  Returns the cap to hand
    PORMAKE2, whose own refusal is underneath."""
    from xtal.core import limits

    verdict = limits.check_rotation(
        lambda s: ways * _count(s, turn) ** orbits, step, n_atoms)
    if verdict.refused:
        raise SizeRefused(verdict.sentence)
    if verdict.warned:
        _say(log, verdict.sentence)
    return max(limits.ROTATION_CANDIDATES,
               _count(step, turn) ** orbits)


def _searcher():
    """PORMAKE2's ``Builder``, given what the docstring above says.

    Made here because the class it extends is imported at the point of
    use, as everything of PORMAKE2's is.
    """
    from xtal.mof.build import import_pormake2

    import_pormake2()
    from xtal.mof.pormake2.builder import Builder
    from xtal.mof.pormake2.symmetry import EdgeSymmetryManager

    class Searcher(Builder):
        def __init__(self, topology, blocks, structure_of, log, cancel):
            # ``symmetry`` and not PORMAKE2's default: that groups
            # edges by the line of the net file they came from, and on
            # a net repeated along one axis most of such a group is
            # related by no operation at all.
            super().__init__(group_mode="symmetry")
            self.topology, self.blocks = topology, blocks
            self.structure_of = structure_of
            self.log, self.cancel = log, cancel
            self.total = self.done = 0
            self.engine = None
            self.calculator = None
            self.refused = ""
            self.using = None
            self.zero: dict[int, tuple[float, float]] = {}
            #: ``{edge: the atom that says which way round it is}``,
            #: for every linker that has one.
            self.turned = {}
            for edge in self._active_edges(topology, blocks):
                atom = _off_axis(blocks[edge])
                if atom is not None:
                    self.turned[edge] = atom

        # -- the symmetry ----------------------------------------------

        def manager(self):
            return EdgeSymmetryManager(
                self.topology, symprec=self.symprec,
                group_mode=self.group_mode)

        def orbits(self, manager, operations) -> list[list[int]]:
            """The orbits of the linkers that can be turned, one block
            to an orbit."""
            out = []
            for group in _orbits(manager, operations):
                by_block: dict[str, list[int]] = {}
                for local in group:
                    edge = int(self.topology.edge_indices[local])
                    if edge in self.turned:
                        by_block.setdefault(self.blocks[edge].name,
                                            []).append(edge)
                out += by_block.values()
            return out

        def _edge_symmetry(self, topology):
            manager = self.manager()
            orbits = self.orbits(manager, self.using)
            manager.orbit_members = lambda: orbits
            return manager

        def two_fold(self) -> bool:
            return all(_two_fold(self.blocks[edge])
                       for edge in self.turned)

        # -- the search ------------------------------------------------

        def use(self, engine) -> tuple[str, str]:
            """Rank with ``engine``: ``(its label, "")``, or ``("",
            why not)``."""
            from xtal.ff.registry import ENGINES

            try:
                entry = ENGINES.get(engine.name)
                options = entry.coerce(engine.options)
                ready = entry.availability(**options)
            except (KeyError, ValueError) as exc:
                return "", str(exc)
            if not ready.ok:
                return "", (ready.reason
                            or f"{entry.label} is not available")
            self.engine = (engine.name, options)
            return said(engine.name, options), ""

        def search(self, every, turn, step, cap, permutations):
            """PORMAKE2's search, once per set of operations."""
            from xtal.mof.pormake2.log import logger

            manager = self.manager()
            self.done = 0
            results = []
            # Its builder logs a dozen lines a candidate.
            silent, logger.disabled = logger.disabled, True
            try:
                fitted = super()._build_with_angles(
                    self.topology, self.blocks, {},
                    permutations=permutations)
                self.zero = {
                    edge: _azimuth(manager, fitted, edge, atom)
                    for edge, atom in self.turned.items()}
                for operations in every:
                    self.using = operations
                    results.append((self.build(
                        self.topology, self.blocks,
                        rotation_mode="spacegroup_orbit",
                        calculator=self.engine,
                        orbit_angle_range=(0.0, turn),
                        orbit_angle_step=step, max_candidates=cap,
                        return_result=True, verbose=False,
                        permutations=permutations), operations))
            finally:
                logger.disabled = silent
            return results

        def _build_with_angles(self, topology, bbs, angles, **kwargs):
            """Each angle from the symmetry's zero, and not from where
            the fit left the linker."""
            return super()._build_with_angles(topology, bbs, {
                edge: self.zero[edge][1] * (angle - self.zero[edge][0])
                for edge, angle in angles.items()}, **kwargs)

        def _next(self) -> None:
            if self.cancel is not None:
                self.cancel.check()
            self.done += 1
            _say(self.log, f"candidate {self.done} of {self.total}")

        def _energy(self, framework, calculator):
            if calculator is None:
                return None
            self._next()
            if _overlap(framework):
                # Not an energy anybody should rank by: UFF leaves a
                # pair on one spot out of its sum, and a potential
                # fitted to crystals has seen nothing like it.
                return math.inf
            try:
                if self.calculator is None:
                    from xtal.ff import as_ase

                    name, options = calculator
                    self.calculator = as_ase.calculator(
                        name, self.structure_of(framework), options,
                        cancel=self.cancel)
                energy = super()._energy(framework, self.calculator)
            except CalculatorStopped:
                if self.cancel is not None:
                    self.cancel.check()
                raise
            except CalculatorError as exc:
                if not self.refused:
                    # An engine's message runs to paragraphs, for the
                    # panel that shows it alone.  The log has all of
                    # it; a table row has room for what went wrong.
                    _say(self.log, str(exc))
                    self.refused = _first_sentence(str(exc))
                return math.inf
            return energy if math.isfinite(energy) else math.inf

        def _edge_steric_clearance(self, framework, topology):
            self._next()
            return super()._edge_steric_clearance(framework, topology)

    return Searcher


def said(name: str, options: dict) -> str:
    """An engine and the one setting worth naming beside it."""
    from xtal.ff.registry import ENGINES

    label = ENGINES.get(name).label
    for key in ("parameter_set", "model", "method"):
        if options.get(key):
            return f"{label} ({options[key]})"
    return label


# ======================================================================
#  ONE LINKER
# ======================================================================

def _across(block) -> tuple:
    """``(axis, every atom's offset across it)`` from the middle of a
    block's two connection points."""
    start, end = np.asarray(block.connection_points, dtype=float)
    axis = (end - start) / np.linalg.norm(end - start)
    offset = block.atoms.positions - (start + end) / 2
    return axis, offset - np.outer(offset @ axis, axis)


def _off_axis(block) -> int | None:
    """The atom farthest from a linker's axis, or ``None`` when they
    all lie on it."""
    _axis, across = _across(block)
    far = np.linalg.norm(across, axis=1)
    return int(np.argmax(far)) if far.max() > _ON_AXIS else None


def _two_fold(block) -> bool:
    """Whether half a turn about its axis leaves a linker as it was."""
    from scipy.spatial import cKDTree

    axis, across = _across(block)
    along = (block.atoms.positions @ axis)[:, None] * axis
    distance, other = cKDTree(along + across).query(along - across)
    return bool(distance.max() < _ON_AXIS
                and np.array_equal(block.atoms.numbers[other],
                                   block.atoms.numbers))


def _azimuth(manager, framework, edge: int, atom: int) -> tuple:
    """``(angle, sense)``: where ``atom`` of a placed linker is round
    its edge in the symmetry's own frame, and which way PORMAKE2's
    positive turn goes there.

    The frame is the net's as it was before the cell was scaled,
    because that is the one the angles are mapped between -- and the
    choice of its zero is a tie on a cubic axis, so working it out
    again from the scaled net could answer differently.
    """
    block = framework.info["located_bbs"][edge]
    axis, u, v = manager._frame_from_endpoints(
        *manager._edge_endpoint_carts(edge))
    own, across = _across(block)
    return (manager._angle_in_frame(across[atom], u, v),
            1.0 if own @ axis > 0 else -1.0)


def _overlap(framework) -> bool:
    """Whether two atoms that are not bonded are on top of one another
    (:data:`xtal.mof.build.OVERLAP`)."""
    from ase.neighborlist import neighbor_list

    bonded = {(int(min(b)), int(max(b))) for b in framework.bonds}
    return any((int(i), int(j)) not in bonded for i, j in zip(
        *neighbor_list("ij", framework.atoms, OVERLAP), strict=True)
        if i < j)
