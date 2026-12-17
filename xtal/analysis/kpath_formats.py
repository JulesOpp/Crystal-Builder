"""
xtal.analysis.kpath_formats
===========================
A band path written the way each code reads one.

**A k-point's coordinates are written together with the cell they
belong to.**  Every file says which basis its fractions are in -- in
its header, or in a column of a CSV, which has no comments -- and an
export in the standard primitive basis writes that cell beside the
path (:func:`write_with_cell`).  The cell is ``KPath.primitive``,
HPKOT's, and **not** the one ``symmetry.standardize`` makes: for a
C-centred monoclinic, an A-centred and a triclinic crystal that one
has other axes, and these fractions in it are other points.

**A jump is written as each code reads one**, checked against the
code's own reader or manual, because a break read as a line is points
on no path and nothing says so:

* Quantum ESPRESSO (``generate_k_along_lines``): a weight is the
  number of points to the next vertex, and 0 starts again there.
* VASP: a line is a pair of points, so a break is nothing at all.
* DFTB+ (``parser.F90``): a line of one point starts again at it.
* phonopy: a comma in ``BAND``.
* CASTEP: ``BREAK`` on a line of its own.
* CP2K (``bs_build_kpath``): one ``KPOINT_SET`` a run.

QE and DFTB+ take a count for each segment, and get the one the vertex
table shows.  VASP, phonopy and CP2K take one count for many segments,
and get the longest's, so no segment is coarser than was asked for.

No band is calculated here and no bond is perceived.
"""

from __future__ import annotations

import textwrap
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import numpy as np

from xtal.analysis import kpath as kp
from xtal.core import p1, symmetry
from xtal.core.spacegroup import SpaceGroup
from xtal.core.structure import Structure
from xtal.ff.dftb.hsd import KLines
from xtal.io import atomic
from xtal.io.export import for_export
from xtal.io.registry import FORMATS as CELL_FORMATS
from xtal.params import Registry

#: How far apart the copies of one atom may be, in A.  Four times what
#: a site's own position is read to: two copies may each be that far
#: off, and no two atoms are this close.
COPY_TOL = 4 * p1.SPECIAL_POSITION_TOL

#: What a header may hold that a Fortran reader's bytes may not.
_PLAIN = str.maketrans({"Γ": "Gamma", "Å": "A", "–": "-", "—": "-",
                        "▸": ">", "×": "x", "’": "'", "°": " deg"})


# ======================================================================
#  THE FORMATS
# ======================================================================

@dataclass(frozen=True)
class PathFormat:
    """One code's way of writing a path."""

    name: str
    label: str
    #: The file's name for an entry called ``{stem}``.  Never a code's
    #: own fixed one (``KPOINTS``, ``POSCAR``): an export into the
    #: folder of a calculation would replace the one it ran with.
    filename: str
    #: What a person has to do with the file, for the window to say.
    note: str
    #: The registered format the cell beside it is written in: the one
    #: the code opens where we write it, and a CIF where we do not.
    cell_format: str
    #: ``(rows, header lines, density) -> str``.
    write: Callable


class PathFormatRegistry(Registry):
    noun = "k-path format"


#: In the order a chooser lists them.
FORMATS = PathFormatRegistry()


def _qe(rows, header, _density) -> str:
    return _lines(
        _comments("#", header),
        ["K_POINTS crystal_b", str(len(rows))],
        [f"{_fractions(row)} {row.samples:4d}  ! {plain(row.label)}"
         for row in rows])


def _vasp(rows, header, _density) -> str:
    # The file has room for one line of comment and no more.
    out = [header[0], str(_longest(rows) + 1), "Line-mode",
           "Reciprocal"]
    pairs = [(a, b) for a, b in zip(rows, rows[1:], strict=False)
             if a.run == b.run]
    for number, pair in enumerate(pairs):
        if number:
            out.append("")
        out += [f"{_fractions(row)}  {plain(row.label)}"
                for row in pair]
    return _lines(out)


def _dftb(rows, header, _density) -> str:
    counts = [1 if before is None or before.run != row.run
              else before.samples
              for before, row in zip([None, *rows], rows, strict=False)]
    block = [line[2:] for line in KLines(tuple(
        (count, row.k) for count, row in zip(counts, rows, strict=True)
        )).lines()]
    named = [f"{line}  # {plain(row.label)}"
             for line, row in zip(block[1:-1], rows, strict=True)]
    return _lines(_comments("#", header), [block[0], *named, block[-1]])


def _phonopy(rows, header, _density) -> str:
    sections = ["  ".join(" ".join(f"{v:.10g}" for v in row.k)
                          for row in run) for run in _runs(rows)]
    return _lines(
        _comments("#", header),
        # phonopy reads BAND in its primitive cell, which left to
        # itself it may work out and put on other axes.
        ["PRIMITIVE_AXES = 1 0 0 0 1 0 0 0 1",
         f"BAND = {', '.join(sections)}",
         f"BAND_LABELS = {' '.join(_mathtext(r.label) for r in rows)}",
         f"BAND_POINTS = {_longest(rows) + 1}",
         "BAND_CONST_INTERVAL = .TRUE."])


