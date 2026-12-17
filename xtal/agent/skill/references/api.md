# The session API

Every verb below is a method of `xtal.agent.Session`. The heading gives
the exact parameter names; a test checks each one against the installed
code, so if `help_for("verb")` and this page ever disagree, the page is
out of date. Trust `help_for`.

Conventions:

- **Sites** are indices into the asymmetric unit (`inspect().sites`,
  field `index`). An edit of a site edits every atom of its orbit.
- **Atoms** are indices into the P1 cell (`session.cell`); each site row
  of `inspect()` carries `first_atom`.
- Coordinates are fractional (`frac`) unless a parameter says `cart`,
  which is Cartesian in Å.
- Every verb that changes the structure is **one** undo step, and
  returns a `VerbResult`. `ok=False` means nothing was changed.
- Bonds are perceived afresh only by `recalculate_bonds()` and by the
  verbs that rebuild the cell into a different set of atoms
  (`supercell`, `find_symmetry`, `standardize`, `set_space_group`,
  `prepare`). Every other verb leaves the bond graph as it was, and
  `slab` carries it, losing only the bonds its surfaces cut.

## Getting a session

### `open(path, workspace)`

A classmethod. Opens a structure file (CIF, POSCAR, XYZ, PDB …) or a
`.xtalproj` project. With `workspace`, the file is **copied into** the
workspace and the session follows the copy; the original is recorded in
`structure.meta["source"]`. A file already inside a workspace is used
where it is, and naming another workspace for it says
`WORKSPACE_IGNORED`. A project keeps its view and selection through a
save.
`session.opened` is the open's own `VerbResult`: opening a CIF whose
entry already holds a saved project carries `PROJECT_EXISTS`, because
the project is where earlier work was kept. To continue across
processes, open the `.xtalproj` that `save()` returned.

### `new(a, b, c, alpha, beta, gamma, space_group, name, workspace)`

A classmethod. An empty cell to build into; `space_group` is any
Hermann–Mauguin symbol or number. With `workspace`, it gets an entry
named `name` of its own.

### `build(action, workspace, **params)`

A classmethod. Runs a builder module (`mof.build`, `net.draw`,
`build.molecule`, `carbon.build`, `polymer.build`, `nanotube.build`,
`fullerene.build`, `graphene.build`)
and opens what it built, filed in `workspace` as the window files it:
one entry, one CIF, the run underneath.
`session.built` is the builder's `VerbResult`, with its report tables
in `data["tables"]`. Raises `BuildFailed` (whose `.result` is the
`VerbResult`) when nothing was built. See `mof.md`, `carbon.md` and
`polymer.md`; a nanotube, a fullerene and a graphene sheet have no
page of their own, and `help_for("nanotube.build")`,
`help_for("fullerene.build")` and `help_for("graphene.build")` list
their parameters.  A fullerene is `n` and `isomer` (0 is the
cage the formula means: C60-Ih, C80-Ih) from the shipped table --
every isomer to C40, the IPR ones from C60 to C100 -- or `spiral`,
its twelve pentagon places, for any other cage.  Graphene is
`element_a`/`element_b`, `layers`, `stacking` (AA, AB, ABC, AA',
`twisted`), `stack` (`slab` or `bulk`; bulk needs a whole number of
the stacking's period), `cells_a`/`cells_b` and `rectangular`; no
bond joins two layers.  `twisted` turns every other layer by `twist`,
an angle as text read to the precision written: the smallest
commensurate cell at it, so `"1.08"` is (m, r) = (30, 1), 11 164
atoms a bilayer.  An angle no cell is near is refused naming the
nearest, and one over the size limit naming the nearest that fits.

## Reading

### `inspect(symprec)`

The `Inspection` (see below). `symprec` defaults to 0.01 Å, the
tolerance at which a file written to four decimals shows the group it
means. Which site rows the answer carries is chosen when it is read:
`to_dict(sites=...)` and `to_json(sites=...)` take `"problems"` (the
default: the sites a diagnostic names), `"all"` or `"none"`, as does
`xtal inspect --sites`.

### `render(path, view, size, style, highlight, show_cell, draw_style, depth_cue, color_by_element, wedges, cell, explicit_hydrogens, oxidation_states)`

A PNG, drawn as the viewport draws it, in a subprocess. `view` is
`"diagonal"`, `"a"`, `"b"`, `"c"`, a lattice direction `[u, v, w]`,
or a plane `{"hkl": [h, k, l]}` -- seen face on, along its normal,
which outside an orthogonal cell is not the direction `[h, k, l]`;
`style` is a viewport style (`ball_stick`, `stick`, `spacefill`,
`wireframe`, `polyhedra`, `net` …) and `show_cell` true or false, each
for this picture only; left out, both are the view's own (`view`,
`set_view`). `highlight` is a list of P1 atoms to draw selected.
Everything else `set_view` set (rings, colour by, display ranges) is
drawn too, except the projection: a headless render is always
orthographic, so a straight channel looks straight. Comes back
`ok=False` with `RENDER_UNAVAILABLE` where there is no OpenGL.

