"""The CIF written for ChemDraft: the structure, and its cell drawn out.

ChemDraft draws a crystal from the ``_xtal_cell_*`` section alone and
hands the file back whole, so the section has to be the cell exactly
-- every atom once, every bond once -- and the rest has to reopen here
as the structure it was written from.  See ``xtal/io/exchange.py`` and
``docs/formats/chemdraft-exchange.md``.
"""

import re
from pathlib import Path

import gemmi
import numpy as np
import pytest

from xtal.cli import main
from xtal.core import bonding, p1
from xtal.core.site import Site
from xtal.core.structure import TOPOLOGY, Bond
from xtal.io import FORMATS, read_cif
from xtal.io.cif_reader import read_cif_string
from xtal.io.exchange import (
    ATOM_TAGS,
    BOND_TAGS,
    CHARGE_TAG_V1,
    VERSION_TAG,
    VIEW_TAGS,
    UnknownVersion,
    View,
    exchange_string,
    read_cell_section,
)

SAMPLES = Path(__file__).parent.parent / "resources" / "samples"
SPEC = (Path(__file__).parent.parent / "docs" / "formats"
        / "chemdraft-exchange.md")


def _section(text):
    return read_cell_section(gemmi.cif.read_string(text).sole_block())


def _keys(pairs):
    out = set()
    for i, j, image in pairs:
        image = tuple(int(t) for t in image)
        out.add(min((i, j, image), (j, i, tuple(-t for t in image))))
    return out


@pytest.mark.parametrize("name", ["MOF-5.cif", "MFU4l.cif"])
def test_the_cell_section_has_every_atom_of_the_cell_once(name):
    """MFU-4l's Cl1 is written 0.0006 A off its three-fold axis; a
    reader expanding the orbits itself with a tight tolerance gets it
    three times.  The section is the cell this program expanded."""
    structure = read_cif(SAMPLES / name)
    cell = p1.expand(structure)
    atoms, _ = _section(exchange_string(structure))
    assert len(atoms) == cell.n_atoms
    assert [a.element for a in atoms] == list(cell.elements)
    assert [a.id for a in atoms] == list(range(1, cell.n_atoms + 1))


@pytest.mark.parametrize("name", ["MOF-5.cif", "MFU4l.cif"])
def test_every_bond_of_the_graph_is_in_the_cell_section_once(name):
    """Without the perceived half ChemDraft would draw the metal
    clusters and leave every linker's ring loose."""
    structure = read_cif(SAMPLES / name)
    graph = bonding.graph(structure)
    atoms, bonds = _section(exchange_string(structure))
    assert len(bonds) == len(graph.bonds)
    said = _keys((b.atom_1 - 1, b.atom_2 - 1, b.image) for b in bonds)
    assert said == _keys((b.i, b.j, b.image) for b in graph.bonds)
    # Measured from the section's own coordinates: an image read
    # against the wrong wrap joins the copy of an atom on the far
    # side of the cell, tens of angstroms away.
    frac = np.array([a.frac for a in atoms])
    one = frac[[b.atom_1 - 1 for b in bonds]]
    two = frac[[b.atom_2 - 1 for b in bonds]] + [b.image for b in bonds]
    lengths = np.linalg.norm((two - one) @ structure.lattice.matrix,
                             axis=1)
    assert lengths.max() < 3.0


def test_aromatic_bonds_are_written_one_and_a_half():
    """ChemDraft draws an order the file states; inferred again from
    the drawing, MOF-5's rings came out as Kekule or single."""
    structure = read_cif(SAMPLES / "MOF-5.cif")
    _, bonds = _section(exchange_string(structure))
    assert any(b.order == 1.5 for b in bonds)
    assert {b.kind for b in bonds} <= {"explicit", "perceived"}


def test_a_suppressed_bond_is_absent_from_the_section_and_kept_above(
        dry_ice):
    """The section is what is drawn; the symmetric part is read back,
    and a suppression dropped from it would be drawn again by the next
    Recalculate Bonds."""
    whole = len(bonding.graph(dry_ice).bonds)
    dry_ice.add_bond(Bond(0, 1, kind="suppressed"))
    drawn = len(bonding.graph(dry_ice).bonds)
    assert drawn < whole
    text = exchange_string(dry_ice)
    _, bonds = _section(text)
    assert len(bonds) == drawn
    back = read_cif_string(text, "back")
    assert any(b.kind == "suppressed" for b in back.bonds)
    assert len(bonding.graph(back).bonds) == drawn


