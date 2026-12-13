"""The path of a layer, which stays in its plane, and what a layer
is."""

import itertools
from pathlib import Path

import numpy as np
import pytest

from xtal import Lattice, Site, Structure
from xtal.analysis import kpath
from xtal.core import slab
from xtal.io import read_cif

SAMPLES = Path(__file__).resolve().parents[1] / "resources" / "samples"


def _graphene(c=15.0):
    return Structure.from_arrays(
        Lattice.from_parameters(2.46, 2.46, c, 90, 90, 120), ["C", "C"],
        [[1 / 3, 2 / 3, 0.5], [2 / 3, 1 / 3, 0.5]], space_group="P1")


def _sheet(a, b, gamma, atoms=((0, 0),), c=15.0):
    return Structure.from_arrays(
        Lattice.from_parameters(a, b, c, 90, 90, gamma),
        ["Na"] * len(atoms), [[x, y, 0.5] for x, y in atoms],
        space_group="P1")


#: One sheet of each plane lattice, as its own primitive cell or, the
#: centred one, as the rectangle it is usually drawn in.
SHEETS = {
    "mp": _sheet(3.0, 4.0, 105),
    "op": _sheet(3.0, 4.0, 90),
    "oc": _sheet(3.0, 7.0, 90, ((0, 0), (0.5, 0.5))),
    "tp": _sheet(3.0, 3.0, 90),
    "hp": _graphene(),
}
PATHS = {"mp": "BGA,Y_2G", "op": "GXSYG", "oc": "GYC_0,SIGMA_0GS",
         "tp": "GXMG", "hp": "GMKG"}


def _in_cell(structure, rows):
    """The same atoms in the cell whose edges are ``rows`` of the old
    one's, which hold a whole number of it."""
    rows = np.array(rows)
    n = abs(round(np.linalg.det(rows)))
    reach = range(-int(np.abs(rows).sum()) - 1,
                  int(np.abs(rows).sum()) + 2)
    shifts = np.array(list(itertools.product(reach, repeat=3)))
    elements, places = [], []
    for site in structure.sites:
        frac = (np.array(site.frac) + shifts) @ np.linalg.inv(rows)
        frac = np.mod(np.round(frac, 9), 1.0)
        frac = np.unique(np.round(frac, 7) % 1.0, axis=0)
        assert len(frac) == n
        elements += [site.element] * n
        places += frac.tolist()
    return Structure.from_arrays(
        Lattice(rows @ np.asarray(structure.lattice.matrix)), elements,
        places, space_group="P1")


def _cart(path):
    b = kpath.reciprocal(path.cell)
    return {name: np.array(k) @ b for name, k in path.points.items()}


def _normal(path):
    way = np.array(path.sheet.plane) @ np.linalg.inv(
        np.asarray(path.cell.matrix)).T
    return way / np.linalg.norm(way)


def _lengths(path):
    """What a point's letter has to mean in any cell."""
    return {name: float(np.linalg.norm(k))
            for name, k in _cart(path).items()}


# ----------------------------------------------------------------------
#  What is a layer
# ----------------------------------------------------------------------

def test_graphene_is_given_the_path_round_its_own_hexagon():
    """The three-dimensional one spends half its points along kz,
    where a sheet with vacuum over it has nothing to show."""
    path = kpath.special_path(read_cif(SAMPLES / "simple/graphene.cif"))
    assert path.convention == "layer"
    assert path.text == "GMKG"
    assert path.bravais == "hp"
    assert path.sheet.plane == (0, 0, 1)
    assert path.sheet.gap == pytest.approx(20.0)
    assert path.sheet.vacuum
    assert path.points["M"] == pytest.approx((0.5, 0, 0))
    assert path.points["K"] == pytest.approx((1 / 3, 1 / 3, 0))
    assert path.folds == 1 and path.notes == ()
    assert not path.fallback


def test_the_path_of_a_crystal_in_space_is_still_one_choice_away():
    path = kpath.special_path(_graphene(), "hpkot")
    assert path.text == "GMKGALHA,LM,HK"
    assert not path.flat
    assert path.sheet.vacuum


