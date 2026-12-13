"""A ``.pdb`` read as a structure.

What breaks if these regress: a file from PyMOL, VMD or Mercury opens
with bonds nobody wrote, a molecule collapses into a 1 A cell, or a
crystal's bonds are drawn on one copy of its molecule and not the
rest.
"""

from pathlib import Path

import numpy as np
import pytest

from xtal.core import bonding, p1
from xtal.core.atom_groups import META_KEY
from xtal.io import FORMATS
from xtal.io.pdb import read_pdb

SAMPLES = Path(__file__).parent.parent / "resources" / "samples"

CUBE = "CRYST1   10.000   10.000   10.000  90.00  90.00  90.00 P 1"


def atom(serial, name, x, y, z, element="", altloc="", occ="  1.00",
         b="  0.00", residue=1, chain="A"):
    """One HETATM in the standard's columns."""
    return (f"HETATM{serial:>5} {name:4s}{altloc or ' '}UNL {chain}"
            f"{residue:4d}    {x:8.3f}{y:8.3f}{z:8.3f}{occ:6s}{b:6s}"
            f"          {element:>2s}")


CO = [atom(1, " C1 ", 1, 1, 1, "C"), atom(2, " O1 ", 2.2, 1, 1, "O")]


@pytest.fixture
def opened(tmp_path):
    def read(*lines, name="made.pdb"):
        path = tmp_path / name
        path.write_text("\n".join(lines) + "\n")
        return FORMATS.read(path)
    return read


def _pairs(structure):
    cell = p1.expand(structure)
    return sorted(tuple(sorted((cell.labels[b.i], cell.labels[b.j])))
                  for b in bonding.graph(structure).bonds)


def _warnings(structure):
    return " ".join(structure.meta.get("warnings", []))


# --------------------------------------------------------------- bonds

def test_the_bonds_are_the_conect_records_and_no_others(opened):
    """Three atoms in a row at bonding distance, one pair written: the
    other is not found by distance, which Recalculate Bonds is for."""
    structure = opened(CUBE, *CO, atom(3, " C2 ", 3.4, 1, 1, "C"),
                       "CONECT    1    2", "END")

    assert _pairs(structure) == [("C1_1", "O1_1")]
    assert bonding.graph(structure).bonds[0].distance == \
        pytest.approx(1.2)


def test_a_file_with_no_conect_opens_with_no_bonds(opened):
    """And says where bonds come from, since a cell of loose atoms
    looks like a failed read."""
    structure = opened(CUBE, *CO)

    assert bonding.graph(structure).bonds == []
    assert "Recalculate Bonds" in _warnings(structure)


def test_a_bond_written_from_both_ends_or_twice_is_one_bond(opened):
    """Every writer lists a bond under both atoms, and some repeat a
    partner to mean a double bond."""
    structure = opened(CUBE, *CO, "CONECT    1    2    2",
                       "CONECT    2    1    1")

    assert len(bonding.graph(structure).bonds) == 1


def test_a_bond_is_carried_to_every_copy_of_its_molecule(opened):
    """CONECT joins two atoms of the asymmetric unit.  Four operations,
    four molecules, and a bond in only the first would look like
    solvent."""
    structure = opened(
        "CRYST1   10.000   11.000   12.000  90.00  90.00  90.00 "
        "P 21 21 21    4", *CO, "CONECT    1    2")
    bonds = bonding.graph(structure).bonds

    assert p1.expand(structure).n_atoms == 8
    assert len(bonds) == 4
    assert {round(b.distance, 3) for b in bonds} == {1.2}
    assert sorted(i for b in bonds for i in (b.i, b.j)) == \
        list(range(8))


def test_a_bond_to_an_atom_on_a_symmetry_element_reaches_every_side(
        opened):
    """A metal on the inversion centre with one ligand written is bonded
    to both."""
    structure = opened(
        "CRYST1   10.000   11.000   12.000  90.00  95.00  90.00 P -1",
        atom(1, "ZN  ", 0, 0, 0, "ZN"), atom(2, " O1 ", 2, 0, 0, "O"),
        "CONECT    1    2")
    cell = p1.expand(structure)
    graph = bonding.graph(structure)

    assert cell.n_atoms == 3
    assert graph.coordination()[cell.elements.index("Zn")] == 2


