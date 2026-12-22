---
paths:
  - "xtal/mof/**"
  - "xtal/modules/mof*.py"
  - "xtal/modules/synthesis.py"
  - "scripts/synthesis_precedents.py"
  - "xtal/analysis/interpenetrate.py"
  - "xtal/analysis/topology.py"
  - "xtal/analysis/rcsr.py"
  - "xtal/build/clearance.py"
  - "xtalapp/dialogs/mof_*.py"
  - "xtalapp/dialogs/draw_block.py"
  - "xtalapp/dialogs/save_block.py"
  - "xtalapp/dialogs/interpenetrate.py"
  - "xtalapp/widgets/catalog_picker.py"
---

# The MOF builder

## Layout

| Package | What it is |
|---|---|
| `xtal/mof/`, `xtal/build/` | PORMAKE frameworks (`orient.py` is which way round a node goes, `rotation.py` the linkers turned by symmetry and ranked by energy), and SMILES to a molecule: `sketch.py` is a molecule as drawn (no Qt, no RDKit; `chem.py` turns it into CXSMILES and back), `coordination.py` the shapes a metal is built with. **PORMAKE is vendored** at `xtal/mof/pormake/` — MIT, trimmed of `jax`, `pymatgen` and `networkx`; see its `PROVENANCE.md`, and do not reformat it. **PORMAKE2 is vendored beside it** at `xtal/mof/pormake2/` (MIT, commit `6e1ca05f`), trimmed the same way, its unchanged `topology`/`local_structure`/`neighbor_list` re-exported from PORMAKE's; it is not PORMAKE's successor here, since it places free linker turns elsewhere and drops the mirrored re-fit, so **no build of PORMAKE's blocks goes through it** (`test_an_ordinary_build_never_loads_pormake2`). Its 1092 v2 blocks are in `xtal/mof/pormake2/database/bbs/`, copied byte for byte by `scripts/pormake2_blocks.py` and renamed `P2N<n>`/`P2E<n>` (PORMAKE uses `N`/`E` for other blocks; `M<n>` kept), with `aliases.json` for the paper's names (`v2:E40`); a build with one of them or a single metal, and no other, goes through it (`build.needs_pormake2`). Its random sampler (`random_mof_generation/`, names in upstream's spelling, read onto our `P2` blocks by `V2Database`) is `xtal run mof.random` (`xtal/modules/mof_random.py`, `listed=False`: the command line only): each name goes through `mof.build.build` into one run folder, written as it finishes; a seed names the same frameworks everywhere, so a failed one is a row and is never replaced. `metal_nodes.py` is the single metals with their shape held (`Zn_T4`, `Cu_SP4`), listed without a file and written into the run folder; the catalogue reads each block's roles and stated charge with PORMAKE2's own `metadata.py`, loaded by file so the builder is not imported. The MOF builder needs the `ase` extra, the molecule builder the `build` one; the check is `find_spec` and never an import, and the entries grey out naming the extra. |
| `precedent.py`, `candidates.py`, `typed_linker.py` | `precedent.py` is **From a synthesis** (Modules ▸ MOF builder ▸ From a synthesis…, one form; `xtal run synthesis.forecast` is the vote alone): the nearest published syntheses vote on node and net, over `data/precedents.json.gz` (CoRE MOF 2024 joined with SynMOF-ME by refcode family, written by `scripts/synthesis_precedents.py`, which also prints the held-out accuracy quoted in `BASIS`); a share is not a probability, and another table is another `Source`. `precedent.linker_key` puts back the protons MOFid writes as radicals, so a typed azole matches; change it and run the script with `--rekey`. `candidates.py` builds what it names (`synthesis.build`): the typed linker as a block by its donor (`typed_linker.py`: a carboxylate, pyrazolate or tetrazolate is the node's, and a carboxyl's carbon becomes the point, so a double bond keeps its E/Z; a pyridyl or imidazolate is whole, a point on each N, its ends stated `donor` in its file, its node the typed element's shape-held metal nearest the slot's shape, `Zn_T4`), plain clusters of exactly the voted metals, the typed one among them (TiCl4 + BDC opened a zinc framework) -- or, for a bridging azolate, of a voted lone metal, since MOFid takes those clusters apart; and two the vote has no net for, scored `--` and saying so: the shipped `MBDP` rod of the typed metal for a two-ended pyrazolate voted a lone metal (Zn(BDP)), first, and a 12-connected cluster no voted net fits on `fcu` (MIL-125), last -- test builds best-ranked first until *Frameworks to open* (`top`) distinct net-and-node builds come out clean or the time budget is spent, each opened in a tab -- **a build with atoms overlapping is never opened**, only listed (`JobResult.more` carries all but the first, and the CLI and the agent file them too). |
| `analogue.py` | Hf put in a Zr cluster where the catalogue has no Hf one (`Hf-N419`, written beside the linker block), called hypothetical in the row and the tab. One pair, coordinates untouched, because Zr-O and Hf-O agree to 0.03 A over the catalogue; **do not add a pair without rescaling it**. |
| `oxidation.py` | The state a metal source states (`TiCl4` +4, `ferric chloride` +3; `titanium` and `iron chloride` are open) and the most a node holds, for From a synthesis. A candidate that cannot hold the salt's goes last with the reason in its row and is **never built or opened**, and never hidden: CrO3 does make MIL-101(Cr). **Read one way only**: an oxygen drawn with no hydrogen counts as oxide and one undrawn counter-ion is allowed for, so "holds too little" is wrong for 0 of the 174 clusters of single-state metals (a test counts them), where "asks too much" was wrong for 21, being anions with cations in the pores. So TiCl3 is not kept from a Ti(IV) node. |

## Invariants

- **A connection point is 0.75 A from the centroid of the atoms it
  hangs off**, not a bond length — `mof.block.CONNECTION_DISTANCE`,
  measured over the 867 blocks PORMAKE ships. A block written at 1.4 A
  builds a framework with every linker bond twice too long and nothing
  reports it. It is an `X`, so everything that holds a marker back at
  the door already holds these back too, and there is no *Unmark*: an
  `X` does not remember what it was, so the way back is Ctrl+Z.
  It said *the atom* until 2026-09-20, and that is why MFU-4l and
  Ni3(HITP)2 could not be built: a chelate meets its metal through two
  atoms, and marked one at a time those blocks come out with twice the
  coordination number they have and fit no net in the catalogue.
  **An attachment is one `X` plus the *distinct* body atoms bonded to
  it** — `xtal/mof/attach.py`. The bond block said so all along and
  PORMAKE has always read it, so nothing new enters the `.xyz`.
  Distinct and never the bond count: 54 shipped points carry more than
  one bond *record* and 52 name one partner twice, across 26 blocks.
  With one member the centroid is that atom, so every single-point
  block is written byte for byte as it was, pinned by a test rather
  than argued. Two bonds are no longer refused; what is, is a point
  bonded to another point, members further apart than
  `attach.MAX_ATTACHMENT_SPAN`, and a point facing back into the
  molecule — judged one bond in and never against the block's middle,
  because a node's arms are concave and 77 of the 4256 shipped points
  face their own centroid. *Mark as one connection point* is the
  gesture that makes one, and the grouping is the structure's own
  bonds rather than new state on a marker, which is why there is
  still no *Unmark*. **A joint is as many bonds as the two ends have
  members**, paired by rectangular assignment on distance so that
  every member arrives bonded: PORMAKE writes one bond per joint and
  which member it keeps is an accident, so `build._joints_of`
  enumerates them from `info` instead and the enumeration owns the
  joint. MFU-4l on `pcu` goes from 6 joints to 12.
  **A donor end is the exception**: PORMAKE2's v2 blocks keep their X
  0.9 A from the donor, as their files say, and the *metal's* point
  makes up the rest -- `_target_distance(metal, donor, role)` less
  what the linker brings, set before the cell is scaled (`_reach` in
  the vendored assembler, off under `as_published`). So a one-metal
  block's X radius is a placeholder, and what it meets decides it.
  A pyridine (`pyridine`, `pyridine_N`, `pyrimidine_N`) on a metal
  PORMAKE's crystal-cut nodes have one on takes their median instead,
  by donor count (`metal_nodes.PYRIDYL_N`, re-measured by a test):
  the radii built Cu-N at 2.13 for the crystals' 2.04, and Zn-N at
  2.03 for 2.15. An azolate is left to the radii, which build ZIF-8
  nearer its cell than its own 1.99 does. A synthesis's linker says
  which neutral nitrogen it has (`pyridine_N`, `imidazole_N`,
  `amine_N`), so a DABCO is not sized as a pyridine.
- **Which end of an edge comes first is the geometry's, in a
  PORMAKE2 build** (`build._ends_in_order`). Both ends are the same
  distance from the middle, and sorted by that distance the last bit
  decided it, so ZIF-8 was three different builds on CI's machines.
  PORMAKE's own builds are left as they were.
- **A single metal is held to a shape or left to the net, and the
  report says which.** `Zn_T4` is a rigid block: fitted to its slot,
  its polyhedron kept. `M1`-`M88` are PORMAKE2's, their angles the
  net's, and their RMSD is 0 whatever those are -- so the angles and
  the metal-donor bonds are measured and said
  (`BuildOutcome.metals`). PORMAKE2 reads which off the *file name*
  (an `M` first), which is why a template is written as
  `held-Mn_T4.xyz`. A lone metal has no face, so neither orientation
  rule turns one; a linker on one is drawn as written and turned only
  for room, as everywhere.
  **Its charge is screened, never refused** (`xtal/mof/charge.py`,
  `BUILD_CHARGE`): PORMAKE2's own sums against its own tables, for a
  held shape as for an `M` node (its `check` passes the first), and
  silent where any other block states no charge.
- **Which way round a symmetric node goes is a tie, and the default
  breaks it so that the faces across every edge agree.** An
  octahedral node fits its slot 24 ways at the same RMSD while its
  body moves 8.2 A between them. `xtal/mof/orient.py` enumerates that
  tie set — the block's rotation group from ordered *pairs* of
  connection directions and the normal they span, never triples,
  because three directions of a planar block span no volume and
  triples would call a trigonal node unsymmetric — and `consistent`,
  **the default since 2026-09-21**, minimises `attach.pair_cost` over
  the two nodes each edge joins; it is what builds MOF-5 with its
  clusters alternating. It was `as-found` until then, and what made
  the change safe is structural: the search **starts from the fit**
  (`orient._admit` -- the fit need not be in the tie set `tie_set`
  locates afresh), moves a node only where it is *strictly* cheaper,
  and a second pass is **thrown away** if its `max_rmsd` is worse
  than the first's by more than `orient.FIT_SLACK` or its cell is not
  the first's to `orient.CELL_SLACK` (0.5 %): a tie cannot move the
  cell, and `dia` on N623 turned collapsed *b* to 0.007 A with every
  block "fitting" to 1e-4. `build._build` returns
  at pass 1 unless some *node* presents a frame -- several atoms at a
  point, or a face -- so a build of faceless nodes is what PORMAKE
  made. `as-found` stays, one down in the form, and is PORMAKE's
  choice of which way round every node goes; its linkers are drawn as
  written (below), which PORMAKE left to rounding. The upstream
  comparison in `test_mof_vendored.py` asks for it by name, and reads
  nothing a linker's turn changes. The results table's *Joint twist left* is
  what the rule could not fix: `pcu` x 1x1x1 on N16 is 6.0 over 3,
  because one slot cannot alternate.
- **A face is scored, never bonded.** A connection point standing for
  one atom presents the plane of that atom and its two other
  neighbours (`attach.face_of`): a carboxylate on N16, a ring on E14.
  That is why MOF-5's clusters alternate -- a Td node's opposite
  carboxylates are a quarter turn apart, so neighbours the same way
  round meet with the two carboxylates on each linker at 90 degrees,
  against 0 in the crystal. The plane is the atom's and its
  neighbours', never where the `X` was written (2045 of 3899 shipped
  faces have it off the plane); one neighbour (linear) or three
  (a rotor, a metal) is no face. A face never enters `members_of`,
  so joints and bond counts are what they were: `bond_joints` still
  asks `_is_polydentate`, and MOF-5 has its 48 joints.
