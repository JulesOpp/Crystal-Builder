"""The Brillouin zone of a cell, and a band path through it."""

from pathlib import Path

import numpy as np
import pytest

from xtal import Lattice, Site, Structure
from xtal.analysis import kpath
from xtal.core import p1
from xtal.io import read_cif

A = 5.431
FCC = Lattice(np.array([[0, A / 2, A / 2], [A / 2, 0, A / 2],
                        [A / 2, A / 2, 0]]))

needs_ase = pytest.mark.skipif(not kpath.installed(),
                               reason="the band path needs ASE")


def test_the_fcc_zone_is_a_truncated_octahedron():
    zone = kpath.brillouin_zone(FCC)
    assert len(zone.faces) == 14
    assert len(zone.vertices) == 24
    assert len(zone.edges) == 36
    assert sorted(len(face) for face in zone.faces) == [4] * 6 + [6] * 8


def test_a_cubic_zone_is_a_cube_centred_on_gamma():
    zone = kpath.brillouin_zone(Lattice.cubic(4.0))
    assert (len(zone.faces), len(zone.vertices)) == (6, 8)
    assert zone.vertices.mean(axis=0) == pytest.approx([0, 0, 0],
                                                       abs=1e-9)
    assert np.abs(zone.vertices).max() == pytest.approx(np.pi / 4.0)


def test_a_sheared_cell_still_closes_its_zone(quartz):
    zone = kpath.brillouin_zone(quartz.lattice)
    assert len(zone.faces) == 8                 # a hexagonal prism
    assert len(zone.vertices) == 12


def test_a_cell_sheared_by_many_edges_has_the_zone_of_its_lattice():
    """The neighbours were looked for within two steps of the cell's
    own vectors, and those of a cell sheared three edges over are not
    the near ones: its zone came out 1.6 times too large."""
    from scipy.spatial import ConvexHull
    for shear in (3, 5, 40):
        lattice = Lattice(np.array([[4.0, 0, 0], [4.0 * shear, 5, 0],
                                    [0, 0, 6]]))
        zone = kpath.brillouin_zone(lattice)
        assert (ConvexHull(zone.vertices).volume
                == pytest.approx((2 * np.pi) ** 3 / lattice.volume))
        assert len(zone.faces) == 6


@needs_ase
def test_gamma_is_the_origin_and_the_path_is_the_cells_own():
    path = kpath.band_path(FCC)
    assert path.points["G"] == (0.0, 0.0, 0.0)
    assert path.text == "GXWKGLUWLK,UX"
    # In this primitive cell X is (1/2, 0, 1/2), not the textbook
    # (0, 1/2, 1/2) of the conventional one.
    assert path.points["X"] == pytest.approx((0.5, 0.0, 0.5))


@needs_ase
def test_the_rutile_path_matches_ase(rutile):
    from ase.cell import Cell
    expected = Cell(rutile.lattice.matrix).bandpath(npoints=0)
    path = kpath.band_path(rutile.lattice)
    assert path.text == expected.path
    for name, k in expected.special_points.items():
        assert path.points[name] == pytest.approx(tuple(k))


def test_a_path_is_read_longest_name_first():
    points = {"X": (0, 0, 0), "X1": (1, 0, 0), "G": (0, 0, 0)}
    assert kpath.parse_path("GX1X,XG", points) == (("G", "X1", "X"),
                                                   ("X", "G"))
    with pytest.raises(ValueError, match="not a point"):
        kpath.parse_path("GQ", points)
    with pytest.raises(ValueError, match="two points"):
        kpath.parse_path("G", points)


def test_klines_start_each_run_with_one_point_and_ticks_join_a_jump():
    points = {"G": (0.0, 0.0, 0.0), "X": (0.5, 0.0, 0.5),
              "L": (0.5, 0.5, 0.5)}
    path = kpath.BandPath(points, (("G", "X"), ("L", "G")))
    lines = kpath.klines(path, FCC, density=10)
    counts = [count for count, _k in lines.segments]
    assert counts[0] == 1 and counts[2] == 1
    assert all(count >= 2 for count in (counts[1], counts[3]))
    x, ticks = kpath.positions(lines, FCC)
    assert len(x) == lines.n_points
    assert np.all(np.diff(x) >= 0)
    assert [label for _x, label in ticks] == ["Γ", "X|L", "Γ"]
    gx = np.linalg.norm(np.array(points["X"]) @ kpath.reciprocal(FCC))
    assert ticks[1][0] == pytest.approx(gx)


# ----------------------------------------------------------------------
#  A path from the crystal rather than from the cell's shape
# ----------------------------------------------------------------------

SAMPLES = Path(__file__).resolve().parents[1] / "resources" / "samples"