@pytest.mark.parametrize("name", ["rutile", "quartz", "halite",
                                  "dry_ice"])
def test_a_crystal_gets_the_path_it_always_had(name, request):
    structure = request.getfixturevalue(name)
    usual = kpath.special_path(structure)
    named = kpath.special_path(structure, "hpkot")
    assert usual.sheet is None and not usual.flat
    assert (usual.points, usual.runs, usual.to_cell, usual.notes,
            usual.convention) == (named.points, named.runs,
                                  named.to_cell, named.notes, "hpkot")


@pytest.mark.parametrize("file", [
    "MOF-5.cif", "HKUST1.cif", "MIL53.cif", "ZIF-8.cif",
    "simple/CsCl.cif", "simple/NaCl.cif", "cod/SIFSIX-1-Cu.cif"])
def test_a_framework_or_a_salt_is_no_layer(file):
    """CsCl has 2.9 A of nothing between its planes, but between the
    planes of six families; SIFSIX-1-Cu's bonds, as they are perceived,
    run in two directions, and the crystal fills space."""
    structure = read_cif(SAMPLES / file)
    assert kpath.find_sheet(structure) is None
    with pytest.raises(ValueError, match="not a layer"):
        kpath.special_path(structure, "layer")


@pytest.mark.parametrize("file", ["NiHITP.cif", "simple/graphite.cif"])
def test_a_stack_is_offered_its_sheets_path_and_keeps_its_own(file):
    """NiHITP's bands run along c too, so the path in the plane is
    there to be chosen and is not what it opens with."""
    structure = read_cif(SAMPLES / file)
    usual = kpath.special_path(structure)
    assert usual.convention == "hpkot"
    assert usual.text == kpath.special_path(structure, "hpkot").text
    assert usual.sheet.plane == (0, 0, 1) and not usual.sheet.vacuum
    assert 3 < usual.sheet.gap < 3.5
    assert usual.notes == kpath.special_path(structure, "hpkot").notes
    flat = kpath.special_path(structure, "layer")
    assert (flat.text, flat.bravais) == ("GMKG", "hp")
    assert any("stacked" in note for note in flat.notes)


def test_a_chain_or_a_molecule_in_a_box_is_no_layer():
    """Vacuum on more than one side leaves no plane for a path."""
    chain = _sheet(1.3, 15.0, 90)
    molecule = _sheet(20.0, 20.0, 90, ((0, 0), (0.07, 0)), c=20.0)
    assert kpath.find_sheet(chain) is None
    assert kpath.find_sheet(molecule) is None
    assert kpath.special_path(chain).convention == "hpkot"


def test_a_marker_in_the_vacuum_does_not_fill_it():
    marked = _graphene()
    for height in (0.1, 0.25, 0.75, 0.9):
        marked.add_site(Site("X", [0.3, 0.1, height]))
    path = kpath.special_path(marked)
    assert (path.text, path.bravais) == ("GMKG", "hp")


def test_a_slab_of_a_crystal_gets_its_surfaces_path(halite):
    """Four atoms of NaCl's cube are two primitive squares of its
    (100) face, and the surface cell Slab makes is one of them."""
    made = slab.make_slab(halite, (1, 0, 0), 2, 15.0).structure
    path = kpath.special_path(made)
    assert (path.text, path.bravais, path.folds) == ("GXMG", "tp", 2)
    # The square's own edge is the cube's over root two.
    a = 5.6402 / np.sqrt(2)
    assert _lengths(path)["X"] == pytest.approx(np.pi / a)
    assert any("folded 2 times" in note for note in path.cautions)
    assert all(abs(k[2]) < 1e-9 for k in path.points.values())


# ----------------------------------------------------------------------
#  The five lattices
# ----------------------------------------------------------------------

@pytest.mark.parametrize("kind", SHEETS)
def test_each_plane_lattice_has_its_path(kind):
    path = kpath.special_path(SHEETS[kind])
    assert (path.bravais, path.text) == (kind, PATHS[kind])
    assert kpath.parse_path(path.text, path.points) == path.runs
    assert path.folds == (2 if kind == "oc" else 1)
    assert np.linalg.det(path.to_cell) > 0
    assert all(k[2] == 0 for k in path.points.values())