def _castep(rows, header, density) -> str:
    block = ["%BLOCK BS_KPOINT_PATH"]
    for number, run in enumerate(_runs(rows)):
        if number:
            block.append("BREAK")
        block += [f"{_fractions(row)}  ! {plain(row.label)}"
                  for row in run]
    block.append("%ENDBLOCK BS_KPOINT_PATH")
    # "1/ang" here is 2 pi/A, as the .cell manual says of it.  Were a
    # version to mean 1/A, the path would be finer and never coarser.
    spacing = 1.0 / (2 * np.pi * density)
    return _lines(_comments("!", header), block,
                  ["", f"BS_KPOINT_PATH_SPACING {spacing:.6f} 1/ang"])


def _cp2k(rows, header, _density) -> str:
    out = ["&BAND_STRUCTURE"]
    for run in _runs(rows):
        out += ["  &KPOINT_SET", "    UNITS B_VECTOR"]
        # A quote opens a string in CP2K's input.
        out += [f"    SPECIAL_POINT "
                f"{plain(row.label).replace(chr(39), '_prime')}"
                f"{_fractions(row)}" for row in run]
        out += [f"    NPOINTS {_longest(run)}", "  &END KPOINT_SET"]
    return _lines(_comments("#", header), out, ["&END BAND_STRUCTURE"])


def _csv(rows, header, _density) -> str:
    # No comment line, which a spreadsheet would read as a row: the
    # basis and its cell are columns, so a copied row keeps them.
    basis = '"' + header[0].replace('"', "'") + '"'
    out = ["label,k1,k2,k3,kx (1/A),ky (1/A),kz (1/A),distance (1/A),"
           "samples,run,basis"]
    for row in rows:
        numbers = ",".join(f"{v:.10f}" for v in (
            *row.k, *row.cartesian, row.distance))
        out.append(f"{plain(row.label)},{numbers},{row.samples},"
                   f"{row.run + 1},{basis}")
    return _lines(out)


FORMATS.register(PathFormat(
    "qe", "Quantum ESPRESSO (K_POINTS crystal_b)", "{stem}_kpath.in",
    "Replace the K_POINTS card of a calculation = 'bands' input with "
    "this one.", "cif", _qe))
FORMATS.register(PathFormat(
    "vasp", "VASP (KPOINTS, line mode)", "{stem}_KPOINTS",
    "Rename it to KPOINTS.", "poscar", _vasp))
FORMATS.register(PathFormat(
    "dftb", "DFTB+ (Klines)", "{stem}_kpath.hsd",
    "Put it in the Hamiltonian block, in place of "
    "KPointsAndWeights.", "gen", _dftb))
FORMATS.register(PathFormat(
    "phonopy", "phonopy (BAND)", "{stem}_band.conf",
    "Add the DIM of your supercell. The cell the points belong to is "
    "phonopy's unit cell.", "poscar", _phonopy))
FORMATS.register(PathFormat(
    "castep", "CASTEP (BS_KPOINT_PATH)", "{stem}_kpath.cell",
    "Add it to the .cell file of a band structure task.", "cif",
    _castep))
FORMATS.register(PathFormat(
    "cp2k", "CP2K (KPOINT_SET)", "{stem}_kpath.inc",
    "Put it in the DFT / PRINT section.", "cif", _cp2k))
FORMATS.register(PathFormat(
    "csv", "Table (CSV)", "{stem}_kpath.csv",
    "One row for each point of the path.", "cif", _csv))


# ======================================================================
#  A PATH AS TEXT
# ======================================================================

def path_text(path_format: PathFormat, path: kp.KPath,
              basis: str = "cell",
              density: float = kp.DEFAULT_DENSITY) -> str:
    """``path`` as that code reads it, its header naming ``basis``."""
    rows = kp.vertex_table(path, basis, density)
    if not rows:
        raise ValueError("there is no path to write, only the points "
                         "of the zone")
    if any(len(run) < 2 for run in path.runs):
        # Half a pair to VASP, and an error to phonopy.
        raise ValueError("each part of a path needs at least two "
                         "points; one has a single point")
    return path_format.write(rows, _header(path, basis), density)


