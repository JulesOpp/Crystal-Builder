"""A band path written out for each code, with the cell it belongs to."""

import csv
import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from xtal import Bond, Lattice, Site, Structure
from xtal.analysis import kpath, kpath_formats
from xtal.core import elements, p1, symmetry
from xtal.core.structure import TOPOLOGY
from xtal.io.registry import FORMATS

NAMES = ["qe", "vasp", "dftb", "phonopy", "castep", "cp2k", "csv"]

#: How each file starts a line nobody's reader reads.
COMMENT = {"qe": "#", "dftb": "#", "phonopy": "#", "castep": "!",
           "cp2k": "#"}

#: Few enough points a segment to read a golden file by eye.
DENSITY = 10


def _text(name, path, basis="primitive", density=DENSITY):
    return kpath_formats.path_text(kpath_formats.FORMATS.get(name),
                                   path, basis, density)


def _body(name, text):
    """The file without its header."""
    lines = text.splitlines()
    if name == "vasp":                  # its first line is the comment
        return lines[1:]
    if name in COMMENT:
        return [line for line in lines
                if not line.startswith(COMMENT[name])]
    return lines


def _expected(rows, places=10):
    return ["".join(f" {value:{places + 3}.{places}f}" for value in row)
            for row in rows]


G, X, U, K, L, W = (
    (0, 0, 0), (.5, 0, .5), (.625, .25, .625), (.375, .375, .75),
    (.5, .5, .5), (.5, .25, .75))
#: halite's HPKOT path in its primitive cell, GXU|KGLWX.
VISITED = list(zip("GXUKGLWX", (G, X, U, K, G, L, W, X), strict=True))


def _golden(name):
    """What halite's path is in each code's own words."""
    at = _expected([k for _label, k in VISITED])
    label = [{"G": "GAMMA"}.get(a, a) for a, _k in VISITED]
    if name == "qe":
        counts = (11, 4, 0, 12, 10, 8, 6, 0)
        return ["K_POINTS crystal_b", "8"] + [
            f"{k} {n:4d}  ! {a}"
            for k, n, a in zip(at, counts, label, strict=True)]
    if name == "vasp":
        pairs = [(0, 1), (1, 2), (3, 4), (4, 5), (5, 6), (6, 7)]
        out = ["13", "Line-mode", "Reciprocal"]
        for number, pair in enumerate(pairs):
            out += [""] * bool(number)
            out += [f"{at[i]}  {label[i]}" for i in pair]
        return out
    if name == "dftb":
        counts = (1, 11, 4, 1, 12, 10, 8, 6)
        return ["KPointsAndWeights = Klines {"] + [
            f"  {n} " + " ".join(f"{v:.8f}" for v in k) + f"  # {a}"
            for n, (_a, k), a in zip(counts, VISITED, label,
                                     strict=True)] + ["}"]
    if name == "phonopy":
        return [
            "PRIMITIVE_AXES = 1 0 0 0 1 0 0 0 1",
            "BAND = 0 0 0  0.5 0 0.5  0.625 0.25 0.625, "
            "0.375 0.375 0.75  0 0 0  0.5 0.5 0.5  0.5 0.25 0.75  "
            "0.5 0 0.5",
            "BAND_LABELS = $\\Gamma$ X U K $\\Gamma$ L W X",
            "BAND_POINTS = 13",
            "BAND_CONST_INTERVAL = .TRUE."]
    if name == "castep":
        lines = [f"{k}  ! {a}" for k, a in zip(at, label, strict=True)]
        return (["%BLOCK BS_KPOINT_PATH"] + lines[:3] + ["BREAK"]
                + lines[3:] + ["%ENDBLOCK BS_KPOINT_PATH", "",
                               "BS_KPOINT_PATH_SPACING 0.015915 1/ang"])
    if name == "cp2k":
        points = [f"    SPECIAL_POINT {a}{k}"
                  for k, a in zip(at, label, strict=True)]
        opened = ["  &KPOINT_SET", "    UNITS B_VECTOR"]
        return (["&BAND_STRUCTURE"]
                + opened + points[:3] + ["    NPOINTS 11",
                                         "  &END KPOINT_SET"]
                + opened + points[3:] + ["    NPOINTS 12",
                                         "  &END KPOINT_SET",
                                         "&END BAND_STRUCTURE"])
    raise AssertionError(name)