def test_a_chemdraft_cif_holds_no_markers_or_net_edges(dry_ice):
    """A marker is not chemistry and a net edge is not a bond, and
    ChemDraft would draw both as if they were."""
    plain = _section(exchange_string(dry_ice))
    marked = dry_ice.copy()
    marked.sites.append(Site("X", (0.5, 0.5, 0.5), label="X1"))
    marker = len(marked.sites) - 1
    marked.add_bond(Bond(0, marker, kind=TOPOLOGY))
    marked.add_bond(Bond(1, marker, kind="explicit"))
    text = exchange_string(marked)
    atoms, bonds = _section(text)
    assert len(atoms) == len(plain[0])
    assert len(bonds) == len(plain[1])
    assert "X1" not in text
    assert TOPOLOGY not in text


def test_a_chemdraft_cif_reopens_with_the_same_graph_and_nothing_perceived(
        monkeypatch):
    """*Send back to Crystal Builder* hands this file back; reopening
    it has to be the structure it was, bonds and all, without asking
    perception for anything."""
    structure = read_cif(SAMPLES / "MOF-5.cif")
    graph = bonding.graph(structure)
    text = exchange_string(structure)

    def refuse(*_args, **_kw):
        raise AssertionError("perceived on open")

    monkeypatch.setattr(bonding, "_search", refuse)
    back = read_cif_string(text, "back")
    assert back.perceived is not None
    assert back.space_group.number == structure.space_group.number
    assert len(back.sites) == len(structure.sites)
    assert len(bonding.graph(back).bonds) == len(graph.bonds)
    assert not back.meta.get("warnings")


def test_a_cell_section_that_disagrees_is_ignored_with_a_warning(
        rutile):
    """The symmetric part is the truth.  A section edited by another
    program is said, never used, and never a reason to refuse."""
    bonding.graph(rutile)
    text = exchange_string(rutile)
    lines = text.splitlines()
    start = lines.index(ATOM_TAGS[-1]) + 1
    del lines[start]                       # one atom fewer
    back = read_cif_string("\n".join(lines), "edited")
    assert len(p1.expand(back).elements) == len(p1.expand(rutile).elements)
    (warning,) = back.meta["warnings"]
    assert "ChemDraft section" in warning and "ignored" in warning


def test_the_view_is_written_when_given(rutile):
    text = exchange_string(rutile, view=View((0, 0, -1), (0, 1, 0)))
    block = gemmi.cif.read_string(text).sole_block()
    assert block.find_value(VIEW_TAGS[0]).strip("'") == (
        "0.000000 0.000000 -1.000000")
    assert block.find_value(VIEW_TAGS[2]) == "parallel"
    assert VIEW_TAGS[0] not in exchange_string(rutile)


def test_every_cif_still_opens_as_cif_with_the_chemdraft_format_registered(
        tmp_path, rutile):
    """Registered after ``cif`` on purpose: the ChemDraft file is a
    CIF and is opened as one; the format is only ever named."""
    assert FORMATS.by_extension(tmp_path / "x.cif").name == "cif"
    fmt = FORMATS.get("chemdraft")
    assert fmt.settles_bonds and not fmt.can_read
    path = FORMATS.write(rutile, tmp_path / "x.cif", fmt="chemdraft")
    assert VERSION_TAG in path.read_text()
    assert len(read_cif(path).sites) == len(rutile.sites)


def test_convert_writes_the_chemdraft_format_when_named(
        rutile_cif, tmp_path):
    out = tmp_path / "out.cif"
    assert main(["convert", rutile_cif, str(out),
                 "--format", "chemdraft"]) == 0
    assert VERSION_TAG in out.read_text()
    plain = tmp_path / "plain.cif"
    assert main(["convert", rutile_cif, str(plain)]) == 0
    assert VERSION_TAG not in plain.read_text()


def test_every_tag_the_writer_emits_is_in_the_spec(rutile):
    """Jeremiah codes against the spec, so a tag it does not name is a
    tag ChemDraft will never read."""
    spec = SPEC.read_text(encoding="utf-8")
    text = exchange_string(rutile, view=View((0, 0, -1), (0, 1, 0)))
    emitted = set(re.findall(r"^(_xtal_(?:cell|view|exchange)\w*)",
                             text, flags=re.M))
    assert emitted == {VERSION_TAG, *ATOM_TAGS, *BOND_TAGS, *VIEW_TAGS}
    missing = sorted(t for t in emitted if f"`{t}`" not in spec)
    assert not missing


