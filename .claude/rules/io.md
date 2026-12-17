---
paths:
  - "xtal/io/**"
  - "xtal/core/kekule.py"
  - "xtal/chemdraft.py"
  - "xtalapp/chemdraft.py"
  - "xtalapp/dialogs/chemdraw_export.py"
---

# Reading and writing files

## Layout

| Package | What it is |
|---|---|
| `xtal/io/` | CIF and project (`.xtalproj`) read/write; a SHELX `.res`/`.ins` is read (`shelx.py`), its sofs times the site's stabiliser and its PARTs left for the window as a CIF's are; a `.pdb` is read (`pdb.read_pdb`) with its CONECT records as the stored graph, carried through the space group and empty when it has none, a box made and said where it has no cell, and an atom group per altloc |
| `xtal/io/exchange.py` | The CIF for ChemDraft: the ordinary CIF plus the cell drawn out (`_xtal_cell_*`), exchange version 2 -- oxidation state and partial charge in separate columns, occupancy and disorder group; a version not in `READS` is refused by the reader and ignored with a warning on open. Specified in `docs/formats/chemdraft-exchange.md`. *Export to ChemDraft…* writes it into `<entry>/chemdraft/` with the camera as `_xtal_view_*` (`view_of`, into the file's standard cell frame); it refuses a structure with no atoms and parses the text before writing it |
| `xtal/io/cdxml.py` | The *view* as ChemDraw chemistry, not a `Format`: the scene model through the camera, one `n` per drawn atom with hydrogens folded into labels and `NumHydrogens` on every one (ChemDraft fills an unstated atom up by valence), a `b` per bond with both ends drawn, a donor's single bond to a metal `Order="dative"`. How it is drawn is a `DrawOptions` (`ACS`, the default and byte for byte the file before there was a choice, or `SKELETAL`; depth cue, element colours, wedges, cell, folded hydrogens, oxidation-state numerals), kept as `AppSettings.chemdraw_options` and read back leniently by `options_from_dict`. Returns a `Summary` of what it left out and assumed, shown in the notice bar (`xtalapp.chemdraft.report`). Written by *Export to ChemDraw…*, *Export Image…*, Send to ChemDraft, `xtal render x.cdxml` and the agent's `render`, the last two with no GL through `projection_along` |
| `xtal/core/kekule.py` | The stored graph's aromatic bonds as single and double, and the formal charges that follow, for the whole P1 cell (`of_cell`) |
| `xtal/chemdraft.py` | Finding ChemDraft (no Qt), its version, the gate (`READS_CIF`, `None` until a release opens our CIF) and the launch; `xtalapp/chemdraft.py` greys the entries and sends a fresh file into `<entry>/chemdraft/` each time |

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
  length it was written at; ordinary saves do not write it, and
  `xtal run ... -o x.cif` does, since a build's linkers are bonded by
  that graph alone. A graph with no bonds writes the atom count and
  no loop: a loop with no rows is not CIF, and copper's file was
  refused by gemmi and by our own reader. **The CIF for ChemDraft** is
  the other exception (`xtal/io/exchange.py`): its symmetric part
  keeps the suppressions, because it is read back here, and its
  `_xtal_cell_*` section is every atom and every bond of the cell
  once, so ChemDraft never expands an orbit; on reading, a section
  that disagrees is said and ignored. Registered after `cif`, so a
  `.cif` always opens as CIF and the format is only ever named.
- **A drawing's double bonds and charges are the cell's, decided once
  over it** (`xtal/core/kekule.py`). A view cuts rings and ligands,
  and deciding on what it showed came out differently for each
  numbering of ZIF-8's imidazolate and stripped HKUST-1's copper
  while keeping its carboxylates' -1 (the drawing at -96). **Bonds
  and charges are solved together, as one problem, not a rule per
  group**: a rule per group missed nitro, sulfonate, pyridinium,
  BF4-, fused azolates and porphyrins, and one missed group dropped
  every charge in the cell. How many pi bonds an atom may carry is
  its shape's (`bonding.pi_capacity`), never the stored 1.5 orders,
  which hide a quinone's C=O; a dative bond does not spend valence.
  Each state of an atom has a cost (neutral free, an expected charge
  cheap, an unexpected one dearer, a bond short dearest), and the
  cheapest structure is a vertex-weighted matching found greedily
  with Edmonds' search -- no ring-size limit, no special case for an
  odd ring, and the same answer for every numbering. Ties go to the
  bond stored at the higher order, then the shorter. A bond order
  the user set is kept and spends its atoms' valence. Bonds and the
  balance are counted by occupancy; where that leaves an atom's
  charge open (a half-occupied hydroxide H), no charge is guessed.
  Guessed charges are written together if the cell is neutral and
  none of them otherwise; the file's own charges always, on any
  element. A metal's state is taken from the balance only when it is
  the one open question. A charge is written only on an atom whose
  own bonds are all drawn, so a drawing's charges need not sum to
  zero when the cell's do. `tests/test_kekule_battery.py` (116
  species, 50 renumberings each) is the check on all of it.
