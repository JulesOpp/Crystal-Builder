"""One of our engines as an ASE calculator (``xtal/ff/as_ase.py``),
which is how PORMAKE2's search over linker turns asks for an energy."""

import numpy as np
import pytest

from tests.test_mof_builder import needs_builder
from xtal.core import bonding, p1
from xtal.ff.api import CalculatorError
from xtal.ff.ase_engine import KCAL_PER_EV, ASECalculator
from xtal.ff.registry import ENGINES, Engine

pytestmark = needs_builder


def _atoms(structure):
    from ase import Atoms

    cell = p1.expand(structure)
    return Atoms(symbols=list(cell.elements), positions=cell.cart,
                 cell=structure.lattice.matrix, pbc=True)


def _energy(calculator, atoms) -> float:
    atoms = atoms.copy()
    atoms.calc = calculator
    return atoms.get_potential_energy() * KCAL_PER_EV


def test_the_uff_adapter_gives_the_engines_own_energy(quartz):
    """In eV, as ASE means it: PORMAKE2 compares them, and the report
    gives them back in kcal/mol."""
    from xtal.ff import as_ase

    ours = ENGINES.build("uff", quartz)
    expected = ours.compute(ours.cell.cart,
                            quartz.lattice.matrix).energy

    assert _energy(as_ase.calculator("uff", quartz), _atoms(quartz)) \
        == pytest.approx(expected, rel=1e-9)


def test_an_atom_wrapped_to_the_other_face_has_the_same_energy(quartz):
    """PORMAKE2 wraps every candidate into the cell, and a bond is
    stored with the cell it crosses to: without laying the atoms out
    along the bonds, a linker turned across a face had a bond a cell
    long and the highest energy of them all."""
    from xtal.ff import as_ase

    calculator = as_ase.calculator("uff", quartz)
    here = _atoms(quartz)
    moved = here.copy()
    moved.positions -= [0.4, 0.3, 0.2]
    moved.wrap()
    shifted = moved.copy()
    shifted.positions[::2] += np.asarray(shifted.cell)[0]

    assert np.abs(moved.positions - here.positions).max() > 2.0
    expected = _energy(calculator, here)
    assert _energy(calculator, moved) == pytest.approx(expected)
    assert _energy(calculator, shifted) == pytest.approx(expected)


def test_the_adapter_keeps_the_bonds_it_was_given(quartz, monkeypatch):
    """Stated, never perceived: a candidate whose rings overlap would
    otherwise be bonded across the overlap and typed as chemistry."""
    from xtal.ff import as_ase

    bonding.graph(quartz)                   # the graph is stored here

    def perceived(*_args, **_kwargs):
        raise AssertionError("perceived the bonds again")

    monkeypatch.setattr(bonding, "perceive", perceived)
    calculator = as_ase.calculator("uff", quartz)
    squeezed = _atoms(quartz)
    squeezed.positions[0] += 0.8

    assert _energy(calculator, squeezed) > _energy(calculator,
                                                   _atoms(quartz))


def test_an_ase_engine_hands_over_the_calculator_it_wraps(rutile):
    """A model is hundreds of megabytes and already speaks ASE."""
    from ase.calculators.lj import LennardJones

    from xtal.ff import as_ase

    model = LennardJones()

    class Wrapped(ASECalculator):
        name = label = "wrapped"

        def load_model(self, options):
            return model

        def summary(self):
            return "a wrapped model"

    ENGINES.register(Engine(
        "wrapped", "Wrapped", "",
        lambda structure, **options: Wrapped(structure, options)))
    try:
        assert as_ase.calculator("wrapped", rutile) is model
    finally:
        ENGINES.unregister("wrapped")


def test_other_atoms_than_the_engines_are_refused(quartz, rutile):
    from xtal.ff import as_ase

    with pytest.raises(CalculatorError, match="not the atoms"):
        _energy(as_ase.calculator("uff", quartz), _atoms(rutile))
