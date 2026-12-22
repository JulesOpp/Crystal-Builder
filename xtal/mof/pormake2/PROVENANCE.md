# PORMAKE2, vendored

Upstream: **PORMAKE2 2.2.0**, https://github.com/Timeout-99/PORMAKE2,
commit `6e1ca05f1463243cc8d15f96b43d8a378bdad893` (2026-10-22, "Release
PORMAKE2 v2.2.0 with revision updates").
Licence: **MIT**, "Copyright (c) 2026 PORMAKE2 contributors". It is in
`LICENSE`, unchanged.

There is no wheel to check against: as of 2026-12-11 the repository has
no releases or tags, and `pormake2` is not on PyPI. The commit hash is
the record. The modules were first committed here byte for byte
(`Vendor PORMAKE2 2.2.0 as published`), so

    git diff <that commit> -- xtal/mof/pormake2

is every change this file describes.

Lee, Kim, Lee & Kim, *Chem. Mater.* 2026, doi
10.1021/acs.chemmater.6c02674.

## Why it is here, and why beside PORMAKE rather than in place of it

PORMAKE2 adds single-metal nodes (ZIF- and CALF-20-type frameworks),
donor-ended blocks with their roles and charges, an oxidation-state
check, and linker rotation coupled by the net's symmetry and ranked by
energy. We copy that code rather than rebuild it.

**What PORMAKE2 is, measured.** Docstrings and formatting were stripped
by `ast.unparse` and the result compared module by module with PORMAKE
0.2.3:

| Module | 0.2.3 → PORMAKE2 | What changed |
|---|---|---|
| `topology.py`, `local_structure.py` | **identical** | -- |
| `neighbor_list.py` | 1 line | exception type |
| `locator.py` | +5 | count checks with a readable message |
| `scaler.py` | +9, -2 | each block's connection direction normalised |
| `building_block.py` | +18, -2 | `find_furthest_atom_index`; reader renamed |
| `framework.py` | +38, -23 | CIF bond images by rounding fractional differences |
| `utils.py` | +86, -27 | an `.xyz` reader that reads `# key = value` metadata |
| `database.py` | rewritten | v1 / v2 libraries |
| `builder.py` | replaced | a new `Builder` with three rotation modes; the old `Builder.build` is `_framework_assembler.py` |
| new | | `symmetry`, `edge_rotation`, `metadata`, `checker`, `node_selection` |

**It does not build what 0.2.3 builds.** Both vendored trees, run in one
process on the same expanded net and the same blocks (PORMAKE2's
`Builder` in `no_rotation`, which is also `FrameworkAssembler` with its
defaults), compared site for site after periodic matching:

| Build | Atoms | Cell | Worst site |
|---|---|---|---|
| pcu N59 E32 | 98 = 98 | same | 5e-15 A |
| pcu N59 (no linker) | 20 = 20 | same | 0 |
| sny N59 (no linker) | 120 = 120 | same | 1e-8 A |
| pcu N16 E14 (MOF-5) | 53 = 53 | same | 1.1 A |
| fcu N419 E14 (UiO-66) | 440 = 440 | same | 2.3 A |
| dia N12 E32 | 752 = 752 | same | 4.8 A |
| tbo N10 + N12, E14 | 2256 = 2256 | **61.96 cubic → 51.67, 66.07, 66.07** | -- |

Where the fit is unique the two agree to rounding. Where a linker's
turn about its own axis is free, PORMAKE2's edge placement leaves it
at another angle. The application settles that angle itself anyway
(`orient.as_drawn`, `align_edges`). `tbo` is a real difference (as published; see the re-fit below).
0.2.3 re-fits a node with more trial orientations, and then with its
mirror image, when its RMSD exceeds the slot's best by 1 %
(`xtal/mof/pormake/builder.py`, the `ratio > 1.01` branches), and
`xtal.mof.orient.substitute_mirrored` depends on that. PORMAKE2's
`FrameworkAssembler.build`, step 1, does neither. The scaler is not the
cause: swapping either tree's `Scaler` into the other's assembler gives
the same cells. PORMAKE2's `framework.info` also carries no
`max_rmsd` or `mean_rmsd` as published.

So **every existing build stays on `xtal.mof.pormake`**, byte for byte,
and this tree is used only for what only it can do. Replacing PORMAKE
would have moved every MOF the application has ever built.

## What was changed

### `_framework_assembler.py`: three changes of behaviour

`build(as_published=True)` turns the first two off, and the result is
then the assembler's of the pristine commit to the last digit (ZIF-8 on
`M2` + `P2E27`: a = 15.640 A, Zn-N 1.680-1.682 A, in both).

