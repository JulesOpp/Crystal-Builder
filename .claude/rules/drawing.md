---
paths:
  - "xtal/view/**"
  - "xtalapp/viewport/**"
  - "xtal/core/rings.py"
  - "xtal/core/scalars.py"
  - "xtal/core/atom_groups.py"
  - "xtal/core/tracking.py"
  - "xtal/commands/atom_groups.py"
  - "xtalapp/docks/style_panel.py"
  - "xtalapp/docks/move.py"
---

# Drawing, picking and view state

## Layout

| Package | What it is |
|---|---|
| `xtal/view/` | How a structure is drawn, with no Qt or VTK: the `ViewSettings` record and its checks (`settings.py`), the named styles and the colour scales; the scene builder (`builder.py`, Structure + ViewSettings -> `SceneModel`), the scene model (`scene.py`, flat arrays of what to draw), the Skeletal style's folding and its cut, wedged and hashed bonds (`sketch.py`), and `Projection` (`projection.py`, world to picture as plain arrays; `projection_from` builds one for a described camera, as VTK frames it after Reset View, and refuses a zero direction; `vtk_scene.projection_for` reads the live one). All moved from `xtalapp/viewport/` (whose old names are aliases of these) so the agent's headless `view`/`set_view` and a headless export can use them. |

## Invariants

- **A style draws the structure; it never changes it.** The Skeletal
  style (`xtalapp/viewport/sketch.py`) writes each atom as its element
  and folds a hydrogen into its neighbour's label (`NH2`, `OH2`) --
  the H is not drawn, its bond is not drawn, and it cannot be clicked,
  but the site and the bond graph are untouched, and any other style
  shows it. Labels are counted off the stored graph: nothing is
  perceived to decide what an atom is called. A hydrogen on a metal,
  a bridging one and one on an `X` stay atoms of their own. A label's
  box interrupts the ink behind it but not a pore sphere, by default:
  the box is drawn in the translucent pass before the sphere with
  order-independent transparency off (`vtk_scene._set_label_box`),
  because VTK honours a depth-mask override in that pass alone.
- **A ring is a primitive ring of the stored graph.** Style ▸ Rings
  fills each with a face coloured by size (`xtal/core/rings.py`,
  `builder._emit_rings`): Franzblau's shortest-path rings, so two
  fused hexagons are two faces and never a third round both --
  unfiltered, a 24 x 24 graphene sheet has 1728 ten-cycles. Read off
  the stored graph, never perceived, no dummy in any ring, memoised
  until the chemistry changes, and found in a cell smaller than the
  ring (graphene's two-atom cell), which `bonding.find_rings` -- the
  aromaticity search -- does not do. A face is drawn only where every
  atom of its ring is.
- **A polyhedron is drawn from the stored graph, and what makes one is
  view state.** `builder._emit_polyhedra`: the vertices are a centre's
  bonded neighbours; three, or a flat set (square-planar MX4), is one
  two-sided face fanned in its plane (`_planar_face`), more is the
  convex hull. Both polyhedral styles take the **metals** as centres
  unless Bond Rules names others (`ViewSettings.polyhedron_centres`),
  and Bond Rules' *Polyhedra* column is
  `ViewSettings.polyhedron_pairs_off` -- an unticked pair is no vertex
  and its bond is drawn as a bond. **Never in `BondRules`**: its
  `signature()` keys the stored graph, so a tick there would perceive
  the bonds again.
- **Colour by draws a number; it never stores a colour.** The Style
  panel's *Colour by* (`xtal/core/scalars.py`, `ViewSettings.color_by`)
  colours bonds by length or atoms by coordination, angle, smallest
  ring or charge, read off the stored graph at build time and written
  nowhere, so *Element* brings back the colours chosen by hand. **No
  value is NaN, drawn grey and off the scale, never zero**: an atom
  with fewer than two neighbours has no angle, and only three and four
  neighbours have an ideal one (120, 109.5) -- with 180 for two, the
  ether oxygens were the brightest atoms on MFU-4l. The range is the
  whole cell's, not the drawn atoms', and a colour bar replaces the
  element legend.
- **A hidden atom is still in the structure.** View ▸ Show Only
  Selected is `Document.hidden`: view state, never an undo step,
  never saved, read by the scene builder alone -- not drawn, not
  completed as a ghost, no bond to it drawn, so it cannot be picked
  -- and every calculation, export and save sees the whole cell. An
  edit keeps the same atoms hidden by where they are
  (`Document._keep_hidden`, `xtal/core/tracking.py`), because a
  substitution renumbers the cell; what an edit adds is shown.
  **Through a symmetry or cell change the command says where the
  atoms went**: every `StructureOperation` states
  `atom_map()` (`old = M·new + t`, inverted for an undo) -- the two
  lattices' map unless it moves the origin or the atoms, and
  Standardize (spglib's `P, p`), Invert, a subgroup's setting, a slab
  and Move origin say so. Where they were is not enough: Standardize
  moves ZIF-8's origin and lost 93 of its 102 atoms that way. Matched
  both ways at 0.05 A, so a supercell hides every copy of a hidden
  atom and a primitive cell the atom standing for any hidden one.
  `test_every_structure_operation_states_a_map_that_finds_its_atoms`
  sweeps every operation, and a new one fails it until it is added.
  **An atom group is the same view state with a name**
  (`xtal/core/atom_groups.py`, `Document.atom_groups`): a hidden
  group is in `hidden_mask` beside Show Only Selected's set, a
  colour is drawn in place of the element's on the atom and its bond
  halves, and both follow their atoms exactly as the hidden set does
  (`Document._keep_atom_groups`). **Making, colouring and deleting
  one are undo steps** (`xtal/commands/atom_groups.py`) that touch no
  crystal and announce `atomGroupsChanged`, never `structureChanged`;
  a tick and a rename are not. Never in a
  CIF or an export, but **saved in the project's session** -- a
  restore that no longer fits its cell is dropped. Where groups
  overlap the later wins; *Colour by* and charges draw over all of
  them, and Show All ticks every group again. **A CIF's embedded
  SHELX file makes one group per non-zero PART** (`xtal/io/shelx.py`,
  read from `_shelx_res_file`): the reader leaves
  `meta["shelx_parts"]` and the Document pops it into groups as it is
  built, so a reopened project never makes them twice.
- **A drag moves the copy the cursor has hold of.** Move mode displaces
  *sites*, but the delta it is given is the one the drawn atom sees, so
  the site moves by the inverse of the operation that generated it
  (`MoveSites.by_image_delta` / `by_image_rotation`,
  `p1.parent_coordinates`) and the atom under the cursor follows the
  cursor in every space group. Handing the parent the cursor's travel —
  which is right for a number typed into the Move dock — slides the
  atom sideways in everything but P1. One image per site is all it can
  promise; where two images of one site are selected, the first wins.
- **Alt claims a Move drag, and shift is then read inside it.** Plain
  drag translates in the plane facing the camera, alt turns the
  selection about its own middle (a trackball, one radius of travel to
  the radian), shift-alt moves along the view axis. Shift means
  "extend the selection" only when Alt is not held — a gesture that
  turns a fragment is not one in which adding an atom to it means
  anything.
- **A click inside a net edge is the net edge**, whatever chemistry
  crosses under it: within `picking.TOPOLOGY_CORE_FRACTION` of the
  axis the edge wins, outside it whatever is behind it does, and an
  atom always does. Depth alone was the old rule and it meant a click
  aimed at the net selected the bond beneath — with `Del` then
  suppressing that bond and its whole orbit, 96 chemical bonds on
  MOF-5 with the net still on screen.
