---
paths:
  - "xtal/orca/**"
  - "xtal/modules/orca.py"
  - "xtalapp/dialogs/orca_input.py"
  - "scripts/orca_tables.py"
---

# ORCA input files

## Layout

| Package | What it is |
|---|---|
| `xtal/orca/` | An ORCA input for the structure in front (Modules ▸ ORCA ▸ Input file…, `xtal run orca.input`); writes, never runs. `catalogue.py` holds the native functionals (Tables 3.1–3.9 of the 6.1 manual, by hand) and loads `data/tables.json` -- 440 basis sets with the elements each covers, and the solvents -- which `scripts/orca_tables.py` reads off the manual (not shipped; a test re-runs it when `JulesWork/` has it). `input.py` makes the **cluster**: ORCA has no cell, so the cell's atoms (or the selected ones) with each molecule made whole by the stored graph and a framework written as cut; markers are left out there, not by removing sites, which would renumber a selection. A multiplicity the electrons cannot have is refused before anything is written. `*xyzfile` takes its name unquoted and no closing `*`, and the coordinates are `<name>_from_crystal_builder.xyz` because ORCA's Opt writes its last geometry to `<name>.xyz`. **TD-DFT with Opt or Freq is the ground state then the spectrum** (a two-step `%compound`) unless the excited route is chosen: ORCA itself follows excited state IRoot there, and only for `catalogue.EXCITED_GRADIENT`, measured against ORCA 6.1. |