@pytest.mark.parametrize("kind", SHEETS)
def test_the_table_is_hpkots_path_less_what_leaves_the_plane(kind):
    """seekpath over the same sheet, its third dimension and all: the
    table is right when every letter of it is seekpath's vector, and
    when no line of its in the plane is missing."""
    ours = kpath.special_path(SHEETS[kind])
    theirs = kpath.special_path(SHEETS[kind], "hpkot")
    flat = {name: k for name, k in theirs.points.items()
            if abs(k[2]) < 1e-9}
    assert set(ours.points) <= set(flat)
    here, there = _cart(ours), _cart(theirs)
    names = list(ours.points)
    a, b = (np.array([one[n] for n in names]) for one in (here, there))
    assert a @ a.T == pytest.approx(b @ b.T, abs=1e-6)

    def lines(path):
        return {frozenset(pair) for run in path.runs
                for pair in itertools.pairwise(run)
                if set(pair) <= set(flat)}
    assert lines(ours) == lines(theirs)


@pytest.mark.parametrize("kind, corners, middles", [
    ("mp", ("H", "H_2", "H_4"), ("Y_2", "A", "B")),
    ("op", ("S",), ("X", "Y")),
    ("oc", ("SIGMA_0", "C_0"), ("Y", "S")),
    ("tp", ("M",), ("X",)),
    ("hp", ("K",), ("M",))])
def test_the_points_are_where_the_flat_zone_has_corners_and_edges(
        kind, corners, middles):
    """A corner is as far from Gamma as from two other points of the
    reciprocal lattice, the middle of an edge as from one."""
    path = kpath.special_path(SHEETS[kind])
    zone = path.zone("primitive")
    assert len(zone.faces) == 1
    assert len(zone.vertices) == (4 if kind in ("op", "tp") else 6)
    spots = _cart(path)
    for name in corners:
        away = np.linalg.norm(zone.vertices - spots[name], axis=1)
        assert away.min() < 1e-6, name
    edges = np.array([zone.vertices[list(e)].mean(axis=0)
                      for e in zone.edges])
    for name in middles:
        away = np.linalg.norm(edges - spots[name], axis=1)
        assert away.min() < 1e-6, name


def test_a_name_does_not_depend_on_which_edge_was_written_first():
    """X is across the shorter edge, whichever the file calls a."""
    swapped = _sheet(4.0, 3.0, 90)
    assert _lengths(kpath.special_path(swapped)) == pytest.approx(
        _lengths(kpath.special_path(SHEETS["op"])))
    assert kpath.special_path(swapped).points["X"] == pytest.approx(
        (0, 0.5, 0))


def test_the_atoms_and_not_the_shape_say_which_lattice_it_is():
    """A square cell of a sheet with no four-fold axis is a rectangle
    to its electrons."""
    sheet = Structure.from_arrays(
        Lattice.from_parameters(4, 4, 15, 90, 90, 90), ["Na", "Cl"],
        [[0, 0, .5], [.5, 0, .5]], space_group="P1")
    assert kpath.special_path(sheet).bravais == "op"


# ----------------------------------------------------------------------
#  Any cell
# ----------------------------------------------------------------------

CELLS = {
    "vacuum along a": [[0, 0, 1], [1, 0, 0], [0, 1, 0]],
    "vacuum along b": [[0, 1, 0], [0, 0, 1], [1, 0, 0]],
    "along no edge": [[1, 0, 1], [0, 1, 0], [0, 0, 1]],
    "along none of them": [[1, 0, 1], [0, 1, 1], [0, 0, 1]],
    "acute": [[1, 0, 0], [1, 1, 0], [0, 0, 1]],
    "c over two cells": [[1, 0, 0], [0, 1, 0], [2, 1, 1]],
}


