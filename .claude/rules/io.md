---
paths:
  - "xtal/io/**"
---

# Reading and writing files

## Layout

| Package | What it is |
|---|---|
| `xtal/io/` | CIF and project (`.xtalproj`) read/write; a SHELX `.res`/`.ins` is read (`shelx.py`), its sofs times the site's stabiliser and its PARTs left for the window as a CIF's are; a `.pdb` is read (`pdb.read_pdb`) with its CONECT records as the stored graph, carried through the space group and empty when it has none, a box made and said where it has no cell, and an atom group per altloc |

## Invariants

- **The CIF carries the bonds; Export cleans.** `_geom_bond` says
  (site, site, operation, translation) and always could, so the
  workspace copy of a structure *is* the document: the markers the
  user placed and the net drawn over a framework are in the file. What
  a bond means here rides in `_xtal_bond_*` tags in the same loop, and
  **a foreign `_geom_bond` loop is not read as bonding** — it is
  nearly always a refinement's distance table, and reading one would
  bond a structure on open, which is what Recalculate Bonds exists to
  stay in charge of. **Bonds name atoms by label, so labels are
  unique**: the reader renames a repeated one (`Zr1_2`,
  `Structure.ensure_unique_labels`) and says so, and the writer does
  the same to its copy -- UiO-66's 432 sites under seven labels sent
  every bond to the last holder. In a project `bonds.json` is the only
  record of the bonds; the CIF part's are dropped on read. **The
  reader refuses a cell it does not have** (all six `_cell_*` tags,
  numeric), where gemmi gave a 1 A cube, and says when the file's
  operations match no tabulated setting and were not used.
  `xtal.io.export.for_export` is the one door out:
  no dummy atoms, no net edges, no suppressions. The exception is a
  format that writes bonds from the graph itself: the LAMMPS data file
  (`xtal/io/lammps.py`, `Format.settles_bonds`). It is handed the
  structure uncleaned, because once the suppressions are gone the
  graph is perceived again. It drops the markers itself, as
  `cellcut.cut_cell` does. **A scan point's CIF
  also carries the perceived graph** (`write_cif(perception=True)`,
  an `_xtal_perceived_bond_*` loop of P1 bonds), because its cell is
  not the one the bonds were perceived at and opening it would
  otherwise perceive again — MFU-4l at +15% on *a* opens with 560 of
  its 848 bonds. The reader takes it only if every bond is still the
  length it was written at; ordinary saves do not write it.
