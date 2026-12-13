---
paths:
  - "xtal/carbon/**"
  - "xtal/nanotube/**"
  - "xtal/fullerene/**"
  - "xtal/graphene/**"
  - "xtal/polymer/**"
  - "xtal/modules/{carbon,nanotube,fullerene,graphene,polymer}.py"
  - "xtalapp/dialogs/{carbon,fullerene,graphene,polymer}_build.py"
  - "scripts/fullerene_spirals.py"
---

# Carbon, nanotube, fullerene, graphene and polymer builders

## Layout

| Package | What it is |
|---|---|
| `xtal/carbon/` | The disordered-carbon builder (Modules ▸ Carbon builder ▸ Disordered carbon..., `xtal run carbon.build`): a closed sheet round a net (`surface`), remeshed and given Stone–Wales defects (`mesh`), cut into ribbons (`ribbons`), dualised to carbon and terminated (`lattice`), put together and relaxed (`build`). See the invariant. |
| `xtal/nanotube/` | The nanotube builder (Modules ▸ Carbon builder ▸ Nanotube..., `xtal run nanotube.build`): (n,m) arithmetic and one period rolled, its bonds from the sheet (`geometry`); periodic or finite ends, H caps at UFF's X–H, the thin-tube refusals (`build`). |
| `xtal/fullerene/` | Fullerene cages: a face spiral wound up into the dual and read back (`spiral`, the canonical spiral and the order of its point group), the shipped isomers -- every one to C40, IPR from C60 to C100 -- in `data/spirals.json`, written by `scripts/fullerene_spirals.py` and **never enumerated in the app** (`catalogue`; a point group named only where checked by hand), topological coordinates and springs (`geometry`), one element in a box, optionally CnHn, relaxed with UFF over the stated bonds (`build`). The module is `xtal/modules/fullerene.py` (`xtal run fullerene.build`), and its form `xtalapp/dialogs/fullerene_build.py`, because the isomer list follows the size. |
| `xtal/graphene/` | Honeycomb sheets (Modules ▸ Carbon builder ▸ Graphene..., `xtal run graphene.build`): two atoms a hexagonal cell, any supercell or the rectangular one an integer transform of it, every bond stated with the cell it crosses, AA/AB/ABC/AA' as lateral shifts, bulk (a whole number of the stacking's period) or a slab. **No bond joins two layers.** A twisted stack (`twist.py`) turns every other layer by a commensurate (m, r) about a shared atom, each layer whole in its own integer cell of the twisted one; the angle is read to the precision written (the smallest cell at it, never coarser than 0.005 degrees), and the form lists the nearest under the size limit. |
| `xtal/polymer/` | Amorphous polymers: a monomer is a starred SMILES with a head and a tail (`monomer.py`), joined by bond length (`chain.py`), all chains grown at once by configurational bias (`pack.py`), pushed off or compressed holding every bond and angle (`pushoff.py`), written by `build.py`. `polymer.build` is the module; it needs the `build` extra. |

## Invariants

- **A carbon build is one connected sheet with stated bonds.**
  `xtal/carbon/` makes a ZTC or schwarzite as the dual of a closed
  surface round a net: every triangle a carbon, every shared edge a
  bond, so a closed sheet is all three-coordinate and a valence-*n*
  vertex is an *n*-ring. **The rings are partly fixed**: Gauss–Bonnet
  makes the closed sheet's sum of (6 − n) six times its χ, the net's
  2(V − E) per cell, so a recipe sets Stone–Wales pairs, never a free
  5:6:7 ratio, and the dialog says what is fixed. **Ribbons follow
  paths**, a seeded meandering path along each strut between anchors
  shared at its nodes, so the kept carbon percolates exactly as the
  net does -- a cut by a random score needed half the sheet before
  the pieces joined -- and only carbons in a ring are kept. Each
  layer is one piece through all three directions or the build is
  refused. **The cell is solved from the carbon density**, not
  chosen, and the ribbons are cut to the count; UFF relaxes at that
  cell, positions applied unwrapped (wrapped by hand, bonds came out
  39 Å long). The graph is stated as the stored one, as a MOF
  build's is. A termination goes only where it has room, per kind,
  and the rest of the edge stays bare. The defaults match the
  example ZTC (dia, 2×2×2, 0.42 g/cm³, H/C 0.07, F/C 0.29, O/C 0.044,
  coverage 0.38) on density, ratios, hexagon share and pore-size peak
  (`test_carbon_validation.py`, skipped without the private file).
  **Mind the memory**: a field or a remesh that runs away takes the
  machine with it, which is why the field is summed in blocks, a
  Newton step is capped at 0.5 Å, and a remesh past four times the
  triangles its area needs stops with `MeshError`.
- **A polymer build is packed, not equilibrated, and says so.** Its
  bonds are the chains' own, stated and never perceived; no `X` is
  left; a membrane's surfaces are its chains', grown between walls, and
  no bond crosses c. The report's last line says the chains have not
  relaxed at their own scale, and a ladder's that its literature
  density comes from MD. Chains are grown loose and compressed, by
  minimisation alone, and the report says that too.