@pytest.mark.parametrize("kind", SHEETS)
@pytest.mark.parametrize("rows", CELLS.values(), ids=CELLS)
def test_one_sheet_has_one_path_in_any_cell(kind, rows):
    """The vacuum need not be along c, nor along an edge at all: every
    letter is the same wave vector, in the plane, in all of them."""
    path = kpath.special_path(_in_cell(SHEETS[kind], rows))
    usual = kpath.special_path(SHEETS[kind])
    assert (path.bravais, path.text) == (kind, PATHS[kind])
    assert path.sheet.gap == pytest.approx(usual.sheet.gap)
    assert path.folds == usual.folds
    assert _lengths(path) == pytest.approx(_lengths(usual))
    for k in _cart(path).values():
        assert abs(k @ _normal(path)) < 1e-9


def test_a_leaning_cell_does_not_make_graphene_triclinic():
    """What c does over a sheet in vacuum is nothing to the sheet, and
    spglib, which is given the crystal, finds only a centre in this
    one."""
    matrix = np.asarray(_graphene().lattice.matrix).copy()
    matrix[2] += [0.31, 0.17, 0]
    leaning = Structure.from_arrays(
        Lattice(matrix), ["C", "C"],
        [[1 / 3, 2 / 3, 0.5], [2 / 3, 1 / 3, 0.5]], space_group="P1")
    path = kpath.special_path(leaning)
    assert (path.bravais, path.text) == ("hp", "GMKG")
    assert _lengths(path) == pytest.approx(
        _lengths(kpath.special_path(_graphene())))
    for k in _cart(path).values():
        assert abs(k @ _normal(path)) < 1e-9
    assert abs(path.points["M"][2]) > 0.01
    assert any("leans" in note for note in path.notes)


@pytest.mark.parametrize("rows, folds", [
    ([[2, 0, 0], [0, 2, 0], [0, 0, 1]], 4),
    ([[1, 0, 0], [1, 2, 0], [0, 0, 1]], 2),
    ([[1, 0, 0], [0, 1, 0], [0, 0, 2]], 2)],
    ids=["2x2", "rectangle", "two sheets apart"])
def test_a_cell_of_several_sheets_cells_says_it_folds(rows, folds):
    path = kpath.special_path(_in_cell(_graphene(), rows))
    assert (path.bravais, path.text, path.folds) == ("hp", "GMKG", folds)
    assert (f"This cell holds {folds} primitive cells, so bands "
            f"calculated in it are folded {folds} times.") in path.cautions
    primitive = path.in_basis("primitive")
    assert primitive["M"] == pytest.approx((0.5, 0, 0))
    assert primitive["K"] == pytest.approx((1 / 3, 1 / 3, 0))
    assert path.primitive.parameters == pytest.approx(
        (2.46, 2.46, 15, 90, 90, 120))
    assert _lengths(path) == pytest.approx(
        _lengths(kpath.special_path(_graphene())))


def test_the_two_bases_are_one_vector_in_a_layer_too():
    path = kpath.special_path(_in_cell(
        SHEETS["oc"], [[1, 0, 1], [0, 2, 1], [0, 0, 1]]))
    assert path.folds == 4
    cell = np.array(list(_cart(path).values()))
    primitive = np.array(list(path.in_basis("primitive").values())
                         ) @ kpath.reciprocal(path.primitive)
    assert cell @ cell.T == pytest.approx(primitive @ primitive.T,
                                          abs=1e-9)


def test_a_stack_that_leans_says_whose_points_they_are():
    """ABC graphite's sheets stand a third of a cell over one another:
    M of a sheet is not a special point of the crystal."""
    a, d = 2.46, 3.35
    abc = Structure.from_arrays(
        Lattice.from_parameters(a, a, 3 * d, 90, 90, 120), ["C"] * 6,
        [[x / 3, 2 * x / 3, z / 3] for z in range(3)
         for x in (z, z + 1)], space_group="P1")
    path = kpath.special_path(abc, "layer")
    assert (path.text, path.bravais, path.folds) == ("GMKG", "hp", 3)
    assert any("one sheet" in note for note in path.notes)
    # c stands straight, so this cell's own fractions are plain.
    assert path.points["M"][2] == pytest.approx(0, abs=1e-9)
    assert abs(path.in_basis("primitive")["M"][2]) > 0.1
    # A stack straight up has nothing to be said about that.
    straight = kpath.special_path(
        read_cif(SAMPLES / "NiHITP.cif"), "layer")
    assert not any("one sheet" in note for note in straight.notes)