**PORMAKE 0.2.3's re-fit is back in step 1.** A node whose RMSD is more
than 1 % above its slot's best is located again with more trial
orientations (`accuracy`, default 6), then mirrored. Without it tbo
(N10 + N12, E14) is 51.67, 66.07, 66.07 A; with it, 0.2.3's cubic
61.96 A. 0.2.3's exception for a node *better* than its slot's best is
not ported: it guards its own cache.

**A single metal reaches its donors (step 2a, `_reach`), before the
cell is scaled.** The files put a donor's X at 0.9 A and a metal's at
0.9 A, so as published every M-donor bond is 1.8 A or less and the cell
is sized from it. The metal's X radius becomes
`_target_distance(metal, donor, role)` less the meeting block's X-donor
distance. Several donors on one X (a chelating carboxylate) are met at
their mean, nearer by their spread, with the arithmetic upstream's
`_metal_target_for_endpoint` uses. The meeting block is the linker, or
the node across an empty edge. It applies to PORMAKE2's `M` nodes and
to any other one-metal node (`xtal/mof/metal_nodes.py`).

**A pyridine's bond to a lone metal is the crystals'.** `_reach`
takes the node's donor count, and for a role in `_PYRIDINE_ROLES`
on a nitrogen asks `xtal.mof.metal_nodes.pyridyl_length` first: the
median metal-pyridine N over PORMAKE's 867 crystal-cut blocks, by
metal and donor count. `_target_distance` is kept for every other
role, every metal those blocks have no pyridine on, and the block
checks (their tolerances are 0.35 below and 0.50 above, which the
crystals' lengths are well within). As published nothing changes.

| 4,4'-bipyridine (`P2E207`) | radii | crystals |
|---|---|---|
| `sql`, `Cu_SP4` | 2.13 | 2.04 |
| `pcu`, `Cu_OC6` | 2.13 | 2.06 |
| `dia`, `Zn_T4` | 2.03 | 2.15 |

`_target_distance` was lifted out of `build` to module level for this,
its code unchanged. **Its table does not have the roles the v2 linkers
state**: they say `azolate` and `pyridine_N`, it has `azole` and
`pyridine`, so those take the 0.10 A default offset and not 0.05.
Zn-N(azolate) is therefore 2.03 A and not 1.98. It was left so,
because it measures better:

| ZIF, `P2E27` | 1.98 (role mapped) | 2.03 (as shipped) | Crystal |
|---|---|---|---|
| sod, `M2`: a / Zn-N | 16.62 / 1.85 | 16.90 / 1.90 | 16.99 / 1.99 |
| sod, tetrahedral held | 16.62 / 1.83-1.89 | 16.90 / 1.88-1.94 | same |

On dia, where a tetrahedron fits the net exactly, 2.03 builds Zn-N
at 2.00 A: the donor is a little off the line between the metals, so
the bond is shorter than the two radii in a row. On sod the scaler
also shortens every edge by 3.4 %, trading length against angles the
net cannot have (90 and 120 against 109.5), which is the rest of the
gap.

**`framework.info` carries what 0.2.3's does**: `permutations`,
`relax_obj`, `max_rmsd` and `mean_rmsd`, which `xtal/mof/build.py`
reads. An `M` node counts as 0: its points are put on the net's own
directions, so its fit says nothing about its angles.

### `jax`, in `scaler.py`: the same hand-written gradient as PORMAKE's

The objective, its `jax.jit(jax.grad(fun))` and the two numpy adapters
were replaced by `value_and_gradient` from
`xtal/mof/pormake/scaler.py`, copied verbatim, with its derivation in
the comment above it. `minimize` gets `jac=True` and loses
`"disp": False`, which scipy deprecated. PORMAKE2's own change to this
file, `_connection_vector`, normalises the block's directions *before*
the target dot products are formed. Those are constants of the
objective, so the derivative is unchanged.
`tests/test_mof_pormake2_vendored.py` checks it against finite
differences anyway.

### `pymatgen`, in `utils.py`: `read_cgd` is PORMAKE's

PORMAKE2's `read_cgd` is 0.2.3's, with the same
`mg.Structure.from_spacegroup` expansion and the same ase neighbour
list. The function and the `pymatgen.core` import are gone. `read_cgd`
is imported from `xtal.mof.pormake.utils`, whose expansion and KD-tree
overlap removal are described and tested there.

### `topology.py`, `local_structure.py`, `neighbor_list.py`: re-exported

Their code is 0.2.3's, so each is a one-line re-export of the vendored
PORMAKE module, trims included. That gives one `Topology` class, so the
net `xtal.mof.catalog.Topology.expanded` makes is either builder's, and
one copy of the expansion. PORMAKE2's
`database/topologies/` (2406 nets, identical to PORMAKE's apart from
the list files) is not vendored.

### `ase.visualize`, `get_cell_lengths_and_angles`

`BuildingBlock.view` and `Framework.view`, and their `ase.visualize`
import, are removed, as from PORMAKE: an interactive viewer has no
place in a worker thread, and the import is not traced into a bundle.
`atoms.get_cell_lengths_and_angles()` → `atoms.cell.cellpar()`, which
ase deprecated, and the suite raises deprecations as errors.

### `random_mof_generation/`: the sampler, and the loop that builds

`xtal run mof.random` (`xtal/modules/mof_random.py`) draws its names
with `mof_names.generate_names` and builds them in
`mof_generation.run_generation`. The folder was committed byte for byte
first, as the rest of the tree was. The sampling itself -- the order of
the draws, the screens, the names -- is upstream's, except for the tie
in `node_selection.py` below.

`_common.py`:
- `import pormake2` is relative. One such import is inside
  `count_edge_angle_orbits`, under an `except Exception` that counts a
  net's edges instead, so left alone it would have failed in silence
  and passed over nearly every net.
- The folders are ours: PORMAKE's nets and v1 blocks, and one folder of
  v2 blocks. `V2Database` reads the renamed v2 files **under upstream's
  names** through `aliases.json`, so the pools, their order and the
  names written are upstream's (`dia+M2+E40`), while a block read
  through it is named for its file (`P2E40`). Nothing in `metal` mode
  can reach PORMAKE's `E40`.
- `topology_status/valid_topologies.txt` is shipped. Upstream reads the
  file if it is there and does not publish one, so its first name waits
  for all 2404 nets to be loaded. `scripts/pormake2_topologies.py`
  writes it by asking the same question. It is read only for the
  bundled nets; upstream would use it for a folder of your own too.
- `recorded_edge_orbits` and `topology_status/edge_orbits.json`, from
  the same script: `count_edge_angle_orbits` of each net. Four nets in
  five (1892 of the 2364 that load) are over the default limit, and each
  was loaded to find out.

`mof_names.py`: the imports, as above; `say=` in place of `print`;
`check=`, called at every try, so that Stop is heard; a net over the
limit is passed over before it is loaded, after the same draw. The
error that names command-line flags names the settings instead.
`main()` is removed: the command is `xtal run mof.random`.

`mof_generation.py`: **what makes a framework is handed in** (`build=`),
where upstream calls its `Builder` with one calculator for the whole
run. Ours is `xtal.mof.build.build`, which states the bonds, holds the
ends rule and the edge order, and checks the charges. With it went the
rotation settings, `_make_calculator` and its `--mace-mp`: *By energy*
is that build's own orientation, ranked by any engine of ours through
`xtal/ff/as_ase.py`. The status table takes the caller's columns and is
replaced in one step rather than rewritten in place. `say=`, `check=`
and `on_row=` as above, so there is no `generation.log`; skipping a
name whose CIF exists, and `main()`, are removed.

Of the 472 nets within the default limit, four are drawn and cannot be
built: `bcu-b`, `cds-b` and `eta-c` give edge midpoints, from which our
catalogue cannot tell the slots, and `pry` is not in it. They are left
in, so that a seed draws what upstream's would, and are rows that say
why. On the other 468 the sampler's numbering of node and edge types is
the catalogue's.

### `node_selection.py`: a tie that rounding does not settle

A rigid node is drawn from those within `1e-8` A of the best fit. A
perfect fit comes out at 0 to 4e-8 A, so which of several perfect nodes
were in the draw, and in what order, was rounding: on `tbo` N495 is
left out at 2.4e-8, and on `srs` it is in. The tie is `RMSD_TIE`,
1e-4 A, the precision the files are written at, and what ties is sorted
by name. On a triangle it adds the few nodes at 2e-6. `metal` mode fits
nothing and is untouched.

## The v2 blocks and the screening data

`database/` holds PORMAKE2's `bbs/v2` and `data/`, copied **byte for
byte** by `scripts/pormake2_blocks.py` from a checkout of the same
commit (`--check` compares them, and
`tests/test_mof_pormake2_library.py` runs it when `PORMAKE2_CHECKOUT`
names a clone):

| Upstream | Here | Files |
|---|---|---|
| `bbs/v2/Node_metal/M<n>.xyz` | `database/bbs/M<n>.xyz` | 88 |
| `bbs/v2/Node_nonmetal/N<n>.xyz` | `database/bbs/P2N<n>.xyz` | 777 |
| `bbs/v2/Edge_metal/E<n>.xyz` | `database/bbs/P2E<n>.xyz` | 227 |
| `data/` | `database/data/` (same layout) | 3 |

**Only the file names change.** PORMAKE2 reuses PORMAKE's `N`/`E`
names for different blocks, and the catalogue is keyed by name with a
later folder winning, so its E27 (an imidazolate) would have replaced
PORMAKE's E27 everywhere. A block's name is its file stem in both
readers, so no file is edited. `M<n>` collide with nothing and keep
their names, which PORMAKE2's assembler reads (a one-metal block
named `M...` is placed as a metal node). `database/aliases.json` maps
upstream's names to ours; the catalogue resolves `v2:E40` through it.
The data are where `checker.py` already looks for them.