@pytest.mark.parametrize("name", NAMES[:-1])
def test_each_format_writes_halites_path_as_its_code_reads_it(
        name, halite):
    """The whole file, because a k-path that parses and is not the one
    asked for gives a band structure nobody can tell is wrong."""
    path = kpath.special_path(halite)
    assert _body(name, _text(name, path)) == _golden(name)


def test_csv_is_the_vertex_table(halite):
    """What Copy puts on the clipboard is what the window lists."""
    path = kpath.special_path(halite)
    rows = list(csv.DictReader(io.StringIO(_text("csv", path))))
    table = kpath.vertex_table(path, "primitive", DENSITY)
    assert [row["label"] for row in rows] == [
        "GAMMA", "X", "U", "K", "GAMMA", "L", "W", "X"]
    for row, vertex in zip(rows, table, strict=True):
        assert [float(row[c]) for c in ("k1", "k2", "k3")] \
            == pytest.approx(vertex.k)
        assert [float(row[c]) for c in ("kx (1/A)", "ky (1/A)",
                                        "kz (1/A)")] \
            == pytest.approx(vertex.cartesian, abs=1e-9)
        assert float(row["distance (1/A)"]) == pytest.approx(
            vertex.distance)
        assert int(row["samples"]) == vertex.samples
        assert int(row["run"]) == vertex.run + 1


# ----------------------------------------------------------------------
#  Read as the code reads it
# ----------------------------------------------------------------------

def _read_qe(text):
    """Quantum ESPRESSO's generate_k_along_lines: a weight is how many
    points to the next vertex, and none starts again there."""
    lines = [line for line in text.splitlines()
             if line and not line.startswith("#")]
    assert lines[0] == "K_POINTS crystal_b"
    rows = np.array([[float(v) for v in line.split("!")[0].split()]
                     for line in lines[2:]])
    assert len(rows) == int(lines[1])
    out = [rows[0, :3]]
    for here, there in zip(rows, rows[1:], strict=False):
        count = int(here[3])
        if count == 0:
            out.append(there[:3])
        for step in range(1, count + 1):
            out.append(here[:3] + (there - here)[:3] * step / count)
    return np.array(out)


def _read_vasp(text):
    lines = text.splitlines()
    count = int(lines[1])
    rows = np.array([[float(v) for v in line.split()[:3]]
                     for line in lines[4:] if line.strip()])
    assert len(rows) % 2 == 0
    return np.concatenate([np.linspace(a, b, count) for a, b in
                           zip(rows[::2], rows[1::2], strict=True)])


def _read_dftb(text):
    """parser.F90: each line is that many points ending at its k."""
    out, previous = [], np.zeros(3)
    for line in text.splitlines():
        words = line.split("#")[0].split()
        if len(words) != 4 or not words[0].isdigit():
            continue
        count, k = int(words[0]), np.array([float(w) for w in words[1:]])
        out += [previous + (k - previous) * (step + 1) / count
                for step in range(count)]
        previous = k
    return np.array(out)


def _read_castep(text):
    """BREAK ends a path at the point before it."""
    block = text.split("%BLOCK BS_KPOINT_PATH\n")[1].split("%END")[0]
    out = []
    for chunk in block.split("BREAK"):
        rows = np.array([[float(v) for v in line.split("!")[0].split()]
                         for line in chunk.strip().splitlines()])
        out += [np.linspace(a, b, 9)
                for a, b in zip(rows, rows[1:], strict=False)]
    return np.concatenate(out)


