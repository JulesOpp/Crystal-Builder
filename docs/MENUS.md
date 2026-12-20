# The menu bar and the toolbar

**Approved and built**, all four sections, in the same phase that
wrote it.  It stays here as the record of *why* each bar reads the way
it does — the "Today" tables below describe what was replaced, not
what is there now.  What was built:

| Section | What changed | Where |
|---|---|---|
| § 1 | `build_menus` creates the Window menu; `build_docks` fills it | `menus.py:533`, `layout.py:162` |
| § 2 | Structure · Symmetry · Cell, then Measure · View, then Modules · Window · Help; the mouse modes are a submenu; Open Recent moved up | `menus.py:build_menus` |
| § 3 | The element combo sits with Add atom; Reset view and the axis views close the bar | `menus.py:build_toolbar` |
| § 4 | Nothing renamed, so nothing in the six files changed | — |
| § 5 | 2026-10: Structure regrouped with a Bonds and a Building blocks submenu; Select... → Advanced Selection...; Blender in File only; a periodic table beside the element box | `menus.py:build_menus`, `build_toolbar` |
| § 6 | 2026-10-04, the v1.0 review: sentence case throughout; builders lead Modules; the builders' names say what they build; Mirror the structure beside Reduce to P1; By element beside Same element; the mouse modes are Ctrl+1 to Ctrl+7 | `menus.py:build_menus`, `xtal/modules/*.py` |
| § 8 | 2026-10-27: a *Carbon builder* submenu (`Module.menu`) holds Fullerene..., Nanotube... and Disordered carbon (ZTC, schwarzite)..., which were *Build a ...* entries of three submenus; registry keys unchanged | `xtal/modules/registry.py`, `menus.py:build_modules_menu`, `docks/modules.py` |
| § 7 | 2026-10-12: Force Field gains *Frequencies and thermochemistry...* and *IR spectrum...*; the panel a *Thermochemistry...* button; Energy scan gains *Quasi-harmonic free energy...* | `xtal/modules/forcefield.py`, `ff_panel.py`, `xtal/modules/scan.py` |

Nothing was renamed, which is why § 4 cost nothing: every registry key
is the key it was, and the seven new tests in
`tests/test_app_shell.py` assert the new order rather than replacing
an old assertion.

One thing in it was not a matter of taste, and § 1 is that.

---

## 1. The defect: Window sat after Help

The menu bar read

> File · Edit · Select · Structure · Measure · Symmetry · Cell ·
> Modules · View · **Help** · **Window**

and the TODO entry asks for Help to be last.  It was not last, and no
file said to put Window after it.  The order was a side effect of the
construction order in `MainWindow.__init__`:

```python
menus.build_menus(self)          # mainwindow.py:132 -- through Help
menus.build_toolbar(self)
layout.build_docks(self)         # mainwindow.py:134 -- adds Window
```

`build_docks` ended with `menuBar().addMenu("&Window")`, because the Window menu is one toggle per dock and
the docks do not exist until it has built them.  `addMenu` appends, so
Window lands after everything `build_menus` had added — Help included.

That makes the menu bar's order a property of two files' *call order*
rather than of either file's contents, which is why it can be wrong
without any line looking wrong.

**Two ways to fix it.**

* **Insert Help last** — `build_docks` uses `insertMenu` to put Window
  before it, or `build_menus` re-inserts Help at the end.  Two lines,
  and it leaves the same trap: the next menu added by a third file
  lands after Help again.
* **`build_menus` owns the order; `build_docks` fills the menu.**
  ✅ *taken.*  `build_menus` creates every top-level menu,
  Window among them, in the order the bar should read:

  ```python
  window.window_menu = bar.addMenu("&Window")     # empty for now
  help_menu = bar.addMenu("&Help")
  ```

  and `build_docks` keeps the loop it already has, adding the dock
  toggles into `window.window_menu` instead of into a menu of its own.
  It is the same number of lines and it puts the whole order in one
  readable place — which is the property that was missing, not the
  position of one menu.

