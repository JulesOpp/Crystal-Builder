---
paths:
  - "xtal/core/prepare.py"
  - "xtalapp/dialogs/prepare.py"
  - "scripts/prepare_samples.py"
  - "tests/test_prepare*.py"
---

# Preparing for simulation

## Invariants

- **Preparing for simulation is a rebuild, one undo step, and every
  step says what it chose.** Structure ▸ Prepare for simulation… and
  `xtal prepare` run `xtal/core/prepare.py`: sites written twice
  merged, deuterium, the declared centring's primitive cell, disorder
  ordered into whole components, solvent out, M3O trimers completed,
  hydrogens. **A step that changes the chemistry -- adds what the
  file never located -- is never a default, and is a warning either
  way** (`prepare.CHEMISTRY`, today the trimers' terminal ligands):
  unticked in the dialog and left out of `xtal prepare` unless named,
  and `prepare.run`'s cautions say, in warning tone, that it changed
  the chemistry when run and that the cell is not neutral when not.
  Left alone, a trimer's terminal oxygens get no hydrogen at all,
  because the planner would make all three hydroxide. Duplicates go
  first because a ConQuest export writes symmetry copies as sites
  (Ni2Cl2BTDD: 40 sites, 13 of them independent), which stack 1152
  atoms on 378 places and made the centring's count refuse. **Chemistry is
  decided by connectivity and charge, never by a refinement's bond
  lengths**: a powder model's ring bonds of 1.51 A are still a
  benzene ring, and a metal bond is dative, not covalent -- the
  valence planner reads it as covalent, which is why an M6O8 core's
  terminal ligands, a mu2-OH and a bound methanol are placed by rule
  (`prepare.RULES`). A bare oxygen on one metal that no cluster rule
  covers is a **water** (`_aqua_hydrogens`): hydroxide takes a proton
  away, a charge claim only the M6 and trimer rules know enough to
  make, and the planner made Ni2Cl2BTDD's "diaqua" oxygens hydroxide.
  Ordering keeps a place's most probable occupant
  and the composition the occupancies add up to; a hydrogen goes with
  the atom it rides on; no oxygen is shared by two oxyanions; two
  orientations written at full occupancy (a three-membered ring of
  sp2 bonds) are disorder too, and so is an atom at full occupancy
  too close to an image of its own site (`_self_clashes`: Ni2Cl2BTDD's
  pore water O4, 1.21 A from its mirror image, with the occupancy
  column dropped by the export) -- unless it is at a bond's length and
  bonded to something else, which is a peroxide or a bound O2. The
  primitive cell is P1, so it tags each atom with its deposited site
  (`prepare.SOURCE_SITE`) and `run` strips the tag before returning,
  since props are written into projects. Bonds drawn by hand are
  refused rather than lost. The shipped COD files stay as deposited;
  `resources/samples/prepared/` holds the prepared models, written by
  `scripts/prepare_samples.py`, some relaxed with ORB-v3 + D3(BJ)
  because UFF made MIL-88B's linker geometry worse, not better.