def _read_cp2k(text):
    """bs_build_kpath: NPOINTS is for every line of the set."""
    out = []
    for block in text.split("&KPOINT_SET\n")[1:]:
        lines = [line.split() for line in
                 block.split("&END KPOINT_SET")[0].splitlines()]
        count = next(int(w[1]) for w in lines if w and w[0] == "NPOINTS")
        rows = np.array([[float(v) for v in w[2:]] for w in lines
                         if w and w[0] == "SPECIAL_POINT"])
        out.append(rows[:1])
        out += [np.linspace(a, b, count + 1)[1:]
                for a, b in zip(rows, rows[1:], strict=False)]
    return np.concatenate(out)


READ = {"qe": _read_qe, "vasp": _read_vasp, "dftb": _read_dftb,
        "castep": _read_castep, "cp2k": _read_cp2k}


def _off_the_path(points, path):
    """How far the worst of ``points`` is from the drawn path."""
    at = path.in_basis("primitive")
    lines = [(np.array(at[a]), np.array(at[b])) for run in path.runs
             for a, b in zip(run, run[1:], strict=False)]
    worst = 0.0
    for k in points:
        near = []
        for a, b in lines:
            t = np.clip((k - a) @ (b - a) / ((b - a) @ (b - a)), 0, 1)
            near.append(np.linalg.norm(a + t * (b - a) - k))
        worst = max(worst, min(near))
    return worst


@pytest.mark.parametrize("name", READ)
def test_a_jump_is_a_break_in_every_format(name, halite):
    """U|K: a code that reads the break as a line calculates points
    between U and K and draws a band that is not on the path."""
    path = kpath.special_path(halite)
    points = READ[name](_text(name, path))
    assert _off_the_path(points, path) < 1e-9
    for vertex in (U, K):
        assert np.abs(points - vertex).max(axis=1).min() < 1e-9


@pytest.mark.parametrize("name", ["qe", "dftb"])
def test_a_code_given_a_count_a_segment_samples_the_table(name, halite):
    """These two take a count for every segment, so they calculate
    exactly the points the table says."""
    path = kpath.special_path(halite)
    lines = kpath.klines(path, path.cell, DENSITY)
    assert len(READ[name](_text(name, path))) == lines.n_points


@pytest.mark.parametrize("name", ["vasp", "cp2k"])
def test_a_code_given_one_count_is_no_coarser_than_asked(name, halite):
    path = kpath.special_path(halite)
    points = READ[name](_text(name, path))
    b = kpath.reciprocal(path.primitive)
    steps = np.linalg.norm(np.diff(points, axis=0) @ b, axis=1)
    jump = np.linalg.norm((np.array(U) - K) @ b)
    steps = steps[np.abs(steps - jump) > 1e-6]
    assert steps.max() < 1.05 / DENSITY


# ----------------------------------------------------------------------
#  What the header says, and how a point is spelled
# ----------------------------------------------------------------------

@pytest.mark.parametrize("name", NAMES)
def test_the_header_names_the_basis(name, halite):
    """(0,1,0) and (1/2,0,1/2) are one point of halite, and a file with
    either and no word of which cell is a file nobody can use."""
    path = kpath.special_path(halite)
    cell, primitive = (_text(name, path, b) for b in kpath.BASES)
    assert "standard primitive cell" in primitive
    assert "3.9882" in primitive and "60.000" in primitive
    assert "standard primitive" not in cell
    assert "cell as given" in cell and "5.6402" in cell


@pytest.mark.parametrize("name", sorted(COMMENT))
def test_a_header_with_room_says_the_bands_are_folded(name, halite):
    path = kpath.special_path(halite)
    cell, primitive = (_text(name, path, b) for b in kpath.BASES)
    assert "folded 4 times" in cell
    assert "folded" not in primitive
    assert "HPKOT" in primitive and "cF2" in primitive
    assert all(len(line) < 200 for line in cell.splitlines())


def test_a_path_of_the_cells_shape_alone_says_so():
    """CFA-1's kind of file: both bases are the cell's, and calling one
    the standard primitive cell would be a claim nobody checked."""
    if not kpath.installed():
        pytest.skip("the band path needs ASE")
    path = kpath.special_path(_unreadable())
    text = _text("qe", path, "primitive")
    assert "standard primitive" not in text
    assert "No symmetry could be read" in text


