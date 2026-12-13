---
paths:
  - "xtal/ff/{scan,constraints,coordinates,optimize}.py"
  - "xtal/modules/{scan,report}.py"
  - "xtalapp/dialogs/{scan,landscape}.py"
  - "xtalapp/heatmap.py"
---

# Scans and constraints

## Invariants

- **A scan holds a coordinate; it does not freeze the atoms that
  define it.** Freezing four atoms to hold one dihedral removes twelve
  degrees of freedom to constrain one, and the profile that comes back
  is the constraint's rather than the material's. `xtal/ff/
  constraints.py` projects the search direction off the coordinate's
  gradient and restores the point onto it by Newton — inside the line
  search, so the search walks *along* the constraint and the energy it
  compares belongs to a point that satisfies it. The projector is
  applied **after** the site-symmetry projectors and the frozen mask,
  so a constraint can only ever take freedom away: a site on a mirror
  stays on it, a frozen site stays frozen. A coordinate nothing may
  move — one the group ties, like every Na–Cl distance in Fm-3m — is
  refused before the first step, not discovered on the hundredth.
- **A held cell quantity is a strain subspace, not a check.**
  `CellFreedom` (`xtal/ff/optimize.py`) intersects the space group's
  allowed strains with the null space of whatever is held, in a
  metric-normalised coordinate — the shears scaled by √2, because only
  there is the group's average an orthogonal projector and only there
  does intersecting subspaces give the right subspace. Holding the
  **volume** with the shape free is the scan the flexible-framework
  literature actually runs; a profile at a frozen cell *shape* is a
  measurement of the shape that was frozen.  The subspace is worked
  out at the starting cell, so it holds a volume to first order only
  (a traceless strain loses volume as its square: MIL-53 came out at
  680 A^3 for 700); a scan point is relaxed again from its target
  volume until it is within `scan.VOLUME_SLACK`.
- **A scan point is written the moment it finishes.** Not gathered up
  and saved at the end. A scan is an overnight job — 0.44 s a step on
  Ni2Cl2BTDD's 1152 atoms under UFF, so a 12×12 grid is ~2.6 hours —
  and Stop, a crash or a full disk has to leave a landscape behind
  rather than lose one. It runs in **one job on one thread**, never
  one per point: a point starts from its relaxed neighbour
  (`xtal/ff/scan.py`, the "previous" seed), so the grid is a walk and
  not a batch, and splitting it across workers would seed each point
  from wherever its worker happened to be. (This used to be argued
  from the `workers.py` teardown race, which was fixed on 2026-09-21.)
- **An unconverged scan point is not a number.** NaN, hatched on the
  heat map, outside the colour scale, crossed out in the contour
  window, `--` in the log. A hole plotted as a zero is the deepest
  point of every landscape it appears in, and a false minimum looks
  exactly like a real one. Measured: the same target cell relaxed from
  a neighbour and from the input differed by 2.60 kcal/mol at 300
  unconverged steps, which is why both scan directions are walked by
  default and drawn apart rather than averaged.
- **A scan refuses what it cannot hold, before the first point.**
  `scan.plan` runs the constraint check against the asymmetric unit,
  so a distance the group fixes is a message in the dialog, not a
  grid of holes. A point whose relaxed cell expands to a different
  atom count is a hole with the reason beside it, never a number for
  another crystal. Scanning with the symmetry broken is Reduce to P1
  first — the scan never drops the group on its own.
- **An axis is written `distance 32, 33`**: commas or spaces between
  anchors, `+` inside a centroid (`plane 0+1+2, 6+7+8`). The older
  `0,1,2 6,7,8` still parses when the new reading gives the wrong
  count, so old logs re-run.
- **A scan leaves `report.json`**, and double-clicking it in the
  workspace puts the landscape back in the Results panel
  (`xtal.modules.report.save` / `load`, surface paths relative to the
  run). Only modules whose report is small write one.
- **A scan reads the engine; it does not configure one.** The Force
  Field panel is where an engine is set up, and
  `xtalapp/dialogs/scan.py` reads it — the same bargain
  `xtalapp/dialogs/dftb_run.py` strikes with the Hamiltonian. A scan
  returns **no structure**: the tab it ran on is the crystal the
  landscape is *of*, and the points are files to open.