def test_without_time_reversal_a_sheet_with_no_twofold_axis_has_both():
    """Boron nitride's K and -K are two valleys; graphene has the
    axis that takes one to the other."""
    bn = Structure.from_arrays(
        Lattice.from_parameters(2.5, 2.5, 15, 90, 90, 120), ["B", "N"],
        [[1 / 3, 2 / 3, 0.5], [2 / 3, 1 / 3, 0.5]], space_group="P1")
    assert kpath.special_path(bn).text == "GMKG"
    both = kpath.special_path(bn, time_reversal=False)
    assert both.text == "GMKG,GM'K'G"
    assert both.points["K'"] == pytest.approx((-1 / 3, -1 / 3, 0))
    assert kpath.special_path(_graphene(),
                              time_reversal=False).text == "GMKG"


def test_unreadable_atoms_leave_the_path_of_the_planes_shape():
    """Two atoms on one place, as a disordered file has: spglib
    refuses it, and the sheet is still flat and hexagonal."""
    broken = _graphene()
    broken.add_site(Site("N", [1 / 3, 2 / 3, 0.5001]))
    path = kpath.special_path(broken)
    assert path.fallback and path.flat
    assert (path.text, path.bravais) == ("GMKG", "hp")
    assert path.points == path.in_basis("primitive")
    (note,) = path.notes
    assert "No symmetry could be read" in note
    assert path.whose == "layer" and "Hinuma" in path.citation


def test_a_layers_path_is_cited_and_listed_like_the_others():
    assert kpath.CONVENTIONS.names() == ["hpkot", "setyawan-curtarolo",
                                         "layer"]
    assert [name for name, _label in kpath.choices()] == [
        "auto", *kpath.CONVENTIONS.names()]
    path = kpath.special_path(_graphene())
    assert path.whose == "layer"
    assert "Hinuma" in path.citation


# ----------------------------------------------------------------------
#  Its zone
# ----------------------------------------------------------------------

def test_a_layers_zone_is_a_flat_hexagon():
    path = kpath.special_path(_graphene())
    zone = path.zone("primitive")
    assert (len(zone.faces), len(zone.vertices), len(zone.edges)) \
        == (1, 6, 6)
    assert np.abs(zone.vertices @ _normal(path)).max() < 1e-9
    assert path.zone_measure("primitive") == pytest.approx(
        (2 * np.pi) ** 2 / (2.46 ** 2 * np.sqrt(3) / 2))


def test_the_cells_zone_is_the_smaller_one_of_a_supercell():
    path = kpath.special_path(_in_cell(
        _graphene(), [[2, 0, 0], [0, 2, 0], [0, 0, 1]]))
    whole, cells = path.zone("primitive"), path.zone("cell")
    assert np.linalg.norm(cells.vertices, axis=1).max() \
        == pytest.approx(
            np.linalg.norm(whole.vertices, axis=1).max() / 2)
    assert path.zone_measure("primitive") == pytest.approx(
        4 * path.zone_measure("cell"))


def test_a_crystals_zone_is_the_solid_it_was(halite):
    path = kpath.special_path(halite)
    assert len(path.zone("primitive").faces) == 14
    assert len(path.zone("cell").faces) == 6
    assert path.zone_measure("cell") == pytest.approx(
        kpath.ReciprocalLattice.of(halite.lattice).zone_volume)


@pytest.mark.slow
def test_the_search_for_a_gap_is_quick_on_the_largest_cell():
    """Every plane is looked at, and MIL-101 has thousands of them
    over 16 000 atoms: the window reads it again after each edit."""
    import time
    structure = read_cif(SAMPLES / "cod/MIL-101.cif")
    from xtal.core import p1
    p1.expand(structure)
    start = time.perf_counter()
    assert kpath.find_sheet(structure) is None
    assert time.perf_counter() - start < 10
