# Reciprocal space: the zone, its high-symmetry paths, and their coordinates

## Context

A user wrote (2026-11):

> "...reciprocal lattice and Brillouin zone calculations, the ability to
> select high-symmetry paths, and the option to display the coordinates
> of high-symmetry points along the selected path ... similar to
> XCrySDen, but with a completely redesigned, more modern, and
> user-friendly interface."

Most of the core already exists, but it is hidden inside one dialog.
`xtal/analysis/kpath.py` builds the first zone (a Voronoi cell, tested
on fcc, cubic and quartz), reads ASE's path for the cell, parses
`"GXWKGL,UX"`, and samples DFTB+ `Klines`. `xtalapp/widgets/brillouin.py`
is a QPainter zone you can drag to rotate. Both are reached only through
DFTB+ ▸ Band structure (`dftb_run.BandStructureDialog`) and the band
results block (`report.Zone`). What is missing:

1. a reciprocal-space tool of its own;
2. a path that comes from the crystal's symmetry rather than the cell's
   shape;
3. the coordinates shown and written out for the codes people use.

Decisions taken with the user (2026-11-16):

- **Its own window.** Cell ▸ Reciprocal space…, a non-modal window like
  the refinement workbench, not a dock.
- **HPKOT through seekpath is the default.** ASE's Setyawan–Curtarolo
  is kept as a choice in a box.
- **Export to all of these:** QE `crystal_b`, VASP line mode, DFTB+
  `Klines`, phonopy `BAND`, CASTEP `BS_KPOINT_PATH`, CP2K `KPOINT_SET`,
  and CSV or the clipboard.

## What is actually there — measured

Measured on 2026-11-16 with
`scratchpad/measure_kpath.py`, using seekpath 2.2.1, spglib 2.7.0 and
the ASE in /opt/anaconda3.

| Structure | Declared | ASE (lattice only) | seekpath @1e-5 | seekpath @0.05 Å | ASE path | seekpath ms | zone ms |
|---|---|---|---|---|---|---|---|
| halite, conventional | Fm-3m | **CUB** | cF2 | cF2 | ΓXMΓRX,MR | 19 | 4 |
| MOF-5 | Fm-3m* | **CUB** | cF2 | cF2 | ΓXMΓRX,MR | 25 | 2 |
| HKUST-1 | Fm-3m | **CUB** | cF2 | cF2 | ΓXMΓRX,MR | 27 | 4 |
| MFU-4l | Fm-3m | **CUB** | **oP1** | cF2 (from 0.01) | ΓXMΓRX,MR | 31 | 3 |
| NiHITP | P6/mmm | HEX | hP2 | hP2 | ΓMKΓALHA,LM,KH | 4 | 6 |
| ZIF-8 (P1 file) | P1 | TRI | aP2 | mC3 | — | 3 | 3 |
| CFA-1 | — | HEX | **refused**: "too close distance between atoms" | | | — | — |

\* as read by `read_cif` from the shipped sample.

seekpath's points carried back into the user's conventional halite cell
come out right: X (½,0,½)prim becomes (0,1,0) in the cell's reciprocal
fractions, and K becomes (¾,¾,0). Importing seekpath costs 0.36 s, and
it is pure Python on top of spglib (already a core dependency), under
the MIT licence.

Decisions that follow:

1. **ASE alone is wrong for a centred cell given in its conventional
   setting.** ASE reads only the metric, so every F-centred sample above
   gets the simple-cubic path. That path is the zone of the conventional
   *cell*, folded, and not the crystal's zone. The default has to read
   the space group from the atoms, which is what HPKOT does.
2. **symprec is `p1.SPECIAL_POSITION_TOL` (0.05 Å), not seekpath's
   1e-5.** At 1e-5, MFU-4l is found as oP1, because its four-decimal
   coordinates are off by more than that. The app already says a site
   is where its coordinates say "to the precision they were written
   at" (see the special-position invariant). Reusing that tolerance
   keeps one answer to "what is this crystal's symmetry". When the
   group found differs from the declared one, the window says so.
3. **The spglib cell is the app's own** (`symmetry._spglib_cell`): it
   handles occupancy, and markers are held back first
   (`markers.hold_back`). An `X` is not chemistry and would break the
   symmetry.
