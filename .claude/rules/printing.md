---
paths:
  - "xtal/printing/**"
  - "xtal/modules/print3d.py"
  - "xtal/io/{stl,threemf}.py"
  - "xtalapp/dialogs/stl_export.py"
---

# 3D printing in colors

## Layout

| Package | What it is |
|---|---|
| `xtal/printing/` | File ▸ Export as STL in 2 to 16 *Colors* (`xtal/modules/print3d.py`, `xtal run print3d.export colors=3`; at 1 the same form runs Blender's export, and an old `two_color=true` is read as 2 by `Action.upgrade`), no Blender: one cell as balls and sticks each in a color (`primitives`; Atomic Blender's radii transcribed in `radii`, so both exports print the same balls), a sparse blocked distance field (`field`), a body per color marched from one labelled grid (`mesh`) and the closed-solid check the run trusts before writing (`check`). Written as a 3MF of a part per color (`xtal/io/threemf.py`, Bambu/Orca and Prusa extruder side files) and an STL per color (`xtal/io/stl.py`). See the invariant. |

## Invariants

- **A print in colors is a body per color marched from one labelled
  grid, and nothing is decimated.**  `xtal/printing/mesh.py` labels
  every grid point outside or the color of the nearest body (a field
  per color, the lowest color winning a tie) and writes each a|b
  interface into *both* bodies on the same vertices, welded by what
  they are (edge, face, tetrahedron) and never by a tolerance -- two
  meshes made apart, or a boolean, overlap or gap where they meet
  and a slicer refuses them. A tetrahedron of four labels is real (a
  space-filling ball scale makes them) and has its own march. Winding
  is read off the idealised tetrahedron (edge vertices at their
  middles), because a clamped vertex makes slivers whose normals
  point anywhere.  The
  triangle budget coarsens the voxel (`print3d.voxel_for`); a body is
  checked closed (`check.report`) after float32 rounding and is a
  failure, never a file, if it is not.
