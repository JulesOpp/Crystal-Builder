"""
xtal.modules.dftb
==================
DFTB+, as a registry entry of its own.

Reached as an *engine* under ``Forcefield`` since Phase H, sharing its
panel with UFF behind an engine chooser -- which meant that panel had
to hold both UFF's controls and DFTB+'s generated form (eight fields:
Hamiltonian, parameter directory, dispersion, charge, temperature,
k-point spacing, SCC tolerance, angular momentum overrides) at once,
and it grew taller than a laptop screen the day DFTB+ arrived.

Phase I splits it out: its own module, its own dock, its own entry in
the Modules tree, so a user who has never touched DFTB+ never sees a
form for it, and a user who has does not have to find it inside
Forcefield first.

The three entries and the ``shell`` mechanism are exactly what
:mod:`xtal.modules.forcefield` already does for UFF -- see that
module's docstring for why ``Action.shell`` exists at all.
"""

from __future__ import annotations

from xtal.modules.registry import (
    MODULES,
    Action,
    Availability,
    Module,
    Param,
)

#: The runs themselves import the DFTB+ engine, and the engine imports
#: this package on its way in -- so they are reached through these
#: functions at run time, and this module declares their parameters
#: without importing them.

def _conventions() -> tuple:
    from xtal.analysis.kpath import choices
    return choices()


BAND_PARAMS = (
    Param("convention", "Convention", kind="choice", default="auto",
          choices=_conventions,
          help="Whose special points and whose path through them: "
               "HPKOT's, and for a layer with vacuum beside it the "
               "part in its plane, unless another is chosen.  Both "
               "are read from the crystal's symmetry, and the points "
               "written in fractions of this cell's reciprocal vectors, "
               "the cell DFTB+ is given"),
    Param("path", "Path", kind="text", default="",
          help="The points to visit, as the convention names them, with "
               "Gamma written G: 'GXU,KGLWX'.  A comma is a jump.  "
               "Empty is the convention's own path for this crystal"),
    Param("density", "Points per 1/A", kind="float", default=40.0,
          minimum=2.0, maximum=500.0, step=5.0, decimals=0,
          help="How finely each segment is sampled"),
    Param("dos", "Density of states beside it", kind="bool",
          default=True,
          help="Projected onto each element, from the run on the mesh "
               "that converges the charges -- no extra invocation, and "
               "as fine as that mesh"),
    Param("sigma", "DOS broadening", kind="float", default=0.1,
          minimum=0.005, maximum=2.0, step=0.05, decimals=3,
          suffix=" eV"),
)

DOS_PARAMS = (
    Param("spacing", "K-point spacing", kind="float", default=0.1,
          minimum=0.01, maximum=1.0, step=0.02, decimals=3,
          suffix=" 1/A",
          help="Denser than the charges need: a density of states is "
               "an integral over the zone"),
    Param("sigma", "Broadening", kind="float", default=0.1,
          minimum=0.005, maximum=2.0, step=0.05, decimals=3,
          suffix=" eV",
          help="DFTB+ does not broaden; this Gaussian width is ours"),
    Param("shells", "Resolve s, p and d", kind="bool", default=False),
)


FREEZE = Param("freeze", "Hold the frozen sites still", kind="bool",
               default=True,
               help="The sites frozen in the structure are left out of "
                    "DFTB+'s MovedAtoms")

RELAX_PARAMS = (
    Param("lattice", "Relax the cell as well", kind="bool",
          default=False,
          help="DFTB+'s LatticeOpt, against its analytic stress"),
    Param("pressure", "External pressure", kind="float", default=0.0,
          minimum=-100.0, maximum=1000.0, step=0.1, decimals=3,
          suffix=" GPa"),
    Param("optimiser", "Optimiser", kind="choice", default="lbfgs",
          choices=(("lbfgs", "L-BFGS"),
                   ("cg", "Conjugate gradient"))),
    Param("max_force", "Largest force", kind="float", default=1e-4,
          minimum=1e-7, maximum=1e-1, step=1e-4, decimals=7,
          suffix=" Ha/Bohr",
          help="Converged when no force component is larger"),
    Param("max_steps", "Step limit", kind="int", default=200,
          minimum=1, maximum=100000),
    FREEZE,
)

MD_PARAMS = (
    Param("steps", "Steps", kind="int", default=500, minimum=1,
          maximum=10000000),
    Param("time_step", "Time step", kind="float", default=1.0,
          minimum=0.01, maximum=10.0, step=0.1, decimals=2,
          suffix=" fs",
          help="Half a femtosecond or less with hydrogen in the "
               "structure"),
    Param("thermostat", "Thermostat", kind="choice",
          default="nose-hoover",
          choices=(("none", "None (constant energy)"),
                   ("berendsen", "Berendsen"),
                   ("nose-hoover", "Nose-Hoover"))),
    Param("temperature", "Temperature", kind="float", default=300.0,
          minimum=0.0, maximum=10000.0, step=50.0, decimals=1,
          suffix=" K",
          help="The thermostat's, or the starting temperature with "
               "none"),
    Param("coupling", "Coupling", kind="float", default=3200.0,
          minimum=1e-6, maximum=100000.0, decimals=4,
          help="Nose-Hoover's in cm^-1; Berendsen's is a fraction "
               "between 0 and 1"),
    Param("write_every", "Write every", kind="int", default=10,
          minimum=1, maximum=100000, suffix=" steps",
          help="A frame for the transport bar, and a line of md.out"),
    FREEZE,
)


