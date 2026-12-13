---
paths:
  - "xtal/build/**"
  - "xtalapp/widgets/sketcher/**"
  - "xtalapp/dialogs/sketch.py"
  - "xtalapp/dialogs/draw_smiles.py"
  - "xtalapp/dialogs/build_molecule.py"
  - "xtalapp/dialogs/substitute.py"
  - "xtalapp/dialogs/draw_group.py"
---

# Drawn molecules, the sketcher and substitution

## Layout

| Package | What it is |
|---|---|
| `xtalapp/widgets/sketcher/` | The 2D sketcher every window that draws a molecule embeds, through `build_molecule.sketch_for` and `dialogs/sketch.SketchEditor` (a generated form's *Draw...*, for a text `Param` declared with `sketch`, opens it in `dialogs/draw_smiles.py`) (`set_smiles` in, `smilesChanged` out). Our own painted canvas over `xtal.build.sketch.Sketch`, replacing rdeditor: any element, Ctrl+A over atoms and bonds, a tool chosen with a selection applied to all of it, the gestures (bonds, rings and the five-ring templates -- `sketch.TEMPLATES` -- charges) as pictures in a palette left of the page and the elements and commands above it, an element typed over the hovered atom (two letters typed fast are one element, one undo step; its own element again is one hydrogen fewer, round from none to full), 1-3 typed over a bond its order and 4-8 a fused ring, a page that zooms and pans, a metal's shape and a point's head/tail on right-click (raised through `menus.popup`). Needs `build` only; `sketch` is now an alias for it. |

## Invariants

- **A drawn metal is built with its shape, and the organic path is
  untouched.** `chem.embed` sends a molecule with a metal in it down
  `_metal_coordinates`: the metal and its donors pinned to a
  `coordination.SHAPES` polyhedron (the CN's default, or the
  drawing's `xtal_shape` atom property) -- one metal directly, a
  metal-metal pair end to end with the donors leaning 6 degrees in,
  metals sharing a mu-O round it, otherwise as distance bounds with
  every bound through a metal let go first -- then measured against
  5 degrees (15 for a metal bonded to a metal, whose direction is
  never pinned). The ligands relax under our UFF4MOF with the shape
  held; RDKit's UFF has no Pt+2. **A drawing no shape fits is still
  built, and says so** (`embed(notes=...)`, `Molecule.notes`, the
  dialog's footer in warning tone): the closest attempt, or ETKDG's
  own when none embeds, relaxed with nothing held -- a Co in a
  four-membered ring cannot be tetrahedral, and a refusal left nothing
  to look at. A metal with one bond, or more than any shape has (a
  sandwich), gets no shape; a right-clicked shape for another count
  gives way to the default. **A built molecule's bonds are the
  drawing's**: `Molecule.to_structure` states the perceived graph
  empty, so distance adds nothing (the Co was bonded across its ring,
  2.25 A). A molecule with no metal never reaches any of it
  and embeds bit for bit as before. A bond to a metal is drawn as
  what it is: `N` on Pt is amido NH2, an ammine is dative or three H.
- **A hydrogen is replaced by a whole group, bonded as built.**
  `xtal/build/substitute.py` puts the group's attaching atom
  `bond_distance` out along the old X-H and turns the rest about that
  bond for the most room (`clearance.clearest_angle(keep_clear=False)`,
  its own images counted); `SubstituteHydrogens` removes the H sites
  and adds the group in one expansion, holding the stored graph
  through both halves -- the group's bonds and the one to its parent
  are explicit, and nothing is perceived. A selected hydrogen stands
  for its orbit: the space group is kept when the substituent keeps
  the site symmetry (F on MOF-5 keeps Fm-3m), and otherwise -- and
  always for *one per ring* -- the cell is reduced to P1 inside the
  step and the report says so. The ring is never turned, so a group
  with under `clearance.CLEAR` of room is a warning, not a refusal (a
  phenyl on every MOF-5 ring). The groups are the library's `Group`
  category; embedding them needs the `build` extra.
