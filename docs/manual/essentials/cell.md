# Cell

The *Cell* menu changes the box the crystal is described in: its
parameters, its multiples, its basis and where the origin's cell
begins.  After this page you can strain a cell or add vacuum around a
molecule, build a supercell or a transformed cell, reduce a cell to
its shortest basis, read its Brillouin zone, and know which of these keep the space group and
which give you P1.

None of these commands changes the bonding.  The *Edit cell* dialog
says so at the bottom: *The bonds are unchanged by this.  Structure ▸
Recalculate bonds afterwards if the new cell should change them.*

## Edit cell

```{index} single: cell; editing parameters
```

{ref}`Edit cell… <cmd-edit_cell>` is the six cell parameters, with two
questions answered before you press *OK*
({numref}`fig-edit-cell`).

1. Type the parameters that are free.  A space group constrains the
   cell as well as describing it, so the parameters the group ties
   down are greyed and follow the ones that are not: for HKUST-1 in
   Fm-3m the note reads *Fm-3m is cubic: only a is free (b = a, c =
   a, alpha = 90, beta = 90, gamma = 90).  To edit the rest, change
   the space group or reduce to P1.*  Typing a non-cubic cell into a
   cubic group would not give a cubic crystal with an odd cell; it
   would give a structure its own operations no longer map onto
   itself.
2. Say what is held fixed.  **Keep fractional coordinates** drags the
   atoms with the cell: the crystal is scaled, bonds stretch, this is
   a strain.  **Keep cartesian coordinates** leaves every atom where
   it is in space and rescales the fractions: the crystal is
   unchanged, the box is not, and this is how vacuum is added around
   a molecule.  The preview says what each choice does to the volume
   and the density -- *V = 18280.821 A^3 (1x the current 18280.821);
   density scales by 1x -- the atoms move with the cell*.
3. *Reset* puts the parameters back; *OK* applies them as one undo
   step, and the status bar reads the new cell with *(fractional
   kept)* or *(cartesian kept)* after it.

:::{figure} /figures/essentials/edit-cell.png
:name: fig-edit-cell
:width: 55%

*Cell ▸ Edit cell…* on HKUST-1: the group leaves one parameter free,
and the dialog says what keeping fractional or cartesian coordinates
will do before you choose.
:::

## Supercell

```{index} single: supercell
```

{ref}`Supercell… <cmd-supercell>` builds a bigger cell, or a
differently shaped one, on two tabs.

1. **Multiples** is the everyday case: *n{sub}`a` × n{sub}`b` ×
   n{sub}`c`* of the cell you have, up to 20 along each axis, same
   shape, more atoms.
2. **Transformation** takes a general integer matrix *P* -- the new
   *a*, *b*, *c* as integer combinations of the old ones, entries up
   to 12 -- which is the only way to write the cells crystallographers
   want and cannot express as three multiples: a primitive cell out of
   a centred one, a √2 × √2 surface cell, the C-centred setting of a
   monoclinic structure.
3. The line under the tabs says what will come out before it comes
   out -- *supercell 1x1x1: 624 sites, 624 atoms, V = 18280.82 A^3*
   -- because 2 × 2 × 2 of a 648-atom framework is a number worth
   seeing first.

Both land in {term}`P1`: which sites are independent is a question
about a particular cell, and it stops meaning anything the moment the
cell changes.  *Symmetry ▸ Find symmetry…* recovers whatever symmetry
the supercell has.

## Slab

```{index} single: slab
```
```{index} single: surface; slab along (hkl)
```

{ref}`Slab… <cmd-slab>` cuts a slab of the structure along a lattice
plane (hkl), with vacuum above it, for a surface or a film.

1. **Plane (hkl)** is a Miller index of the cell *as it is* -- the
   conventional cell for a centred group, which is what a
   crystallographer means by (111) of rock salt.  Indices go to ±9.
2. **Layers** is how many spacings of the plane thick the slab is (3 to
   start, up to 50).  A layer is one d(hkl) and holds exactly the atoms
   of one cell, so the surface cell is the plane's own lattice.
3. **Vacuum above** is empty space along the plane normal, 15 Å to
   start.  The cell's *c* is turned to the normal, which moves no atom.
4. **Termination** moves the cut up the normal by that fraction of a
   layer (0 to 0.99), which is how a different set of atoms ends up on
   the surface.
5. The line under the form says what will come out before it does:
   *(1 0 0) slab, 3 layers, 77.60 Å thick under 15 Å of vacuum: 1272 sites,
   1272 atoms, V = 61951.60 Å³; 16 bonds cut at the surfaces, left
   unsaturated* -- here for MOF-5's (1 0 0).  OK is greyed, with the
   reason, when the plane or size is not possible.

:::{note}
**A slab carries its graph.**  Each stored bond is taken to every copy
of its first atom and kept where its partner is in the slab too, so
the bonds the two surfaces cut are simply gone, and counted -- not
perceived again, which would bond whatever you had unbonded.  A
supercell still perceives afresh.  The cut atoms are left as they are:
capping them is chemistry, and *Add hydrogens* is yours to ask for.
The result is in {term}`P1`, and the whole operation is one undo step.
:::

An assistant has the same operation as the `slab` verb
({doc}`/workflows/assistant`).

## Reductions and wrapping

```{index} single: Niggli reduction
```
```{index} single: Delaunay reduction
```