def _cart(path, basis, name):
    """A named point's cartesian k, in the frame of ``basis``."""
    return (np.array(path.in_basis(basis)[name])
            @ kpath.reciprocal(path.lattice(basis)))


def _unreadable():
    """Two atoms on one place, which is all it takes for spglib to
    refuse a cell: what CFA-1's file does with its disorder."""
    return Structure.from_arrays(
        Lattice.cubic(4.0), ["Na", "Cl"],
        [[0.0, 0.0, 0.0], [0.001, 0.0, 0.0]], space_group="P1")


def test_a_conventional_fcc_cell_gets_the_fcc_path_not_the_cubic_one(
        halite):
    """ASE reads the metric alone, so halite's cubic cell got the
    simple-cubic zone's points: M and R, and no L."""
    path = kpath.special_path(halite)
    assert path.bravais == "cF2"
    assert path.group_found == "Fm-3m"
    assert {"G", "X", "L", "W", "K", "U"} <= set(path.points)
    assert "M" not in path.points
    assert path.runs == (("G", "X", "U"), ("K", "G", "L", "W", "X"))
    assert not path.fallback


def test_fcc_x_in_the_conventional_basis_is_a_reciprocal_lattice_vector(
        halite):
    """(0,1,0) is Gamma of the conventional cell, which is what a
    folded calculation is; written without saying so it reads as a
    mistake."""
    path = kpath.special_path(halite)
    assert path.points == path.in_basis("cell")
    assert path.points["X"] == pytest.approx((0, 1, 0))
    assert path.points["K"] == pytest.approx((0.75, 0.75, 0))
    assert path.in_basis("primitive")["X"] == pytest.approx((.5, 0, .5))
    assert path.folds == 4
    assert any("folded" in note for note in path.notes)


def test_a_primitive_cell_is_not_folded(rutile):
    path = kpath.special_path(rutile)
    assert path.folds == 1
    assert path.notes == ()


@pytest.mark.parametrize("name", ["rutile", "quartz", "halite",
                                  "dry_ice"])
def test_every_point_maps_back_to_the_same_cartesian_k(name, request):
    """The two bases are one set of vectors seen from two frames: what
    a rotation leaves alone, every length and every angle between two
    points, is the same in both."""
    path = kpath.special_path(request.getfixturevalue(name))
    cell, primitive = (
        np.array([_cart(path, basis, name) for name in path.points])
        for basis in ("cell", "primitive"))
    assert np.abs(cell).max() > 0.1
    assert cell @ cell.T == pytest.approx(primitive @ primitive.T,
                                          abs=1e-9)


def _hpkot_examples():
    """The structure HPKOT ships for each shape of zone, with and
    without an inversion centre: every lattice it tells apart."""
    import seekpath
    root = Path(seekpath.__file__).parent / "hpkot" / "band_path_data"
    return sorted(root.glob("*/POSCAR_*"))


def _read_poscar(file):
    ase_io = pytest.importorskip("ase.io")
    atoms = ase_io.read(file, format="vasp")
    return Structure.from_arrays(
        Lattice(atoms.cell.array), atoms.get_chemical_symbols(),
        atoms.get_scaled_positions(), space_group="P1")


@pytest.mark.filterwarnings("ignore")
@pytest.mark.parametrize("file", _hpkot_examples(),
                         ids=lambda f: f"{f.parent.name}-{f.stem[7:]}")
def test_the_cell_basis_is_right_in_every_bravais_lattice(file):
    """Seekpath's own way back to the input cell goes through a
    Cartesian rotation; ours is an integer matrix, so one is a check
    of the other.  And every label survives being typed."""
    import seekpath

    from xtal.core import symmetry
    structure = _read_poscar(file)
    # By name: CuO2 and PbSe here have 6 and 9 A of nothing between
    # their sheets, and are layers when nobody says otherwise.
    path = kpath.special_path(structure, "hpkot")
    assert path.bravais == file.parent.name
    expected = seekpath.get_path_orig_cell(
        symmetry._spglib_cell(structure)[0],
        symprec=p1.SPECIAL_POSITION_TOL)["point_coords"]
    ours = {"GAMMA": "G", "G": "G_1"}
    assert len(path.points) == len(expected)
    for name, k in expected.items():
        assert path.points[ours.get(name, name)] == pytest.approx(
            tuple(k), abs=2e-3), name
    assert all(isinstance(v, int) for row in path.to_cell for v in row)
    assert kpath.parse_path(path.text, path.points) == path.runs