def _unreadable():
    return Structure.from_arrays(
        Lattice.cubic(4.0), ["Na", "Cl"],
        [[0.0, 0.0, 0.0], [0.001, 0.0, 0.0]], space_group="P1")


@pytest.mark.parametrize("name", NAMES)
def test_every_file_is_plain_ascii(name, quartz):
    """A Fortran reader counts bytes, and a note in the header may
    hold a Gamma or an Angstrom."""
    path = kpath.special_path(symmetry.reduce_to_p1(quartz),
                              time_reversal=False)
    for basis in kpath.BASES:
        assert _text(name, path, basis).isascii()


def test_hpkots_own_g_is_not_written_as_gamma():
    """tI2 has both, and the application spells them G_1 and G."""
    path = kpath.special_path(Structure.from_arrays(
        Lattice.from_parameters(3, 3, 6, 90, 90, 90), ["Ti"],
        [[0, 0, 0]], space_group="I4/mmm"))
    assert path.bravais == "tI2"
    labels = [line.split("! ")[1]
              for line in _text("qe", path).splitlines() if "! " in line]
    assert "GAMMA" in labels and "G" in labels
    assert "G_1" not in labels
    band = _text("phonopy", path)
    assert "$\\Gamma$" in band and " G " in band


def test_a_primed_point_survives_the_readers_that_quote(quartz):
    """A quote opens a string in CP2K's input and closes one in the
    band.yaml phonopy writes its labels into."""
    path = kpath.special_path(quartz, time_reversal=False)
    assert "K'" in path.points
    (labels,) = [line for line in _text("phonopy", path).splitlines()
                 if line.startswith("BAND_LABELS")]
    assert "'" not in labels and "$K^{\\prime}$" in labels
    points = [line for line in _text("cp2k", path).splitlines()
              if "SPECIAL_POINT" in line]
    assert "'" not in "".join(points)
    assert any("K_prime" in line for line in points)


@pytest.mark.parametrize("name", NAMES)
def test_a_path_with_no_line_in_it_is_refused(name, halite, monkeypatch):
    """A lone point parses as a run; as half a pair in KPOINTS it would
    pair every point after it with the wrong one."""
    path = kpath.special_path(halite)
    with pytest.raises(ValueError, match="two points"):
        _text(name, path.with_text("GX,L"))
    monkeypatch.setattr(kpath, "installed", lambda: False)
    with pytest.raises(ValueError, match="no path"):
        _text(name, kpath.special_path(_unreadable()))


def test_the_formats_are_listed_in_the_order_a_box_shows_them():
    assert kpath_formats.FORMATS.names() == NAMES
    with pytest.raises(ValueError, match="crystal_b|qe"):
        kpath_formats.FORMATS.get("siesta")


# ----------------------------------------------------------------------
#  Read by somebody else's reader
# ----------------------------------------------------------------------

def _in_a_fresh_interpreter(package, code, *arguments):
    """Both readers bring a stack that is not loaded half way through
    a test process; see "Aborted runs" in CLAUDE.md."""
    if importlib.util.find_spec(package) is None:
        pytest.skip(f"needs {package}")
    done = subprocess.run(
        [sys.executable, "-c", code, *map(str, arguments)],
        capture_output=True, text=True, timeout=110)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


def test_phonopy_reads_its_band_back(halite, tmp_path):
    """Through phonopy's own settings parser: the runs, a label for
    every vertex, and the axes it reads the points in."""
    path = kpath.special_path(halite)
    file = tmp_path / "band.conf"
    file.write_text(_text("phonopy", path), encoding="utf-8")
    read = _in_a_fresh_interpreter(
        "phonopy",
        "import sys, json\n"
        "from phonopy.cui.settings import PhonopyConfParser\n"
        "s = PhonopyConfParser(filename=sys.argv[1]).settings\n"
        "print(json.dumps([[b.tolist() for b in s.band_paths],\n"
        "    s.band_labels, s.band_points,\n"
        "    bool(s.is_band_const_interval),\n"
        "    [list(map(float, r)) for r in s.primitive_matrix]]))\n",
        file)
    runs, labels, points, even, axes = read
    at = path.in_basis("primitive")
    assert runs == [[list(at[name]) for name in run]
                    for run in path.runs]
    assert len(labels) == sum(len(run) for run in path.runs)
    assert (points, even) == (13, True)
    assert axes == np.eye(3).tolist()


