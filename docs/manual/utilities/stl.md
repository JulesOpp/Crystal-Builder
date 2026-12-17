# STL through Blender

*Export as STL…* turns one unit cell with its bonds into a mesh a 3D
printer can take, and Blender does the meshing.  After this page you
know what Blender is needed for and how the application finds it,
what each setting of the export changes, and exactly what the printed
cell will contain.

## What Blender is for

```{index} single: STL export
```
```{index} single: Blender
```
```{index} single: 3D printing
```

A crystal has no edges, and everything that makes a *thing* out of
one has to decide where the edges go.  The application's part of the
job is to cut one cell out of the crystal and hand it over; Blender's
is to make a solid of it.  The run is a module run like any other
({ref}`Blender ▸ Export as STL… <mod-blender-export-stl>` in the
reference), which is what gives it a run folder, a *Stop* that
reaches Blender, and a greyed entry that says when Blender was not
found.  In order:

1. The cell is cut out -- faces and corners included, with the bonds
   the document has -- and written as a PDB with a `CONECT` record
   for every bond.  The PDB is written for one reader above all,
   Blender's *Atomic Blender* importer, which draws sticks only from
   `CONECT` and never works a bond out for itself.
2. Blender runs headless (`--background --factory-startup`) on
   `pdb_to_printable_stl.py`, a script that ships unchanged with the
   application, with one thing declined: the importer's centring,
   because the PDB is written already centred, a little off the
   origin -- a stick whose line runs through the origin is one Atomic
   Blender cannot draw.  Atomic Blender imports balls and sticks; the
   instances are baked into one mesh; a voxel remesh welds it into a
   single watertight solid; the STL is written.
3. The STL is copied to where you asked for it.  A copy stays in the
   run folder beside the PDB it was made from and the log.

