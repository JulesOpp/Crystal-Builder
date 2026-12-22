# Crystal Builder

A desktop crystal structure builder: read/write CIF, edit symmetry and
bonding, run force field / DFTB+ / Zeo++ calculations on the result.

## Where the detail is

This file is the map and one line per rule. The full text of each rule
-- why it is so, what broke before it, the numbers -- is in
`.claude/rules/<topic>.md`. Claude Code loads a topic by itself when a
file its `paths:` name is read or edited. **Before planning or changing
something in an area, read its topic file** if it has not been loaded:
`grep` and scripts do not load it, and a line here is a reminder of the
rule, not the rule.

A new rule goes in its topic file, with one line here. Keep this file
under 300 lines.

## Layout

| Package | What it is | Topic |
|---|---|---|
| `xtal/` | The headless core. **Imports no Qt.** Anything crystallographic lives here and is testable without a display. | |
| `xtal/core/` | Structure, lattice, symmetry, subgroups, bonding; `limits.py` is how big anything may get | `structure` |
| `xtal/core/prepare.py` | Prepare for simulation | `prepare` |
| `xtal/io/` | CIF, project, SHELX, PDB and the other formats | `io` |
| `xtal/commands/` | Undoable operations on a structure | `structure`, `shell` |
| `xtal/analysis/kpath*.py`, `layer.py` | The Brillouin zone, k-paths and their export (seekpath) | `reciprocal` |
| `xtal/analysis/` (the rest) | Porosity, pore surface, nets, interpenetration, PXRD | `porosity`, `mof` |
| `xtal/ff/`, `xtal/modules/` | Calculators (UFF, xTB, DFTB+, MACE, ORB-v3, MatterSim), vibrations, scans, and the module/job registry | `forcefield`, `scans` |
| `xtal/powder/` | Refinement against a measured pattern; `bridge.py` alone imports rietx | `powder` |
| `xtal/mof/` | MOF frameworks. `pormake/` and `pormake2/` are **vendored: do not edit or reformat** | `mof` |
| `xtal/build/` | SMILES or a drawing to a molecule, substitution | `molecules` |
| `xtal/carbon/`, `nanotube/`, `fullerene/`, `graphene/`, `polymer/` | The builders | `builders` |
| `xtal/orca/` | Writes an ORCA input, never runs it | `orca` |
| `xtal/printing/` | STL/3MF export in colors, no Blender | `printing` |
| `xtal/agent/` | What an AI assistant drives: `Session`, the MCP tools, the shipped skill | `agent` |
| `xtal/view/` | How a structure is drawn, with no Qt or VTK | `drawing` |
| `xtalapp/` | The Qt/PySide6 + VTK GUI shell. Holds no crystallography of its own. | `shell` |
| `xtalapp/document.py` | `Document` -- a structure plus its undo stack. The GUI asks it to change things. | `shell`, `workspace` |
| `xtalapp/mainwindow.py` | The shell, with three mixins: `shell_state`, `symmetry_actions`, `edit_actions` | `shell` |
| `xtalapp/viewport/` | The VTK viewport and picking | `drawing` |
| `xtalapp/reciprocal/` | Cell > Reciprocal space | `reciprocal` |
| `xtalapp/refine/` | The refinement workbench | `powder` |
| `xtalapp/widgets/sketcher/` | The 2D molecule sketcher | `molecules` |
| `xtalapp/agent_host.py`, `agent_server.py` | The window as the assistant's host | `agent` |

## Commands

```bash
python -m pytest -q                    # full suite, workers sized to the machine
python -m pytest -q -n0 tests/test_bonding.py  # while iterating
python -m pytest -q -m "not gui"       # headless core only, about half
python -m pytest -q -m "not slow"      # skips the ones marked slow
python -m pytest -q --durations=20     # what the run is actually spending
ruff check .                           # lint (check only — see below)
xtal inspect FILE --json               # what an agent reads first
xtal mcp                               # the agent verbs as MCP tools, stdio
crystal-builder                        # launch the GUI
```

- **A targeted file while iterating, the full suite once before
  committing.** It is 3000+ tests; running it after every edit is the
  most expensive habit in this repo. `-n0` for one file.
- A plain `pytest` sizes its own workers (`XTAL_TEST_WORKERS`
  overrides). No single test should take anything like a minute.

## Conventions

- **Line length 79.** The code is hand-formatted to it. Run `ruff
  check` only — **never `ruff format`**, it will fight the layout. CI
  runs `ruff check .` with `E, F, W, I, UP, B`.
- **Comments say why, not what.** Look at any existing file: the
  docstrings explain the failure the code is avoiding. Match that.
  Don't add narrating comments.
- **Test names are sentences** describing the behaviour, not the
  function: `test_a_modified_tab_closes_without_a_question`, not
  `test_close_document`. Docstrings say what breaks if it regresses.