- **A linker's angle about its own axis is not "as found", because
  the fit never found it.** Placing a two-connected block is Kabsch
  on two vectors — "not uniquely defined", as scipy says out loud —
  so `orient.align_edges` settles it in closed form after every
  build, whatever `orientation` asked for, and that is not a hole in
  the rule above: there is no earlier decision there to be faithful
  to. It is a refinement and not a second fit because **both
  connection points are on the axis** and a turn about it moves
  neither, so the RMSD, the relaxed cell and every X-to-X
  coincidence stay true. `phi* = -arg(sum z_here conj(z_there))`
  over the unit laterals, the pairing re-solved once at `phi*`; the
  cost is `attach.pair_cost`, the same one the discrete rule
  minimises. What turns is asked of the **block** — two points and a
  face at one of them — and never of the slot, so a two-connected
  *node* turns too. **Faces count only under `consistent`**
  (`align_edges(faces=...)`) -- the default, so E14 turns until its
  ring lies flat on both carboxylates it meets; under `as-found` no
  shipped block is on that list. Ni3(HITP)2's own blocks come back
  wanting 6e-08 radians, which is the crystal's angle and below
  `_STILL`. **Room comes first, and the closed form breaks its ties**
  (`xtal/build/clearance.py`, since 2026-09-28): an angle whose atoms
  come no closer than `clearance.CLEAR` (1.5 A) to anything, the
  block's own images included, is kept as it is. Otherwise a full turn
  is sampled every 10 degrees, and of the angles within 0.1 A of the
  best clearance the one nearest φ* is taken. So a block with a
  substituent is turnable under either rule, even with no face to
  present. The search samples from the preferred angle, not from
  wherever the block sits, and a build that was clear with the search
  writes what it wrote with it off, to the byte (a test holds MOF-5
  2x2x2 under both rules). **Where nothing prefers an angle, the
  linker is drawn as it was written** (`orient.as_drawn`, since
  2026-09-29): under `as-found`, and under `consistent` for a linker
  with no face at either end. Every linker is settled there before
  any is searched for room, so none is measured against a neighbour
  the fit left. It used to stay where the fit put it, and the fit
  never put it anywhere: Kabsch onto an edge's two opposite
  directions is rank one, and the turn it returns is the SVD's
  completion of a null space -- a 1e-9 A nudge to E14 moved MOF-5's
  atoms by up to 5 A as found, and OpenBLAS (macOS Intel, Windows)
  built 2-phenyl-BDC with its ring on the other side from
  Accelerate. `test_a_rounding_error_in_a_linker_does_not_turn_it_
  as_found` holds it.
  **By energy (`orientation="energy"`) is the third choice, and never
  the default** (`xtal/mof/rotation.py`, since 2026-12-11): the nodes
  go as `consistent` puts them, then PORMAKE2's `spacegroup_orbit`
  turns the linkers the net's symmetry relates together, every
  `angle_step` (15 degrees), and the Force Field panel's engine ranks
  the unrelaxed candidates; `align_edges` and the turn for room are
  skipped. PORMAKE2's search is run through a subclass, because as
  released it added its angles to the turn the fit left and used
  operations the placed nodes do not have: ZIF-8 came out P1 at
  0.3-0.9 A, against I-43m at 2.15 A (`consistent` is 1.78). With no
  engine that can rank them it is PORMAKE2's clearance ranking, and
  the report says so and why. Sized before the first energy
  (`limits.check_rotation`). It is not always lower -- where no
  operation settles a linker (ZIF-8's blocks on `dia`) the report says
  *Symmetric: no* and `consistent` is better.
- **A layer net is stacked after it is built, never by the builder.**
  The layers are the RCSR's own: every 2-periodic net in its file
  that PORMAKE can build on (196 of 200; `catalog.PORMAKE_REJECTS`
  names the four), written flat in the plane group's layer group at
  c = 10 by `rcsr.as_layer` and held as text (`catalog.rcsr_layers`)
  -- PORMAKE is handed a file only when one is built on. `hcb` is,
  value for value, the hand-written file it replaced in
  `xtal/mof/library/nets/`, which is gone. PORMAKE's scaler multiplies
  *c* with everything else (10 → 107 A on Ni3(HITP)2), so `xtal/mof/layers.restack` rewrites it,
  moving framework, net and placed blocks together and putting the
  sheets' *mean planes* one spacing apart. A layer is known by its
  graph (`Topology.is_layer`), and a spacing or offset given for a
  3-periodic net is refused, never ignored. PORMAKE's own nets arrive
  already answered -- every one is 3-periodic, recorded by
  `catalog._record_pormake_dimensions` and re-derived by a slow test
  -- because asking 2400 graphs is ten seconds, and the picker's
  3D / 2D boxes need the answer for every row. The RCSR's layers are
  told the opposite, and re-derived the same way.
- **A joint pairs carbon with carbon, or donor atoms with a single
  metal, and nothing else.** `BuildingBlock.ends` is `metal` for a
  one-metal block, `donor` for a PORMAKE2 v2 block or one whose file
  states its points' roles as a v2 file does (a pyridyl or imidazolate
  typed into From a synthesis), and `carbon` for every other --
  PORMAKE's, ours, the user's -- decided by where the block came from
  and what it states, never by roles worked out, because PORMAKE ships
  pyridyl linkers that build against paddlewheels today.
  `build._check_ends` refuses any other pair by name before anything
  is built: a donor-ended linker on a carboxylate cluster builds, and
  is not a framework. **The rule is `xtal/mof/ends.py`**, and the
  picker greys by it (`barred`), each row by the node rows *above* it
  only: greyed both ways, a cluster and its carbon linker hold each
  other there. A chosen block is never taken off a row; Build waits. *Suggest linkers* offers carbon-ended blocks
  only.