4. **A refusal falls back, and says so.** CFA-1 is refused by spglib.
   The window then shows the lattice-only path (ASE's, or the zone with
   Γ alone when the `ase` extra is missing), and says that the atoms
   could not be read for symmetry, with *Prepare for simulation* as the
   remedy.
5. **Cost is not an issue.** Everything is in milliseconds on 648
   atoms, so there is no `limits` entry, no worker, and a recompute on
   every structure change.

## The invariant this adds

**A k-point's coordinates are written together with the cell they
belong to.** A point is held in two bases: the standard primitive cell
(HPKOT's) and the cell the tab holds. In the conventional halite cell,
fcc X is (0,1,0), which is a reciprocal lattice vector of that cell and
so equivalent to Γ. A band calculation run there is correct for that
cell but folded. So:

- every table and export names its basis: *this cell (8 atoms,
  conventional F)* or *standard primitive cell (2 atoms)*;
- exporting in the primitive basis also writes that primitive cell
  (CIF, POSCAR or a QE `CELL_PARAMETERS`/`ATOMIC_POSITIONS` block),
  so the coordinates never travel without their cell;
- when the cell in front is not primitive, the window says the bands
  in its basis are folded, in warning tone (`tone`).

This goes into CLAUDE.md next to the other invariants.

## Other invariants kept

- **xtal imports no Qt.** All the crystallography goes in
  `xtal/analysis/kpath.py` and a new `kpath_formats.py`. The window only
  presents it.
- **Nothing here changes the structure.** The window holds no undo
  step. The one action that leads to a new structure, *Open the
  primitive cell*, files a new entry through
  `Workspace.adopt_build`-style filing and opens a new tab. The tab in
  front is left as it is, so its bonds, hidden atoms and groups are
  never at stake.
- **Dummy atoms are held back at the door** (decision 3).
- **Bonds are untouched.** The primitive cell that gets written is
  built from `KPath.primitive` and `to_cell`, and not by
  `symmetry.standardize(to_primitive=True)`, whose cell is another one
  for some lattices (see *What Phase 1 found different*); it perceives
  no bonds.
- **A panel never holds its column open.** This is a window, not a
  dock, so the rule does not apply, but the tables still sit in
  `docks.scrolling`.
- **The agent edits through the same commands.** The new verb only
  reads, so it joins `agent_host.READ_ONLY` and is answered even during
  a calculation.

---

## Phase 1: the path comes from the crystal (`xtal/analysis/kpath.py`)

- Add seekpath to the core dependencies in `pyproject.toml`
  (`seekpath>=2.1`), with a comment giving its licence and the
  spglib-only reason. It is imported lazily inside `kpath`. Check that
  PyInstaller picks it up and add a `kpath` line on rutile to
  `--selftest`.
- Add `CONVENTIONS`, a small registry: `hpkot` (seekpath) and
  `setyawan-curtarolo` (ASE, available only when `kpath.installed()`).
  Each entry has a label, an availability and a citation string.
- Add `KPath`, frozen, extending `BandPath` (which keeps its `points`
  and `runs`):
  - `primitive` (a Lattice) and `to_cell` (an exact rational 3×3
    matrix, taken from seekpath's `primitive_transformation_matrix`
    and the conventional transform rather than from Cartesian
    rotation);
  - `bravais` (for example `cF2`), `group_found`, `group_declared`;
  - `notes` (folded cell, group mismatch, fallback used);
  - `in_basis("cell" | "primitive")`, which returns the points in that
    basis.
- `special_path(structure, convention="hpkot", time_reversal=True,
  symprec=p1.SPECIAL_POSITION_TOL) -> KPath`. It holds markers back,
  uses `symmetry._spglib_cell`, falls back as in decision 4, and leaves
  `band_path(lattice)` untouched for its current callers.
- `ReciprocalLattice.of(lattice, two_pi)`: the vectors, lengths,
  angles and volume, plus the zone's volume.
- `vertex_table(kpath, basis, density)`: for each vertex of the path,
  its label, fractional k, Cartesian k (1/Å, 2π included), cumulative
  distance and the number of samples to the next vertex. It reuses
  `positions()`.
- Tests (`tests/test_kpath.py`, all headless):
  - `test_a_conventional_fcc_cell_gets_the_fcc_path_not_the_cubic_one`:
    halite gives cF2 with an L. Breaks if ASE's metric-only path comes
    back as the default.
  - `test_fcc_x_in_the_conventional_basis_is_a_reciprocal_lattice_vector`:
    (0,1,0), and the folded note is set.
  - `test_every_point_maps_back_to_the_same_cartesian_k`: on rutile,
    quartz, halite and dry ice, a point in the cell basis and in the
    primitive basis is the same vector up to the standardising
    rotation.
  - `test_mfu4l_is_found_fm3m_at_the_written_precision` (slow). Breaks
    if symprec goes back to 1e-5.
  - `test_a_marker_does_not_lower_the_symmetry`: an `X` at a general
    position in halite still gives cF2.
  - `test_a_structure_spglib_refuses_falls_back_and_says_so`: CFA-1.
  - `test_a_found_group_unlike_the_declared_one_is_a_note`.
  - `test_without_time_reversal_a_polar_crystal_gets_the_longer_path`:
    quartz.
  - `test_the_reciprocal_lattice_times_the_real_one_is_two_pi`.
- Size: M.

## Phase 2: the formats (`xtal/analysis/kpath_formats.py`)

- A registry of `PathFormat(key, label, extension, write(table, cell)
  -> str)`, one entry for each of `qe`, `vasp`, `dftb`, `phonopy`,
  `castep`, `cp2k` and `csv`. Each header comment names the basis and
  the cell. A jump (`U|K`) is written the way each code reads one:
  - QE: a zero weight on the last point of a run;
  - VASP: pairs, so a jump comes out naturally;
  - phonopy: a comma in `BAND`;
  - CASTEP: `BREAK`;
  - CP2K: one `KPOINT_SET` per run;
  - DFTB+: the existing `KLines` (one point that starts the run).
- `write_with_cell(path_format, structure, kpath, basis, out_dir)`. In the
  primitive basis it also writes the primitive cell, through
  `export.for_export` so that markers and net edges are cleaned out.
- Tests (`tests/test_kpath_formats.py`): golden text for halite's
  primitive path in every format
  (`test_each_format_writes_halites_path_as_its_code_reads_it`);
  `test_a_jump_is_a_break_in_every_format`;
  `test_a_primitive_basis_export_writes_its_cell_beside_it`;
  `test_the_header_names_the_basis`. One round trip where a reader
  exists: phonopy parses its own `BAND` string, and ASE reads the VASP
  `KPOINTS`.
- Size: M.

## Phase 3: the zone view grows up (`xtalapp/widgets/brillouin.py`)

Still QPainter: tests stay GL-free, and the zone is a few dozen
polygons.
- Faces drawn back to front with low alpha, and hidden edges dashed.
- The arrows b1, b2 and b3 are labelled and can be turned off. The
  zone of the cell as it is (folded) can be drawn as a second wireframe
  inside the crystal's zone. The wireframe is what makes folding
  visible.
- Points are markers with labels. Hovering one shows its coordinates
  in both bases. **A click appends it to the path** (XCrySDen's
  gesture), shift-click starts a new run, and Backspace removes the
  last point. Emits `pathEdited(runs)`.
- View along b1, b2, b3 or Γ→a selected point, and save as PNG or SVG
  (extending `save_zone`).
- Tests (`tests/test_brillouin_view.py`, gui):
  `test_clicking_a_point_appends_it_to_the_path`,
  `test_shift_click_starts_a_new_run`,
  `test_hover_names_the_point_and_both_coordinates`,
  `test_the_folded_zone_is_drawn_only_for_a_non_primitive_cell`. The
  existing DFTB+ dialog tests stay green.
- Size: M.

## Phase 4: the window (`xtalapp/reciprocal/window.py`), Cell ▸ Reciprocal space…

Wired by `add-action`: `reciprocal_space` under Cell, after the
reductions. It is opened through `windows.present` and follows the
document it was opened over.
- Left: the zone view. Right, top to bottom:
  - **Lattice**: real and reciprocal vectors, a 2π toggle (off is the
    crystallographic convention, as in `Lattice.reciprocal`), and the
    volume of the BZ.
  - **Symmetry**: the group found or the declared one, the Bravais type
    (`cF2`), the convention box, the time-reversal tick, and the notes
    line in warning tone.
  - **Path**: the text field (`GXWKGL,UX`, using the existing parser),
    *Recommended*, and *Add point…* for a custom named point given in
    either basis.
  - **Points** table: label, fractional, Cartesian, distance, samples.
    A basis box (*this cell* / *standard primitive*) and a density
    spinbox. Selecting a row highlights the point.
  - Buttons: **Export…** (format box, with the cell written beside it
    when needed), **Copy** (CSV), and **Open primitive cell** (a new
    entry and tab; this tab is left alone).
- It recomputes on `structureChanged` for its document (a few ms) and
  closes with the document's tab.
- Tests (`tests/test_reciprocal_window.py`, gui, stub viewport as in
  `test_open_once.py`):
  - `test_reciprocal_space_opens_over_the_tab_in_front`;
  - `test_editing_the_cell_redraws_the_zone_without_an_undo_step`;
  - `test_the_basis_box_changes_every_coordinate_and_the_note`;
  - `test_a_custom_point_can_be_put_on_the_path`;
  - `test_export_in_the_primitive_basis_writes_the_cell_too` (patch the
    file dialog);
  - `test_open_primitive_cell_leaves_this_tab_unchanged`;
  - `test_the_window_closes_with_its_document`.
- Size: L.

## Phase 5: one path everywhere (DFTB+, results, CLI, agent)

- `dftb_run.BandStructureDialog` gains the convention box and uses
  `special_path`. **DFTB+ runs on the cell as it is**, so its points
  stay in the cell basis. For a non-primitive cell the dialog shows the
  folded note and a *Reduce to primitive cell* button that runs the
  existing `primitive` action. `report.Zone` records the convention.
  (This changes the default path for centred conventional cells, as
  settled below.)
- CLI: `xtal kpath FILE [--convention] [--basis cell|primitive]
  [--format qe|…] [--density] [--out DIR]`, which prints the vertex
  table by default.
- Agent: a read-only verb `band_path` on `Session`, an MCP tool in
  `tools.py`, an entry in `READ_ONLY`, and changes to the skill,
  `mcp.md` and `diagnostics.md` in the same commit. New diagnostic
  codes: `SYMMETRY_UNREADABLE` (the fallback) and `FOLDED_CELL`.
  `test_agent_skill.py` will hold them.
- Tests: `test_the_band_dialog_offers_both_conventions`,
  `test_xtal_kpath_writes_quantum_espresso_crystal_b`,
  `test_band_path_is_answered_while_a_calculation_runs`.
- Size: M.

## Phase 6: a layer's path stays in its plane

Asked for: graphene, NiHITP and slabs get a 2D path (Γ–M–K–Γ on a
hexagonal sheet) and a 2D zone. Designed 2026-12-12 on what follows.

### What is a layer — measured

The widest empty spacing between lattice planes, over every plane of
the crystal (markers held back), in all 56 shipped samples and some
built for it:

| Structure | Widest empty spacing | Planes with over 2.5 Å |
|---|---|---|
| graphene (sample, and the builder's) | 20 Å, 15 Å | 1 |
| slabs, 15 Å of vacuum: NaCl, Si, rutile, Cu, MFI, HKUST-1, NiHITP | 15.0–18.2 Å | 1 at 5 Å |
| graphite, NiHITP, black P, 2H-MoS₂ | 3.36, 3.24, 3.11, 2.98 Å | 1 |
| CsCl, NaCl | 2.92, 2.81 Å | 6, 3 |
| Bi₂Te₃ | 2.92 Å (and 2.61 Å between its sheets) | 4 |
| every framework and zeolite | under 1.75 Å | 0 |
| a chain, and a molecule, in a box | 13–20 Å | 36, 425 |

1. **The atoms' positions decide, and the bond graph is not asked.**
   The graph says SIFSIX-1-Cu is 2-periodic (its long Cu–F bonds are
   not perceived) though there is nothing between its "sheets" to see;
   and a file just read has no stored graph, so `xtal kpath` and the
   window would have disagreed about one crystal.
2. **A layer has one plane with 5 Å or more of nothing beside it**
   (`VACUUM`): wider than any contact (3.4 Å), narrower than any vacuum
   somebody puts in. More than one such plane is a chain or a molecule
   in a box, and no layer. **A stack of sheets has one plane with
   2.5 Å or more** (`STACKED`). All planes are looked at, not the
   three faces of the cell, so the vacuum may lie along any axis or
   none of them. It costs 0.8 s on MIL-101 (16 000 atoms), most of it
   in hundreds of planes a small sample of the atoms rules out.
3. A stack the rule misses (Bi₂Te₃, or sheets that interlock) is
   refused with the reason; it keeps its 3D path.

### The path

4. **The convention is HPKOT's own**: the points and segments of its
   path that lie in the plane of the layer, with HPKOT's letters. A
   letter is then one vector whichever path is shown, the paper to
   cite is the one already cited, and seekpath is the test of our
   table: the path it gives for a sheet of each lattice, less what
   leaves the plane.

   | Lattice | Type | From | Points | Path |
   |---|---|---|---|---|
   | oblique | mp | mP1 (unique axis up) | Γ Y₂ A B, corners H H₂ H₄ | Y₂–Γ–A, Γ–B in HPKOT's order |
   | rectangular | op | oP1 | Γ X S Y | Γ–X–S–Y–Γ |
   | centred rectangular | oc | oC1 | Γ Y S, corners Σ₀ C₀ | Γ–Y–C₀, Σ₀–Γ–S |
   | square | tp | tP1 | Γ X M | Γ–X–M–Γ |
   | hexagonal | hp | hP2 | Γ M K | Γ–M–K–Γ |

   a ≤ b in the two rectangular ones and the oblique one, which is
   obtuse, so a name does not depend on how the cell was written.
5. **It is a third entry of `CONVENTIONS`** (`layer`), and not a
   second function: everything Phase 5 did reads that registry. The
   default becomes `auto`: `layer` where there is vacuum, `hpkot`
   otherwise, so nothing changes for a crystal, and HPKOT's 3D path
   of a layer is one choice away.
6. **The 2D lattice is read from the atoms.** The translations are the
   ones Phase 1 already finds (`to_cell`), the in-plane ones picked
   out by whole-number arithmetic. The rotations are spglib's, of the
   crystal for a stack; of the layer **stood on its own with c
   straight up** for one in vacuum, because a leaning c, which is
   nothing physical there, makes graphene triclinic.
7. **In the plane is Cartesian.** Where the cell's third edge is along
   the normal the third fraction is 0. Where it leans, the fraction
   that keeps k in the plane is not 0, and a note says why. In a stack
   that leans (ABC graphite) the zone-edge points are one sheet's
   special points and not the stack's, which is also said.
8. `to_cell`, the folding note and the primitive cell work as in 3D:
   the standard primitive cell is the 2D one with the shortest edge
   out of the plane third. Two sheets to a cell in separate vacuum
   fold too.
9. Atoms spglib refuses: the type is of the cell's shape in the plane,
   `fallback`, with the note. ASE is not needed for it.
10. `KPath.sheet` (the plane and the gap) is filled for every path, so
    the window can offer the 2D one over a stack and grey it out
    elsewhere. `KPath.zone(basis)` is the zone to draw, flat for a
    layer; `report.Zone.plane` records it.

### Tests

- `tests/test_kpath_layers.py`: what is a layer (every row of the table); the
  five lattices against seekpath; corners are equidistant from three
  lattice points; vacuum along a, b, c and a diagonal plane give one
  path; a leaning cell stays in the plane; supercell, centred cell and
  doubled c fold; a marker in the vacuum; spglib's refusal; a crystal
  gets exactly the path it had.
- `tests/test_kpath_formats.py`: each format on graphene; the band
  structure in miniature across both cells.
- `tests/test_brillouin_view.py`, `test_reciprocal_window.py`,
  `test_dftb_bands.py`, `test_cli.py`, `test_agent_session.py`: each
  door on a layer, a stack and a crystal.

Size: M.

---

## Verification (end to end)

```bash
python .claude/skills/run-app/drive.py --scratch $SCRATCH \
  --open resources/samples/MOF-5.cif --action reciprocal_space \
  --grab ReciprocalSpaceWindow --viewport-shot zone.png
```

The screenshot must show:

- the truncated octahedron (fcc) and not a cube;
- the folded cubic wireframe inside it;
- Γ, X, L, W, K and U labelled;
- the Points table with a basis box and the folded-cell note.

Then switch to the primitive basis, *Export…* to QE, and check that
`K_POINTS crystal_b` and the primitive cell were both written. Repeat
on NiHITP (hexagonal prism) and CFA-1 (the fallback note).

Per phase:

```bash
python -m pytest -q -n0 tests/test_kpath.py tests/test_kpath_formats.py
```

and the GUI files for that phase. The full suite runs once at the end
with `-n 3`.

## Docs

- CLAUDE.md:
  - the new invariant ("A k-point's coordinates are written together
    with the cell they belong to", and symprec = the special-position
    tolerance);
  - `xtal/analysis/kpath*.py` and `xtalapp/reciprocal/` in Layout;
  - seekpath as a core dependency.
- docs/MENUS.md: Cell ▸ Reciprocal space….
- docs/TODO.md: schedule the phases under
  *Scheduled*, and delete each section as it ships.
- The manual: a short "Reciprocal space" chapter with one scripted
  screenshot (`manual-writing`).
- The agent skill: `band_path` and the two codes.
- Release notes: credit the user's suggestion.

## Suggested order

1. Phase 1 (the folded-cubic problem is what is wrong; everything
   else is missing).
2. Phase 2.
3. Phase 3.
4. Phase 4.
5. Phase 5.
6. Phase 6.

One commit per phase, on `features/reciprocal-space` from main.

## Settled on 2026-12-12

The two questions this plan left open, answered by the user:

1. **The DFTB+ band dialog's default on a centred conventional cell**
   becomes the crystal's own HPKOT path, in the cell's basis, with the
   folded note and a *Reduce to primitive cell* button (Phase 5).
2. **Phase 6 (2D paths for layers) is wanted**, after Phase 5.

## What Phase 1 found different

Shipped 2026-12-12. The table above was measured again and holds:
halite, MOF-5, HKUST-1 and MFU-4l are CUB to ASE and cF2 to seekpath
at 0.05 Å (MFU-4l oP1 at 1e-5), X is (0,1,0) and K (¾,¾,0) in the
conventional cell, and CFA-1 is refused at every tolerance. ZIF-8 (the
P1 file) does have an ASE path, XΓY,LΓZ,NΓM,RΓ, where the table has a dash.
What was wrong or missing:

1. **`symmetry.standardize(to_primitive=True)` is not always HPKOT's
   primitive cell**, and this plan said to write that one (corrected
   under "Other invariants kept"). It is spglib's. Over the structures seekpath ships, the two
   are the same cell for every lattice but mC, oA and aP; there the
   axes differ, and points in HPKOT's basis beside spglib's cell are
   wrong. ZIF-8's shipped file is one of these (mC3). Phase 2 has to
   write `KPath.primitive`: `to_cell` (T) takes a position there,
   `x_primitive = T x_cell`, modulo 1 with the copies merged.
2. **`to_cell` is whole numbers, not only rational**, since an edge of
   the cell is always a lattice vector of the crystal. It is taken
   from spglib's `transformation_matrix` and the standard and primitive
   lattices, which share one Cartesian frame, rather than from
   `primitive_transformation_matrix`: seekpath re-reduces a triclinic
   cell and gives no matrix for it.
3. **HPKOT has a point called G besides Γ**, in tI2 and mC2, and the
   app writes Γ as `G`. HPKOT's is `G_1` here, shown as G
   (`kpath.pretty`); a format that writes labels (Phase 2) has to do
   the same.
4. **Setyawan-Curtarolo is read off the primitive cell too**, so
   choosing it gives halite ASE's FCC path and not the simple-cubic
   one. Its `bravais` is in ASE's words (`FCC`, `MCLC3`).
5. **seekpath imports `packaging` and does not declare it**, so that is
   a core dependency as well, and it asks `importlib.metadata` for
   spglib's version, so the bundle carries spglib's `dist-info`.
6. seekpath's `EdgeCaseWarning`, for a lattice on the border between
   two shapes of zone, becomes a note beside the folded one.

## What Phase 2 found different

Shipped 2026-12-12. Each jump was checked against the code's own
reader (QE's `generate_k_along_lines`, DFTB+'s `parser.F90`, CP2K's
`bs_build_kpath`, phonopy's settings parser) or manual (VASP's wiki,
CASTEP's `.cell` page), and the plan had all of them right. The rest:

1. **`write_with_cell` takes the structure as well**, since a `KPath`
   holds no atoms, and returns `Written(path, cell)`. The cell is
   `None` in the cell's own basis. `primitive_structure(structure,
   path)` is the cell by itself, for Phase 4's *Open primitive cell*;
   a structure edited since the path was read is refused.
2. **The proof is a band structure in miniature**: a Gaussian hopping
   between every two atoms, whose levels in the primitive cell at its
   own k have to be levels of the given cell at the k the path gives
   that one. It passes for all of seekpath's example lattices, and
   *fails* for spglib's primitive cell of a C-centred monoclinic
   crystal, so it tells the two apart.
3. **ASE does not read line-mode `KPOINTS`** (it takes "Reciprocal",
   the fourth line, for a k-point). The round trip is pymatgen's, and
   phonopy's for `BAND`; both run in a subprocess.
4. **phonopy reads `BAND` in its own primitive cell**, which it may
   put on other axes, so the file says `PRIMITIVE_AXES = 1 0 0 0 1 0
   0 0 1` and the cell beside it is the unit cell to give it.
5. **VASP, phonopy and CP2K take one count for many segments.** They
   get the longest segment's, so nothing is coarser than asked.
   CASTEP takes a spacing in units of 2π/Å, by its current manual;
   older pages say 1/Å, which would make the path finer.
6. **A CSV has no comments**, so its basis is a column.
7. **No file is called `KPOINTS` or `POSCAR`**: an export into a
   calculation's folder would replace the one it ran with. They are
   `<stem>_KPOINTS` and `<stem>_primitive.vasp`. VASP and phonopy get
   a POSCAR, DFTB+ a `.gen`, the others a CIF.
8. Files are ASCII. Γ is `GAMMA` and HPKOT's own G is `G`; phonopy
   gets mathtext. A prime is spelled out for CP2K, where a quote opens
   a string, and for phonopy, whose `band.yaml` puts labels between
   single quotes.

## What Phase 3 found different

Shipped 2026-12-12.

1. **Clicking edits the path only where the view was made editable**
   (`set_editable`, off by default). The band dialog's path is its
   text box and the results block's is what was run, and neither
   listens to `pathEdited` yet. Phase 4 and 5 turn it on.
2. **The zone is turned into the frame of the cell in front**: the
   primitive vectors are `inv(to_cell).T @ cell`, not
   `KPath.primitive`, which is in the convention's frame. The arrows
   b₁ b₂ b₃ are the cell's, like the a b c triad.
3. **`brillouin_zone` was wrong for a strongly sheared cell**: it looked
   for neighbours within two steps of the cell's own vectors, and the
   zone of a cell sheared three edges over came out 1.6 times too
   large, five edges 6.8 times. Such a cell's folded zone would have
   stuck out of its crystal's. It reduces the vectors first now
   (spglib's Niggli reduction).
4. **No fixed view suits every crystal**, since a path's points are
   all in one wedge of the zone. The first view is chosen to keep the
   points and arrows apart on the near side; a view turned by hand is
   never changed, and `reset_view` goes back to the chosen one.
5. **"Along b₁" has the viewport's sense**, as *Along a* has: b₁ runs
   away from the eye. Γ→a point is the same, the point behind Γ.
6. The views, the two ticks and *Save the picture…* are on the view's
   right-click menu, so the band dialog and the results have them too.
7. **Two of HPKOT's names can be one point** (ZIF-8's mC3 has I₂ and
   K₄ together); the one the path visits is drawn on top and is the
   one clicked.
8. A picture somebody saves is on white in any theme; a run folder's
   keeps the window's colours, as the plots beside it do.

## What Phase 4 found different

Shipped 2026-12-12.

1. **One basis box governs the whole window**, at the top, not the
   points table alone: the lattice, the arrows and the triad on the
   zone (`BrillouinView.set_basis`), the points and the export. Two
   tables of two cells under one b1 is the mistake the invariant is
   there for.
2. **Symmetry and Path come before Lattice**, since the path is what
   the window is opened for and the lattice table pushed it under the
   fold.
3. **The crystal is read again 120 ms after the last edit**, not on
   each `structureChanged`: a drag announces every step. Anything that
   writes calls `catch_up()` first, and a hidden window waits until it
   is shown. A reading of MFU-4l is 70 ms.
4. **A path of one's own survives an edit** while the Bravais type is
   the same and its points are still there; otherwise the recommended
   one comes back and the status bar says so. A custom point is kept
   as it was given, number and basis, and read again in the new cell.
5. **A custom point's name is one letter and a number** (`P`, `K1`):
   a path is names run together, so a point called GX would be what G
   then X had meant.
6. A path with a lone point, or text that is not a path, greys Export
   and Copy and says why; the last good path stays drawn while one is
   being typed.
7. Export asks for a folder, not a name, so it asks before it replaces
   a file there (`kpath_formats.file_names` says which).
8. **Where the atoms cannot be read the path is ASE's** whichever
   convention was chosen, so the citation shown is Setyawan and
   Curtarolo's and the convention box is greyed.
9. docs/MENUS.md is the record of a redesign and not a live map, so it
   was not touched. The manual has a section on the Cell page rather
   than a chapter of its own.

## What Phase 5 found different

Shipped 2026-12-12.

1. **The `primitive` action reduces nothing on MFU-4l**: it detects at
   1e-5 Å. The dialog's button runs the same command at the tolerance
   the folding was counted at (0.05 Å); the menu is unchanged.
2. **`report.Zone` records `to_cell` and the Bravais type too**: X of a
   conventional fcc cell is outside that cell's own zone, so the results
   draw the crystal's round it. An old report has the defaults.
3. The band entry no longer needs ASE, only its second convention does.
4. `KPath.whose` and `.citation` hold the rule for a fallback path.
5. `xtal kpath` refuses a primitive-basis format with no `--out`, having
   nowhere to put the cell, and an existing file without `--force`.
6. Run with real DFTB+ on silicon: along the path every level of the
   primitive cell is one of the conventional cell's, to the digits
   printed.

## What Phase 6 found different

Shipped 2026-12-12.

1. **No table of our own was needed, only HPKOT's less what leaves
   the plane** (decision 4), and no second function: `layer` is a third
   entry of `CONVENTIONS`, so every door had it by asking for `auto`.
2. **Two of seekpath's own example crystals are sheets**: oP1 CuO₂
   (5.96 Å of nothing) and oF3 PbSe (9.09 Å). They get the layer path
   by default, and the test that holds us to seekpath asks for `hpkot`
   by name.
3. **Not offered**: Bi₂Te₃, whose van der Waals gap is no wider than
   several others of its planes, and stacks whose sheets interlock.
   They keep the path of the crystal.
4. **The box and its hint are one module** (`xtalapp/reciprocal/
   choice.py`) for the window and the band dialog. Automatic's entry
   says what it comes to, and Layer is grey, with the reason, where
   there are no sheets.
5. **`KPath.centric` replaced the window's own inversion test**: in
   the plane a two-fold axis along the normal does what an inversion
   centre does in space, so *Time reversal* is moot for a layer that
   has either.
6. **The flat zone is measured as an area** (1/Å²), is seen from above
   when it opens, and its reciprocal vector along the normal is not
   drawn: it would point at the reader.
7. Checked on 80 slabs cut from the simple samples along six planes,
   each again in two other cells, sheared and doubled at random: the
   same lattice, the same points and the folding the cell implies, all
   five plane lattices among them.