def test_pymatgen_reads_the_vasp_kpoints_back(halite, tmp_path):
    """ASE's reader does not know line mode (it takes the fourth line
    for a k-point), so the reader here is pymatgen's."""
    path = kpath.special_path(halite)
    file = tmp_path / "KPOINTS"
    file.write_text(_text("vasp", path), encoding="utf-8")
    style, coords, count, kpts, labels = _in_a_fresh_interpreter(
        "pymatgen",
        "import sys, json\n"
        "from pymatgen.io.vasp.inputs import Kpoints\n"
        "k = Kpoints.from_file(sys.argv[1])\n"
        "print(json.dumps([k.style.name, k.coord_type, k.num_kpts,\n"
        "    [list(map(float, p)) for p in k.kpts], k.labels]))\n",
        file)
    assert (style, coords, count) == ("Line_mode", "Reciprocal", 13)
    assert labels == ["GAMMA", "X", "X", "U", "K", "GAMMA", "GAMMA",
                      "L", "L", "W", "W", "X"]
    assert kpts == [list(map(float, k)) for k in
                    (G, X, X, U, K, G, G, L, L, W, W, X)]


# ----------------------------------------------------------------------
#  The primitive cell
# ----------------------------------------------------------------------

def _bands(structure, k):
    """The levels of a crystal with a Gaussian hopping between every
    two atoms, at ``k`` in the cell's own fractions.

    What a band calculation is in miniature: it knows the atoms, the
    cell and what the fractions are fractions of, so it comes out the
    same in two cells only when all three belong together.
    """
    cell = p1.expand(structure)
    matrix = np.asarray(structure.lattice.matrix)
    reach = 6.0
    spans = [range(-n, n + 1) for n in np.ceil(
        reach * np.linalg.norm(np.linalg.inv(matrix), axis=0)
        ).astype(int) + 1]
    shifts = np.array(np.meshgrid(*spans)).reshape(3, -1).T
    frac = np.asarray(cell.frac)
    between = frac[None, :, :] - frac[:, None, :]
    levels = np.zeros((len(frac),) * 2, dtype=complex)
    for shift in shifts:
        away = between + shift
        d2 = ((away @ matrix) ** 2).sum(axis=2)
        levels += (np.exp(-d2 / 2.25) * (d2 < reach ** 2)
                   * np.exp(2j * np.pi * away @ np.asarray(k)))
    size = [0.1 * elements.atomic_number(e) for e in cell.elements]
    levels *= np.sqrt(np.outer(size, size))
    return np.linalg.eigvalsh(levels)


def _worst_level(small, small_k, big, big_k):
    """How far the worst level of the small cell is from the folded
    ones of the big cell."""
    there = list(_bands(big, big_k))
    worst = 0.0
    for level in _bands(small, small_k):
        near = int(np.argmin(np.abs(np.array(there) - level)))
        worst = max(worst, abs(there.pop(near) - level))
    return worst


def _worst_point(structure, primitive, path):
    prim = path.in_basis("primitive")
    return max(_worst_level(primitive, prim[name], structure,
                            path.points[name]) for name in path.points)


def _centred_monoclinic():
    """C2/m in its conventional cell, with atoms on and off the
    mirror, so nothing but the right axes fits it."""
    return Structure.from_arrays(
        Lattice.from_parameters(9.1, 4.3, 5.7, 90, 107, 90),
        ["Ga", "O", "O"],
        [[0.09, 0.0, 0.79], [0.17, 0.0, 0.11], [0.31, 0.21, 0.44]],
        space_group="C2/m")


def _a_centred():
    return Structure.from_arrays(
        Lattice.from_parameters(4.1, 5.9, 7.3, 90, 90, 90),
        ["Ga", "O"], [[0.0, 0.0, 0.0], [0.5, 0.13, 0.31]],
        space_group="Amm2")


