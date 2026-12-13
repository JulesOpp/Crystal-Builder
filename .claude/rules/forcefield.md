---
paths:
  - "xtal/ff/**"
  - "xtal/modules/{forcefield,thermo,qha,registry,job}.py"
  - "xtalapp/docks/ff_panel.py"
  - "xtalapp/dialogs/thermo.py"
  - "xtalapp/widgets/atom_types.py"
---

# Force fields, vibrations and thermochemistry

## Layout

| Package | What it is |
|---|---|
| `xtal/ff/`, `xtal/modules/` | Calculators (UFF with UFF4MOF, xTB, DFTB+, MACE, ORB-v3, MatterSim) and the module/job registry (Zeo++). The ML engines (MACE, ORB-v3, MatterSim) run in process on `ase_engine.ASECalculator` rather than as a binary; `as_ase.py` is the other way round, one of our engines as an ASE calculator (energy only, over stated bonds) for code that asks for one; each needs its own extra (`mace`, `orb`, `mattersim`), and `_load_model` is the seam their tests replace. Vibrations: `vibrations.py` (a Gamma Hessian by finite differences, or the engine's own where it `provides` `"hessian"` -- MACE), `phonons.py` (phonopy: a supercell and a q-mesh, the `phonons` extra, bundled), `thermo.py` (harmonic, quasi-RRHO, ideal gas), `infrared.py` and `qha.py` (F(V, T) over a volume scan); the runs are `modules/thermo.py` and `modules/qha.py`, and DFTB+'s modes go through the same table (`thermo.tabulate`). |

## Invariants

- **A force field or optimiser never changes the bonding or the
  atoms.** All structural changes are the user's, made explicitly.
  **And nobody changes them under a running optimisation**: the
  Force Field panel `Document.hold`s the document from Optimise until
  the result lands, because it is applied over the geometry the run
  started from. Edits and undo are greyed (`is_busy` is playback or
  a hold), and one that still arrives raises `DocumentHeld`, which
  the exception hook says in the status bar rather than as a crash
  (`DocumentBusy.quiet`). A crash box is one at a time and each fault
  once; a segfault's stack goes to `faults.log` beside the log.
- **A thermochemistry is harmonic about a minimum, and says what it
  left out.** `forcefield.thermo`, `forcefield.infrared`, DFTB+'s
  modes and `scan.qha` return no structure: *Relax first* relaxes a
  copy (written as `relaxed.cif`, never applied), and the Hessian's
  displaced copies are never perceived. **An imaginary mode (below
  -50 cm^-1, `thermo.IMAGINARY_BELOW`, held equal to the mode
  table's) is counted and never summed**, a zero mode (a rigid motion
  or Gamma acoustic) likewise, and the summary says in warning tone
  that G is not a minimum's G -- `IMAGINARY_MODES` for an agent. In
  a quasi-harmonic run such a volume, or an unconverged one, is a
  hole (NaN), left out of every fit and named. The rigid motions are
  projected out before diagonalising (`vibrations.from_hessian`),
  DFTB+'s `hessian.out` included, since `modes` leaves them in. The
  mass matrix uses each site's own isotope; a marker has no mass and
  no mode. Gamma only is said when it is Gamma only, and a solid's G
  is its Helmholtz F. An IR intensity names the charge model it came
  from. A Hessian is numerical unless the engine declares `"hessian"`
  *and* it is asked for: Automatic never picks the analytic route,
  and naming it for an engine without one is refused, never a fall
  back. A phonopy supercell (`limits` "phonons") and an analytic
  Hessian (`limits` "hessian", 13 MB an atom) are sized before
  anything runs, and refused over the hard limit as `SIZE_LIMIT`.
- **The atom types table is one widget** (`xtalapp/widgets/
  atom_types.py`), shown by the Force Field panel and by the scan
  dialog for any engine that `provides` types. An override made in
  either is `Document.set_atom_type` — one undoable edit both show.
