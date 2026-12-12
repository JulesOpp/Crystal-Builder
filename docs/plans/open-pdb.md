# Opening a `.pdb`

## Context

*PDB* is registered for export only, so a file from PyMOL, VMD,
Mercury, an MD run or our own *Export…* cannot be brought back. Asked
for 2026-11-30 (PR #96) and decided with Julius then:

- **The bonds are the file's `CONECT` records**, as the stored graph.
  Nothing is perceived, and a file with none opens with no bonds.
- **No `CRYST1`, or the 1 Å cube** written for a molecule, opens as a
  molecule in a box with a note that the cell was made.
- **Alternate locations are disorder**: occupancies are kept, and each
  altloc letter is an atom group, as a SHELX PART is.
- **Every other record is dropped.** The atom name and residue number
  are the label.

## What gemmi does with a PDB — measured (0.7.5)

| File | gemmi | So |
|---|---|---|
| Hybrid-36 serials, `TER`, no element columns, `SCALE`, `H 3` | Read correctly | Nothing to do |
| No `CRYST1`, or the 1 Å cube | A 1 Å cell, `is_crystal()` false | Make a box |
| `CRYST1` of zeros | `is_crystal()` **true**, volume 0 | Test the volume too |
| Text that is not a PDB, or an empty file | No error, no atoms | Refuse |
| A line cut short | `RuntimeError` naming the line | A `ValueError` naming the file |
| `*****` serials (over 99,999 atoms) | Every serial 0 | No `CONECT` can be matched; say so |
| Several `MODEL`s | All of them | Read the first and say so |
| `CONECT 1 2 2` (a double bond, to some programs) | The partner twice | One bond; its order is inferred |

## Decisions that follow

1. `CONECT` joins two atoms of the **asymmetric unit**. The bond is
   carried through every operation of the `CRYST1` space group, as an
   explicit bond is, but for all bonds at once: one lookup a bond is
   too slow for a large file.
2. **Which copy of the partner** is not in the file, so it is the
   nearest, as the LAMMPS reader does. It is the copy drawn for any
   atom pair inside the cell, and the right one for a program that
   wrapped its atoms.
3. A bond to an `X` is stored as an explicit bond. The stored graph
   never holds a marker, and dropping it would lose a connection point.
4. A name that does not tell the atoms of one residue apart (our export
   calls every carbon `C`) is no label: those atoms are numbered `C1`,
   `C2` as anywhere else.
5. A space group nobody can name is P1 **with a warning**.

## Phase 1 — the reader (`xtal/io/pdb.py`, `xtal/io/__init__.py`)

- `read_pdb(path)`, registered as the format's `read`. File ▸ Open, the
  CLI, the agent and drag-and-drop take it from the registry.
- `xtal/workspace.py` knows a `.pdb` as a structure in the tree.
- Invariants kept: bonds only on Recalculate Bonds (the graph is stated
  even when empty); no marker in the stored graph; unique labels.
- Tests in `tests/test_pdb_reader.py`, headless, plus the window's
  altloc groups in `tests/test_atom_groups_ui.py`.

## Verification

`run-app`: export MOF-5 as a PDB, open it, and see the same picture
less the bonds through the faces. Then a molecule with no `CRYST1`.

## Docs

`docs/manual/utilities/formats.md`, the generated inventory if it lists
formats, and `docs/TODO.md` (the entry is only on PR #96's branch, so
there is nothing to delete on `main`).
