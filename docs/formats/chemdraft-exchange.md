# The CIF for ChemDraft (exchange version 1)

Crystal Builder writes this file for ChemDraft: **File ▸ Export ▸ CIF
for ChemDraft** in the window, or `xtal convert FILE out.cif --format
chemdraft` on the command line. It is one CIF data block with two
parts:

1. **The ordinary CIF**: the cell, the space group and its operations,
   the asymmetric unit, `_geom_bond`, and Crystal Builder's own bond
   tags. Crystal Builder reads this part when the file comes back, so
   a file ChemDraft keeps and later sends back reopens as the
   structure it was. **Hand it back byte for byte; do not rewrite it.**
2. **The cell drawn out**: the `_xtal_cell_*` loops and the
   `_xtal_view_*` values described here. ChemDraft draws from this part
   alone. Every atom of the unit cell is listed once and every bond
   once, so **a reader never applies a symmetry operation**.

The writer is `xtal/io/exchange.py` and its reference reader is
`read_cell_section` in the same module.

## Rules

- **Tags are added, never renamed.** A reader ignores tags it does not
  know. `_xtal_exchange_version` changes only when an existing tag's
  meaning changes.
- No dummy atoms (`X`) and no net edges are written: the file is the
  chemistry. Bonds the user deleted are absent from the cell section.
- Numbers are plain CIF numbers, with no uncertainties in brackets.
  `?` means unknown.
- The cell is `_cell_length_a` … `_cell_angle_gamma` from part 1. The
  cartesian frame is the standard one: **a** along x, **b** in the xy
  plane, **c** completing a right-handed set.

## `_xtal_exchange_version`

An integer, `1` for this document. It is written before the loops.

## `_xtal_view_*`: which way the structure was being looked at

These are optional. They are written when the export came from a window
with a camera.

| Tag | Value |
|---|---|
| `_xtal_view_direction` | Three numbers in one quoted string: the cartesian direction from the camera into the scene. |
| `_xtal_view_up` | Three numbers in one quoted string: the screen's up, cartesian. |
| `_xtal_view_projection` | `parallel` or `perspective`. |

## `_xtal_cell_atom_*`: every atom of the unit cell, once

| Tag | Value |
|---|---|
| `_xtal_cell_atom_id` | Integer, 1 to N, in file order. Bonds refer to atoms by this number. |
| `_xtal_cell_atom_type_symbol` | The element symbol (`Zn`, `C`, `D` for deuterium). |
| `_xtal_cell_atom_fract_x` | Fractional coordinate, in [0, 1). |
| `_xtal_cell_atom_fract_y` | Fractional coordinate, in [0, 1). |
| `_xtal_cell_atom_fract_z` | Fractional coordinate, in [0, 1). |
| `_xtal_cell_atom_site_label` | The `_atom_site_label` of the site in part 1 that this atom is a copy of. Several atoms share a label when the structure has symmetry. |
| `_xtal_cell_atom_charge` | The site's charge (an oxidation state or a computed partial charge), or `?`. |

## `_xtal_cell_bond_*`: every bond, once

| Tag | Value |
|---|---|
| `_xtal_cell_bond_atom_1` | The atom id the bond starts from. |
| `_xtal_cell_bond_atom_2` | The atom id it goes to. |
| `_xtal_cell_bond_image` | `i,j,k`: the lattice translation applied to atom 2. The bond joins atom 1 at its fractional position *f₁* to atom 2 at *f₂ + (i, j, k)*. `0,0,0` is a bond inside the cell; anything else crosses a face. |
| `_xtal_cell_bond_order` | `1`, `1.5` (aromatic), `2` or `3`, written with three decimals. |
| `_xtal_cell_bond_kind` | `explicit` if the bond was drawn by hand or stated by a builder, `perceived` if it was found by distance. Both are bonds; the kind only says where the bond came from. |

A bond appears once, from either end. A bond from an atom to its own
copy in the next cell (atom 1 = atom 2, image ≠ 0) is legal: it is how
a one-atom chain closes.

**Drawing a repeat.** To draw *n₁ × n₂ × n₃* cells, place each atom at
*f + (u, v, w)* for every cell *(u, v, w)*. Then draw each bond from
atom 1 in cell *(u, v, w)* to atom 2 in cell *(u, v, w) + image*,
where that cell is drawn. Bonds whose far cell is not drawn are left
out, or drawn as stubs.

## Example (MOF-5, abridged)

```
_xtal_exchange_version 1
_xtal_view_direction '0.000000 0.000000 -1.000000'
_xtal_view_up '0.000000 1.000000 0.000000'
_xtal_view_projection parallel

loop_
_xtal_cell_atom_id
_xtal_cell_atom_type_symbol
_xtal_cell_atom_fract_x
_xtal_cell_atom_fract_y
_xtal_cell_atom_fract_z
_xtal_cell_atom_site_label
_xtal_cell_atom_charge
     1 Zn   0.293367  0.293367  0.206633 Zn1      ?
     2 Zn   0.706633  0.706633  0.793367 Zn2      ?
...

loop_
_xtal_cell_bond_atom_1
_xtal_cell_bond_atom_2
_xtal_cell_bond_image
_xtal_cell_bond_order
_xtal_cell_bond_kind
     1     33 0,0,0      1.000 perceived
...
```

## What Crystal Builder does with the section on reading

It reads part 1. If the cell section is present, it checks that the
section lists the same atoms as part 1 and, where part 1 stores its
bond graph, the same bonds. On a mismatch it warns that the section was
ignored, and opens the structure that part 1 describes. It never
refuses the file.

## Builds

`xtal run mof.build … -o out.cif` writes the build's whole bond graph
into part 1, as the window's own copy does. Linker bonds are included,
not only the joints. The cell section is written only in the
`chemdraft` format.