**Cost: none in the suite.**  Nothing asserted menu *order*.
`tests/test_ff_ui.py:171` asserts membership (`"&Modules" in titles`)
and `tests/test_modules_ui.py:107` asserts the Modules submenu list
equals the registry's labels; both survived the rearrangement
unchanged.  There is an order assertion now --
`test_the_menu_bar_ends_with_window_and_help` -- because the whole
point of § 1 is that the order should be something a file states
rather than something two files happen to produce.

---

## 2. The menu bar

### Before

| # | Menu | What is in it |
|---|---|---|
| 1 | File | new/open/samples, save file, export, export to draw ▸ (export to ChemDraft, export to ChemDraw (a dialog: style, depth cue, label colours, wedges, cell, hydrogens, file name; Send and Export Image's CDXML reuse its last choice), send to ChemDraft as CDXML, send .cif to ChemDraft greyed until ChemDraft reads it), export as STL, render in Blender, workspaces, close, close all, recent, preferences, quit |
| 2 | Edit | undo/redo, clipboard, delete, change element |
| 3 | Select | all/none/invert, same element, by element, grow |
| 4 | Structure | add atom/centroid/hydrogens/molecule, substitute hydrogens, fill pores, mark connection points, bonds, bond type, **and the six mouse modes** |
| 5 | Measure | measure selection, planes |
| 6 | Symmetry | find, set group, subgroup, standardise, primitive, Wyckoff, merge, invert, P1 |
| 7 | Cell | edit cell, supercell, slab, Niggli, Delaunay, wrap |
| 8 | Modules | one submenu per registered module -- or per `Module.menu`, which several share (Carbon builder: fullerene, nanotube, graphene, disordered carbon) -- a separator between `Module.group`s (energy · build · characterise · export) |
| 9 | View | style, show, clear charges and orbital, background, display range, boundary, projection, axis views |
| 10 | Help | log, feedback, check for updates, about |
| 11 | Window | one toggle per dock, reset layout |

### Now

> File · Edit · Select · **Structure · Symmetry · Cell** ·
> **Measure · View** · Modules · Window · Help

Three moves, and one rule behind all of them: **the menus that change
the crystal are together, the menus that change the picture are
together, and the menus that are about the application come last.**

* **Symmetry and Cell join Structure.**  All three edit the structure
  and land on the undo stack; Measure sits between them today and
  changes nothing.  A user who has just added an atom and wants to
  re-find the symmetry crosses one menu instead of three.
* **Measure joins View.**  Neither modifies the crystal: a distance,
  a plane, a style and a background are all things drawn on top of it.
  It is also where a user looks for Measure once they stop thinking of
  it as an edit.
* **Modules, Window, Help last.**  Modules is this application's
  Tools menu — it runs something and leaves a folder behind rather
  than editing what is open — and Tools · Window · Help is where every
  desktop application of this shape ends.  Help last is the entry's
  own requirement and § 1 is what makes it hold.

### Two moves inside a menu, worth taking with it

* **The six mouse modes leave Structure for a submenu.**  Select, Box
  select, Add atom, Add bond, Draw net and Measure are what the *mouse*
  does; they are checkable, they are already the middle of the toolbar,
  and as six flat entries under the bond commands they make Structure
  read as though a mode were an edit.  `Structure ▸ Mouse mode ▸ …`
  keeps the keyboard shortcuts, keeps the registry keys, and gives
  Structure a bottom that is all edits.  (`View` is the other candidate
  home and is worse: a mode decides what a click *does to the
  structure*, not how it is drawn.)
* **Open Recent moves up beside Open Sample.**  It is below Close
  today, at the far end of a menu whose top is where somebody opening
  a file is looking.

### Not done, and not owed

**Item 21, the Supercell rename, is withdrawn** rather than deferred.
`Cell ▸ Supercell...` builds a genuinely periodic supercell — a real
`na × nb × nc` cell, output in P1 (`xtal/commands/cell.py:71`) — so
"Non-periodic supercell" would name it for what the *other* control
does.  The non-periodic replication is the toolbar's a/b/c spins,
and those now read `cells a [1] b [1] c [1]`, which is the label the
entry was really asking for.

---

## 3. The toolbar

### Before

> Open · Save ║ Undo · Redo ║ Reset view ║ Select · Box select ·
> Add atom · Add bond · Draw net · Measure ║ Recalculate bonds ·
> `[element ▾]` ║ cells a `[1]` b `[1]` c `[1]`

Text buttons, eleven of them plus two widgets.  Two things are in the
wrong group and one thing that belongs on a toolbar is missing.

### Now

> Open · Save ║ Undo · Redo ║ **Select · Box select · Add atom ·
> `[element ▾]` · Add bond · Draw net · Measure** ║ Recalculate bonds
> ║ cells a `[1]` b `[1]` c `[1]` ║ **Reset view · a · b · c**

* **The element combo moves next to Add atom.**  Its own tooltip says
  "Element placed by Add atom" and it sits two controls away from that
  button, on the other side of a separator, beside Recalculate bonds —
  which it has nothing to do with.
* **Reset view moves to the right end, and brings the axis views with
  it.**  It is grouped with Undo and Redo today, which reads as though
  it undid something; Along a / b / c are the three commands a user
  presses as often as Reset view and they are on no toolbar at all.
  At the right end, next to the cell spins, the whole right-hand third
  of the bar is "what you are looking at" — which is also what the
  cell spins are.
* **Nothing is added or removed otherwise.**  A toolbar of eleven text
  buttons is already at the width where Qt starts folding the end of
  it into a chevron menu on a narrow window; the answer to that is
  icons, which is a separate piece of work with a separate cost (an
  icon set, and a decision about what happens to the labels).

**Width.**  The bar's size hint went from 1074 pt to 1214 pt, which
still fits a maximised window on a 15-inch screen (1512 pt) with room
to spare; below about 1214 pt Qt folds the right-hand end into a
chevron menu, as it already did below 1074.  The axis buttons are a
letter wide because a toolbar button shows the action's *icon text*:
`setIconText("a")` on the bar, `Along &a` still in the View menu.

**Cost: one line in the suite.**  `tests/test_reset_bonds.py:304`
reads the toolbar's actions and asserts `"&Recalculate bonds" in
on_bar` — membership, not position.  `tests/test_app_shell.py`'s new
label test finds the axis labels by their text.  Both survive any
reordering.

---

## 4. What renaming would cost, if any of this ever grows one

Rearranging is free.  **Renaming is the expensive half**, and it is
worth knowing which half of a rename is expensive before proposing
one.

Six test files assert on actions, and they split cleanly:

| Asserted | Where | What breaks |
|---|---|---|
| Action **text** | `test_reset_bonds.py:305` (`"&Recalculate bonds"`), `test_ff_ui.py:172` (`"&Modules"`), `test_modules_ui.py:107` (submenu labels = module labels), `test_context_menu.py:74`, `:143`, `:214` | A rename is the rename plus the literal in each of these |
| Action **keys** | `test_symmetry_ui.py:389` (`actions_["supercell"]`), `test_applog.py:188` (`"show_log"`) | Nothing, as long as the key stays |

So the rule for anything built from this document: **keep the registry
key when the label changes.**  A key is the name the whole application
uses — menus, toolbar, context menus, the log, saved shortcuts — and a
label is what one user reads.  `test_modules_ui.py:107` is the one to
watch, because it ties a *module's* label to the registry rather than
to a literal: renaming a module there is one edit and no test change.

---

## 5. The second pass (2026-10)

### Structure

> Add atom... · Add centroid... · Merge atoms · Change element... ║
> Add hydrogens... · Substitute hydrogens... ║ Insert molecule... ·
> Fill pores with molecules... · Interpenetrate... ║ **Bonds ▸** ·
> **Building blocks ▸** ║ Prepare for simulation... ║ Mouse mode ▸

* **Bonds ▸** holds Recalculate bonds, Reset bonds to automatic, Set
  Bond Type ▸, Bond rules... and Bonds follow the geometry.  Six bond
  entries in the middle of Structure were a list to read through.
  Recalculate bonds keeps its toolbar button and Reset bonds keeps
  Ctrl+B -- the same actions, so bonds are still recalculated only
  when somebody asks.
* **Building blocks ▸** holds the two Mark entries and Save as a
  building block..., which moved from File.
* **Change element...** moved from Edit, beside the other things that
  change which atoms there are.  Both moved entries are where they
  were in the context menus.

### Elsewhere

* Select ▸ **Advanced Selection...** was "Select...", a name that
  repeated its menu's.  Registry key `select_dialog` unchanged.
* **Export as STL and Render in Blender are in File only.**  They were
  also Modules ▸ Blender; both entries are `listed=False` now, and a
  module with nothing listed (`Module.listed`) has no submenu and no
  row in the Modules panel.  A missing Blender is said when Render is
  chosen, by `run_module_action`, and in Export as STL's form (§ 8).
* **The toolbar's periodic table** (`PeriodicTableToolButton`, a drawn
  glyph) sits after the element box: the pick goes in the box and the
  mouse goes to Add atom.  The words between the boxes ("cells", the
  axis letters, "along") take the toolbar buttons' font.

## 6. The v1.0 review (2026-10-04)

Registry keys are unchanged; only labels and order moved.

* **Sentence case everywhere** a label had drifted to title case:
  Select all, Select none, Advanced selection..., Show only selected,
  Show all, Export net for Systre..., Open workspace..., New
  workspace..., Show log file.  *Save File* stays: it is the name the
  conversion invariant is written about.
* **Modules: builders first**, then Porosity and PXRD, then the
  calculations -- building something is what a first visit is for.
  *Forcefield* is *Force Field*, as the panel is, and its panel entry
  is the module's own *Setup and atom types...*.  DFTB+'s entries lose
  the `DFTB+:` prefix their submenu already says, and its driver run
  is *Optimise (DFTB+ driver)...*.
* **Builders say what they build**: Build a framework (MOF)..., Build
  a molecule with the 2D sketcher... (it was *Molecule from SMILES*,
  from before the sketcher), Build an amorphous polymer....
* **Select**: Same element and By element sit together; Grow last.
* **Symmetry**: *Invert the structure* read too close to *Invert
  selection*; it is *Mirror the structure (change hand)*, beside
  Reduce to P1, the other entry that rewrites the structure.
* **Mouse modes**: Ctrl+1 to Ctrl+7 in toolbar order; the bare digits
  were already the views along a, b, c.

## 7. Thermochemistry (2026-10-12)

* **Modules ▸ Force Field** gains *Frequencies and thermochemistry...*
  and *IR spectrum...* after the panel's three entries.  They are
  ordinary registry runs (`forcefield.thermo`, `forcefield.infrared`)
  with a run folder, a worker and Stop, and one dialog
  (`ThermoDialog`) that opens on the panel's engine.
* **The Force Field panel** gains a *Thermochemistry...* button on a
  row of its own under Single point, Optimise and Pause -- four in
  one row would hold the dock wider than its column allows -- and
  greyed while an optimisation runs.
* **Modules ▸ Energy scan** gains *Quasi-harmonic free energy...*
  after *Bulk modulus...*, in the same scan dialog.

## 8. Multi-color printing (2026-11-21)

* **File ▸ Export as STL...** is one form for one color and several:
  `print3d.export`, `listed=False` like the Blender entries.  A
  *Colors* spin box at the top, 1 to 16, chooses: at 1 it runs
  Blender's `blender.export-stl` unchanged (still there for `xtal
  run`), at 2 or more our own 3MF of a body per color, which needs no
  Blender.  Its form is `PrintExportDialog`: the generated fields,
  *Remesh* shown only at 1, *Bonds* and a table of the elements
  present and one of the atom groups, each with a color, only at 2 or
  more; the path's suffix follows the count.  Every row and the
  *Bonds* box offer exactly *Color 1* to *Color N*; lowering the count
  sends a row above it back to its default (metals 2, the rest 1).
  Without Blender the form still opens, says so, and keeps Run off
  until Colors is 2 or more.  It began as a *Two-color printing* tick
  box, and there was briefly a separate *Export for Two-Colour
  Printing...* entry; both were replaced before they shipped, and the
  feature is spelled *color*.