def _triclinic():
    return Structure.from_arrays(
        Lattice.from_parameters(8.9, 4.7, 5.3, 71, 99, 64),
        ["Ga", "O", "O"],
        [[0, 0, 0], [0.21, 0.34, 0.11], [0.62, 0.15, 0.48]],
        space_group="P-1")


@pytest.mark.parametrize("name", [
    "rutile", "quartz", "halite", "dry_ice", _centred_monoclinic,
    _a_centred, _triclinic])
def test_the_primitive_cell_is_the_same_crystal_and_the_points_are_its(
        name, request):
    """Every level of the primitive cell at its own k is a level of the
    given cell at the k the path gives that one."""
    structure = (name() if callable(name)
                 else request.getfixturevalue(name))
    path = kpath.special_path(structure)
    primitive = kpath_formats.primitive_structure(structure, path)
    assert primitive.lattice == path.primitive
    assert (p1.expand(primitive).n_atoms * path.folds
            == p1.expand(structure).n_atoms)
    assert primitive.lattice.volume * path.folds == pytest.approx(
        structure.lattice.volume)
    assert _worst_point(structure, primitive, path) < 1e-6


def test_spglibs_primitive_cell_is_not_the_one_the_points_belong_to():
    """The trap Phase 1 found: the cell ``standardize`` makes has other
    axes for a C-centred monoclinic crystal, and a band calculation in
    it at HPKOT's coordinates is at other k-points."""
    structure = _centred_monoclinic()
    path = kpath.special_path(structure)
    assert path.bravais.startswith("mC") and path.folds == 2
    other, _report = symmetry.standardize(structure, to_primitive=True)
    assert other.lattice.volume == pytest.approx(path.primitive.volume)
    assert _worst_point(structure, other, path) > 0.01


def test_the_primitive_cell_keeps_the_hand_of_the_crystal(quartz):
    """Levels do not know left from right, and a cell turned inside out
    would pass every other test here."""
    path = kpath.special_path(quartz)
    primitive = kpath_formats.primitive_structure(quartz, path)
    assert symmetry.detect(primitive).space_group.number \
        == symmetry.detect(quartz).space_group.number
    assert np.linalg.det(primitive.lattice.matrix) > 0


def _hpkot_examples():
    import seekpath
    root = Path(seekpath.__file__).parent / "hpkot" / "band_path_data"
    return sorted(root.glob("*/POSCAR_*"))


@pytest.mark.filterwarnings("ignore")
@pytest.mark.parametrize("file", _hpkot_examples(),
                         ids=lambda f: f"{f.parent.name}-{f.stem[7:]}")
def test_the_primitive_cell_is_right_in_every_bravais_lattice(file):
    structure = FORMATS.read(file, "poscar")
    path = kpath.special_path(structure)
    primitive = kpath_formats.primitive_structure(structure, path)
    # The lattice written is the idealised one, so a structure typed
    # to four decimals is its own rounding away from it.
    assert _worst_point(structure, primitive, path) < 2e-2


def test_the_copies_of_an_atom_merge_at_the_precision_written():
    """Four decimals on the copies of one atom are not one number, and
    merging them by equality would keep all of them."""
    structure = Structure.from_arrays(
        Lattice.cubic(5.64), ["Na"] * 4 + ["Cl"] * 4,
        [[0, 0, 0], [0, .5004, .5], [.5, 0, .4997], [.5, .5, .9998],
         [.5, .5, .5], [.5, 0, 0], [0, .5, 0], [0, 0, .5]],
        space_group="P1")
    path = kpath.special_path(structure)
    assert path.folds == 4
    primitive = kpath_formats.primitive_structure(structure, path)
    assert sorted(site.element for site in primitive.sites) \
        == ["Cl", "Na"]


def test_a_path_of_another_cell_is_refused(halite, rutile):
    """The window recomputes on every change, and a path kept from
    before one would write a cell that is neither."""
    with pytest.raises(ValueError, match="another cell"):
        kpath_formats.primitive_structure(
            halite, kpath.special_path(rutile))


