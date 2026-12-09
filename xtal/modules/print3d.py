"""
xtal.modules.print3d
====================
File > Export as STL: one unit cell as a model to 3D print, in one
color or in several.

**One form, two makers.**  In one color the model is Blender's, as it
always was (:func:`xtal.modules.blender.export_stl`, run unchanged,
and refused with Blender's own reason when it is not installed).  With
two colors or more -- up to :data:`MAX_COLORS`, one a filament -- it
is ours: a printable body per color in a 3MF a slicer opens as one
object of that many parts, with an STL of each body beside it.
Blender cannot make that -- its remesh welds everything into one
solid, and one solid has one color -- and several colors are bodies
that must meet exactly, which is :mod:`xtal.printing`'s whole job, so
the export in colors needs no Blender.  The settings the two share
(the cut, the balls and sticks, the voxel, the budget, the size) are
the same parameters, so changing the count keeps them.  The count was
once a *Two-color printing* box, and ``two_color=true`` from a
remembered form, a log or a command line still means two
(:func:`upgrade`).

**Which atom is which color** is an element table (``Zn=2 O=3``, every
element not named is color 1) and then, over it, a list of P1 atoms
(``17=2 18=1``): the window fills the second from the atom groups
ticked in its form, so a person can color by element and still pick
out one linker.  Bonds are all one color, any of them, or half and
half (each half its atom's, changing at the middle of the visible
stick).  A color above the count is refused by name rather than
printed in a filament the printer was not told about.

**Nothing a slicer would have to repair is written.**  Each body is
checked closed, consistently wound, free of zero-area triangles and
enclosing a positive volume (:mod:`xtal.printing.check`) after it is
scaled and rounded to the float32 the files hold; a body that fails is
a failure naming what was wrong, never a file.

**The triangle budget is met by the grid, never by decimating.**
Decimating the two bodies apart would move the interface in one and
not the other.  The triangles are estimated from the balls' and
sticks' area before anything is built, and the voxel is coarsened
until the estimate fits; the run says so when it does.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path

import numpy as np

from xtal.core import cellcut, limits
from xtal.core import elements as el
from xtal.io.stl import write_stl
from xtal.io.threemf import Part, write_3mf
from xtal.modules.job import JobResult
from xtal.modules.registry import MODULES, Action, Module, Param
from xtal.printing import check, mesh, primitives

#: Triangles a mesh comes out with per square Angstrom of the
#: primitives' area bound, over the voxel squared, in one color; and
#: what each place two colors meet adds (:func:`triangles_per_area`).
#: An interface is written into both bodies, and a stick end inside a
#: ball of another color makes one as large as the ball's cap, so a
#: single number undershot by half: MOF-5 and MFU-4l came out at
#: 4.7 and 4.6 in one color, 5.3 and 5.1 with Zn in color 2 and half
#: bonds, 6.3 and 6.0 with a color per element and half bonds, 7.4 and
#: 7.5 with that and every bond color 1, and 10.5 with every bond a
#: color of its own -- against 5.5 for all of them before.  The fit
#: is 3-8 % over every one of the sixteen (two voxels, 0.15 A lower).
TRIANGLES_PER_AREA = 5.0
#: Added per unit of the fraction of stick ends whose ball is another
#: color, bonds in one color.
PER_MIXED_END = 6.0
#: Added per unit of the fraction of half-and-half bonds between two
#: colors: one disk at the middle, far cheaper than an end.
PER_MIXED_BOND = 2.5

#: The most colors a print may have: more filaments than any changer
#: holds.  Refused above it by the run, not clamped, since a model
#: quietly short of the colors asked for prints wrong.
MAX_COLORS = 16

BOND_CHOICES = (("half", "Half and half"),) + tuple(
    (str(k), f"Color {k}") for k in range(1, MAX_COLORS + 1))


def _params() -> tuple[Param, ...]:
    return (
        Param("output", "Save as", kind="path", default="",
              help="Where the model goes: an STL, or with two colors "
                   "or more a 3MF with an STL of each color beside "
                   "it.  A copy also stays in the run folder"),
        Param("colors", "Colors", kind="int", default=1, minimum=1,
              step=1,
              help=f"One is Blender's one-color STL.  Two to "
                   f"{MAX_COLORS} are a body per filament, meeting "
                   f"exactly, in a 3MF Bambu Studio, Orca and Prusa "
                   f"open as one object of that many parts.  Needs no "
                   f"Blender"),
        Param("bonds", "Bonds", kind="choice", default="half",
              choices=BOND_CHOICES,
              help="Half and half changes color halfway between the "
                   "two balls' surfaces, each half its atom's"),
        Param("element_colors", "Element colors", kind="text",
              default="",
              help="Each element's color, as Zn=2 O=3; any element "
                   "not named is color 1"),
        Param("atom_colors", "Atoms by index", kind="text", default="",
              help="P1 atoms whose color overrides their element's, "
                   "as 17=2 18=1.  The window fills this from the "
                   "atom groups"),
        Param("bonded_partners", "Complete bonds across the cell faces",
              kind="bool", default=False,
              help="Bring in the atom at the far end of every bond "
                   "that leaves the cell, so a linker cut by a face "
                   "prints with both its ends"),
        Param("ball_scale", "Ball scale", kind="float", default=0.8,
              minimum=0.1, maximum=5.0, step=0.1, decimals=2,
              help="Atomic radii times this"),
        Param("h_scale", "Hydrogen scale", kind="float", default=2.0,
              minimum=0.1, maximum=10.0, step=0.1, decimals=2,
              help="Hydrogens again times this: at atomic radii they "
                   "are too small to print"),
        Param("stick_radius", "Stick radius", kind="float",
              default=0.4, minimum=0.05, maximum=3.0, step=0.05,
              decimals=2, suffix=" A"),
        Param("remesh", "Remesh into one solid", kind="bool",
              default=True,
              help="One color only: weld the balls and sticks into one "
                   "watertight mesh.  Off leaves overlapping pieces, "
                   "which most slicers refuse.  Several colors are "
                   "always welded"),
        Param("voxel_size", "Voxel size", kind="float", default=0.10,
              minimum=0.01, maximum=2.0, step=0.01, decimals=3,
              suffix=" A",
              help="The grid the model is meshed on.  Smaller keeps "
                   "more detail; the triangles go as one over its "
                   "square"),
        Param("max_tris", "Triangle budget", kind="int",
              default=1000000, minimum=0, maximum=100000000,
              step=100000,
              help="Every color together.  The grid is coarsened "
                   "until the model fits; 0 is no budget; a binary "
                   "STL is about 50 bytes a triangle"),
        Param("target_size", "Longest side", kind="float", default=0.0,
              minimum=0.0, maximum=10000.0, step=10.0, decimals=1,
              suffix=" mm",
              help="Scale the model so its longest side is this.  0 "
                   "leaves one Angstrom as one millimetre"),
    )


class ColorError(ValueError):
    pass


def parse_colors(text: str, key=str, count: int = MAX_COLORS) -> dict:
    """``"Zn=2 O=1"`` (commas or spaces) as ``{"Zn": 2, "O": 1}``;
    ``key`` turns the left side into what it names, and a color must
    be one of the ``count`` there are."""
    out = {}
    for item in str(text or "").replace(",", " ").split():
        name, sep, value = item.partition("=")
        value = value.strip()
        if not sep or not value.isdigit():
            raise ColorError(f"{item!r}: write a color as NAME=1 to "
                              f"NAME={count}")
        if not 1 <= int(value) <= count:
            raise ColorError(f"{item!r}: there "
                              f"{_are(count)} -- write NAME=1 to "
                              f"NAME={count}")
        try:
            out[key(name.strip())] = int(value)
        except ValueError as exc:
            raise ColorError(f"{item!r}: {exc}") from None
    return out


def _are(count: int) -> str:
    return "is 1 color" if count == 1 else f"are {count} colors"


def _element(text: str) -> str:
    symbol = el.canonical_symbol(text)
    if symbol is None:
        raise ValueError(f"{text!r} is not an element")
    return symbol


def image_colors(cut, by_element: dict, by_atom: dict) -> np.ndarray:
    """Each image's color: its P1 atom's if named, else its
    element's, else 1."""
    out = np.array([by_element.get(e, 1) for e in cut.elements],
                   dtype=int)
    for k, site in enumerate(cut.sites):
        if site in by_atom:
            out[k] = by_atom[site]
    return out