def test_hpkots_own_g_is_not_taken_for_gamma():
    """Two of HPKOT's lattices have a point called G besides Gamma,
    and the application writes Gamma as G: named alike, the one read
    second replaced the other and Gamma was off the origin."""
    path = kpath.special_path(Structure.from_arrays(
        Lattice.from_parameters(3, 3, 6, 90, 90, 90), ["Ti"],
        [[0, 0, 0]], space_group="I4/mmm"))
    assert path.bravais == "tI2"
    assert path.points["G"] == (0, 0, 0)
    assert np.linalg.norm(path.points["G_1"]) > 0.1
    assert path.runs[-1] == ("G_1", "M")
    assert kpath.pretty("G") == "Γ"
    assert kpath.pretty("G_1") == "G"


def test_a_label_is_shown_as_the_paper_prints_it():
    assert kpath.pretty("SIGMA_0") == "Σ₀"
    assert kpath.pretty("DELTA_0'") == "Δ₀'"
    assert kpath.pretty("H_2") == "H₂"
    assert kpath.pretty("X") == "X"


@pytest.mark.slow
def test_mfu4l_is_found_fm3m_at_the_written_precision():
    """At seekpath's own 1e-5 it is orthorhombic, because its four
    decimals are coarser than that on a 31 A cell."""
    mfu4l = read_cif(SAMPLES / "MFU4l.cif")
    path = kpath.special_path(mfu4l)
    assert (path.bravais, path.group_found) == ("cF2", "Fm-3m")
    assert kpath.special_path(mfu4l, symprec=1e-5).bravais == "oP1"


def test_a_marker_does_not_lower_the_symmetry(halite):
    """An X is a note on the drawing, and one at a general position
    would make any crystal P1."""
    marked = halite.copy()
    marked.add_site(Site("X", [0.11, 0.23, 0.37]))
    path = kpath.special_path(marked)
    assert (path.bravais, path.group_found) == ("cF2", "Fm-3m")


@needs_ase
def test_a_structure_spglib_refuses_falls_back_and_says_so():
    """CFA-1 is drawn with its disorder, atoms on top of each other.
    The cell's own path is still worth having, said to be that."""
    cfa1 = read_cif(SAMPLES / "CFA1.cif")
    path = kpath.special_path(cfa1)
    assert path.fallback
    assert path.text == kpath.band_path(cfa1.lattice).text
    assert path.points == kpath.band_path(cfa1.lattice).points
    assert path.group_found == "" and path.bravais == ""
    assert path.in_basis("primitive") == path.in_basis("cell")
    (note,) = path.notes
    assert "too close" in note and "Prepare for simulation" in note


def test_a_refused_structure_without_ase_still_has_gamma(monkeypatch):
    """The zone needs neither, so there is something to draw."""
    monkeypatch.setattr(kpath, "installed", lambda: False)
    path = kpath.special_path(_unreadable())
    assert path.fallback
    assert path.points == {"G": (0.0, 0.0, 0.0)}
    assert path.runs == () and path.text == ""
    assert "ASE" in path.notes[0]


def test_a_found_group_unlike_the_declared_one_is_a_note(halite):
    """The path is the atoms', so a file that says P1 over a cubic
    crystal has to be told why it got a cubic path."""
    from xtal.core import symmetry
    path = kpath.special_path(symmetry.reduce_to_p1(halite))
    assert (path.group_found, path.group_declared) == ("Fm-3m", "P1")
    (note,) = [n for n in path.notes if "P1" in n]
    assert "Fm-3m" in note
    assert not [n for n in kpath.special_path(halite).notes
                if "declare" in n]


def test_without_time_reversal_a_polar_crystal_gets_the_longer_path(
        quartz, halite):
    """With neither an inversion centre nor time reversal, E(-k) is
    not E(k), and half of the bands would never be drawn."""
    usual = kpath.special_path(quartz)
    longer = kpath.special_path(quartz, time_reversal=False)
    assert longer.runs[:len(usual.runs)] == usual.runs
    assert len(longer.runs) == 2 * len(usual.runs)
    assert longer.points["K'"] == pytest.approx(
        tuple(-v for v in longer.points["K"]))
    assert "G'" not in longer.points
    assert kpath.parse_path(longer.text, longer.points) == longer.runs
    # halite has the centre, so there is nothing to add.
    assert kpath.special_path(halite, time_reversal=False).runs \
        == kpath.special_path(halite).runs


@needs_ase
def test_setyawan_curtarolo_is_read_off_the_primitive_cell_too(
        halite, quartz):
    """The other convention is another set of labels, not a way back to
    the simple-cubic path of a centred cell."""
    path = kpath.special_path(halite, "setyawan-curtarolo")
    assert path.text == "GXWKGLUWLK,UX"
    assert path.bravais == "FCC"
    assert path.points["X"] == pytest.approx((0, 1, 0))
    assert path.folds == 4
    longer = kpath.special_path(quartz, "setyawan-curtarolo",
                                time_reversal=False)
    assert "K'" in longer.points