def test_a_bond_between_wrapped_atoms_goes_through_the_face(opened):
    """A program that folds every atom into the cell writes the two
    ends of a bond on opposite sides: 1.2 A apart, not 8.8."""
    structure = opened(CUBE, atom(1, " C1 ", 0.5, 1, 1, "C"),
                       atom(2, " O1 ", 9.3, 1, 1, "O"),
                       "CONECT    1    2")
    (bond,) = bonding.graph(structure).bonds

    assert bond.distance == pytest.approx(1.2)
    assert any(bond.image)


def test_a_bond_to_a_marker_is_kept_out_of_the_perceived_graph(opened):
    """A building block's connection point: the bond is a stated one,
    as a person would have drawn it."""
    structure = opened(CUBE, *CO, atom(3, " X1 ", 0.2, 1, 1, "X"),
                       "CONECT    1    2    3")

    assert len(structure.perceived.bonds) == 1
    assert len(structure.bonds) == 1
    assert len(bonding.graph(structure).bonds) == 2


def test_serials_over_the_columns_are_read(opened):
    """Past 99999 atoms a serial is written in base 36."""
    structure = opened(CUBE, atom("A0000", " C1 ", 1, 1, 1, "C"),
                       atom("A0001", " O1 ", 2.2, 1, 1, "O"),
                       "CONECTA0000A0001")

    assert _pairs(structure) == [("C1_1", "O1_1")]


def test_serials_that_name_two_atoms_join_nothing_and_say_so(opened):
    """VMD writes ``*****`` when it runs out.  Bonding whichever atom
    came last would draw a star from one corner of the cell."""
    structure = opened(CUBE, atom("*****", " C1 ", 1, 1, 1, "C"),
                       atom("*****", " O1 ", 2.2, 1, 1, "O"),
                       atom(7, " C2 ", 5, 5, 5, "C"),
                       "CONECT    7*****")

    assert bonding.graph(structure).bonds == []
    assert "share a serial number" in _warnings(structure)


def test_a_conect_to_an_atom_that_is_not_there_is_counted(opened):
    """A selection saved out of a larger file keeps the records of the
    atoms it left behind."""
    structure = opened(CUBE, *CO, "CONECT    1    2    9")

    assert _pairs(structure) == [("C1_1", "O1_1")]
    assert "1 CONECT bond left out" in _warnings(structure)


# ---------------------------------------------------------------- cell

def test_a_molecule_with_no_cell_is_put_in_a_box(opened):
    structure = opened(*CO, "CONECT    1    2")
    a, b, c = structure.lattice.parameters[:3]

    assert (a, b, c) == pytest.approx((11.2, 10.0, 10.0))
    assert np.all((np.array([s.frac for s in structure.sites]) > 0)
                  & (np.array([s.frac for s in structure.sites]) < 1))
    assert len(bonding.graph(structure).bonds) == 1
    assert "no cell" in _warnings(structure)


@pytest.mark.parametrize("edge", ["1.000", "0.000"])
def test_a_placeholder_cell_is_no_cell(opened, edge):
    """Programs write a 1 A cube, or zeros, where CRYST1 is wanted and
    there is none; read as a cell, the molecule is one heap."""
    structure = opened(
        f"CRYST1{edge:>9}{edge:>9}{edge:>9}  90.00  90.00  90.00 P 1",
        *CO)

    assert structure.lattice.parameters[0] == pytest.approx(11.2)
    assert "no cell" in _warnings(structure)


def test_the_space_group_is_crystallographys_own(opened):
    """The PDB calls the hexagonal setting of R3 ``H 3``."""
    structure = opened(
        "CRYST1   20.000   20.000   30.000  90.00  90.00 120.00 H 3",
        *CO)

    assert structure.space_group.number == 146
    assert len(structure.space_group.operations) == 9


def test_a_space_group_nobody_can_name_is_p1_and_said(opened):
    structure = opened(
        "CRYST1   10.000   10.000   10.000  90.00  90.00  90.00 Q 9 9",
        *CO)

    assert structure.space_group.number == 1
    assert "Q 9 9" in _warnings(structure)


# --------------------------------------------------------------- atoms