PORMAKE's `.xyz` reader takes the `# x_roles = ...` lines after a v2
linker's bonds for bonds and fails on them; ours skips them, and reads
them through PORMAKE2's own `metadata.py`, loaded by file so the
catalogue does not import the builder.

## What is not vendored

- `random_mof_generation/README.md`, and the two command lines of that
  folder (above).
- `database/topologies` (above) and `bbs/v1` (PORMAKE's 867, which we
  ship already).
- `examples/`, `tests/`, `source_data/` and the notebooks, and every
  Markdown file but `LICENSE`.

## Left as upstream wrote it

- `log.py` already writes no `runtime.log` (PORMAKE's did, into the
  cwd at import). Its logger is `"pormake2"`, not PORMAKE's
  `"unique_logger"`, so a caller forwards both.
- `_framework_assembler.py` writes files only when asked: `debug_dir=`
  for its step dumps, and `PORMAKE2_METAL_SAFE_TRACE=<path>` (an
  environment variable) for a CSV of metal-distance violations. Neither
  is set by this application. Nothing in the tree opens a socket, runs
  a subprocess or evaluates text.
- Its `open()` calls name no encoding (`framework.py`, `utils.py`), as
  PORMAKE's do; `tests/test_text_encoding.py` skips both trees.
- `checker.py`, checked on 2026-12-11 and **unchanged**. It never reads
  a role, so `azolate` against `azole` does not reach it; it reads the
  charges and donor counts the files state, end by end. ZIF-8 gives
  zinc +2 and four donors. On a net with two kinds of node it gives
  each end of a mixed linker to the node the build does (pts, Cu and
  Zn). Three things about `OxidationChecker.check`, all handled in
  `xtal/mof/charge.py`, which uses its sums and tables but not `check`
  itself: it passes any block whose name does not start with `M`, our
  shape-held metals included; it returns at the first failure; and an
  edge slot left empty adds nothing, so a metal bonded straight to a
  `P2N` node is asked for 0 (our check is silent there, because no
  `P2N` node states a charge). Its numbers are averages over a kind of
  node: on dia with a pyridyl-carboxylate it reads six donors, where
  the eight zincs built have four to seven.
