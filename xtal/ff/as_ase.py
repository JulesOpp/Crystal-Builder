"""
xtal.ff.as_ase
==============
One of our engines, presented as an ASE calculator: energy only.

The other direction from :mod:`xtal.ff.ase_engine`.  PORMAKE2 ranks
the ways its linkers may be turned with ``atoms.calc = calculator``
and ``atoms.get_potential_energy()``, so whatever the Force Field
panel has chosen has to answer to that.

An engine that already wraps an ASE calculator -- MACE, ORB-v3,
MatterSim -- hands that one over, and the model sees the atoms it is
given.  Every other engine is built over a :class:`~xtal.core.
structure.Structure`, **once**, with the bonds that structure states:
the types, the bond orders and the charges are then the same for every
arrangement asked about, so what differs between two energies is where
the atoms are and nothing else.  Nothing is perceived, here or
underneath.
"""

from __future__ import annotations

from collections import deque

import numpy as np
from ase.calculators.calculator import Calculator as ASEBase
from ase.calculators.calculator import all_changes

from xtal.core import bonding, p1
from xtal.ff.api import CalculatorError
from xtal.ff.ase_engine import KCAL_PER_EV, ASECalculator
from xtal.ff.registry import ENGINES


def calculator(engine: str, structure, options=None, cancel=None):
    """An ASE calculator over ``engine``, for the atoms of
    ``structure`` in its own order, at whatever positions.

    Raises :class:`~xtal.ff.api.CalculatorError` where the engine
    cannot be built for it, in the engine's own words.
    """
    ours = ENGINES.build(engine, structure, **dict(options or {}))
    ours.stop_with(cancel)
    if isinstance(ours, ASECalculator):
        return ours.model
    return EngineCalculator(ours, structure)


class EngineCalculator(ASEBase):
    """The energy of one of our calculators, in eV.

    The atoms may be wrapped into the cell differently each time, as
    PORMAKE2 writes them, while the engine's bonds name the periodic
    image they cross to.  So every call lays the atoms out along the
    stated bonds first, each next to the one it is bonded to: without
    it an atom turned across a cell face had a bond a cell long.
    """

    implemented_properties = ["energy"]

    def __init__(self, engine, structure):
        super().__init__()
        self.engine = engine
        cell = p1.expand(structure)
        self._elements = tuple(cell.elements)
        self._frac = np.array(cell.frac, dtype=float)
        self._walk = _walk(cell.n_atoms,
                           bonding.graph(structure).bonds)

    def calculate(self, atoms=None, properties=("energy",),
                  system_changes=all_changes):
        super().calculate(atoms, properties, system_changes)
        if tuple(self.atoms.get_chemical_symbols()) != self._elements:
            raise CalculatorError(
                "these are not the atoms this engine was set up for")
        matrix = np.asarray(self.atoms.cell, dtype=float)
        frac = self.atoms.get_scaled_positions(wrap=False)
        self.results["energy"] = self.engine.compute(
            self.unwrapped(frac) @ matrix, matrix).energy / KCAL_PER_EV

    def unwrapped(self, frac) -> np.ndarray:
        """``frac`` with every atom in the periodic image its bonds
        put it in."""
        out = np.array(frac, dtype=float)
        for i, j, image in self._walk:
            if i < 0:
                # The first atom of each piece, where the engine's own
                # cell has it.
                out[j] -= np.round(out[j] - self._frac[j])
            else:
                step = out[j] + image - out[i]
                out[j] -= np.round(step)
        return out


def _walk(n_atoms: int, bonds) -> list[tuple]:
    """Every atom once, as ``(from, to, image)`` along the bonds, with
    ``(-1, atom, None)`` at the start of each bonded piece."""
    around: list[list] = [[] for _ in range(n_atoms)]
    for bond in bonds:
        image = np.asarray(bond.image, dtype=float)
        around[bond.i].append((bond.j, image))
        around[bond.j].append((bond.i, -image))
    seen = np.zeros(n_atoms, dtype=bool)
    steps: list[tuple] = []
    for first in range(n_atoms):
        if seen[first]:
            continue
        seen[first] = True
        steps.append((-1, first, None))
        queue = deque([first])
        while queue:
            i = queue.popleft()
            for j, image in around[i]:
                if not seen[j]:
                    seen[j] = True
                    steps.append((i, j, image))
                    queue.append(j)
    return steps