def test_atoms_that_do_not_come_in_whole_copies_are_refused(halite):
    """An atom changed since the path was read, the cell the same."""
    path = kpath.special_path(halite)
    edited = symmetry.reduce_to_p1(halite)
    edited.sites[0].element = "K"
    with pytest.raises(ValueError, match="4 copies"):
        kpath_formats.primitive_structure(edited, path)


# ----------------------------------------------------------------------
#  Writing both
# ----------------------------------------------------------------------

@pytest.mark.parametrize("name", NAMES)
def test_a_primitive_basis_export_writes_its_cell_beside_it(
        name, halite, tmp_path):
    """Coordinates in a cell the reader does not have are numbers."""
    path = kpath.special_path(halite)
    written = kpath_formats.write_with_cell(
        kpath_formats.FORMATS.get(name), halite, path, "primitive",
        tmp_path, density=DENSITY, stem="halite")
    assert (written.path.read_text(encoding="utf-8")
            == _text(name, path))
    assert "halite" in written.path.name
    assert sorted(tmp_path.iterdir()) == sorted(written)
    read = FORMATS.read(written.cell)
    assert p1.expand(read).n_atoms == 2
    assert read.lattice.parameters == pytest.approx(
        path.primitive.parameters, abs=1e-4)
    assert _worst_point(halite, read, path) < 1e-4


@pytest.mark.parametrize("name", NAMES)
def test_the_written_cell_of_a_monoclinic_crystal_fits_its_points(
        name, tmp_path):
    """Read back from the file, since a CIF keeps the cell's lengths
    and angles and not which way it was turned."""
    structure = _centred_monoclinic()
    path = kpath.special_path(structure)
    written = kpath_formats.write_with_cell(
        kpath_formats.FORMATS.get(name), structure, path, "primitive",
        tmp_path)
    assert _worst_point(structure, FORMATS.read(written.cell),
                        path) < 1e-3


def test_the_names_are_known_before_anything_is_written(
        halite, tmp_path):
    """The window asks about a file it would replace, by these."""
    path = kpath.special_path(halite)
    for number, name in enumerate(kpath_formats.FORMATS.names()):
        one = kpath_formats.FORMATS.get(name)
        for basis in kpath.BASES:
            out = tmp_path / f"{number}{basis}"
            kpath_formats.write_with_cell(one, halite, path, basis, out,
                                    stem="salt")
            assert {p.name for p in out.iterdir()} == set(
                kpath_formats.file_names(one, basis, "salt"))


def test_an_export_in_the_cells_own_basis_writes_the_path_alone(
        halite, tmp_path):
    """Its cell is the file the person already has."""
    written = kpath_formats.write_with_cell(
        kpath_formats.FORMATS.get("qe"), halite,
        kpath.special_path(halite), "cell", tmp_path)
    assert written.cell is None
    assert list(tmp_path.iterdir()) == [written.path]


def test_the_written_cell_holds_no_marker_and_no_net(halite, tmp_path):
    """Another program reads an X as an element it has never heard
    of."""
    marked = halite.copy()
    marked.add_site(Site("X", [0.11, 0.23, 0.37]))
    marked.add_site(Site("X", [0.61, 0.23, 0.37]))
    first = len(marked.sites) - 2
    marked.add_bond(Bond(first, first + 1, (0, 0, 0), 1, TOPOLOGY))
    written = kpath_formats.write_with_cell(
        kpath_formats.FORMATS.get("castep"), marked,
        kpath.special_path(marked), "primitive", tmp_path)
    read = FORMATS.read(written.cell)
    assert {site.element for site in read.sites} == {"Na", "Cl"}
    assert "_geom_bond" not in written.cell.read_text(encoding="utf-8")
    assert len(marked.sites) == first + 2