ORBITAL_PARAMS = (
    Param("state", "State", kind="choice", default="homo",
          choices=(("homo", "Highest occupied (HOMO - n)"),
                   ("lumo", "Lowest empty (LUMO + n)"),
                   ("index", "By index"))),
    Param("offset", "n", kind="int", default=0, minimum=0,
          maximum=1000,
          help="How many states below the HOMO, or above the LUMO"),
    Param("index", "Index", kind="int", default=1, minimum=1,
          maximum=1000000, help="The state, counting from 1"),
    Param("kpoint", "k-point", kind="int", default=1, minimum=1,
          maximum=100000),
    Param("spin", "Spin", kind="int", default=1, minimum=1, maximum=2),
    Param("isovalue", "Isovalue", kind="float", default=0.02,
          minimum=1e-5, maximum=10.0, step=0.005, decimals=4,
          help="Drawn at plus and minus this"),
    Param("resolution", "Grid points per A", kind="float", default=4.0,
          minimum=1.0, maximum=20.0, step=0.5, decimals=1),
)


def _waveplot() -> Availability:
    from xtal.modules.dftb_runs import electronic
    return electronic.WAVEPLOT.availability()


def _charges(job):
    from xtal.modules.dftb_runs import electronic
    return electronic.charges(job)


def _orbital(job):
    from xtal.modules.dftb_runs import electronic
    return electronic.orbital(job)


MODES_PARAMS = (
    Param("delta", "Displacement", kind="float", default=1e-4,
          minimum=1e-6, maximum=1e-2, step=1e-4, decimals=6,
          suffix=" Bohr",
          help="How far each atom is moved each way along each axis"),
    Param("temperature", "Temperature", "float", default=298.15,
          minimum=1.0, maximum=5000.0, decimals=2, suffix=" K",
          help="The temperature the thermochemistry table is at; the "
               "curves and thermo.dat run from 10 to 800 K."),
    FREEZE,
)


def _modes_available() -> Availability:
    from xtal.modules.dftb_runs import modes
    return modes.MODES.availability()


def _modes(job):
    from xtal.modules.dftb_runs import modes
    return modes.vibrational_modes(job)


def _relax(job):
    from xtal.modules.dftb_runs import driver
    return driver.relax(job)


def _dynamics(job):
    from xtal.modules.dftb_runs import driver
    return driver.dynamics(job)


def _dos(job):
    from xtal.modules.dftb_runs import dos
    return dos.density_of_states(job)


def _band_path() -> Availability:
    """The default convention's.  Without ASE the other is refused by
    the run and greyed in the dialog."""
    from xtal.analysis.kpath import CONVENTIONS
    return CONVENTIONS.get("hpkot").availability()


def _band_structure(job):
    from xtal.modules.dftb_runs import bands
    return bands.band_structure(job)


def _available() -> Availability:
    """The binary and a parameter set, both looked for -- the same
    check the panel itself uses, so the tree and the panel never
    disagree about whether a run is possible."""
    from xtal.ff import ENGINES
    if "dftb" not in ENGINES:
        return Availability(                        # pragma: no cover
            False, "the DFTB+ engine is not registered")
    return ENGINES.get("dftb").availability()


DFTB = Module(
    name="dftb",
    label="DFTB+",
    description="Density-functional tight binding: atom types have "
                "no place in it, but the energy, the forces and the "
                "geometry optimisation are asked for the same way.",
    order=41, group="energy",
    check=_available,
    provides=frozenset({"energy", "forces", "structure",
                        "trajectory"}),
    actions=(
        Action(name="setup", label="Setup and parameters...",
               tip="Hamiltonian, parameter directory, dispersion, and "
                   "how the run is going",
               shell="show_dftb", writes_run_folder=False),
        Action(name="single-point", label="Single point energy",
               tip="Energy and per-term breakdown at this geometry",
               shell="dftb_single_point", kind="single-point"),
        Action(name="optimise", label="Optimise geometry",
               tip="Relax the structure within its space group",
               shell="dftb_optimize", kind="optimise"),
        Action(name="band-structure", label="Band structure...",
               tip="Eigenvalues along a path through the Brillouin "
                   "zone, from charges converged on a mesh",
               params=BAND_PARAMS, run=_band_structure,
               dialog="band-structure", kind="bands", check=_band_path),
        Action(name="dos", label="Density of states...",
               tip="Total and projected onto each element, on a dense "
                   "mesh",
               params=DOS_PARAMS, run=_dos, dialog="dftb-run",
               kind="dos"),
        Action(name="charges", label="Mulliken charges",
               tip="A charge on every atom, and the atoms coloured by "
                   "it",
               run=_charges, dialog="dftb-run", kind="charges"),
        Action(name="orbital", label="Orbital...",
               tip="One state as its two lobes, through waveplot; "
                   "needs the parameter set's wfc.*.hsd",
               params=ORBITAL_PARAMS, run=_orbital, dialog="dftb-run",
               kind="orbital", check=_waveplot),
        Action(name="relax", label="Optimise (DFTB+ driver)...",
               tip="One DFTB+ run relaxes the atoms, and the cell if "
                   "asked; the answer is mapped back onto the space "
                   "group",
               params=RELAX_PARAMS, run=_relax, dialog="dftb-run",
               kind="relax"),
        Action(name="modes", label="Vibrational modes...",
               tip="The Hessian by finite differences and its modes.  "
                   "It costs six evaluations per free atom, and a "
                   "structure that has not been relaxed first gives "
                   "imaginary modes that mean nothing",
               params=MODES_PARAMS, run=_modes, dialog="dftb-run",
               kind="modes", check=_modes_available),
        Action(name="md", label="Molecular dynamics...",
               tip="Velocity Verlet, with a thermostat; the frames go "
                   "to the transport bar",
               params=MD_PARAMS, run=_dynamics, dialog="dftb-run",
               kind="md"),
    ),
)


def register(registry=MODULES) -> Module:
    return registry.register(DFTB)