- **A built framework's bonds are its blocks' own and its joints',
  never perceived.** `build.state_bonds` stores the blocks' bond
  lists as the graph (`set_perceived`, against the structure's own
  rules), **each bond to the copy of its partner the block placed,
  never the nearest copy** -- a paddlewheel's 2.9 A Zn-Zn in sheets
  stacked 3.4 A apart has the next sheet's Zn 0.53 A away, and stored
  as the bond that collision went unreported -- and the joints stay `bond_joints`' explicit bonds;
  `Workspace.adopt_build` writes the CIF with `perception=True` so
  reopening it does not perceive either. Reading PORMAKE's CIF back
  and perceiving it bonded whatever overlapped -- 2-phenyl-BDC on
  pcu/N16 as found gave five hydrogens two partners each. A clean
  build states exactly what perception finds (a test holds MOF-5 to
  it); an unbonded pair under `build.OVERLAP` (1.0 A) is a warning
  naming both blocks -- the verdict, an *Atoms overlap* report row,
  the new tab's notice, and `BUILD_OVERLAP` for an agent -- and never
  a refusal. Recalculate Bonds is still how a person asks for
  distance instead. **The C-C from a carboxylate to its linker is
  stated aromatic** (`build.state_carboxylate_links`,
  `bonding.carboxylate_links`), as Set Bond Type would: inferred, it
  is single, and UFF turns the carboxylates out of the ring plane.
  Only to a flat, three-coordinate carbon -- an aromatic bond makes
  both ends resonant.