def triangles_per_area(cut, colors, bonds: str) -> float:
    """The rate :func:`estimated_triangles` uses for ``cut`` colored
    ``colors`` with ``bonds``: :data:`TRIANGLES_PER_AREA` and what its
    interfaces add."""
    if not cut.bonds:
        return TRIANGLES_PER_AREA
    colors = np.asarray(colors, dtype=int)
    ends = np.array([(i, j) for i, j, _order in cut.bonds], dtype=int)
    whole = primitives.bond_color(bonds)
    if whole is None:
        mixed = colors[ends[:, 0]] != colors[ends[:, 1]]
        return TRIANGLES_PER_AREA + PER_MIXED_BOND * float(mixed.mean())
    mixed = colors[ends] != whole
    return TRIANGLES_PER_AREA + PER_MIXED_END * float(mixed.mean())


def estimated_triangles(prims, voxel: float,
                        rate: float = TRIANGLES_PER_AREA) -> int:
    return int(rate * prims.area() / voxel ** 2)


def voxel_for(prims, voxel: float, budget: int,
              rate: float = TRIANGLES_PER_AREA) -> float:
    """``voxel``, or the finer of the coarser ones the budget allows,
    to a thousandth of an Angstrom."""
    if budget <= 0 or estimated_triangles(prims, voxel, rate) <= budget:
        return voxel
    need = math.sqrt(rate * prims.area() / budget)
    return math.ceil(need * 1000) / 1000