def table_text(path: kp.KPath, basis: str = "cell",
               density: float = kp.DEFAULT_DENSITY) -> str:
    """The path's vertices as columns for a terminal, under the cell
    they belong to.  ASCII, as every file here is: a Windows console
    may have no Gamma."""
    rows = kp.vertex_table(path, basis, density)
    cells = [("point", "k1", "k2", "k3", "kx", "ky", "kz", "distance",
              "samples")]
    for number, row in enumerate(rows):
        last = number == len(rows) - 1
        cells.append((
            plain(row.label), *(_short(v) for v in row.k),
            *(f"{round(v, 4) + 0.0:.4f}" for v in row.cartesian),
            f"{row.distance:.4f}",
            str(row.samples) if row.samples
            else "" if last else "jump"))
    widths = [max(len(row[i]) for row in cells) for i in range(9)]
    table = ["  ".join(
        text.ljust(width) if i == 0 else text.rjust(width)
        for i, (text, width) in enumerate(zip(row, widths, strict=True))
        ).rstrip() for row in cells]
    cite = [_ascii(f"Cite {path.citation}")] if path.citation else []
    return _lines(
        [line for said in (*_header(path, basis), *cite)
         for line in textwrap.wrap(said, 78)], [""], table,
        ["", "kx, ky, kz and distance are in 1/A, the 2 pi included."])


def as_dict(path: kp.KPath, basis: str = "cell",
            density: float = kp.DEFAULT_DENSITY) -> dict:
    """The path for a program to read: the points, the vertices in
    order, and the cell they are fractions of, which the Cartesian
    ones are in the frame of."""
    lattice = path.lattice(basis)
    names = ("a", "b", "c", "alpha", "beta", "gamma")
    return {
        "path": path.text,
        # Both are the cell's where no symmetry was read.
        "basis": "cell" if path.fallback else basis,
        "basis_is": basis_text(path, basis),
        "cell": {**dict(zip(names, map(float, lattice.parameters),
                            strict=True)),
                 "vectors": np.asarray(lattice.matrix).tolist()},
        "folds": path.folds,
        "convention": path.whose,
        "cite": path.citation,
        "bravais": path.bravais,
        "space_group": path.group_found,
        # Whichever path this is: there is another one to ask for.
        "layer": None if path.sheet is None else {
            "plane": list(path.sheet.plane), "gap": path.sheet.gap,
            "vacuum": path.sheet.vacuum},
        "points": {name: list(k)
                   for name, k in path.in_basis(basis).items()},
        "vertices": [{"label": row.label, "k": list(row.k),
                      "cartesian": list(row.cartesian),
                      "distance": row.distance, "samples": row.samples,
                      "run": row.run}
                     for row in kp.vertex_table(path, basis, density)],
        "notes": list(path.notes_in(basis)),
    }


def basis_text(path: kp.KPath, basis: str) -> str:
    """Which cell the fractions are of, and its shape."""
    a, b, c, alpha, beta, gamma = path.lattice(basis).parameters
    cell = ("the standard primitive cell"
            if basis == "primitive" and not path.fallback
            else "the cell as given")
    return (f"{cell}, a={a:.4f} b={b:.4f} c={c:.4f} A, "
            f"alpha={alpha:.3f} beta={beta:.3f} gamma={gamma:.3f}")


def plain(label: str) -> str:
    """A label as HPKOT and ASE spell it out, in ASCII: ``GAMMA``, and
    ``G`` for the point HPKOT calls that."""
    stem, prime = label.rstrip("'"), label[len(label.rstrip("'")):]
    return {"G": "GAMMA", kp.HPKOT_G: "G"}.get(stem, stem) + prime


def _header(path: kp.KPath, basis: str) -> list[str]:
    """What the file is, the basis on the first line because that is
    all the room some formats have."""
    found = (f"{path.group_found}, {path.bravais}; "
             f"{kp.CONVENTIONS.get(path.convention).label}"
             if not path.fallback else "")
    said = [f"k-points in fractions of the reciprocal vectors of "
            f"{basis_text(path, basis)}"]
    if path.flat:
        found = f"{found or kp.CONVENTIONS.get(path.convention).label}; " \
                f"{path.sheet.text}"
    if found:
        said.append(f"Path: {found}")
    said += path.notes_in(basis)
    return [_ascii(line) for line in said]


def _ascii(text: str) -> str:
    return text.translate(_PLAIN).encode("ascii", "replace").decode()


def _short(value: float) -> str:
    return f"{round(value, 6) + 0.0:g}"


def _comments(mark: str, header) -> list[str]:
    return [f"{mark} {line}" for said in header
            for line in textwrap.wrap(said, 110)]


def _lines(*parts) -> str:
    return "\n".join(line for part in parts for line in part) + "\n"


def _fractions(row) -> str:
    return "".join(f" {v:13.10f}" for v in row.k)


def _runs(rows) -> list[list]:
    out: dict[int, list] = {}
    for row in rows:
        out.setdefault(row.run, []).append(row)
    return list(out.values())


def _longest(rows) -> int:
    return max(row.samples for row in rows)