def test_a_build_written_with_o_carries_the_graph_it_was_built_with(
        tmp_path):
    """A MOF build's linkers are bonded by the stored graph, which a
    plain CIF does not hold: ``xtal run mof.build -o`` wrote the nine
    joints of MOF-5 and none of its 55 linker bonds."""
    from xtal.modules import MODULES, Action, JobResult, Module

    source = read_cif(SAMPLES / "MOF-5.cif")
    built = source.copy()
    built.bonds = []
    stated = len(bonding.graph(built).bonds)

    def build(job):
        return JobResult(message="built", structure=built)

    module = MODULES.register(Module(
        name="_graph_builder", label="Builder", actions=(
            Action(name="go", label="Go", run=build,
                   needs_structure=False),)))
    try:
        out = tmp_path / "out.cif"
        assert main(["run", "_graph_builder.go", "-o", str(out),
                     "-q"]) == 0
    finally:
        MODULES.unregister(module.name)
    assert "_xtal_perceived_bond_atom_1" in out.read_text()
    back = read_cif(out)
    assert back.perceived is not None
    assert len(bonding.graph(back).bonds) == stated


@pytest.mark.slow
def test_a_real_mof_build_written_with_o_carries_its_linkers_bonds(
        tmp_path):
    from xtal.mof import database_root, installed

    if database_root() is None or not installed():
        pytest.skip("the MOF builder needs ase and the PORMAKE database")
    out = tmp_path / "mof5.cif"
    assert main(["run", "mof.build", "-p", "topology=pcu",
                 "-p", "nodes=N16", "-p", "edges=E14",
                 "-o", str(out), "-q"]) == 0
    back = read_cif(out)
    assert back.perceived is not None
    assert len(bonding.graph(back).bonds) > len(back.bonds)


def test_a_view_is_written_in_the_files_cell_frame_not_the_structures(
        rutile):
    """A structure held rotated -- a transformed cell keeps its matrix
    -- is rebuilt a-along-x by whoever reads ``_cell_*``, so a camera
    looking down the structure's c must arrive looking down the
    file's c, or ChemDraft opens it from the side."""
    from xtal.core.lattice import Lattice
    from xtal.io.exchange import view_of

    turn = np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    turned = Lattice(np.asarray(rutile.lattice.matrix) @ turn)
    a, b, c = np.asarray(turned.matrix)
    view = view_of(turned, -c, b, parallel=False)
    file_c = np.asarray(turned.standard_orientation().matrix)[2]
    assert np.allclose(view.direction, -file_c / np.linalg.norm(file_c))
    assert np.allclose(view.up, (0.0, 1.0, 0.0), atol=1e-9)
    assert view.parallel is False


@pytest.mark.parametrize("direction", [(0.0, 0.0, 0.0),
                                       (np.nan, 0.0, 1.0),
                                       (0.0, np.inf, 0.0)])
def test_a_camera_with_no_finite_direction_is_refused(rutile, direction):
    """A zero, infinite or NaN camera is a ``ValueError`` the export's
    dialog says, not a view of NaNs written into the file."""
    from xtal.io.exchange import view_of

    with pytest.raises(ValueError):
        view_of(rutile.lattice, direction, (0.0, 1.0, 0.0))
    with pytest.raises(ValueError):
        exchange_string(rutile, view=View(direction, (0.0, 1.0, 0.0)))


@pytest.mark.parametrize("direction", [(1e-13, 0.0, 0.0),
                                       (1e200, 0.0, 0.0)])
def test_a_view_built_by_hand_is_written_at_length_one(rutile, direction):
    """A :class:`View` made directly with a tiny direction was written
    "0.000000 0.000000 0.000000", which no reader can look along, and a
    huge one as three hundred digits."""
    text = exchange_string(rutile, view=View(direction, (0.0, 1e-13,
                                                         0.0)))
    block = gemmi.cif.read_string(text).sole_block()
    assert block.find_value(VIEW_TAGS[0]).strip("'") == (
        "1.000000 0.000000 0.000000")
    assert block.find_value(VIEW_TAGS[1]).strip("'") == (
        "0.000000 1.000000 0.000000")


def test_an_up_a_hair_off_the_direction_is_written_square_to_it(rutile):
    """Direction (1, 0, 0) with up (1000, 0.0001, 0) makes a camera,
    and both were written (1, 0, 0): two parallel vectors, which no
    reader can make one from.  The up written is its part square to
    the direction."""
    from xtal.view.projection import projection_from
    text = exchange_string(rutile, view=View((1.0, 0.0, 0.0),
                                             (1000.0, 0.0001, 0.0)))
    block = gemmi.cif.read_string(text).sole_block()
    direction, up = ([float(x) for x in block.find_value(tag).strip(
        "'").split()] for tag in VIEW_TAGS[:2])
    assert up == [0.0, 1.0, 0.0]
    projection_from(direction, up, True, (100, 100),
                    (-1, 1, -1, 1, -1, 1))