1. {ref}`Niggli reduction <cmd-niggli>` and {ref}`Delaunay reduction
   <cmd-delaunay>` re-express the same crystal on the shortest, most
   nearly orthogonal basis there is -- the usual way to compare two
   descriptions of one lattice, or to tidy a cell a transformation
   left skewed.  The result is in P1: on MOF-5 in Fm-3m the status
   bar reads *niggli-reduced the cell: 424 sites, 424 atoms, V =
   17305.33 A^3*.
2. {ref}`Wrap atoms into the cell <cmd-wrap_cell>` folds every site
   back into the range 0 to 1 and keeps the group: *folded every site
   into the cell: 7 sites, 424 atoms*.  A molecule pasted or dragged
   across a cell face is drawn on the far side afterwards; nothing
   about the crystal changes.

(reciprocal-space)=
## Reciprocal space

```{index} single: Brillouin zone
```
```{index} single: reciprocal lattice
```
```{index} single: k-points; high-symmetry path
```
```{index} single: band structure; path through the Brillouin zone
```

{ref}`Reciprocal space… <cmd-reciprocal_space>` opens a window on the
crystal in front: its Brillouin zone, the high-symmetry path a band
structure is usually drawn along, and the coordinates of the points on
it ({numref}`fig-reciprocal-space`).  It stays open beside the main
window, follows every edit to that structure, and closes with its tab.
It changes nothing in the structure.

:::{figure} /figures/essentials/reciprocal-space.png
:name: fig-reciprocal-space
:width: 100%

*Cell ▸ Reciprocal space…* on MOF-5.  The black outline is the
crystal's zone; the coloured one inside it is the zone of the
conventional cell, four times smaller.
:::

1. Choose the cell in **Coordinates in**: the one in the tab, or the
   crystal's standard primitive cell.  Every number in the window, the
   three arrows on the zone and the files you export are of that cell.
   The box is greyed when the two are the same.
2. Read the path.  It is worked out from the symmetry of the *atoms*,
   which the **Symmetry** box names beside the group the file declares
   when the two differ.  **Convention** is whose points and path:
   HPKOT {cite}`hinuma2017hpkot`, Setyawan and Curtarolo
   {cite}`setyawan2010kpath`, or **Layer**, the path in the plane of a
   sheet.  **Automatic** is HPKOT, and Layer where there is vacuum.  **Time reversal** is for a crystal with
   no inversion centre: clear it when the bands at −**k** need not be
   those at **k**, as in a magnetic crystal.
3. Change the path if you want another.  Type it, with Γ written `G`
   and a comma where it jumps (`GXWKGL,UX`), or click the points on
   the zone in order.  **Add point…** names a point of your own, in
   fractions of either cell, and **Recommended** brings the
   convention's path back.
4. Turn the zone by dragging it.  Its right-click menu looks along an
   axis or at a point, and saves the picture.  Choosing a row of the table marks its point on the zone.
5. **Export…** writes the path for Quantum ESPRESSO, VASP, DFTB+,
   phonopy, CASTEP, CP2K or as CSV into a folder you choose, sampled at
   the **Points per 1/Å** you set.  **Copy table** puts the CSV on the
   clipboard.

:::{warning}
**A k-point's coordinates mean nothing without their cell.**  X of a
face-centred cubic crystal is (0, 1, 0) in the conventional cell and
(½, 0, ½) in the primitive one.  Run the calculation in the cell the
coordinates are of: an export in the primitive basis writes that cell
beside the path for you to use, and **Open primitive cell** opens it
in a new tab, leaving this one as it is.
:::

A conventional cell of a centred crystal holds several primitive
cells, and bands calculated in it are *folded* that many times over:
the same energies, crowded into a smaller zone.  The window says so
when it is the case.  For a band structure to compare with a published
one, calculate in the primitive cell.

The reciprocal vectors in the **Lattice** box are written without the
2π, so that a length is 1/*d*; tick **Include 2π** for the other
convention.  The Cartesian k-points and the distances along the path
always include it.

```{index} single: k-points; path of a layer
```
**A layer** -- graphene, a slab, one sheet of a 2D framework -- has
bands only in its plane, and *Automatic* gives it a path that stays
there: Γ–M–K–Γ on a hexagonal sheet.  The zone is then drawn flat,
seen from above ({numref}`fig-reciprocal-space-layer`).  A structure counts as a layer when there is 5 Å or
more of empty space beside exactly one of its planes, whichever way
the cell is set; the box says which plane and how wide.  The points
are HPKOT's own, less those out of the plane, so that is the paper to
cite.

:::{figure} /figures/essentials/reciprocal-space-layer.png
:name: fig-reciprocal-space-layer
:width: 100%

The same window on graphene: the zone is a hexagon, and the path stays
in it.
:::

Sheets stacked in contact, as in graphite or Ni₃(HITP)₂, are a crystal
whose bands also run from one sheet to the next, so they open on the
three-dimensional path.  Choose **Layer** for the path in the plane of
one.  The entry is grey where there are no sheets.

If the symmetry cannot be read from the atoms -- disordered positions
on top of one another, for example -- the window shows the path of the
cell's shape alone and says so.  *Structure ▸ Prepare for simulation…*
is usually the way to put that right.

How many cells are *drawn*, and what happens to a bond that crosses
the edge of the picture, are questions about the view and not the
cell: the toolbar's *cells* boxes and *View ▸ Display range…* are on
the {doc}`View <view>` page.

:::{note}
**Every command on this menu is one undo step**, whether it moved six
numbers or rebuilt the cell with eight times the atoms, and none of
them recalculates the bonds.  A supercell of a framework carries the
framework's bonds, expanded; a strained cell carries the bonds it had,
stretched.
:::