def test_a_refused_export_leaves_nothing_behind(halite, tmp_path):
    """A path with no cell beside it is the file the rule is about."""
    path = kpath.special_path(halite)
    edited = symmetry.reduce_to_p1(halite)
    edited.sites[0].element = "K"
    with pytest.raises(ValueError):
        kpath_formats.write_with_cell(
            kpath_formats.FORMATS.get("qe"), edited, path, "primitive",
            tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_every_file_is_written_whole_or_not_at_all(
        halite, tmp_path, monkeypatch):
    """An export over last week's, cut short, leaves last week's."""
    import os
    path = kpath.special_path(halite)
    fmt = kpath_formats.FORMATS.get("vasp")
    first = kpath_formats.write_with_cell(fmt, halite, path,
                                          "primitive", tmp_path)
    before = [file.read_text(encoding="utf-8") for file in first]

    def full(*_):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", full)
    with pytest.raises(OSError, match="disk full"):
        kpath_formats.write_with_cell(fmt, halite, path, "primitive",
                                      tmp_path, density=99)
    assert [file.read_text(encoding="utf-8") for file in first] == before
    assert len(list(tmp_path.iterdir())) == 2


# ----------------------------------------------------------------------
#  A layer
# ----------------------------------------------------------------------

@pytest.mark.parametrize("name", NAMES)
def test_every_format_writes_a_layers_path_in_its_plane(name, graphene):
    """Gamma, M, K, Gamma and the third fraction 0, by the formats and
    readers a crystal's path goes through."""
    path = kpath.special_path(graphene)
    text = _text(name, path, "cell")
    body = " ".join(_body(name, text))
    assert text.isascii()
    if name == "phonopy":
        assert "BAND = 0 0 0  0.5 0 0  0.3333333333 0.3333333333 0  " \
            "0 0 0" in body
        return
    if name == "csv":
        rows = list(csv.DictReader(io.StringIO(text)))
        assert [row["label"] for row in rows] == ["GAMMA", "M", "K",
                                                  "GAMMA"]
        assert {float(row["k3"]) for row in rows} == {0}
        return
    places = 8 if name == "dftb" else 10
    for k in ((0.5, 0, 0), (1 / 3, 1 / 3, 0)):
        want = " ".join(f"{v:.{places}f}" for v in k)
        assert want in " ".join(body.split()), name


@pytest.mark.parametrize("name", ["qe", "dftb", "phonopy", "castep",
                                  "cp2k"])
def test_the_header_of_a_layers_path_says_which_plane_it_is_in(
        name, graphene):
    """Read a month later, a path with no kz in it has to say that it
    was meant to have none."""
    header = " ".join(_text(name, kpath.special_path(graphene),
                            "cell").split())
    assert "P6/mmm, hp; Layer, in its plane (HPKOT)" in header
    assert "plane (0 0 1), 15.00 A of vacuum" in header


def _supercell_of_a_stack_of_two():
    """Two kinds of atom in a sheet of no symmetry but the plane's, in
    a cell of two of its own, whose vacuum is along a."""
    return Structure.from_arrays(
        Lattice(np.array([[13.0, 0.4, 0.3], [0, 5.0, 0], [0, 1.4, 4.2]])),
        ["C", "N", "C", "N"],
        [[0.5, 0.10, 0.20], [0.53, 0.30, 0.65],
         [0.5, 0.60, 0.20], [0.53, 0.80, 0.65]], space_group="P1")


def test_a_layers_primitive_cell_is_the_one_its_points_belong_to():
    """The band structure in miniature, over a layer that leans, is
    folded, and has its vacuum along a: the levels agree only where
    the atoms, the cell and the fractions all belong together."""
    layer = _supercell_of_a_stack_of_two()
    path = kpath.special_path(layer)
    assert path.flat and path.folds == 2
    assert path.sheet.plane == (1, 0, 0)
    small = kpath_formats.primitive_structure(layer, path)
    assert p1.expand(small).n_atoms == 2
    assert _worst_point(layer, small, path) < 1e-6


def test_a_layers_path_as_data_says_what_plane_and_how_much_vacuum(
        graphene, halite):
    data = kpath_formats.as_dict(kpath.special_path(graphene))
    assert data["layer"] == {"plane": [0, 0, 1],
                             "gap": pytest.approx(15.0), "vacuum": True}
    assert data["convention"] == "layer"
    json.dumps(data)
    assert kpath_formats.as_dict(kpath.special_path(halite))["layer"] \
        is None