def test_alternate_locations_keep_their_occupancy_and_make_groups(
        opened):
    structure = opened(
        CUBE, atom(1, " CA ", 1, 1, 1, "C", "A", "  0.60", " 20.00"),
        atom(2, " CA ", 1.5, 1, 1, "C", "B", "  0.40", " 20.00"),
        atom(3, " N  ", 3, 1, 1, "N"))

    assert [s.occupancy for s in structure.sites] == \
        pytest.approx([0.6, 0.4, 1.0])
    assert structure.sites[0].u_iso == pytest.approx(
        20.0 / (8 * np.pi ** 2))
    assert structure.meta[META_KEY] == [
        ("Altloc A", None, [0]), ("Altloc B", None, [1])]


def test_a_blank_occupancy_is_a_whole_atom(opened):
    structure = opened(CUBE, atom(1, " C1 ", 1, 1, 1, "C", occ="",
                                  b=""))

    assert structure.sites[0].occupancy == 1.0
    assert structure.sites[0].u_iso is None


def test_an_element_is_read_off_the_name_when_its_column_is_blank(
        opened):
    """``CA`` in column 13 is calcium and in column 14 an alpha
    carbon."""
    structure = opened(CUBE, atom(1, " CA ", 1, 1, 1),
                       atom(2, "CA  ", 5, 1, 1))

    assert [s.element for s in structure.sites] == ["C", "Ca"]


def test_names_that_tell_no_atoms_apart_are_numbered(opened):
    """Our own export calls every carbon ``C``.  Taken as labels they
    were ``C_1``, ``C_1_2``, ``C_1_3``."""
    structure = opened(CUBE, atom(1, " C  ", 1, 1, 1, "C"),
                       atom(2, " C  ", 3, 1, 1, "C"),
                       atom(3, " O1 ", 5, 1, 1, "O"))

    assert [s.label for s in structure.sites] == ["C1", "C2", "O1_1"]


def test_only_the_first_model_is_read_and_the_rest_are_counted(opened):
    structure = opened(CUBE, "MODEL        1", *CO, "ENDMDL",
                       "MODEL        2", *CO, "ENDMDL")

    assert structure.n_sites == 2
    assert "first of 2 models" in _warnings(structure)


# ------------------------------------------------------------ refusals

@pytest.mark.parametrize("text", ["", "hello\nworld\n", CUBE + "\n"])
def test_a_file_with_no_atoms_is_refused(tmp_path, text):
    """gemmi reads any text as a PDB of nothing."""
    path = tmp_path / "notes.pdb"
    path.write_text(text)

    with pytest.raises(ValueError, match="notes.pdb.*no atoms"):
        read_pdb(path)


def test_a_line_cut_short_is_refused_naming_the_file(tmp_path):
    path = tmp_path / "cut.pdb"
    path.write_text(CO[0] + "\n" + CO[1][:50] + "\n")

    with pytest.raises(ValueError, match="cut.pdb.*line 2"):
        read_pdb(path)


# ---------------------------------------------------------- round trip

@pytest.mark.parametrize("name", ["MOF-5", "quartz-trigonal"])
def test_our_own_export_comes_back(tmp_path, name, quartz):
    """The cell, every atom and every bond the file holds; what is
    missing is only what a PDB cannot say, the bonds through faces."""
    before = FORMATS.read(SAMPLES / "MOF-5.cif") if name == "MOF-5" \
        else quartz
    FORMATS.write(before, tmp_path / "out.pdb")
    after = FORMATS.read(tmp_path / "out.pdb")
    was, now = p1.expand(before), p1.expand(after)

    assert after.lattice.parameters == pytest.approx(
        before.lattice.parameters, abs=0.006)
    assert sorted(now.elements) == sorted(was.elements)
    inside = [b for b in bonding.graph(before).bonds if not any(b.image)]
    read = bonding.graph(after).bonds
    assert len(read) == len(inside) < len(bonding.graph(before).bonds)
    assert sorted(b.distance for b in read) == pytest.approx(
        sorted(b.distance for b in inside), abs=0.005)


def test_a_pdb_is_a_structure_in_the_workspace(tmp_path):
    from xtal.workspace import classify

    assert FORMATS.get("pdb").can_read
    assert classify(tmp_path / "ligand.pdb") == "structure"