- `filterwarnings = ["error::DeprecationWarning"]` — a new deprecation
  fails the suite rather than scrolling past.
- Mark anything that takes seconds with `@pytest.mark.slow`.

## Testing the GUI

The whole account is in `.claude/rules/testing.md` (running the suite,
"Aborted runs", "A full run used to wedge", the environment variables).
What must not be got wrong:

- Run `pytest` against the normal display. **Do not set
  `QT_QPA_PLATFORM=offscreen` locally**: a modal then hangs unseen.
- `conftest.py` patches `QDialog.exec` and the `QMessageBox` helpers to
  raise. Reaching one is a bug in the test: patch the dialog.
- A context menu is raised only through `xtalapp.menus.popup`, and a
  window brought forward only through `xtalapp.windows.present`.
- The startup chooser is called from `xtalapp/main.py`, never from
  `MainWindow.__init__`.
- Tests never touch the real preferences or workspace.
- Upstream PORMAKE and MACE never load into the test process.
- If a run hangs, kill orphaned workers before measuring anything:
  `pkill -f pytest; pkill -9 -f "stdin.readline"`.
- **Set `XTAL_NO_CONFIRM_CLOSE=1` whenever launching the app** for a
  screenshot or a smoke run.
- Use the `rutile`, `quartz`, `halite` and `dry_ice` fixtures rather
  than inventing a structure; `MFU4l.cif` is the stress case.

## Invariants — these are product decisions, not implementation details

**Structure and bonding** (`structure.md`)
- Bonds are recalculated only when the user presses Recalculate Bonds:
  not on load, a cell edit, a move, an added atom, a changed element or
  an optimisation.
- A site is on a special position when its coordinates say it is, to
  the precision they were written at (`p1.SPECIAL_POSITION_TOL`, 0.05 A).
- Manually set bond types take precedence over any from distance.
- An inferred bond type is held once it is read.
- A dummy atom `X` is a marker, not chemistry: held back at the door of
  every calculation, never refused and never bonded by perception.
- A functional group is a pattern of the stored graph, never of bond
  lengths.
- A size is estimated before it is built, and the profile decides
  (`xtal/core/limits.py`).

**Prepare for simulation** (`prepare.md`)
- A rebuild in one undo step that says what it chose. A step that
  changes the chemistry is never a default. Chemistry is decided by
  connectivity and charge, never by a refinement's bond lengths.

**Reciprocal space** (`reciprocal.md`)
- A k-point's coordinates are written together with the cell they
  belong to. The path is the crystal's, not the cell's.
- A layer's path stays in its plane, and what is a layer is geometry,
  never the bond graph.

**Drawing** (`drawing.md`)
- A style draws the structure; it never changes it.
- A ring is a primitive ring of the stored graph.
- A polyhedron is drawn from the stored graph, and what makes one is
  view state, never in `BondRules`.
- Colour by draws a number and never stores a colour; no value is NaN,
  drawn grey, never zero.
- A hidden atom is still in the structure: every calculation, export
  and save sees it. Every `StructureOperation` states `atom_map()`.
- A drag moves the copy the cursor has hold of. Alt claims a Move drag,
  and shift is then read inside it.
- A click inside a net edge is the net edge.

**MOF builder** (`mof.md`)
- A connection point is 0.75 A from the centroid of the atoms it hangs
  off, not a bond length.
- Which end of an edge comes first is the geometry's, in a PORMAKE2
  build.
- A single metal is held to a shape or left to the net, and the report
  says which. Its charge is screened, never refused.
- Which way round a symmetric node goes is a tie; `consistent`, the
  default, breaks it so that faces across every edge agree.
- A face is scored, never bonded.
- A linker's angle about its own axis is settled after the fit: room
  first, then the faces, else as drawn.
- A layer net is stacked after it is built, never by the builder.
- A joint pairs carbon with carbon, or donor atoms with a single metal,
  and nothing else.
- A built framework's bonds are its blocks' own and its joints', never
  perceived.
- An interpenetrated framework carries the bonds its copies had, and
  the detector says whether it worked.
- A block drawn in the builder goes to `<workspace>/blocks/`.
- From a synthesis is a vote of precedents, not a prediction, and a
  build with atoms overlapping is listed, never opened. Nor is a node
  that cannot hold the oxidation state the salt states.

**Molecules** (`molecules.md`)
- A drawn metal is built with its shape; a molecule with no metal
  embeds bit for bit as before.
- A hydrogen is replaced by a whole group, bonded as built.

**Builders** (`builders.md`) **and printing** (`printing.md`)
- A carbon build is one connected sheet with stated bonds. Mind the
  memory.
