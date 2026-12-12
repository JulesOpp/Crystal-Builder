# PORMAKE2 in the MOF builder, vendored as code and not rebuilt

## Context

Asked (2026-12-11): "Look at PR #96, and make a plan to implement the
pormake2 features in a new branch. Check to see if the pormake2 has
released its code online. We want to copy as much code as possible,
rather than rebuilding. This was how we implemented the original
pormake initially."

PR #96 (`docs/plans-new-changes`, open, do not merge) holds
`docs/plans/pormake2-single-metal.md`. That plan copied PORMAKE2's
**blocks** only and wrote our own code around them: `MetalNode`
templates, a donor-reach function, an `index.json` sidecar, a
`charge.py` and a reach-at-build-time materialiser. This plan replaces
it. It **vendors PORMAKE2's code** the way `xtal/mof/pormake/` vendors
PORMAKE 0.2.3: trimmed of jax and pymatgen with the replacements we
already wrote, every difference written down in `PROVENANCE.md`, and
the tree excluded from ruff so it stays diffable against upstream.

Branch: `features/pormake2` from `main`. `candidates.py` (From a
synthesis) is not on main yet (PR #95), so the phase that touches it
goes last and waits for #95 to merge.

## Answers (user, 2026-12-11)

1. **Single-metal geometry: both.** PORMAKE2's `M1`-`M88`, placed by
   its own code (net decides), *and* shape-held templates (`Zn_T4`,
   `Cu_SP4`, ...). A template is a one-metal rigid block, so it goes
   through PORMAKE2's existing rigid path (`Locator` + Kabsch) with no
   new placement code. **Shape held is the default** (PR #96's ZIF-8
   measurement: 92-127 deg against 80-134 deg for net decides).
2. **The copied files stay byte for byte.** Donor-ended blocks keep X
   at 0.9 A. The metal side makes up the M-donor distance with
   PORMAKE2's own `_target_distance` (covalent radii plus a role
   offset: Zn-N = 1.22 + 0.71 + 0.05 = 1.98 A against 1.99
   measured). The connection-distance invariant is amended for donor
   ends (see Docs).
3. **Linker rotation: yes, as an option.** PORMAKE2's three modes are
   copied, and a new orientation *By energy (symmetric)* ranks
   `spacegroup_orbit` candidates with the Force Field panel's engine.
   `consistent` stays the default.
4. **Random generation: last phase, CLI only**, `xtal run mof.random`.

## What is actually there, measured

### Released code