def check_size(prims, voxel: float, profile=None,
               rate: float = TRIANGLES_PER_AREA) -> limits.Verdict:
    def fits(limit):
        finer = math.sqrt(rate * prims.area() / limit)
        return f"a voxel of {math.ceil(finer * 100) / 100:.2f} A fits"
    return limits._judge("print", estimated_triangles(prims, voxel, rate),
                         profile, "the model would have {} triangles",
                         fits)


def upgrade(values: dict) -> dict:
    """``two_color``, the box the count replaced, as ``colors``: ticked
    is 2, unticked 1.  A count given beside it wins."""
    values = dict(values)
    if "two_color" in values:
        ticked = _TICKED.coerce(values.pop("two_color"))
        values.setdefault("colors", 2 if ticked else 1)
    return values


_TICKED = Param("two_color", kind="bool", default=False)


def export(job) -> JobResult:
    """One color through Blender, several through
    :func:`export_colors`.

    The path is given the suffix of what is made -- the dialog swaps it
    as the count changes, but a command line or a remembered value may
    still name the other one, and an STL written as ``model.3mf`` is a
    file nothing opens."""
    job.params = upgrade(job.params)
    count = int(job.param("colors", 1))
    if not 1 <= count <= MAX_COLORS:
        return JobResult.failure(
            f"{count} colors: a print has 1 to {MAX_COLORS}")
    output = str(job.param("output", "") or "").strip()
    if output:
        job.params = {**job.params,
                      "output": str(with_suffix(output, count))}
    if count > 1:
        return export_colors(job)
    from xtal.modules import blender

    available = blender.available()
    if not available:
        return JobResult.failure(
            f"{available.reason}.  Two colors or more need no Blender")
    return blender.export_stl(job)


def with_suffix(path, colors: int) -> Path:
    """``path`` ending ``.3mf`` for two colors or more and ``.stl`` for
    one; the other suffix is swapped, anything else kept and added
    to."""
    path = Path(path).expanduser()
    several = int(colors) > 1
    wanted, other = (".3mf", ".stl") if several else (".stl", ".3mf")
    suffix = path.suffix.lower()
    if suffix == wanted:
        return path
    if suffix == other:
        return path.with_suffix(wanted)
    return path.with_name(path.name + wanted)