def test_an_oxidation_state_and_a_partial_charge_are_columns_apart(
        rutile):
    """Version 1's one charge column had to mean both, and a reader
    could not tell Ti4+ from a computed +1.6."""
    rutile = rutile.copy()
    for site in rutile.sites:
        site.charge = 4.0 if site.element == "Ti" else -0.8125
    atoms, _bonds = _section(exchange_string(rutile))
    titanium = [a for a in atoms if a.element == "Ti"]
    oxygen = [a for a in atoms if a.element == "O"]
    assert {(a.oxidation_state, a.partial_charge) for a in titanium} \
        == {(4, None)}
    assert {(a.oxidation_state, a.partial_charge) for a in oxygen} \
        == {(None, -0.8125)}


def test_a_disordered_site_says_its_occupancy_and_group(rutile):
    """Without them every component of a disordered site looked fully
    occupied, two atoms where the crystal has one at a time."""
    rutile = rutile.copy()
    oxygen = next(s for s in rutile.sites if s.element == "O")
    oxygen.occupancy = 0.5
    oxygen.props["disorder_group"] = "2"
    atoms, _bonds = _section(exchange_string(rutile))
    assert {(a.occupancy, a.disorder_group) for a in atoms
            if a.element == "O"} == {(0.5, "2")}
    assert {(a.occupancy, a.disorder_group) for a in atoms
            if a.element == "Ti"} == {(1.0, "")}


def test_a_section_of_a_version_not_known_is_refused_and_ignored(
        rutile):
    """A reader refuses a version it does not know rather than guess;
    here the file still opens, from its symmetric part, and says so."""
    text = exchange_string(rutile).replace(f"{VERSION_TAG} 2",
                                           f"{VERSION_TAG} 99")
    with pytest.raises(UnknownVersion):
        _section(text)
    back = read_cif_string(text, "later")
    assert len(back.sites) == len(rutile.sites)
    (warning,) = back.meta["warnings"]
    assert "version 99" in warning and "ignored" in warning


def test_a_version_1_section_is_still_read(rutile):
    """Files written before the split are in workspaces: their one
    charge column is read by the same rule the writer splits by."""
    rutile = rutile.copy()
    for site in rutile.sites:
        site.charge = 4.0 if site.element == "Ti" else -2.0
    lines = exchange_string(rutile).splitlines()
    old = []
    for line in lines:
        if line == f"{VERSION_TAG} 2":
            line = f"{VERSION_TAG} 1"
        if line in ATOM_TAGS[6:]:
            if line == ATOM_TAGS[6]:
                old.append(CHARGE_TAG_V1)
            continue
        if re.match(r"\s+\d+ (Ti|O) ", line):
            fields = line.split()
            line = " ".join(fields[:6] + [fields[6]])
        old.append(line)
    atoms, _bonds = _section("\n".join(old))
    assert {(a.element, a.oxidation_state) for a in atoms} \
        == {("Ti", 4), ("O", -2)}


@pytest.mark.parametrize("element, group, frac", [
    ("Cu", "Fm-3m", (0.0, 0.0, 0.0)),
    ("Fe", "Im-3m", (0.0, 0.0, 0.0))])
def test_a_metal_with_no_bonds_writes_a_file_that_reads_back(
        element, group, frac, tmp_path):
    """Copper's file had a ``_xtal_perceived_bond`` loop with no rows,
    which gemmi and this reader refused, and ``xtal convert`` said it
    had written it.  The count alone stands for the empty graph, and
    reading it back perceives nothing afresh."""
    from xtal import Lattice, Structure
    structure = Structure.from_arrays(Lattice.cubic(3.0), [element],
                                      [frac], space_group=group)
    bonding.graph(structure)
    source = tmp_path / f"{element}.cif"
    from xtal.io import write_cif
    write_cif(structure, source)
    out = tmp_path / f"{element}.chemdraft.cif"
    assert main(["convert", str(source), str(out),
                 "--format", "chemdraft"]) == 0
    gemmi.cif.read(str(out))
    back = read_cif(out)
    assert back.perceived is not None
    assert bonding.graph(back).bonds == []


def test_an_empty_document_is_refused_rather_than_written(tmp_path):
    from xtal import Lattice, Structure
    from xtal.io.exchange import write_for_chemdraft
    empty = Structure(Lattice.cubic(5.0), [])
    target = tmp_path / "empty.chemdraft.cif"
    with pytest.raises(ValueError, match="no atoms"):
        write_for_chemdraft(empty, target)
    assert not target.exists()