`Timeout-99/PORMAKE2`, **MIT** ("Copyright (c) 2026 PORMAKE2
contributors"). The last commit is still `6e1ca05f`, v2.2.0, 2026-10-22,
the one PR #96 measured. There are no GitHub releases or tags, and it
is not on PyPI (`pip download pormake2`: no distribution). So it is
vendored **from the git commit**, recorded by hash, rather than from a
wheel checked against `RECORD` as PORMAKE was.

6942 lines of Python. Compared module by module with PORMAKE 0.2.3,
with docstrings stripped and the code normalised through `ast.unparse`
(script: `scratchpad/astdiff.py`):

| Module | 0.2.3 → PM2 code lines | What changed |
|---|---|---|
| `topology.py` | 448 → 448, **identical** | -- |
| `local_structure.py` | 38 → 38, **identical** | -- |
| `neighbor_list.py` | 1 line | exception type |
| `locator.py` | +5 | count checks with a readable message |
| `scaler.py` | +9, -2 | `_connection_vector`: each block direction normalised |
| `building_block.py` | +18, -2 | `find_furthest_atom_index`; reader renamed |
| `framework.py` | +38, -23 | CIF bond images by rounding fractional differences, not a 6 A neighbour list; `spacegroup_vis` |
| `utils.py` | +86, -27 | tolerant `.xyz` reader that **reads `# key = value` metadata** |
| `database.py` | rewritten | v1/v2 folders |
| `builder.py` | **replaced** | the new `Builder` (rotation modes, 235 lines); the old `Builder.build` became `_framework_assembler.py` (1764 lines) |
| new | | `symmetry.py` 408, `edge_rotation.py` 194, `metadata.py` 243, `checker.py` 252, `node_selection.py` 136, `random_mof_generation/` ~1100 |

**Dependencies:** numpy, scipy, ase, spglib, **pymatgen**, **jax**.
These are the same two we trimmed from 0.2.3, used in the same places:
`jax.jit(jax.grad(fun))` in `scaler.py:251` and `pymatgen.core` in
`utils.py` (the CGD expansion). Our replacements carry over unchanged.
PM2's scaler change only normalises a vector the gradient treats as a
constant, so `value_and_gradient` needs only that same normalisation.

**Our own patches to 0.2.3** total about 100 code lines in six files:
the scaler gradient, the pymatgen-free expansion, `read_cgd`'s KD-tree,
`cellpar`, the CIF bond cutoff, and small removals. Every one is in
`xtal/mof/pormake/PROVENANCE.md`. PM2's `framework.py` change replaces
the 6 A neighbour list we patched, so that patch is no longer needed
there.

### The library

As measured in PR #96: `bbs/v1` is PORMAKE's 867, which we already
ship. `bbs/v2` has 88 `Node_metal` (352 KB), 227 `Edge_metal` (908 KB)
and 777 `Node_nonmetal` (3.0 MB). The 2406 topologies are identical to
ours. `data/` holds `allowed_oxidation_states.json` and
`metal_donor_coordination_limits.csv`.

**Names collide:** v2's `N1...N777` and `E1...E227` reuse v1's names. A
later folder wins in `Catalog._read`, so shipped as named they would
replace PORMAKE's blocks. No v1 or shipped block is named `M*`.

### How PM2 places a single metal

`_framework_assembler.py:221-318`. A block is "single metal" when it
has one metal and no other real atom, or its name starts with `M`.
Before scaling it is located like any rigid node. After scaling,
`_place_single_metal_node_on_topology_slot` puts the metal at the slot
and each X along the **net's** direction, at the radius the file gave
it (0.9 A). `_target_distance` (cov. radii + role offset) is used
**only to score**, never to place. So PM2 builds Zn-N at 0.9 + 0.9 =
1.8 A, and the scaler sizes the net from 0.9 A arms. Through our path
this gave ZIF-8 a = 15.64 A against 16.99 (PR #96).

### How PM2 ranks rotations

`Builder._energy` copies `framework.atoms`, sets `atoms.calc` to
**any ASE calculator** and takes a single-point energy. With no
calculator, `spacegroup_orbit` ranks by `CollisionChecker` over
linker–linker pairs only. `spacegroup_orbit` refuses past
`max_candidates` (5000) combinations: 12 angles ^ orbits.

We have no adapter that presents one of our `xtal.ff.api.Calculator`s
as an ASE calculator. The ML engines wrap one (`ase_engine`), but UFF
needs the bond graph, which `framework.bonds` provides.

### Measured in Phase 0 (2026-12-11)

Both vendored trees in one process, same net and blocks, PORMAKE2 in
`no_rotation` (also `FrameworkAssembler` with its defaults), sites
matched periodically. The full table is in
`xtal/mof/pormake2/PROVENANCE.md`:

- **Unique fits agree to rounding**: pcu N59 E32 5e-15 A, pcu N59 bare
  0, sny N59 bare 1e-8 A.
- **A free linker turn lands elsewhere**: MOF-5 1.1 A, UiO-66 2.3 A,
  dia N12 E32 4.8 A, with the same atoms and the same cell.
- **tbo (N10 + N12, E14) changes cell**: cubic 61.96 A becomes 51.67,
  66.07, 66.07. The cause is that 0.2.3 re-fits a node with more
  orientations, then mirrored, when its RMSD is over 1 % above the
  slot's best. PORMAKE2's step 1 does neither. The scaler is not the
  cause: swapping the two scalers gives the same cells.
- PORMAKE2's `framework.info` has no `max_rmsd` / `mean_rmsd`.

Running upstream PORMAKE2 itself (jax, pymatgen) was not done. The
ZIF-8 baseline is taken through the vendored tree once the v2 blocks
are in (Phase 1).

### Decisions that follow

1. **Two trees, side by side (decided by the Phase 0 measurement).**
   PM2 does not reproduce 0.2.3 (above), so it is vendored **beside
   it** as `xtal/mof/pormake2/`.
     Its `topology.py` and `local_structure.py` are identical code, so
     they are re-exported from `xtal.mof.pormake`, which keeps one
     KD-tree `read_cgd` and one expansion. Our `Topology.expanded` keeps
     building the one `Topology` both use. A build goes to PM2 only when
     it uses a v2 block or a PM2 rotation mode, so every existing build
     is byte for byte as before.

   Either way it is **copied**: the plan writes no placement, scaling,
   symmetry, metadata or charge code of its own.
2. **jax and pymatgen are trimmed as before**, with the same
   replacement code. `networkx` is not a dependency. `mace` stays out
   of the tree: the calculator is ours, passed in.
3. **The v2 files are renamed on copy, not edited**: `P2N<n>`,
   `P2E<n>`, and `M<n>` kept. The bytes are identical apart from the
   name line. `aliases.json` maps the paper's names (`N12`, `E40` in v2)
   to ours, so "kag + M42 + E40 (v2)" can be typed.
4. **Metadata stays inline**, as PM2 writes it (`# x_roles = ...`). No
   sidecar: PM2's reader and `metadata.infer_endpoint_metadata` read it,
   and every block reaches the builder through the vendored PM2
   `BuildingBlock`. Our catalogue reader (`catalog.BuildingBlock`) gains
   `roles`, `charge` and `ends` by **calling `metadata.parse_metadata_lines`
   and `infer_endpoint_metadata`**, not by parsing again.
5. **Reach: PM2's `_target_distance`, applied before scaling.** This is
   the one behavioural patch to PM2. In Step 1 of
   `FrameworkAssembler.build`, a single-metal node's X radii are set to
   `_target_distance(metal, donor, role) - |X - donor|` of the block that
   meets it. That is 1.98 - 0.90 = 1.08 A for Zn on E27. The function is
   lifted out of the closure, unchanged, to module level so both places
   use it. The patch is listed in `PROVENANCE.md` and is off for
   `as_published=True`, which the upstream comparison test uses.
   Without it, the M-donor bond is 1.8 A in every PM2 build.
6. **Shape-held templates are rigid blocks.** `metal_nodes.template(
   element, shape)` writes a one-metal `.xyz` from
   `coordination.SHAPES` into the run folder. Its name does not start
   with `M`, so PM2 locates it as a rigid node by RMSD and the shape is
   held. Decision 5's radius is applied to it by the same patched step,
   since `_single_metal_local_index` matches it (one metal, nothing
   else). This is the only geometry code we write, and it is a writer
   of `.xyz` files.
7. **Charge and donor limits are PM2's `checker.OxidationChecker`**,
   with its JSON and CSV vendored. We add only the presentation: a
   `BUILD_CHARGE` diagnostic, a report row, the notice.
8. **Ends rule.** PM2 builds a donor linker on a cluster node without
   complaint. Our `build._resolve` refuses it by name using the copied
   roles (decision 7 of PR #96). This is about 30 lines of ours.

## Invariants touched

- *A connection point is 0.75 A from the centroid of the atoms it
  hangs off.* Still true for every carbon-ended block. **Amended**:
  a donor end is where its file puts it, and the metal's point makes
  up the M-donor distance (PM2's `_target_distance`, decided by what
  meets it). This generalises `attach.DATIVE_MN`. It is a CLAUDE.md
  edit in Phase 2.
- *A built framework's bonds are its blocks' own and its joints', never
  perceived.* PM2's `bond_construction='p1_direct'` writes the joints
  from the blocks. They still go through `build.state_bonds` and
  `bond_joints`. A test holds ZIF-8 at 192 Zn-N bonds stated and none
  perceived.
- *Which way round a symmetric node goes* / *a linker's angle about its
  axis.* `consistent` and `as-found` are untouched. *By energy* is a
  third choice: PM2 sets the angles, then `orient.align_edges` and the
  clearance search are **skipped**, because PM2's angles are the
  decision. The report says which rule set the angles.
- *A force field or optimiser never changes the bonding or atoms.*
  *By energy* takes single points on candidate frameworks only. Nothing
  is relaxed and no Document exists yet. `markers.hold_back` is not
  needed, because built frameworks carry no X.
- *A size is estimated before it is built.* The candidate count
  (angles ^ orbits) times the atom count is checked against
  `limits` before the first energy, and refused with
  `SIZE_LIMIT` over the hard limit. PM2's own `max_candidates` stays
  underneath.
- *Every document has an entry.* Builds are filed by
  `Workspace.adopt_build` as now. `mof.random` files a folder of CIFs
  as one run and opens nothing.
- *An agent edits through the same commands.* `Session.build_mof`
  gains `orientation="energy"` and the new names. The skill changes in
  the same commit.

## Phase 0 — the code, vendored (`xtal/mof/pormake2/`) — SHIPPED 2026-12-11

Two commits on `features/pormake2`: upstream byte for byte, then the
trims (jax → our gradient, `read_cgd` and the three unchanged modules
re-exported from `xtal.mof.pormake`, `ase.visualize` and `cellpar`),
with `PROVENANCE.md`, packaging, and
`tests/test_mof_pormake2_vendored.py`. Nothing in the application
imports it yet. `scripts/record_pormake2.py` was dropped because
upstream cannot be run here. The comparison is against the vendored
PORMAKE, which is itself held to the upstream recording.

## Phase 1 — the v2 library — SHIPPED 2026-12-11

As planned, at `xtal/mof/pormake2/database/`, with three changes found
on the way:
- **`ends` is by origin, not by role.** PORMAKE2's role inference reads
  about 70 of PORMAKE's own blocks as donors (azole, pyridine,
  chain_n), and the app already builds its pyridyls on paddlewheels.
- **The ends rule moved here from Phase 2** (`build._check_ends`), with
  *Suggest linkers* and the picker's default keeping to carbon-ended
  blocks. Otherwise the new blocks were offered where they build
  garbage.
- **A build with any v2 block is refused as "not available yet"**
  (`build._resolve`, `decorate.trial`): PORMAKE's reader fails on the
  `# x_roles` lines. Phase 2 replaces that refusal with the routing.

Measured: the first catalogue read goes from about 0.45-0.77 s to
0.57-0.69 s (heavy swap, noisy), the roles of all 1971 blocks take
0.18 s, and `linkers.profile` takes 0.04 s over the v2 blocks.

### As planned

- The script copies the 1092 v2 files from a PM2 checkout, renaming
  them (Decision 3) and changing only the name line. It also writes
  `aliases.json` and copies `data/` (oxidation states, donor limits).
- `Catalog.default` reads the v2 folder after PORMAKE's and before ours.
- `catalog.BuildingBlock` gains `ends` (`carbon`/`donor`/`metal`),
  `roles`, `charge` and `oxidation_states`, from the copied
  `metadata` functions. A block with no metadata is `carbon`.
- Measure the catalogue's first read with 1092 more files, and the
  `linkers.profile` pass over them, on the 8 GB M2. If either passes
  0.5 s, profile lazily per block.
- **Tests** (`tests/test_mof_pormake2_library.py`):
  - `test_every_v2_block_is_upstream_byte_for_byte_but_its_name`: a
    conversion that edits a coordinate has crept in.
  - `test_no_v2_block_shadows_a_pormake_block`: `E40` (v2) silently
    replaces PORMAKE's E40 in every saved request.
  - `test_a_linker_reads_its_roles_and_charge_through_pm2s_reader`
  - `test_a_block_from_before_reads_as_carbon_ended`
  - `test_the_mit_notice_ships_beside_the_blocks`
  - `test_e40_v2_resolves_through_the_alias`
  - `test_the_script_reproduces_the_shipped_library` (skipped without a
    checkout).
- **Size:** S-M.

## Phase 2 — single-metal nodes, both kinds — SHIPPED 2026-12-11

Measured, `P2E27` (imidazolate) on `sod`, against ZIF-8's 16.99 A and
Zn-N 1.99 A:

| Node | a (A) | Zn-N (A) | N-Zn-N (deg) |
|---|---|---|---|
| `Zn_T4`, shape held | 16.895 | 1.885-1.939 | 87-131 |
| `M2`, net decides | 16.897 | 1.899-1.902 | 78-136 |
| `M2`, as published | 15.640 | 1.680-1.682 | -- |

`Zn_T4` + `P2E27` on `dia`, which strains nothing: Zn-N 2.00 A. tbo
(N10 + N12, E14) through PORMAKE2 keeps PORMAKE's cubic 61.96 A.

What differs from the plan below:
- **Zn-N is aimed at 2.03 A, not 1.98.** `_target_distance` has
  `azole` and the files say `azolate`, so it takes the default offset.
  Mapped to 1.98, ZIF-8 is 2.2 % short (16.62 A, Zn-N 1.85).
- **sod is 48 Zn-N bonds, not 192**: twelve zincs of four. 192 is the
  2x2x1, and both are tested.
- A template's file is `held-<name>.xyz`: `Mn_T4.xyz` would be read as
  one of PORMAKE2's `M` nodes and lose its shape.
- No two-connected shape (`linear`): PORMAKE2 sizes a single metal on
  a node slot only.
- The orientation rules are unchanged and find nothing to turn at a
  lone metal; a linker is drawn as written, then turned for room. On
  sod that leaves a closest contact of 1.6-1.8 A between rings. The
  symmetric answer is Phase 4's.

### As planned

- Builds with any v2 block or metal node route to PM2. Every other
  build stays on PORMAKE (`test_an_ordinary_build_never_loads_pormake2`).
- **Port 0.2.3's re-fit into PM2's step 1**: more trial orientations,
  then the mirrored block, when a node's RMSD exceeds the slot's best
  by 1 %. Without it a two-node net (tbo) comes out non-cubic. Also
  record `max_rmsd` / `mean_rmsd` in `framework.info`, which
  `build.py` reads. Both are listed in `PROVENANCE.md`.
  - `test_pormake2_builds_tbo_with_pormakes_cell`
- Decision 5's reach patch in `FrameworkAssembler.build` Step 1.
- `metal_nodes.template(element, shape)` writes shape-held one-metal
  blocks (`Zn_T4`, `Cu_SP4`, `Co_OC6`, `Fe_TBP5`, `Cu_SPY5`, ...).
  CN 7-8 are offered only where PM2's donor-limit CSV allows 8 or more.
  The catalogue lists them as virtual blocks with `ends="metal"`.
  `M<n>` blocks are PM2's, as shipped.
- `build._resolve`: the ends rule (Decision 8), refused by name.
- The amended invariant goes into CLAUDE.md here.
- **Tests** (`tests/test_mof_metal_nodes.py`, `slow` where over 1 s):
  - `test_zif8_shape_held_comes_within_two_percent_of_its_cell`
    (16.99 A).
  - `test_zif8_on_m2_is_built_as_pormake2_places_it_with_our_reach`:
    the net-decides path, with Zn-N 1.9-2.05 A rather than 1.8.
  - `test_the_reach_patch_is_off_as_published`: the upstream comparison
    would compare against a patched build.
  - `test_every_zinc_imidazolate_joint_is_one_stated_zn_n_bond`
    (192, none perceived).
  - `test_a_chelating_carboxylate_bonds_both_oxygens_to_its_metal`
  - `test_a_donor_linker_on_a_cluster_node_is_refused_by_name`
  - `test_a_carbon_linker_on_a_metal_node_is_refused_by_name`
  - `test_dative_point_still_puts_a_pyridyl_where_it_did`
- **Size:** M (most of the work is already in the copied assembler).

## Phase 3 — charge check — SHIPPED 2026-12-11

`xtal/mof/charge.py`, over `checker.OxidationChecker`'s sums and
tables, with `checker.py` itself unchanged. Measured:

| Build | Asked of Zn | Donors | Said |
|---|---|---|---|
| sod, `Zn_T4` or `M2`, `P2E27` (ZIF-8) | +2 | 4 | nothing |
| dia, `P2E12` (pyridine, pyridine) | 0 | 4 | charge |
| dia, `P2E1` (carboxylate, carboxylate) | +4 | 8 | charge, donors |
| dia, `P2E102` (pyridine, carboxylate) | +2 | 6 | nothing |

- **`check` is not what is called.** It passes every block whose name
  does not start with `M`, so a shape-held metal was never checked,
  and it stops at the first failure. A test holds our reading to its
  verdict on `M2`.
- The stated role names do not matter to it: it reads charges and
  donor counts only.
- **The donor limit is under `BUILD_CHARGE` too**, and is checked even
  where a block states no charge, since every linker states its donors.
- **Averages over a kind of node.** On dia with `P2E102` the eight
  zincs have four to seven donors where the sum says six, because each
  linker's way round is the net file's. Nothing is said about that.
- A metal bonded straight to a `P2N` node is not checked for charge,
  and those donors are not counted.

### As planned

- After resolving, run PM2's checker on the slot assignment. If no
  allowed state neutralises the cell, warn and build anyway: the
  verdict, a report row, the notice, and `BUILD_CHARGE` in
  `diagnostics.CODES` and the skill's `diagnostics.md`. A block with
  no stated charge (every v1 block) makes the check silent. The donor
  limit is a warning too, never a refusal.
- **Tests:**
  - `test_zinc_with_two_imidazolates_is_neutral_and_says_nothing`
  - `test_an_impossible_pair_warns_with_the_states_pm2_allowed`
  - `test_a_block_with_no_charge_leaves_the_check_silent`
- **Size:** S.

## Phase 4 — symmetric rotation by energy — SHIPPED 2026-12-11

`xtal/mof/rotation.py` (the search, a subclass of PORMAKE2's `Builder`;
the vendored code is unchanged) and `xtal/ff/as_ase.py` (the adapter).

**`spacegroup_orbit` as released is not symmetric.** Three causes, each
handled in the subclass:

1. An angle is added to the turn the fit left, and Kabsch onto two
   opposite directions leaves that undetermined. ZIF-8's twelve
   candidates at 30 deg were all P1, with contacts of 0.27-0.87 A.
   Angles are now measured from the net's own frame at each edge.
2. Angles are mapped with the net's operations even where the placed
   nodes lack them. On MOF-5 2x2x2 the clusters alternate, so half the
   linkers came out wrong at every angle (best 6696.5 kcal/mol). Only
   the 192 of 384 operations the nodes keep are used: Fm-3m at 6133.6.
3. The first operation joining two edges is taken, though others may
   disagree about the angle. ZIF-8 with all 96 gives P-1; each half of
   the group in which no operation turns a linker in place (two of
   them) is searched instead, and gives I-43m.

`group_mode="cgd"` leaves 32 of 48 edges of a 2x1x1 `sod` unmapped;
`"symmetry"` maps every one, in orbits of 16 and 32, and is used.
Shape-held templates and the Phase 2 reach need nothing special.

| Net and blocks | Edge orbits | Atoms | Build + UFF a candidate (s) |
|---|---|---|---|
| sod, `Zn_T4`, `P2E27` | 24 | 204 | 0.15 + 0.07 |
| pcu, N16, E14, 1x1x1 | 3 | 53 | 0.02 (UFF) |
| pcu, N16, E14, 2x2x2 | 24 | 424 | 0.05 + 0.10 |
| dia / fcu | 16 / 24 | | |

Against `consistent`, UFF at the geometry built, kcal/mol a cell:

| Build | `consistent` | By energy | Candidates, time |
|---|---|---|---|
| sod `Zn_T4` `P2E27` (ZIF-8) | 1.78 A, 1731.5, P1 | 2.15 A, 860.9, I-43m | 48, 3.4 s |
| sod `M2` `P2E27` | 1.65 A, 2855.7, P1 | 2.15 A, 919.4, I-43m | 48, 3.7 s |
| sod 2x1x1, 30 deg | 1.71 A, 3654.2 | 2.15 A, 1728.9, I-43m | 288, 38.4 s |
| tbo N10+N12 E14 | 1.89 A, 22549.0, Fm-3m | 1.98 A, 21661.6, F432 | 24, 10.5 s |
| pcu N16 E14 2x2x2 | 2.33 A, 6133.6, Fm-3m | the same | 12, 1.6 s |
| pcu N16 E14 | 2.33 A, 837.2 | 2.33 A, 837.3 | 12, 0.3 s |
| fcu N419 E14 | 1.77 A, 19063.2 | 1.77 A, 19030.5, not symmetric | 12, 2.2 s |
| hcb N10 E14, stacked at 3.4 A | 1.90 A, 470.9, P6/mmm | 2.25 A, 452.3, C2/m, not symmetric | 12, 0.4 s |
| dia `Zn_T4` `P2E27` | 1.54 A, 3493.0 | 2.00 A, 795.0, not symmetric | |
| dia `Zn_T4` `P2E12` | **1.75 A, 579.4** | 1.41 A, 1234.4 | |

The `consistent` column for imidazolates was remeasured after CI found
it differed by machine (ZIF-8 1.52, 1.63 and 1.65 A): which end of an
edge came first was a rounding error, and a linker that is not the same
both ways round went in end for end. `build._ends_in_order` settles it
for PORMAKE2's builds. PORMAKE's keep the old order, and the fault.

ORB-v3 through the adapter picks the same ZIF-8 (2.15 A; 16 candidates
at 45 deg, 34 s with the model's load, 2.3 GB).

What differs from the plan below:
- **The step is 15 deg, not the paper's 30**, which never reaches the
  45 a cubic net's linkers sit at: MOF-5 2x2x2 at 30 is R-3, 70 kcal/mol
  higher.
- **It is not always lower.** On dia no operation settles the linkers,
  and with `P2E12` `consistent` wins by 655 kcal/mol. The report has a *Symmetric: no*
  row, and nothing falls back on its own.
- A candidate with unbonded atoms under 1.0 A is given no energy.
- The choice is in the form, `xtal run` and the agent's build already;
  Phase 5 keeps the block picker.

### As planned

- `as_ase.calculator(engine, bonds)`: an ASE `Calculator` over one of
  ours. For an `ASECalculator` it returns the wrapped ASE calc. For UFF
  (or xTB, DFTB+) it builds a `Structure` from the atoms and PM2's
  `framework.bonds`, stated, never perceived, and returns energy only.
- `orient.ENERGY = "energy"`: `build._build` calls PM2's
  `Builder.build(rotation_mode="spacegroup_orbit", calculator=...)`
  with the Force Field panel's engine, read the way the scan dialog
  reads it. With no usable engine it uses PM2's clearance fallback, and
  the report says which. The angle step (30 deg default, as in the
  paper) is a form field.
- Sized before the first candidate (see Invariants). Progress shows
  as "candidate k of n", and Stop is honoured between candidates.
- The window's MOF builder form adds *By energy (symmetric)* to
  Orientation, with a line naming the engine it will use.
- **Tests** (`tests/test_mof_orientation.py`, `tests/test_ff_as_ase.py`):
  - `test_the_uff_adapter_gives_the_engines_own_energy`
  - `test_energy_orientation_is_the_minimum_over_pm2s_candidates`
  - `test_symmetry_related_linkers_get_the_mapped_angle` (MOF-5).
  - `test_no_engine_falls_back_to_clearance_and_says_so`
  - `test_too_many_candidates_is_refused_before_the_first_energy`
  - `test_consistent_is_still_the_default_and_unchanged`
- **Size:** M.

## Phase 5 — the window and the agent — SHIPPED 2026-12-11

- **One rule for both**, `xtal/mof/ends.py`: `refusal` is what
  `build._check_ends` raises, `barred` what the picker greys, and both
  ask `meet`. `tests/test_mof_ends.py` holds them to each other over
  every combination of ends on four kinds of net.
- **The picker reads downwards.** A row is greyed by the node rows
  above it and never by one below. Greyed against every neighbour at
  once, MOF-5 has no first click that leads to ZIF-8: the cluster bars
  the donor linker, the carbon linker bars the metal, and an empty
  linker bars both. The same file holds that every framework that
  builds is reached from any other, top row first.
- **Nothing is taken off a row.** A linker the new node cannot take
  stays, with the reason under it, and Build is greyed until it is
  changed. A saved request that cannot be joined opens the same way.
- Three groups in a row's list (carbon ends, *Single metal* with the
  held shapes first, donor atoms), and *Any ends* beside it narrows
  **that row**: a framework of single metals wants metals in one row
  and donors in the next, so one filter for the dialog was no use.
- The search takes `v2:E40`, roles in either spelling (`azole` finds
  what `azolate` does) and shapes. **The chosen block survives a search
  that does not match it**; it used to be emptied out of its row.
- On a net of one node every donor node is greyed: two donor ends
  would need a metal as the linker between them.

| | Before | After |
|---|---|---|
| Open on `pcu` | 384 ms | 389 ms |
| Open on `sod`, `Zn_T4`, `P2E27` | 396 ms | 410 ms |
| Change a block, same ends | 1-2 ms | 4 ms |
| Change a block, other ends | 1-2 ms | 20-23 ms |
| Change net, `sod` to `dia` | 61 ms | 68 ms |
| Search | 30 ms | 34-40 ms |

### As planned

- Block picker: a *Single metal* group (templates and `M<n>`, by
  count); an *Ends* column and filter; search on aliases and roles
  ("azolate"). A block whose ends cannot meet its neighbour's is greyed,
  with the reason in its tooltip.
- `Session.build_mof` takes the new names (`orientation="energy"` since
  Phase 4).
  The skill's MOF page and `mcp.md` gain them and `BUILD_CHARGE`.
- **Tests** (`tests/test_mof_ui.py`, `tests/test_agent_skill.py`):
  - `test_a_four_connected_slot_offers_zinc_tetrahedral_and_m2`
  - `test_a_donor_linker_is_greyed_beside_a_cluster_node`
- **Size:** M.

## Phase 6 — random generation, CLI — SHIPPED 2026-12-12

`xtal run mof.random -p count=20 -p seed=1 -p mode=metal|v1 --workspace
DIR` (`xtal/modules/mof_random.py`), an action of the MOF builder with
`listed=False`, so it is in `xtal modules` and in no menu.

| seed 7, 20 names | Built | Atoms overlapping | Draw | Build, each |
|---|---|---|---|---|
| `metal` | 19 | 7 | 1.8 s a name | 0.7 s |
| `v1` | 19 | 0 | 10.6 s a name | 0.5 s |

The one failure in each is a net drawn by edge midpoints (`cds-b`,
`bcu-b`), whose slots our catalogue cannot work out; four of the 472
nets in the draw are like that. No metal build has a charge warning.

What is worth knowing:
- **A failed name is not replaced**: `count` is how many are named, and
  a seed is then the same list whatever fails.
- **Upstream's first name waits for every net to be loaded**, ten
  minutes and more. The list it would make is shipped, with each net's
  kinds of edge (`scripts/pormake2_topologies.py`).
- **Upstream's `v1` draw rested on rounding** (a tie of 1e-8 A); it is
  1e-4 now, in name order (`node_selection.py`).
- **`v1` draws the best-fitting cluster and not a fitting one**: an
  octahedral slot is always N16, so its variety is in the nets and the
  linkers.
- **The screens do not look at room.** `metal` draws single metals
  bridged by linkers a few atoms long, on nets of any shape.
- `mode=metal_nonmetal` is vendored and not offered.

### As planned

- Vendor `random_mof_generation/` (`mof_names`, `mof_generation`,
  `_common`). Its MACE option is replaced by our engine through
  `as_ase`.
- `xtal run mof.random count=... seed=... mode=metal|v1` writes names
  (with PM2's JSON sidecar of settings) and CIFs into one run folder,
  and opens nothing. Each CIF goes through `state_bonds` as a build
  does.
- **Tests:**
  - `test_the_same_seed_names_the_same_frameworks`
  - `test_every_sampled_name_passes_pm2s_screens`
  - `test_random_builds_land_in_one_run_folder`
- **Size:** S-M.

## Phase 7 (after PR #95 merges) — From a synthesis builds single-metal votes

- `candidates.linker_block` stops refusing azolate and pyridyl linkers
  where the voted node is a single metal, using `P2E*` blocks matched
  by SMILES where one exists. **Size:** S.

## Verification (end to end)

- `python .claude/skills/run-app/drive.py --scratch DIR` with the MOF
  builder: `sod`, `Zn_T4`, `P2E27`, then `--viewport-shot zif8.png`.
  The shot should show sodalite cages, Zn tetrahedra and no stray
  bonds. Repeat with `M2` (net decides).
- Force Field panel: UFF4MOF with the cell relaxed. Expect a near
  16.87 A and Zn-N 1.90-1.96 A.
- *By energy* on MOF-5 with UFF. The report names the engine, the
  candidate count and the chosen angle per orbit.
- `xtal run mof.random count=5 seed=1` writes five CIFs that open
  clean.
- Per phase: `python -m pytest -q -n0 tests/test_mof_vendored.py
  tests/test_mof_pormake2_library.py tests/test_mof_metal_nodes.py
  tests/test_mof_builder.py tests/test_mof_orientation.py`. Then the
  full suite once at the end, `-n 3`.

## Docs

- **CLAUDE.md**: the `xtal/mof/` layout row (PM2 vendored, v2 library,
  `metal_nodes.py`); the connection-point invariant amended for donor
  ends; a new invariant, "a joint pairs carbon with carbon or donor
  with metal"; *By energy* in the linker-angle invariant.
- **docs/TODO.md**: replace PR #96's scheduled *Single-metal nodes*
  section with this plan's phase table. Delete each phase's section
  when it ships.
- **PR #96**: replace `docs/plans/pormake2-single-metal.md` with this
  plan, or close it once this is scheduled.
- **Manual**: the MOF builder chapter gains single-metal nodes, a ZIF-8
  walkthrough and *By energy*. The bibliography gains the PORMAKE2
  paper (doi 10.1021/acs.chemmater.6c02674).
- **Skill** (`xtal/agent/skill/`), in Phases 3 and 5.

## Suggested order

0 → 1 → 2 → 3 → 4 → 5 → 6, then 7 after #95. One commit per phase.
Phases 0 and 1 change no build. Phase 2 is the feature. Phases 3 and 4
can swap.