- `builder.py`'s `spacegroup_orbit` and `symmetry.py`, measured on
  2026-12-11 and **unchanged**. The search runs through a subclass of
  `Builder` in `xtal/mof/rotation.py`, because as released it does not
  give a symmetric framework, for three reasons the subclass handles.
  It adds each angle to the turn the Kabsch fit left, which is
  undetermined for a linker (ZIF-8's twelve candidates were all P1,
  0.27-0.87 A at closest). It maps angles with the net's operations
  even where the placed nodes do not have them (MOF-5 2x2x2, whose
  clusters alternate). And it takes the first operation joining two
  edges where several disagree about the angle (ZIF-8 again). Its
  `group_mode="cgd"` also leaves 32 of 48 edges of a 2x1x1 `sod`
  unmapped, so `"symmetry"` is what is asked for.
- **Nothing is reformatted.** The tree is excluded from `ruff` in
  `pyproject.toml`, as PORMAKE's is.

## Where it is checked

`tests/test_mof_pormake2_vendored.py`: the gradient against finite
differences, a fresh interpreter that builds with it and loads none of
jax, jaxlib, pymatgen or networkx, an ordinary build that never loads
this tree, the shared `Topology`, unambiguous builds against PORMAKE
site for site, and this file and the licence.
`tests/test_mof_metal_nodes.py`: ZIF-8 both ways, the reach, the
re-fit on tbo, `as_published` against the pristine numbers, and the
charge check against `OxidationChecker.check` on `M2`.
`tests/test_mof_rotation.py`: the symmetric search.
`tests/test_mof_random.py`: the sampler's names, its screens, the two
tables of nets, and the runs built from them.
`tests/test_mof_pormake2_library.py`: the blocks, their names, their
roles and ends, and the joint rule they meet.
`tests/test_packaging.py` collects both into a bundle.

## Updating it

Clone the new commit. Copy the same files into a commit of their own,
byte for byte, then re-apply the changes above and re-run the
comparison table with both trees. Then run
`scripts/pormake2_blocks.py CHECKOUT` for the blocks, and
`scripts/pormake2_topologies.py` if a net or the reader changed. If a new upstream module imports
jax or pymatgen, the import test fails first.