def _mathtext(label: str) -> str:
    """As matplotlib sets it, with which phonopy draws the axis.  The
    prime is spelled: phonopy writes a label into band.yaml between
    single quotes."""
    name = plain(label)
    stem = name.rstrip("'")
    prime = "^{\\prime}" if stem != name else ""
    letter, _, index = stem.partition("_")
    greek = (f"\\{letter.capitalize()}"
             if letter in ("GAMMA", "DELTA", "LAMBDA", "SIGMA")
             else letter)
    if greek == letter and not index and not prime:
        return letter
    return f"${greek}{f'_{{{index}}}' if index else ''}{prime}$"


# ======================================================================
#  THE CELL IT BELONGS TO
# ======================================================================

def primitive_structure(structure: Structure,
                        path: kp.KPath) -> Structure:
    """The crystal in ``path.primitive``, the cell the path's primitive
    basis is of: P1, without markers, net or bonds.

    ``x_primitive = to_cell @ x_cell``, modulo one, with the copies a
    centred cell holds of each atom put back into one at their mean.
    Nothing is rotated, so nothing depends on which way round either
    cell was drawn.
    """
    if not structure.lattice.almost_equal(path.cell, 1e-4):
        raise ValueError("this path is of another cell; the structure "
                         "has changed since it was read")
    clean = for_export(structure)
    cell = p1.expand(clean)
    frac = np.asarray(cell.frac, dtype=float) @ np.array(path.to_cell).T
    species, _back = symmetry._species_ids(cell.elements,
                                           cell.occupancy)
    matrix = np.asarray(path.primitive.matrix, dtype=float)
    left = np.ones(len(frac), dtype=bool)
    sites = []
    for k in range(len(frac)):
        if not left[k]:
            continue
        here = frac[k]
        if path.folds > 1:
            # Only then: a cell that is its own primitive one has no
            # copies, and a disordered file does put two on a place.
            away = frac - here
            away -= np.rint(away)
            copies = (left & (species == species[k])
                      & (np.linalg.norm(away @ matrix, axis=1)
                         < COPY_TOL))
            if copies.sum() != path.folds:
                raise ValueError(
                    f"the {cell.elements[k]} atoms do not come in "
                    f"{path.folds} copies of one primitive cell; the "
                    f"structure has changed since the path was read")
            here = here + away[copies].mean(axis=0)
            left &= ~copies
        site = clean.sites[int(cell.site_idx[k])].copy()
        site.frac = np.mod(here, 1.0)
        # Both are of the cell it came from.
        site.u_aniso = site.wyckoff = None
        site.label = ""
        sites.append(site)
    out = Structure(lattice=path.primitive, sites=sites,
                    space_group=SpaceGroup.p1(),
                    meta=({"title": clean.meta["title"]}
                          if clean.meta.get("title") else {}),
                    bond_rules=dict(clean.bond_rules))
    out.ensure_labels()
    return out


class Written(NamedTuple):
    """The files an export made; ``cell`` is ``None`` in the basis of
    the cell the person already has."""

    path: Path
    cell: Path | None


def file_names(path_format: PathFormat, basis: str,
               stem: str) -> tuple:
    """What :func:`write_with_cell` will call its files, the path's
    first, for asking before one is replaced."""
    names = (path_format.filename.format(stem=stem),)
    if basis != "primitive":
        return names
    cell_format = CELL_FORMATS.get(path_format.cell_format)
    # No "POSCAR" for VASP's: see PathFormat.filename.
    suffix = (".vasp" if cell_format.name == "poscar"
              else cell_format.extensions[0])
    return (*names, f"{stem}_primitive{suffix}")


def write_with_cell(path_format: PathFormat, structure: Structure,
                    path: kp.KPath, basis: str, out_dir,
                    density: float = kp.DEFAULT_DENSITY,
                    stem: str = "structure") -> Written:
    """Write the path into ``out_dir``, and beside it the standard
    primitive cell when the points are in that basis."""
    # Both are made before either is written, and the cell goes first:
    # a path with no cell beside it is what must not be left behind.
    text = path_text(path_format, path, basis, density)
    names = file_names(path_format, basis, stem)
    out_dir = Path(out_dir)
    cell_file = None
    if basis == "primitive":
        cell = primitive_structure(structure, path)
        cell_format = CELL_FORMATS.get(path_format.cell_format)
        out_dir.mkdir(parents=True, exist_ok=True)
        cell_file = out_dir / names[1]
        cell_format.write(cell, cell_file)
    out_dir.mkdir(parents=True, exist_ok=True)
    file = out_dir / names[0]
    atomic.write_text(file, text, encoding="utf-8")
    return Written(file, cell_file)


__all__ = ["COPY_TOL", "FORMATS", "PathFormat", "Written",
           "as_dict", "basis_text", "file_names", "path_text", "plain",
           "primitive_structure", "table_text", "write_with_cell"]