- **An interpenetrated framework carries the bonds its copies had,
  and the detector says whether it worked.**
  `xtal/analysis/interpenetrate.py` enumerates rather than theorises
  (there is no topological test for which nets self-interpenetrate):
  Class Ia translations from the index-*n* superlattices of the
  structure's lattice, and at two-fold the Class II inversions
  through eighth-cell points -- which for a centrosymmetric framework
  are translations, and are how 2-fold MOF-5 is found at ¼,¼,¼,
  which no half-vector of its F cell reaches. Rows a *detected*
  symmetry relates are one row. Each is scored by the closest contact
  between copies; one closer than the bond rules' criterion or
  `MIN_CONTACT` is refused by name. Copies carry explicit bonds, the
  stored perceived graph and the drawn net -- nothing is perceived --
  and the array is refused unless `copies()` (the sum of
  `Net.multiplicity` over components) counts *n* times the original.
  Same cell, P1. Two doors: Structure ▸ Interpenetrate… and the MOF
  builder's `interpenetration`.
- **A building block drawn in the MOF builder goes to
  `<workspace>/blocks/`**, which the catalogue reads alongside
  PORMAKE's — `Workspace.blocks`, `Catalog.default(also_blocks=...)`.
  It is an ordinary directory of the workspace, so the tree shows it
  without being taught to; and because there is always a workspace,
  Draw no longer demands a folder be named before it will save.