- A polymer build is packed, not equilibrated, and says so.
- No bond joins two graphene layers. Fullerene isomers are never
  enumerated in the app.
- A print in colors is a body per color marched from one labelled grid,
  and nothing is decimated.

**Force fields** (`forcefield.md`)
- A force field or optimiser never changes the bonding or the atoms,
  and nobody changes them under a running optimisation.
- A thermochemistry is harmonic about a minimum and says what it left
  out: an imaginary mode is counted, never summed.
- The atom types table is one widget.

**Scans** (`scans.md`)
- A scan holds a coordinate; it does not freeze the atoms that define
  it. A held cell quantity is a strain subspace, not a check.
- A scan point is written the moment it finishes, in one job on one
  thread.
- An unconverged scan point is not a number, and never a zero.
- A scan refuses what it cannot hold, before the first point.
- An axis is written `distance 32, 33`. A scan leaves `report.json`.
- A scan reads the engine; it does not configure one, and it returns no
  structure.

**Powder** (`powder.md`)
- A refinement moves atoms and never adds, removes or bonds them. Zero
  cycles is an evaluation, never a fit.

**Porosity** (`porosity.md`)
- A porosity run draws where the pores are, and does not pretend to
  know where D_f is.
- The pore surface is ours, drawn over channels only, and is not
  written into the project.

**Workspaces and saving** (`workspace.md`)
- The workspace is asked for before anything opens, and everything
  lives in it. Every document has an entry.
- Opening what is already open raises its tab; two tabs are never over
  one file.
- `add_structure` de-duplicates by content, never by name.
- Changing workspace closes every tab. A workspace remembers its tabs.
- Save File converts, and never asks where.
- A save never destroys the last good file: every writer goes through
  `xtal/io/atomic.py`.
- An autosave is a side file, never the document: offered, never
  applied.
- Quitting asks before it stops anything.
- The degraded window (`workspace is None`) survives.

**Files** (`io.md`)
- The CIF carries the bonds; Export cleans. A foreign `_geom_bond` loop
  is not read as bonding.
- A ChemDraw drawing's double bonds and charges are the cell's,
  decided once over it, never over the view.

**The assistant** (`agent.md`)
- An agent edits through the same commands as a person. A refusal is a
  coded `Diagnostic`, never an exception. When a verb, parameter or
  code changes, the shipped skill changes in the same commit.

**The window** (`shell.md`)
- Structure edits go through `Document.apply(...)` with a `Change`
  flag, as one undo step. Never mutate a structure behind it.
- The undo history keeps what an undo needs and no more.
- A colour a person did not choose is worked out from the palette
  (`xtalapp.widgets.tone`).
- A panel never holds its column open: no `setMinimumWidth` on dock
  contents.
- A long operation over a selection is applied in one batch.

## Working in `mainwindow.py`

Outline it and its three mixins with `code-map` rather than reading
them whole, and put a new command beside its siblings. Refreshing is
split three ways on purpose; see `.claude/rules/shell.md`.

## Skills

`.claude/skills/` holds the workflows that are worth not re-deriving:

- **code-map**: outline a file (line, signature, first docstring
  sentence) or `--find` a definition, instead of reading the file.
  `python .claude/skills/code-map/outline.py xtalapp/document.py`.
  Use it before opening anything large.
- **plan-feature**: the shape a plan takes here: measure first, name
  the invariants, phases with files and test names, a run-app check,
  the docs to update. Planning only.
- **add-action**: a menu, toolbar or context-menu command, from
  `build_actions` to `Document` verb, enabling rules and tests.
- **add-module**: a calculation: a `MODULES` entry (runs and leaves a
  folder) or an `ENGINES` entry (energy and forces), with binaries,
  extras, dialogs, packaging and tests.
- **run-app**: launch the real window and drive it.
  `python .claude/skills/run-app/drive.py --scratch DIR --open FILE
  --action NAME --viewport-shot OUT.png`. The suite stubs the viewport
  and cannot press a button; this can. `--grab` screenshots one dock
  or dialog, `--list-actions` / `--list-docks` name things, and
  `--scratch` keeps your real preferences and workspaces out of it.
- **pure-move**: moving code between modules without changing
  behaviour. One seam per commit, green suite between steps.
- **ui-text**: every user-visible string out to a CSV for the user to
  reword, and applied back re-wrapped, with the tests that quote the
  old wording listed.
- **manual-writing**: the user manual in `docs/manual` (Sphinx +
  MyST): generated reference pages, scripted screenshots, one chapter
  per session.

## Planning documents

`docs/PLAN.md` is the architecture and the phases that built it;
`docs/TODO.md` is everything still owed -- the scheduled phases first,
in delivery order, then everything raised while using the app that is
not yet scheduled. An entry is **deleted when it ships, not ticked**.
Keep them current — they are how work survives between sessions.
