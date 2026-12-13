---
paths:
  - "xtal/analysis/{porosity,grid,isosurface,voids,overlays}.py"
  - "xtal/modules/{zeopp,poregrid}.py"
---

# Porosity and the pore surface

## Invariants

- **A porosity run draws where the pores are, and does not pretend
  to know where D_f is.** Zeo++'s `-visVoro` gives every accessible
  Voronoi node with the radius that fits at it, so the largest
  *included* sphere is drawn at its node exactly — twice that radius
  is the D_i in the table beside it. The Style panel can draw D_if
  instead. It is also a node: the one whose diameter matches the
  `.res` value to `porosity.DIF_TOL`, never the channel rows, which
  gave HKUST-1 a D_if equal to its D_i. No match means no sphere.
  The Style panel's *Cavity* and *Copy* choose among
  `PoreNetwork.cavities` (nodes no wider node lies inside, classed by
  radius) and their copies -- HKUST-1's D_i is at the F points, and
  its body centre is the second cage -- and every one is still a node
  at its node. D_f is the width of a bottleneck on an *edge* and no Zeo++ output carries edge radii, so what is
  drawn for it is the path it travels along and the report says so.
  The network lives on the Document beside the planes: put there by a
  run (`JobResult.overlay`), not an edit, not on the undo stack, not a
  reason to mark the file modified, saved into the project's session,
  and **dropped the moment the arrangement it measured changes** —
  there is nothing to refit a Voronoi decomposition to. It goes to the
  document the run was *started from*, never the tab in front: a
  structure adopted into the wrong document is visibly the wrong
  crystal, and a pore network over the wrong one is a plausible
  picture of channels that are not there.
- **The pore surface is ours, and it is one measurement with the
  number beside it.** Zeo++ 0.3 cannot supply a distance grid —
  `-gridGAI` aborts on MFU-4l and `-gridG` runs for minutes writing
  nothing — so `xtal/analysis/grid.py` builds it by KD-tree over the
  cell and its 26 neighbours, and `xtal/analysis/isosurface.py`
  marches it (**tetrahedra, not cubes**: a cube has fourteen ambiguous
  sign patterns and a tetrahedron has none). The radii are whichever
  the run was given — `porosity.ZEO_RADII` is Zeo++'s own table,
  transcribed, because it is compiled into the binary and written
  nowhere it could be read back, and a test checks the transcription
  against the vendored source. **The surface is not written into the
  project**: MFU-4l's is 307 680 triangles and 96 MB of JSON against
  1.1 seconds to compute it again. The grid is float32 and the march
  goes a slab of cells at a time, so that second peaks at about 90 MB
  rather than 400. **It is drawn over channels only**, because the
  number is AV: `xtal/analysis/voids.py` splits the grid into channels
  and pockets, joining two neighbouring points only where the field is
  clear at the segment's middle too — face neighbours alone gave
  HKUST-1 104 false pockets, all 26 on their endpoints let N2 through
  ZIF-8's 3.27 A windows. A window within half a grid step of the
  probe is flagged (`Voids.borderline`), never guessed. **The
  "(faster)" entries read their numbers off the same grid**
  (`xtal/modules/poregrid.py`): area from points on the spheres, not
  from the mesh, which reads 2-3 % low; POAV above Zeo++'s `-volpo` by
  up to 0.03 of the cell, because Zeo++ falls short of the union of
  probe spheres -- so POAV is tested against that union, never
  against Zeo++. They sit in the **Porosity** module (registry key
  still `zeopp`) under their Zeo++ twins, and need no binary, so the
  Zeo++ check is on each Zeo++ entry rather than on the module: a
  missing `network` greys four entries, and `Module.blocked` is what
  keeps the reason row in the panel.