A `path` ending `.cdxml` writes the same view for ChemDraw instead:
the atoms and bonds on screen as chemistry, placed as the camera has
them, hydrogens folded into their labels. It needs no OpenGL and no
subprocess, and `data["summary"]` says what it held and what it left
out (bonds leaving the view, markers, pores). There is no picture to
look at; render a `.png` for that.

A `.cdxml` is drawn as File ▸ Export to Draw ▸ Export to ChemDraw…'s
dialog draws it, and the rest of the keywords are that dialog's:
`draw_style` `"acs"` (ACS Document 1996, the default) or `"skeletal"`
(the Skeletal style's proportions, its back greyed); `depth_cue` true
(the view's own fade) or `[start, end, strength]`, three fractions,
greying the back of the drawing towards white; `color_by_element`
(heteroatom labels in the view's element colours); `wedges` (single
bonds out of the page as wedges and hashes; left out, on in Skeletal
and off in ACS); `cell` false to leave the cell's edges off the page;
`explicit_hydrogens` to draw each hydrogen as an atom rather than in
its neighbour's label; `oxidation_states` to tag each metal (and any
atom the file gives one) with its oxidation state as a superscript
numeral. Formal charges are written either way, decided over the
whole cell: a donor on a metal carries the bonds it is short (Cl-, a
carboxylate's O-), an azolate N its -1, the metal its oxidation
state, the file's or else its common one -- but the guessed ones
only if the cell then comes out neutral, which `data["summary"]`
says, with any missing hydrogens, disorder drawn all at once and
atoms still a bond short. `data["drawing"]` says what was chosen; asked
for none, the file is the one it always was, never the person's last
choice in the dialog. Asked of a `.png` they are refused.

### `view()`

How the structure is drawn: `data["view"]` is every view setting, the
Style panel's and the View menu's, by name, and `data["choices"]` the
values of each setting that takes one of a list (`style`, `color_by`,
`color_map`, `label_mode`, `boundary`, `projection`, `pore_spheres`).
Read it before `set_view`. Each setting's type and range are not listed,
to keep the answer small: a value outside them is refused, and the
refusal's message names the setting's type and range.

### `set_view(settings)`

Change how the structure is drawn, never the structure: `settings` is an object
of setting names to values, e.g. `set_view({"style": "polyhedra", "show_rings":
true, "color_by": "coordination"})`. All or nothing: an unknown name, a value
of the wrong type or one outside its choices or range is refused with
`VIEW_SETTING_REFUSED` and nothing changes. Not an undo step. `data["changed"]`
gives the new values and `data["was"]` the old ones; send `was` back to put the
view as it was. A `background` given without `background_follows_theme` stops
following the theme, so a theme change does not paint over it; `was` then holds
the old flag too. Display ranges (`range_a`, `range_b`, `range_c`) are held to
the size limit the Display Range dialog applies: over its hard limit they are
refused with `SIZE_LIMIT`, and over the size the person would be asked about,
and wider than what is drawn now, with `VIEW_SETTING_REFUSED` -- ask the person
to widen the range themselves.
A saved project carries the view, and `render` draws it. In
the window, the tab and its Style panel follow. Only when the person asks, and
say what you changed.

### `select(rule, atoms, **args)`

Finds P1 atoms, bonds or net edges by one rule and changes nothing --
the rules of the window's Select dialog. The answer is in
`data["atoms"]`, `data["bonds"]` and `data["net_edges"]` (a bond is
`[i, j, [image]]`), ready for `substitute`, `fill_pores` or
`add_bond`. `atoms` are what the growing rules grow from.

| `rule` | Arguments |
|---|---|
| `element` | `symbols` (a list) |
| `label` | `pattern` -- `*` and `?`, case counts (`"O1*"`) |
| `site` | `site`: every image of that site |
| `coordination` | `element` (or None), `op` (`"="`, `">="`, `"<="`), `n` |
| `bonded_to` | `element` |
| `neighbours` | -- the atoms one bond from `atoms`, without them |
| `shell` | `depth`: within that many bonds of `atoms` |
| `radius` | `radius` in Å of `atoms` |
| `point` | `point` (fractional), `radius` |
| `box` | `lower`, `upper` (fractional, faces included) |
| `bonds` | `first`, `second`, `order`, `shortest`, `longest`, `kind` (`any`, `explicit`, `perceived`) |
| `net` | `shortest`, `longest` |
| `group` | `name` (`phenol`, `alcohol`, `carboxylic_acid`, `carboxylate`, `ketone`, `aldehyde`, `ether`, `ring_ether`, `epoxide`, `ester`, `lactone`, `anhydride`, `amide`, `amine`, `fluoride`), `part` (`whole`, or `handle`: the atom the group is changed by -- a hydroxyl's H, a C-F's F) |

Every Zn with four bonds is `s.select("coordination", element="Zn",
op="=", n=4)`; lengths are the bonds' now, not when perceived. The
counts are the bond graph's, so they say what the bonds say --
`recalculate_bonds()` first if that is in doubt. Groups are read off
the same graph, never off bond lengths, and each atom is in one group:
an acid's OH is the acid's, not a phenol. Every phenol's hydrogen,
then `substitute("Acetyl", atoms=...)`, esterifies them all.

### `band_path(convention, basis, density)`

The crystal's path through its Brillouin zone, for a band structure,
read from the symmetry of the atoms; changes nothing. `convention` is
`"auto"` (the default: `"layer"` where one plane has 5 Å or more of
vacuum beside it, `"hpkot"` for everything else), `"hpkot"`,
`"setyawan-curtarolo"` (which needs ASE) or `"layer"`, the path that
stays in the plane of a layer; `density` the k-points per 1/Å. `data["vertices"]` is the path in order (`label`,
with Γ as `G`, fractional `k`, `cartesian`, `distance`, `samples` to
the next, `run`: a new one is a jump), and `data["cell"]` **the cell
those fractions are of**: this one, or with `basis="primitive"` the
standard primitive cell. Never give the one without the other: fcc X is
(0, 1, 0) in the conventional cell and (1/2, 0, 1/2) in the primitive.
`data["layer"]` is the plane of a layer or of a stack of sheets, the
`gap` beside it and whether that is `vacuum`, and null for anything
else. A stack (graphite, a 2D MOF) gets the path of the crystal,
because its sheets couple; ask for `"layer"` by name for one sheet's,
which is refused where there is none. `data["convention"]` is the one
used. `data["cite"]` is the paper for the path. `FOLDED_CELL` and
`SYMMETRY_UNREADABLE` say what to tell the person. To write it for a
code, with that cell beside it: `xtal kpath FILE --format qe --basis
primitive --out DIR`.

## Atoms

### `add_atom(element, frac, cart, bonded_to, occupancy, label)`

One atom at `frac` or `cart` (give exactly one). Bonded to nothing,
unless `bonded_to` names a P1 atom: then to that atom, explicitly, in
the same undo step. `data["site"]` is the new site's index. To place a
bonded atom at a sensible distance, the sum of covalent radii is
`xtal.core.bonding.bond_distance(a, b)`.

### `delete_sites(sites)`

Removes whole sites, every atom of each orbit.

### `set_element(sites, element)`

Retypes sites. Bonds are not re-perceived.

### `move_sites(sites, frac_delta, cart_delta, to)`

Moves sites by a fractional or Cartesian delta, or `to` explicit
fractional coordinates (one row per site). Bonds stay as they were
drawn.

## Cell and symmetry

### `set_cell(a, b, c, alpha, beta, gamma, keep)`

`keep="fractional"` (the atoms scale with the cell) or `"cartesian"`
(they stay put in space).

### `supercell(na, nb, nc)`

The cell's atoms times `na * nb * nc` are counted before anything is
built. Over the hard limit (200,000 atoms by default; the window's
Large structures setting) it is refused with `SIZE_LIMIT`, naming the
largest cube that fits.

### `slab(hkl, layers, vacuum, shift)`

A slab cut along the plane `hkl`, a Miller index of the cell as it is
(the conventional cell for a centred group). It is `layers` spacings
d(hkl) thick, with `vacuum` Å above it along the normal. `shift` moves
the cut up by that fraction of a layer, which chooses the termination.
Defaults: one layer, 15 Å, no shift. The result is P1, with *c*
along the plane normal. **The bonds are
carried, not perceived**: a bond the surfaces cut is gone, and the
message counts those bonds. The cut atoms are left unsaturated; add
hydrogens yourself if that is what is wanted.

### `reduce_to_p1()`

Every orbit expanded into independent sites; the group dropped. Needed
before an edit that breaks the symmetry, such as moving one atom of an
orbit, or a scan the group would tie.

### `find_symmetry(symprec)`

Detects the group and keeps it; the cell becomes its asymmetric unit.

### `standardize(symprec, to_primitive)`

Rebuilds the cell in the conventional (or primitive) setting of its
detected group, idealising positions onto their special positions.

### `set_space_group(group, mode)`

`mode="reinterpret"` treats the sites as an asymmetric unit and lets the
group generate the rest. `"impose"` treats them as a whole cell and
looks for an asymmetric unit in it; atoms the group cannot explain are
reported, not dropped.

### `merge_duplicates(tol)`

Merges sites of one element that are the same atom. The remedy for
`COINCIDENT_ATOMS` and `DUPLICATE_SITES`. A site moved slightly off a
special position, so that it is generated as copies of itself `tol`
apart, is first put back on that position, keeping its bonds
(`data`'s report counts it as `snapped`). The copies of a site that has
split are more than 0.05 A apart, so this needs `tol` above the
default: 0.2 puts back MOF-5's Zn1 moved 0.08 A off its axis.

## Bonds

### `recalculate_bonds()`

The only verb that bonds by distance. Bonds drawn or removed by hand
survive it. `data` has `added`, `removed` and `bonds`.

### `add_bond(atom_a, atom_b)`

Draws a bond between two P1 atoms, at their nearest images. Survives
every recalculation.

### `remove_bond(atom_a, atom_b)`

Suppresses the bond, and with it the whole orbit of that bond the group
generates. Survives every recalculation.

### `set_bond_type(atom_a, atom_b, order)`

`order` is 1, 1.5 (aromatic), 2, 3, or `"Single"`, `"Double"`,
`"Triple"`, `"Aromatic"`, `"Automatic"`. A stated order wins over
anything perception infers.

### `add_hydrogens(xray)`

Completes main-group valences, as one undo step, bonded. The one edit
that bonds what it adds. Refused with `NOTHING_TO_DO` when nothing is
missing. For a deposited structure, prefer `prepare()`, which places
cluster and water hydrogens by rule where valence alone would guess.

### `substitute(group, atoms, per_ring, fraction, seed)`

Replaces hydrogens with a group, as one undo step: the group's first
atom a bond's length out along the old X-H, turned for the most room,
bonded to itself and to that atom and to nothing else. `group` is a
library name (`"Amino"`, `"Methoxy"`, `"Nitro"`, `"Phenyl"` ...), a
formula (`"NH2"`, `"OMe"`, `"NO2"`, `"F"`, `"Br"`) or SMILES with one
`*`. `atoms` are P1 hydrogens, each standing for its orbit: the group is
kept if the substituent keeps the site symmetry, else the cell is
reduced to P1 (`SYMMETRY_NOTE`). `per_ring=True` puts one on every
aromatic ring -- MOF-5 to IRMOF-3 is
`s.substitute("NH2", per_ring=True)` -- and always reduces to P1. A
group left under 1.5 Å from anything is `CLOSE_CONTACT`: the ring would
have to turn, and nothing turns it. Needs the `build` extra.
`atoms` may be fluorines, chlorines, bromines or iodines as well as
hydrogens -- any atom on one bond -- so a fluorinated edge takes a
group the same way. An acyl group (`"Acetyl"`, `"Formyl"`,
`"Benzoyl"`, `"Trifluoroacetyl"`) on a hydroxyl's hydrogen makes the
ester. `fraction` below 1 takes that share of `atoms`, drawn by
`seed`, and reduces to P1 first.

### `fill_pores(guest, count, beside, near, overlap_scale, seed)`

Copies of a molecule into the empty space, each clear of the host and
of each other, as one undo step (a symmetric host is reduced to P1
inside it). `guest` is an element symbol (`"Na"`) or a structure file
whose first molecule is taken. With `beside` -- a list of P1 atoms --
one copy goes by each, its centre `near` (default 3.5 to 5.0 Å) from
the atom, and `count` is not read: that is how counter-ions go by a
charged framework's sites, e.g. `s.fill_pores("Na", beside=oxygens)`.
Nothing is bonded. An atom with no room beside it is named in
`data["missed"]`; no room at all is refused.

### `place_molecule(guest, at, turn, keep_group, overlap_scale, seed)`

One copy of a molecule with its centroid at fractional `at`, as one
undo step: `s.place_molecule("dmf.cif", [0.5, 0.5, 0.5])`. `guest` as
for `fill_pores`. Put as drawn in its file unless `turn=True`, which
keeps the seeded orientation with the most room. The host is reduced
to P1 (`SYMMETRY_NOTE`) unless `keep_group=True`, which lets the group
copy it; at a special position those copies fall on each other, and
that is a `SYMMETRY_NOTE` too -- undo and choose again. A crowded point
is placed anyway, the contact named as `CLOSE_CONTACT`;
`data["contact"]` is the closest one whatever it is, and
`data["atoms_made"]` the atoms the cell gained.

## Whole-structure operations

### `prepare(steps)`

See `prepare.md`. `steps` from `duplicates`, `deuterium`, `primitive`,
`disorder`, `solvent`, `cap`, `hydrogens`; the default is all but `cap`.
Each step's sentence comes back as a `PREPARE_STEP` diagnostic, with the
step in `where`. Refused (`OPERATION_REFUSED`) when the structure has
bonds drawn by hand, which ordering cannot carry through.

### `interpenetrate(n)`

`n` copies of the framework, where the detector finds the most room.
Refused by name when no placement fits.

## Calculations

### `energy(engine, **options)`

A single point. Changes nothing and is not on the stack. `data` has
`energy` (kcal/mol), `max_force`, `rms_force` (kcal/mol/Å) and `terms`.
`**options` are the engine's own (`help_for("uff")`).

### `optimize(engine, relax_cell, max_steps, tolerance, method, **options)`

Relaxes positions (and the cell, with `relax_cell=True`, under the
space group's allowed strains) as one undo step. `method` is one of
`lbfgs`, `fire`, `smart`, `steepest_descent`, `conjugate_gradient`,
`quasi_newton`, `abnr`. `tolerance` is the largest force to stop at, in
kcal/mol/Å. `data` has `converged`, `steps`, `initial_energy`,
`energy`, `max_force`, `max_displacement`, and `run`, the folder in the
workspace. An unconverged run is applied and says `NOT_CONVERGED`.
The bonds are left as drawn; `BONDING_WOULD_CHANGE` says when the
relaxation moved atoms into or out of bonding distance.

### `thermochemistry(engine, temperature, system, quasi_rrho, method, relax_first, ir, **options)`

H, S and G from the vibrations: the `forcefield.thermo` run. A copy is
relaxed (`relax_first=True`; the cell too for a crystal) and its
Hessian taken; the session is not changed and nothing is on the stack.
`system` is `auto`, `crystal` (harmonic solid) or `molecule` (ideal
gas); `method` is `auto`, `gamma`, `phonopy` or `analytic`. `data` has,
at `temperature`, `g`, `h`, `ts`, `zpe` and `e_elec` in kcal/mol and
`s`, `cv` in cal/(mol K), per cell (`z` formula units) or per molecule;
`imaginary_modes` (entries of the q-mesh when phonopy sampled one,
each a branch at a point); the report's `tables`; and `run`, whose folder holds
`thermo.dat` and `modes.dat`. `**options` are the run's own
(`tolerance`, `supercell`, `freeze`, `pressure` ...;
`help_for("forcefield.thermo")`) and the engine's (`help_for("mace")`).
`IMAGINARY_MODES` says the structure was not at a minimum;
`SIZE_LIMIT` refuses a phonopy supercell or analytic Hessian over the
limit before anything runs. `ir=True` adds the IR spectrum.

### `run(action, **params)`

Runs a module action against the structure (`zeopp.volume-grid`,
`pxrd.simulate`, `scan.run` …) and returns its report: `data["tables"]`
is the tables as rows, `data["report_text"]` the text the CLI prints,
`data["run"]` the folder. Parameters are the form's
(`help_for("zeopp.volume-grid")`). A module that returns a structure
does not change the session (`RESULT_NOT_APPLIED` says where it is).
A scan of more than one point says how many in `SCAN_SIZE`, whether it
runs or fails.

## History and files

### `undo()`

### `redo()`

### `checkpoint(label)`

Ends the current burst of changes and names the next: the window lists
your edits under `label` in its *Agent changes* strip, and the person
can take them back as one with Revert. Call it when you start on a
request, with what the person asked for (`"Prepared MIL-88B"`). Not an
undo step; answered while the window is busy.

### `save(path)`

Writes the session as a project (`.xtalproj`): the structure, its bonds
and perceived graph, and the person's view. With no `path`, a structure
opened as `X.cif` is saved as `X.xtalproj` beside it; the CIF is left as
it is. Returns the path.

### `export(path)`

A copy for another program, in the format the suffix names: no markers,
no net edges, no suppressions. `.data` or `.lmp` writes a LAMMPS data
file (`atom_style full`) with the bonds as they are drawn, the
suppressed ones left out. It raises `ValueError` when a bond's partner
is not its closest image, which happens in a cell too thin for LAMMPS;
make a supercell first.

## The answers

**`VerbResult`**: `verb`, `ok`, `message`, `undo_label`, `atoms_before`,
`atoms_after`, `data` (dict), `diagnostics` (list), `worst` (the most
severe level present), `to_dict()`, `to_json()`.

**`Inspection`**: `formula`, `z`, `n_sites`, `n_atoms`, `cell` (a, b, c,
alpha, beta, gamma), `volume` (Å³), `density` (g/cm³), `space_group`
and `space_group_number` (declared), `detected_space_group`, `symprec`,
`net_charge` (None unless sites carry charges), `n_bonds`, `fragments`
(kind, n_atoms, formula), `sites` (index, label, element, frac,
occupancy, multiplicity, first_atom, coordination, neighbours as
`[element, distance]`), `site_groups` (sites alike in element,
coordination and neighbour pattern: `element`, `coordination`,
`pattern` such as `"O 1.95 x4"`, `count` of atoms, `sites`, one
`example` row), `diagnostics`, `worst`, `to_dict(sites)`,
`to_json(sites)`. `str()` prints the groups, then the rows a
diagnostic names, then the diagnostics; `to_dict(sites="all")` has
every row.

**`Diagnostic`**: `code`, `level` (`info`, `warning`, `error`),
`message`, `where`, `suggestion`. Codes are closed: `diagnostics.md`.

## Also importable

- `capabilities(verbose=False)`: engines and module actions, each with
  `name`, `label`, `available` and, when it is not, its `reason` (the
  sentence without the install command), and rendering. `verbose=True` (`xtal
  capabilities --verbose`) adds every option and parameter and the
  full reason. Actions only the window performs are left out;
  `help_for` names the verb for them.
- `help_for(name)`: a verb's signature and docstring, or an engine's or
  a module action's parameters.
- `session.cell`: the P1 cell (`elements`, `frac`, `cart`, `site_idx`).
- `session.structure`: read it freely; never write to it.
- `session.history()`: the undo stack's labels.
- `session.log`, and the entry's `agent-session.jsonl`: every verb, one
  JSON object per line.

## As MCP tools

`xtal mcp`, and the window when it serves, offer every verb above as a
tool of the same name and keywords; a verb's `**options` is one object
of that name, and `inspect` takes `sites` too. Beside the verbs, the
tools are `documents` (the open documents, and which is current),
`switch` (make the one at `path` current), `capabilities` and
`help_for`. The `open` tool opens a file, or brings forward the
document already over it; `new` and `build` file what they make in the
workspace and open it. See *Connected to the window* in `SKILL.md`.