Blender itself is not part of the application.  It is a separate
install from [blender.org](https://www.blender.org/); the script's own
header asks for Blender 2.83 or later and the *Atomic Blender PDB/XYZ*
add-on, which Blender 3.x ships and 4.2 and later offer under *Get
Extensions*.  The script tries to enable the add-on itself; if that
fails, the run stops with *Blender could not enable the Atomic Blender
add-on, which reads the PDB* and the script's own sentence naming
where the add-on lives in your Blender version.

## Where Preferences points at it

```{index} single: Preferences; Blender
```

*Preferences ▸ Engines* ({ref}`Preferences… <cmd-preferences>`,
{kbd}`Ctrl+,`) has a row for Blender among the programs the
application shells out to, described there as *File > Export as STL,
which turns one cell into a printable mesh, and File > Render in
Blender.  Both need the Atomic Blender add-on: Blender 3.x ships it,
4.2 and later offer it under Get Extensions.*  Under the field a status line says whether Blender
was found and, if not, where it looked.  Three places are tried: the
path set in this row, the environment variable `XTAL_BLENDER`, and
the `PATH`; on macOS the standard location
`/Applications/Blender.app/Contents/MacOS/Blender` is looked in on
its own, so a Blender installed from the disk image is found without
being named; on Linux, `/usr/bin/blender` (a distribution's package)
and `/snap/bin/blender` (the snap) are looked in the same way.  A
preference beats the environment variable, because a variable is what
a shell set and a preference is what a person set on purpose.
**Test** starts Blender for a moment and shows what it printed, since
a binary can be found and still not run.  Installation
in general is {doc}`/quickstart/installation`.

## Exporting a cell

```{index} single: export; STL
```

1. Open the structure and settle its bonds first: the mesh carries
   the bonds the document has, so a bond you have suppressed prints
   as no stick, and one you drew prints as one.  {ref}`Recalculate
   bonds <cmd-recompute_bonds>` if the structure has none.
2. Choose {ref}`Export as STL… <cmd-export_stl>` from the *File*
   menu -- its only place, because that is where an export is
   looked for -- and leave *Colors* at 1 for one color
   ({ref}`below <several-colors>` for more).  The dialog ({numref}`fig-utilities-stl-export-dialog`)
   suggests `<structure>.stl` in the directory you last used.
3. Set the mesh up.  Every setting, its range and its default is in
   the {ref}`reference <mod-blender-export-stl>`; what each is for:
   - *Complete bonds across the cell faces* brings in the atom at the
     far end of every bond that leaves the cell, so a linker cut by a
     face prints with both its ends rather than as a row of loose
     carbons along the face.  Only one layer is brought in; a
     partner's own partners would be the next cell.
   - *Ball scale* and *Hydrogen scale* multiply the atomic radii; the
     hydrogens are scaled again because at atomic radii they are too
     small to print.  *Stick radius* is the bond cylinder, in Å.
   - *Remesh into one solid* welds the balls and sticks into one
     watertight mesh.  Off leaves overlapping pieces, which most
     slicers refuse.  *Voxel size* is the remesh grid -- smaller keeps
     more detail and costs memory as the cube of it -- and *Triangle
     budget* coarsens the remesh until the mesh fits; a binary STL is
     about 50 bytes a triangle.
   - *Longest side* scales the model so its longest side is that many
     millimetres.  Left at 0, one ångström is one millimetre.
4. Press *Run*.  The status bar follows the script's own progress
   lines; when it finishes it says `wrote <name>.stl (<size> MB):
   <n> atoms, <m> bonds`.  *Stop* stops Blender.

:::{figure} /figures/utilities/stl-export-dialog.png
:name: fig-utilities-stl-export-dialog
:width: 70%

*File ▸ Export as STL…* on HKUST-1, at the defaults.  The form is the
module's parameters, so the same settings are available to `xtal run
blender.export-stl` on the command line.
:::

## What the STL contains

```{index} single: STL export; contents
```

- **One unit cell, faces and corners included** -- the same rule the
  viewport draws by default, so a cubic cell with an atom at the
  origin has eight of it.  That is what a person holding the model
  expects to see, and it is what makes the printed cell look like the
  picture.  A supercell is made first ({doc}`/essentials/cell`) if
  you want more than one.
- **The document's bonds, not a second opinion.**  They come from the
  structure as it is: a bond you suppressed stays gone, one you drew
  is there.  A bond is kept between two atoms that are both in the
  cut; one that leaves the cell is dropped unless *Complete bonds
  across the cell faces* brings its partner in.
- **No net edges and no markers.**  A {term}`topology bond` is not a
  bond and a {term}`dummy atom` is not an atom, and neither is cut.
- **No cell.**  The PDB carries no `CRYST1` record, because the cell
  has been cut out of the crystal and a reader that saw one would put
  the periodicity back.  The STL is a solid at 1 Å = 1 mm unless
  *Longest side* rescales it.

## On a machine without Blender

```{index} single: Blender; not installed
```

Blender is not installed on the machine this manual was written on.
The menu entry is still there -- it is enabled whenever a structure is
open and idle -- and the dialog still opens, because a print in
several colors needs no Blender.  At one color it says under the
form

```text
Blender is not installed, or not on PATH (XTAL_BLENDER is not set).  It is at https://www.blender.org/
```

and that setting *Colors* to 2 or more needs no Blender, and keeps
*Run* off until it is.  The same sentence is
what `xtal modules` prints beside `blender`, and what *Preferences ▸
Engines* says under the empty field.  Once Blender is installed and
found, the one-color run proceeds as above.

% TODO(Sam): Blender is not installed here, so no run was made.  When
% it is, add the run's real output: the "cut one cell: N atoms, M
% bonds" status line, the "wrote ... MB" line, and the run folder's
% listing (structure.pdb, structure.stl, the log), and check the
% add-on sentence Blender prints when Atomic Blender is missing.

(several-colors)=
## In several colors

```{index} single: 3D printing; several colors
```

Set *Colors* at the top of the same dialog to 2 or more -- up to 16,
one a filament -- and the cell is made as **a body per color** by the
application itself: no Blender is needed, and on a machine without it
this is the one way the dialog runs.  *Remesh into one solid* goes,
since the colors are always welded, and *Bonds* and a *Colors* box
come in.  Each element can be any of the colors (metals start in
color 2, everything else in color 1, whatever the count), an atom
group can override its atoms' element, and bonds are all one color or
half and half -- each half its atom's color, changing halfway between
the two balls' surfaces.  Every row offers exactly the colors there
are; lower the count and a row that was above it goes back to where
it started.

It writes a `.3mf` -- the path's suffix follows the count -- that
Bambu Studio, Orca Slicer and PrusaSlicer open as one object of a
part per color, each already on its own filament, and an STL of each
color beside it (`name_color1.stl`, `name_color2.stl`, ...) for any
slicer that does not read 3MF: load them together and answer that
they are one object with several parts.  A color nothing was given is
said, and no part is written for it.  Bambu Studio says the file is not from Bambu
Lab and loads its geometry only; that is every 3MF it did not write,
and the filaments are assigned all the same.

Every color is marched on one grid, so the bodies meet on the very
same vertices: no overlap and no gap for the slicer to resolve.
Every body is checked closed and consistently wound before anything
is written, and a body that is not is a failure rather than a file.
The triangle budget is met by coarsening the grid (the run says when
it does), never by decimating, which would move the interface in one
body and not its neighbour.

## Limitations

- Blender and the Atomic Blender add-on are your installs; the
  application ships neither, and the shipped script is used as its
  author wrote it.
- The remesh's memory grows as the cube of the voxel size, and a
  large cell at a fine voxel is a long run.  Start at the defaults and
  refine the voxel only if the print needs it.
