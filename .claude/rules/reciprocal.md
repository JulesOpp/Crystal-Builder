---
paths:
  - "xtal/analysis/kpath*.py"
  - "xtal/analysis/layer.py"
  - "xtalapp/reciprocal/**"
  - "xtalapp/widgets/brillouin.py"
  - "xtal/ff/dftb/**"
  - "xtal/modules/dftb*/**"
  - "xtal/modules/dftb.py"
  - "xtalapp/dialogs/dftb_run.py"
---

# Reciprocal space and k-paths

## Layout

| Package | What it is |
|---|---|
| `xtal/analysis/kpath.py` | The Brillouin zone and the paths through it. `special_path(structure)` is the crystal's: the group read off the atoms, HPKOT through seekpath by default or ASE's Setyawan–Curtarolo (`CONVENTIONS`), as a `KPath` in two bases, with `vertex_table` and `ReciprocalLattice`. `band_path(lattice)` is ASE's from the cell's shape alone, left for the fallback and for Setyawan–Curtarolo over the primitive cell. The third convention is `layer`, the part of HPKOT's path in the plane of a sheet, and `"auto"`, every door's default, is that where there is vacuum and HPKOT elsewhere. The DFTB+ bands (dialog, run and `xtal run`), `xtal kpath` and the agent's `band_path` all ask `special_path`. A fallback path is ASE's, so cite `KPath.citation`, never the convention asked for. Γ is spelled `G`, so HPKOT's own point G is `G_1`. **seekpath is a core dependency**, imported inside the function, with the `packaging` it imports and does not declare; the bundle collects its tables and spglib's `dist-info`. |
| `xtal/analysis/layer.py` | What is a layer (`find_sheet`: one plane with 5 Å of nothing beside it, or 2.5 Å for a stack of sheets), and the plane lattice and points of one (`TABLE`, the five, tested against seekpath). |
| `xtal/analysis/kpath_formats.py` | A `KPath` as each code reads one (`FORMATS`: `qe`, `vasp`, `dftb`, `phonopy`, `castep`, `cp2k`, `csv`; `path_text`), the basis named in every file and a jump written in that code's own way, checked against its reader. `write_with_cell` writes the standard primitive cell beside a path in that basis, and `primitive_structure` is that cell with the atoms in it: P1, no markers, net or bonds, the copies of each atom merged. No file takes a code's own fixed name (`KPOINTS`, `POSCAR`), which would replace the one a calculation ran with. |
| `xtalapp/reciprocal/` | Cell ▸ Reciprocal space… (`window.py`), one non-modal window per document, closed with its tab: the zone (`xtalapp/widgets/brillouin.py`), the path typed or clicked, the points, and the export. A layer's zone is drawn flat. `choice.py` is the convention box and what it says of a layer, shared with DFTB+'s band dialog. It reads the document and never edits it; *Open primitive cell* is a tab of its own. **One basis box governs every number and arrow in it.** The crystal is read again a moment after the last edit, and whatever writes calls `catch_up()` first. |

## Invariants

- **A k-point's coordinates are written together with the cell they
  belong to.** fcc X is (0,1,0) in the conventional cell, which is a
  reciprocal lattice vector there, and (½,0,½) in the primitive one,
  so a point without its cell is a point of nothing. `KPath` holds
  both -- the cell in front and the convention's standard primitive
  cell, tied by a whole-number matrix and never by a Cartesian
  rotation -- and anything that shows or writes a k-point names the
  basis; a primitive-basis export writes that cell too. **It is
  `KPath.primitive`, not `symmetry.standardize(to_primitive=True)`**:
  spglib's axes are others for C-centred monoclinic, A-centred and
  triclinic crystals. A cell of *n* primitive ones says its bands are
  folded *n* times. The path is the crystal's and not the cell's:
  ASE reads the metric alone and gave halite, MOF-5 and MFU-4l the
  simple-cubic path. **The symprec is `p1.SPECIAL_POSITION_TOL`**,
  one answer to what a crystal's symmetry is -- at seekpath's 1e-5
  MFU-4l is orthorhombic -- and a group found unlike the declared one
  is a note. Atoms spglib refuses (CFA-1) get the path of the cell's
  shape, `fallback` set and the note saying so; markers are held back.
  **A layer's path stays in its plane, and what is a layer is
  geometry, never the bond graph** (which calls SIFSIX-1-Cu a sheet,
  its long Cu-F bonds unperceived): exactly one plane of the lattice
  with 5 A or more of nothing beside it, wherever it lies in the cell.
  A stack in contact (2.5 A: graphite, NiHITP) is a crystal, given
  the layer path only when asked for by name, and anything else is
  refused it. In the plane is Cartesian, so in a cell whose third edge
  leans the third fraction is not 0, and a note says so.