def test_a_convention_that_cannot_run_says_what_is_missing(
        halite, monkeypatch):
    monkeypatch.setattr(kpath, "installed", lambda: False)
    assert not kpath.CONVENTIONS.get(
        "setyawan-curtarolo").availability()
    assert kpath.CONVENTIONS.get("hpkot").availability()
    with pytest.raises(RuntimeError, match="ASE"):
        kpath.special_path(halite, "setyawan-curtarolo")


def test_conventions_default_first_and_each_says_whom_to_cite():
    assert kpath.CONVENTIONS.names()[:2] == ["hpkot",
                                             "setyawan-curtarolo"]
    assert all("10.1016/j.commatsci." in convention.citation
               for convention in kpath.CONVENTIONS)


def test_a_negative_tolerance_is_refused_rather_than_fallen_back_from(
        halite):
    with pytest.raises(ValueError, match="symprec"):
        kpath.special_path(halite, symprec=-1)


def test_retyping_a_path_keeps_what_was_found_about_the_crystal(halite):
    """``with_text`` made a bare BandPath, which has no bases to write
    its points in."""
    path = kpath.special_path(halite).with_text("GL")
    assert isinstance(path, kpath.KPath)
    assert path.runs == (("G", "L"),)
    assert path.folds == 4


def test_the_reciprocal_lattice_times_the_real_one_is_two_pi(quartz):
    lattice = quartz.lattice
    found = kpath.ReciprocalLattice.of(lattice, two_pi=True)
    assert found.vectors @ lattice.matrix.T == pytest.approx(
        2 * np.pi * np.eye(3), abs=1e-12)
    assert found.angles == pytest.approx((90, 90, 60))
    plain = kpath.ReciprocalLattice.of(lattice, two_pi=False)
    assert plain.vectors @ lattice.matrix.T == pytest.approx(
        np.eye(3), abs=1e-12)
    assert plain.lengths[2] == pytest.approx(1 / 5.4052)
    assert plain.volume == pytest.approx(1 / lattice.volume)


def test_the_zones_volume_is_the_one_the_drawn_zone_has(quartz):
    """A wave vector carries its 2 pi whichever way the vectors beside
    it are written."""
    from scipy.spatial import ConvexHull
    hull = ConvexHull(kpath.brillouin_zone(quartz.lattice).vertices)
    for two_pi in (True, False):
        found = kpath.ReciprocalLattice.of(quartz.lattice, two_pi)
        assert found.zone_volume == pytest.approx(hull.volume)


def test_the_vertex_table_is_the_path_klines_would_sample(halite):
    """One row a vertex, in the order visited; a jump starts again at
    the distance the last run stopped at, with nothing sampled across
    it."""
    path = kpath.special_path(halite)
    rows = kpath.vertex_table(path, "cell", density=20)
    assert [row.label for row in rows] == [
        "G", "X", "U", "K", "G", "L", "W", "X"]
    assert [row.run for row in rows] == [0, 0, 0, 1, 1, 1, 1, 1]
    assert rows[1].k == pytest.approx((0, 1, 0))
    gx = 2 * np.pi / 5.6402
    assert rows[1].cartesian == pytest.approx((0, gx, 0))
    assert rows[1].distance == pytest.approx(gx)
    assert rows[0].samples == round(gx * 20)
    assert rows[2].samples == 0 == rows[-1].samples
    assert rows[3].distance == rows[2].distance
    lines = kpath.klines(path, halite.lattice, density=20)
    assert sum(row.samples for row in rows) + 2 == lines.n_points


def test_the_vertex_table_changes_basis_and_not_length(halite):
    """The coordinates are another cell's; how far apart the points
    are is the crystal's."""
    path = kpath.special_path(halite)
    cell, primitive = (kpath.vertex_table(path, basis)
                       for basis in ("cell", "primitive"))
    assert primitive[1].k == pytest.approx((0.5, 0, 0.5))
    assert [row.distance for row in primitive] == pytest.approx(
        [row.distance for row in cell])
    with pytest.raises(ValueError, match="basis"):
        kpath.vertex_table(path, "conventional")


def test_a_path_with_no_runs_has_no_vertices(monkeypatch):
    monkeypatch.setattr(kpath, "installed", lambda: False)
    assert kpath.vertex_table(kpath.special_path(_unreadable()),
                              "cell") == ()


def test_a_cell_between_two_zone_shapes_is_a_note():
    """An I-centred tetragonal cell with c = a: HPKOT picks one of two
    paths there, and an edit to the last decimal picks the other."""
    path = kpath.special_path(Structure.from_arrays(
        Lattice.cubic(5.0), ["Ti", "O"],
        [[0, 0, 0], [0.5, 0.5, 0.2]], space_group="I4/mmm"))
    assert path.bravais.startswith("tI")
    assert any("a almost equal to c" in note for note in path.notes)