def export_colors(job) -> JobResult:
    count = int(job.param("colors", 2))
    output = str(job.param("output", "") or "").strip()
    if not output:
        return JobResult.failure("choose where the 3MF should be saved")
    destination = with_suffix(output, count)
    try:
        by_element = parse_colors(job.param("element_colors", ""),
                                   _element, count)
        by_atom = parse_colors(job.param("atom_colors", ""), int, count)
    except ColorError as exc:
        return JobResult.failure(str(exc))
    bonds = str(job.param("bonds", "half"))
    try:
        bond = primitives.bond_color(bonds)
    except ValueError as exc:
        return JobResult.failure(str(exc))
    if bond is not None and bond > count:
        return JobResult.failure(
            f"bonds in color {bond}: there {_are(count)}")

    cut = cellcut.cut_cell(job.structure,
                           bool(job.param("bonded_partners", False)))
    if not cut.n_atoms:
        return JobResult.failure("there are no atoms in the cell to "
                                 "export")
    colors = image_colors(cut, by_element, by_atom)
    prims = primitives.build(
        cut, colors, bonds,
        ball_scale=float(job.param("ball_scale", 0.8)),
        h_scale=float(job.param("h_scale", 2.0)),
        stick_radius=float(job.param("stick_radius", 0.4)))

    rate = triangles_per_area(cut, colors, bonds)
    asked = float(job.param("voxel_size", 0.10))
    voxel = voxel_for(prims, asked, int(job.param("max_tris", 1000000)),
                      rate)
    if voxel != asked:
        job.say(f"a voxel of {voxel:.3f} A, coarser than the "
                f"{asked:.3f} A asked, to fit the triangle budget")
    verdict = check_size(prims, voxel, rate=rate)
    sentence = f"{verdict.sentence[:1].upper()}{verdict.sentence[1:]}"
    if verdict.refused:
        return JobResult.failure(sentence)
    if verdict.warned:
        job.note(sentence)
        job.say(sentence)
    tally = ", ".join(f"{int((colors == c).sum())} in color {c}"
                      for c in range(1, count + 1))
    job.say(f"cut one cell: {cut.n_atoms} atoms ({tally}), "
            f"{len(cut.bonds)} bonds")
    bodies = mesh.bodies(prims, voxel, colors=count,
                         between=job.cancel.check)

    scale = _scale(bodies.vertices, float(job.param("target_size", 0)))
    vertices = (bodies.vertices * scale).astype(np.float32)
    parts = []
    for color, triangles in enumerate(bodies.bodies[:count], start=1):
        if not len(triangles):
            continue
        report = check.report(vertices.astype(float), triangles)
        if not report.ok:
            return JobResult.failure(
                f"color {color} did not come out a closed solid "
                f"({report.says()}); nothing was written.  Try a "
                f"smaller voxel")
        parts.append(Part(f"color {color}", vertices, triangles,
                          extruder=color))
    if not parts:
        return JobResult.failure("nothing came out of the mesh")

    if job.path is not None:
        return _write(job, parts, job.path, destination, voxel, count)
    with tempfile.TemporaryDirectory(prefix="xtal-print-") as scratch:
        return _write(job, parts, Path(scratch), destination, voxel,
                      count)


def _scale(vertices, target: float) -> float:
    if target <= 0 or not len(vertices):
        return 1.0
    longest = float((vertices.max(axis=0) - vertices.min(axis=0)).max())
    return target / longest if longest > 0 else 1.0


def stl_path(destination: Path, color: int) -> Path:
    return destination.with_name(f"{destination.stem}_color{color}"
                                 f".stl")


def _write(job, parts, folder: Path, destination: Path,
           voxel: float, count: int) -> JobResult:
    destination.parent.mkdir(parents=True, exist_ok=True)
    written = []
    for target in (folder / destination.name, destination):
        write_3mf(target, parts, name=destination.stem)
        for part in parts:
            color = part.extruder
            write_stl(stl_path(target, color), part.vertices,
                      part.triangles, name=part.name)
        if target == destination:
            written = [target] + [stl_path(target, p.extruder)
                                  for p in parts]
    triangles = sum(len(p.triangles) for p in parts)
    missing = [str(c) for c in range(1, count + 1)
               if c not in {p.extruder for p in parts}]
    message = (f"wrote {destination.name}: {len(parts)} part"
               f"{'s' if len(parts) > 1 else ''}, "
               f"{limits.count(triangles)} triangles at {voxel:.3f} A")
    if missing:
        message += f"; nothing is color {', '.join(missing)}"
    return JobResult(message=message, artifacts=tuple(written))


EXPORT = Action(
    name="export", label="Export as STL...",
    tip="One unit cell with its bonds as a model to 3D print: one "
        "color through Blender, or several as a body per color, "
        "meeting exactly, in a 3MF and an STL of each",
    params=_params(), run=export, dialog="print-export", kind="stl",
    keeps_markers=True, listed=False, upgrade=upgrade)

PRINT3D = Module(
    name="print3d", label="3D printing",
    description="A structure as a model to 3D print, in one color or "
                "several.",
    order=81, group="export", actions=(EXPORT,))


def register(registry=MODULES) -> Module:
    return registry.register(PRINT3D)
