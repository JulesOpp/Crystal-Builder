"""The view as CDXML: what ChemDraw is handed when it is asked for the
picture on screen as chemistry.

Built headless, through :func:`xtal.view.builder.build_scene` and
:func:`xtal.view.projection.projection_from`, exactly as the CLI will
build one.  What is checked is what a chemist opening the file would
notice first: an atom too many or too few, a hydrogen drawn as a
vertex, a bond running off into nothing, the wrong bond length, a
marker or a net edge passed off as chemistry.
"""

import json
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial.distance import pdist

from xtal import Lattice, Structure
from xtal.core import p1
from xtal.core.structure import TOPOLOGY, Bond
from xtal.io import cdxml
from xtal.io.cif_reader import read_cif
from xtal.view.builder import build_scene
from xtal.view.projection import projection_from
from xtal.view.settings import ViewSettings

ROOT = Path(__file__).resolve().parent.parent
MOF5 = ROOT / "resources" / "samples" / "MOF-5.cif"


def view(structure, direction=(0, 0, -1), up=(0, 1, 0), *,
         parallel=True, hidden=None, **settings):
    """``(model, projection, root, summary)`` for one camera."""
    model = build_scene(structure, ViewSettings(**settings),
                        view_direction=direction, hidden=hidden)
    lo, hi = model.bounds()
    projection = projection_from(direction, up, parallel, (800, 800),
                                 (lo[0], hi[0], lo[1], hi[1],
                                  lo[2], hi[2]))
    text = cdxml.cdxml_string(model, projection, structure)
    summary = cdxml.summarise(model, projection, structure,
                              hidden=hidden)
    return model, projection, ET.fromstring(_body(text)), summary


def _body(text):
    # ElementTree will not take the DOCTYPE's external DTD on faith.
    return text.split("?>", 1)[1].split(">", 1)[1]


def nodes(root):
    return root.findall(".//n")


def bonds(root):
    return root.findall(".//b")


def label(node):
    s = node.find("t/s")
    return None if s is None else s.text


def a_box(elements, cart, a=14.0):
    lattice = Lattice.cubic(a)
    frac = np.asarray(cart, float) / a + 0.5
    return Structure.from_arrays(lattice, elements, frac,
                                 space_group="P1")


def benzene():
    ring = [(1.39 * np.cos(t), 1.39 * np.sin(t), 0.0)
            for t in np.radians(np.arange(0, 360, 60))]
    hydrogens = [(2.47 * x / 1.39, 2.47 * y / 1.39, 0.0)
                 for x, y, _z in ring]
    return a_box(["C"] * 6 + ["H"] * 6, ring + hydrogens)


def methylamine():
    return a_box(
        ["C", "N", "H", "H", "H", "H", "H"],
        [(0, 0, 0), (1.47, 0, 0),
         (-0.36, 1.03, 0), (-0.36, -0.51, 0.89), (-0.36, -0.51, -0.89),
         (1.81, -0.47, 0.82), (1.81, -0.47, -0.82)])


def dry_ice():
    return Structure.from_arrays(
        Lattice.cubic(5.624), ["C", "O"],
        [[0.0, 0.0, 0.0], [0.118, 0.118, 0.118]], space_group="Pa-3")


def a_framework_with_a_net(a=8.0):
    """Zn nodes joined by O-C-O linkers, a net from node to node, and
    a marker at the middle of the cell."""
    elements, frac = ["Zn"], [[0.0, 0.0, 0.0]]
    for axis in range(3):
        for t in (0.25, 0.5, 0.75):
            point = [0.0, 0.0, 0.0]
            point[axis] = t
            elements.append("C" if t == 0.5 else "O")
            frac.append(point)
    elements.append("X")
    frac.append([0.5, 0.5, 0.5])
    structure = Structure.from_arrays(Lattice.cubic(a), elements, frac,
                                      space_group="P1")
    for image in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
        structure.bonds.append(Bond(0, 0, image, kind=TOPOLOGY))
    structure.touch()
    return structure


@pytest.fixture(scope="module")
def mof5():
    return read_cif(MOF5)


def _bond_ends(root):
    """(xyz of B, xyz of E) for every bond, as arrays."""
    where = {n.get("id"): np.array(n.get("xyz").split(), float)
             for n in nodes(root)}
    b = bonds(root)
    return (np.array([where[x.get("B")] for x in b]),
            np.array([where[x.get("E")] for x in b]))


# ----------------------------------------------------------------------

def test_a_cdxml_view_parses_and_has_one_node_per_drawn_heavy_atom(
        mof5):
    """MOF-5 down c.  An atom missing is chemistry lost; one too many
    is a vertex ChemDraw counts into the formula."""
    model, _projection, root, summary = view(mof5)
    elements = p1.expand(mof5).elements
    assert root.tag == "CDXML"
    assert root.find("colortable") is not None
    page = root.find("page")
    assert page is not None
    heavy = sum(elements[k] != "H" for k in model.atom_index)
    assert len(nodes(root)) == heavy == summary.atoms
    assert summary.folded_hydrogens == model.n_atoms - heavy > 0
    assert len(bonds(root)) == summary.bonds > 0
    # Every bond joins two nodes of its own fragment.
    for fragment in page.findall("fragment"):
        ids = {n.get("id") for n in fragment.findall("n")}
        for b in fragment.findall("b"):
            assert b.get("B") in ids and b.get("E") in ids
    # Carbon unlabelled, everything else named.
    for n in nodes(root):
        if n.get("Element") is None:
            assert label(n) is None
        else:
            assert label(n) in ("O", "Zn")
    # The cell, behind the molecules.
    children = [c.tag for c in page]
    assert children.count("graphic") == 12
    assert children.index("fragment") > max(
        k for k, tag in enumerate(children) if tag == "graphic")


@pytest.mark.parametrize("style", ["ball_stick", "skeletal"])
def test_hydrogens_on_carbon_are_folded_and_counted_not_drawn(style):
    """A hydrogen on a carbon or a nitrogen is in the label (or left to
    ChemDraw on a carbon), never a vertex of its own -- whichever style
    was on screen, because the export is chemistry and not ink."""
    _model, _projection, root, summary = view(
        methylamine(), (1, 0.3, -1), (0, 0, 1), style=style)
    assert [n.get("Element") for n in nodes(root)] == [None, "7"]
    carbon, nitrogen = nodes(root)
    assert label(carbon) is None
    assert label(nitrogen) == "NH2"
    assert nitrogen.get("NumHydrogens") == "2"
    assert len(bonds(root)) == 1
    assert summary.folded_hydrogens == 5
    assert summary.dropped_bonds == 0


def test_a_hydride_on_a_metal_stays_an_atom():
    """A label cannot say Zn-H, so the hydrogen is drawn and bonded."""
    _model, _projection, root, summary = view(
        a_box(["Zn", "H"], [(0, 0, 0), (1.5, 0, 0)]))
    assert sorted(n.get("Element") for n in nodes(root)) == ["1", "30"]
    hydrogen = next(n for n in nodes(root) if n.get("Element") == "1")
    assert label(hydrogen) == "H"
    assert len(bonds(root)) == 1
    assert summary.folded_hydrogens == 0


def test_a_hidden_atom_is_not_in_the_view_export():
    """The export is the view: an atom Show Only Selected hid is not in
    it, and the summary says how many were hidden."""
    hidden = np.zeros(12, bool)
    hidden[0] = True
    model, _projection, root, summary = view(benzene(), hidden=hidden)
    assert len(nodes(root)) == 5
    assert len(bonds(root)) == 4
    assert summary.hidden == 1
    assert "hidden" in summary.text


def test_a_marker_and_a_net_edge_are_never_written():
    model, _projection, root, summary = view(a_framework_with_a_net())
    assert model.n_topology_edges > 0
    assert all(n.get("Element") != "0" for n in nodes(root))
    assert all(label(n) != "X" for n in nodes(root))
    assert summary.markers == 1
    assert "net edges" in summary.left_out
    # The cell is the only line drawn.
    assert len(root.findall(".//graphic")) == model.n_cell_lines


def test_a_bond_leaving_the_view_is_dropped_and_counted():
    """Half a bond is not a bond, and a node at the end of nothing
    would be read as a radical; what left is counted instead."""
    model, _projection, root, summary = view(dry_ice(), boundary="half")
    whole = len(bonds(root))
    assert summary.dropped_bonds > 0
    assert model.n_bond_halves == 2 * whole + summary.dropped_bonds
    assert "leaving the view" in summary.text
    _model, _projection, root, complete = view(dry_ice(),
                                               boundary="bonded")
    assert complete.dropped_bonds == 0
    assert len(bonds(root)) == 2 * len(nodes(root)) // 3


def test_the_median_bond_is_fourteen_point_four_points(mof5):
    """ChemDraw's ACS document style draws a 14.4 pt bond; a view at
    another scale reads as a different drawing style."""
    _model, _projection, root, _summary = view(mof5)
    b, e = _bond_ends(root)
    assert np.median(np.linalg.norm(e - b, axis=1)) == pytest.approx(
        14.4, abs=1e-3)
    _model, _projection, root, _summary = view(dry_ice(),
                                               boundary="bonded")
    b, e = _bond_ends(root)
    assert np.median(np.linalg.norm(e - b, axis=1)) == pytest.approx(
        14.4, abs=1e-3)


def test_xyz_is_the_atoms_cartesian_position_at_the_page_scale():
    """``xyz`` is the crystal, turned to the camera and scaled, and
    under a parallel camera its x and y are the page's -- which is how
    ChemDraft knows the z is that atom's depth."""
    model, _projection, root, _summary = view(
        dry_ice(), (-1, -0.7, -0.4), (0, 0, 1), boundary="bonded")
    xyz = np.array([n.get("xyz").split() for n in nodes(root)], float)
    p = np.array([n.get("p").split() for n in nodes(root)], float)
    assert np.allclose(xyz[:, :2], p, atol=1e-3)
    scale = 14.4 / np.median(np.linalg.norm(
        model.bond_ends - model.bond_starts, axis=1) * 2)
    assert np.allclose(np.sort(pdist(xyz)),
                       np.sort(pdist(model.positions)) * scale,
                       atol=1e-2)
    # z is towards the viewer: the atom nearest the camera is largest.
    direction = np.array((-1, -0.7, -0.4)) / np.linalg.norm(
        (-1, -0.7, -0.4))
    depth = -(np.asarray(model.positions, float) @ direction)
    assert np.allclose(np.sort(xyz[:, 2] - xyz[:, 2].mean()),
                       np.sort(depth - depth.mean()) * scale, atol=1e-2)


def test_an_aromatic_ring_is_written_kekule_with_three_doubles():
    """ChemDraw reads Order="1.5" as a single bond, though its own
    schema lists it, so benzene arrived as cyclohexane.  The ring is
    written single, double, single round, each carbon in one double."""
    _model, _projection, root, _summary = view(benzene())
    orders = [b.get("Order") for b in bonds(root)]
    assert sorted(orders) == ["1", "1", "1", "2", "2", "2"]
    in_double = [e for b in bonds(root) if b.get("Order") == "2"
                 for e in (b.get("B"), b.get("E"))]
    assert sorted(in_double) == sorted(n.get("id") for n in nodes(root))


def test_every_aromatic_carbon_of_mof5_has_one_double_bond(mof5):
    """The linkers' rings and carboxylates, Kekule: no atom in two
    doubles, every carbon with its bonds drawn in exactly one, and one
    C=O per carboxylate."""
    _model, _projection, root, _summary = view(mof5, boundary="bonded")
    organic = [b for b in bonds(root) if b.get("Order") != "dative"]
    assert all(b.get("Order") in ("1", "2") for b in organic)
    doubles = {}
    degree = {}
    for b in organic:
        for e in (b.get("B"), b.get("E")):
            degree[e] = degree.get(e, 0) + 1
            if b.get("Order") == "2":
                doubles[e] = doubles.get(e, 0) + 1
    assert max(doubles.values()) == 1
    carbons = [n.get("id") for n in nodes(root)
               if n.get("Element") is None and degree.get(n.get("id"),
                                                          0) >= 3]
    assert carbons
    assert all(doubles.get(c) == 1 for c in carbons)


def test_a_view_is_written_through_the_atomic_writer(tmp_path):
    """A failed export must leave the last good file whole."""
    structure = dry_ice()
    model = build_scene(structure, ViewSettings(boundary="bonded"))
    lo, hi = model.bounds()
    projection = projection_from((0, 0, -1), (0, 1, 0), True, (400, 400),
                                 (lo[0], hi[0], lo[1], hi[1],
                                  lo[2], hi[2]))
    path = tmp_path / "dry_ice.cdxml"
    summary = cdxml.write(model, projection, structure, path)
    assert summary.atoms == model.n_atoms == 42
    assert path.read_text() == cdxml.cdxml_string(model, projection,
                                                  structure)
    assert [p.name for p in tmp_path.iterdir()] == ["dry_ice.cdxml"]


# ----------------------------------------------------------------------

#: What ChemDraft says of *every* CDXML it did not write itself:
#: notices, not losses.  ``atom_hydrogen_count_kept`` (1.2.5) is the
#: stated ``NumHydrogens`` held over ChemDraft's own count, which is
#: what stating them is for.
_NOTICES = {"cdxml.external_subset_imported",
            "cdxml.structure_string_not_derived",
            "cdxml.atom_hydrogen_count_kept"}

_READER = """
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
const [checkout, file] = process.argv.slice(2);
const mod = await import(pathToFileURL(
  `${checkout}/packages/cdx-compat/src/index.ts`).href);
const result = mod.openChemDraftPayload(readFileSync(file, "utf8"),
                                        "CDXML");
let atoms = 0, bonds = 0, graphics = 0;
for (const page of result.document?.pages ?? []) {
  for (const object of page.objects ?? []) {
    if (object.type === "molecule") {
      atoms += object.atoms?.length ?? 0;
      bonds += object.bonds?.length ?? 0;
    } else graphics += 1;
  }
}
console.log(JSON.stringify({ atoms, bonds, graphics,
  warnings: result.warnings.map(w => [w.code, w.message]) }));
"""


@pytest.mark.slow
@pytest.mark.parametrize("which", ["dry_ice", "mof5"])
def test_chemdraft_reads_the_cdxml(which, tmp_path, request):
    """ChemDraft's own CDXML reader over the file: every atom and bond
    arrives, the cell comes in as lines, and nothing is reported lost."""
    checkout = os.environ.get("XTAL_CHEMDRAFT_CHECKOUT")
    if not checkout or not Path(checkout, "packages",
                                "cdx-compat").is_dir():
        pytest.skip("XTAL_CHEMDRAFT_CHECKOUT names no ChemDraft checkout")
    node = shutil.which("node")
    if node is None:
        pytest.skip("no node to run ChemDraft's reader")
    structure = (dry_ice() if which == "dry_ice"
                 else request.getfixturevalue("mof5"))
    model = build_scene(structure, ViewSettings(boundary="bonded"),
                        view_direction=(0, 0, -1))
    lo, hi = model.bounds()
    projection = projection_from((0, 0, -1), (0, 1, 0), True, (800, 800),
                                 (lo[0], hi[0], lo[1], hi[1],
                                  lo[2], hi[2]))
    path = tmp_path / f"{which}.cdxml"
    summary = cdxml.write(model, projection, structure, path)
    script = tmp_path / "read.mjs"
    script.write_text(_READER)
    done = subprocess.run(
        [node, "--import", "tsx", str(script), checkout, str(path)],
        cwd=checkout, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    read = json.loads(done.stdout.strip().splitlines()[-1])
    assert read["atoms"] == summary.atoms
    assert read["bonds"] == summary.bonds
    assert read["graphics"] == summary.cell_lines
    lost = [w for w in read["warnings"] if w[0] not in _NOTICES]
    assert lost == []


# -- Styles ----------------------------------------------------------

def _header(text):
    return next(line for line in text.splitlines()
                if line.startswith("<CDXML "))


def _drawn(structure, options=None):
    model = build_scene(structure, ViewSettings(),
                        view_direction=(0, 0, -1))
    lo, hi = model.bounds()
    projection = projection_from((0, 0, -1), (0, 1, 0), True, (800, 800),
                                 (lo[0], hi[0], lo[1], hi[1],
                                  lo[2], hi[2]))
    return cdxml.cdxml_string(model, projection, structure,
                              options=options)


def test_the_default_options_write_todays_file_byte_for_byte(dry_ice):
    """Send to ChemDraft and Export Image write the default; a style
    that crept into it would restyle every file already being sent.
    The header is the one written before there was a choice."""
    plain = _drawn(dry_ice)
    assert plain == _drawn(dry_ice, cdxml.DrawOptions(cdxml.ACS))
    header = _header(plain)
    assert 'BondLength="14.4" LabelFont="3" LabelSize="10" ' \
        'LabelFace="96">' in header
    for name in ("LineWidth", "BoldWidth", "HashSpacing",
                 "MarginWidth", "BondSpacing"):
        assert name not in header
    assert 'size="10"' in plain


def test_the_skeletal_style_sets_smaller_labels_with_the_same_margin_to_letter_ratio(  # noqa: E501
        dry_ice):
    """The app's Skeletal labels are a cap of 0.35 bond: 7 pt at
    ChemDraw's bond, against ACS's 10.  The space round them reads
    wider because the letters shrank, not because the margin grew --
    margin over size is ACS's own (ChemDraw's default 1.6 over 10)."""
    style = cdxml.SKELETAL
    assert style.bond_length == cdxml.ACS.bond_length
    assert style.label_size == 7.0
    assert abs(style.margin_width / style.label_size - 1.6 / 10) < 0.01
    text = _drawn(dry_ice, cdxml.DrawOptions(style))
    header = _header(text)
    assert 'LabelSize="7"' in header
    assert 'MarginWidth="1.15"' in header
    assert 'BondSpacing="16"' in header
    assert 'size="7"' in text and 'size="10"' not in text


#: ChemDraw's document-style attributes, as ChemDraft's ``cdx-compat``
#: tag table names them (``cdxTags.ts``, 0x0804-0x081C), transcribed.
_DOCUMENT_ATTRIBUTES = {"BondLength", "BondSpacing", "BoldWidth",
                        "LineWidth", "MarginWidth", "HashSpacing",
                        "LabelFont", "LabelSize", "LabelFace",
                        "CreationProgram", "BoundingBox"}


@pytest.mark.parametrize("name", sorted(cdxml.STYLES))
def test_every_style_writes_attributes_chemdraw_reads(dry_ice, name):
    """An attribute ChemDraw does not know is dropped without a word,
    and the drawing opens in its defaults instead of the style."""
    header = _header(_drawn(dry_ice,
                            cdxml.DrawOptions(cdxml.STYLES[name])))
    written = set(re.findall(r'(\w+)="', header))
    assert written <= _DOCUMENT_ATTRIBUTES


# -- Depth cue and colour --------------------------------------------

_CUE = (0.0, 1.0, 1.0)


def _colours(root):
    """``{index: (r, g, b)}`` in 0-1, as ChemDraw numbers its table."""
    table = root.find("colortable")
    return {k + 2: tuple(float(c.get(x)) for x in "rgb")
            for k, c in enumerate(table.findall("color"))}


def _rgb(element, colours):
    index = element.get("color")
    return (0.0, 0.0, 0.0) if index is None else colours[int(index)]


def _camera_view(structure, direction, options, style="ball_stick",
                 **settings):
    model = build_scene(structure, ViewSettings(style=style, **settings),
                        view_direction=direction)
    lo, hi = model.bounds()
    projection = projection_from(direction, (0, 1, 0), True, (800, 800),
                                 (lo[0], hi[0], lo[1], hi[1],
                                  lo[2], hi[2]))
    text = cdxml.cdxml_string(model, projection, structure,
                              options=options)
    return model, projection, ET.fromstring(_body(text))


def test_the_depth_cue_greys_the_back_of_the_drawing_and_not_the_front(
        dry_ice):
    """Dry ice down c: the bond nearest the viewer is ink and the
    farthest is the cue's full grey.  Reversed, the back of the
    drawing would come forward."""
    _model, _p, root = _camera_view(
        dry_ice, (0, 0, -1), cdxml.DrawOptions(depth_cue=_CUE))
    colours = _colours(root)
    b, e = _bond_ends(root)
    depth = 0.5 * (b[:, 2] + e[:, 2])       # towards the viewer
    grey = np.array([_rgb(x, colours)[0] for x in bonds(root)])
    # The fade starts at the front atom's surface, so the front bond's
    # middle is a step or so in; the back one is all but paper.
    assert grey[np.argmax(depth)] < 0.15
    assert grey[np.argmin(depth)] > 0.8
    assert np.corrcoef(depth, grey)[0, 1] < -0.8
    # Without the cue an ACS drawing is ink throughout.
    _model, _p, plain = _camera_view(dry_ice, (0, 0, -1),
                                     cdxml.DrawOptions())
    assert all(x.get("color") is None for x in bonds(plain))
    assert len(plain.find("colortable")) == 2


@pytest.mark.parametrize("cue", [None, (0.3, 1.0, 0.7)])
def test_the_fade_is_the_windows_own(mof5, cue):
    """Each atom is as grey as :func:`sketch.fade` makes it on screen,
    to the rounding of :data:`cdxml.DEPTH_LEVELS`.  Two arithmetics
    would draw two pictures -- and with the cue off, the Skeletal
    style still greys the back, as the window does."""
    from scipy.spatial import cKDTree

    from xtal.view import sketch
    direction = np.array([0.3, 0.4, -1.0])
    model, _p, root = _camera_view(
        mof5, tuple(direction),
        cdxml.DrawOptions(cdxml.SKELETAL, depth_cue=cue),
        style="skeletal")
    colours = _colours(root)
    # Each node to its drawn atom: ``xyz`` is the atom in the camera's
    # frame, centred on the written atoms and scaled to the page.
    elements = cdxml.structure_elements(mof5)
    drawn = np.array([elements[a] not in ("H", "X")
                      for a in model.atom_index])
    world = np.asarray(model.positions, float)[drawn]
    unit = direction / np.linalg.norm(direction)
    right = np.cross(unit, (0, 1, 0))
    right /= np.linalg.norm(right)
    up = np.cross(right, unit)
    camera = np.column_stack([world @ right, -(world @ up),
                              -(world @ unit)])
    camera -= camera.mean(axis=0)
    xyz = np.array([n.get("xyz").split() for n in nodes(root)], float)
    xyz -= xyz.mean(axis=0)
    assert len(xyz) == len(camera)
    scale = np.linalg.norm(xyz) / np.linalg.norm(camera)
    distance, which = cKDTree(scale * camera).query(xyz)
    assert distance.max() < 1e-2
    expected = sketch.fade(model.positions, model.radii, world,
                           np.zeros(3), unit, cue)[which]
    grey = np.array([_rgb(n, colours)[0] for n in nodes(root)])
    assert np.abs(grey - expected).max() <= (
        0.5 / (cdxml.DEPTH_LEVELS - 1) + 0.005)
    assert grey.max() > 0.3


def _is_ink(rgb):
    return rgb[0] == rgb[1] == rgb[2]


def test_colour_by_element_colours_labels_and_leaves_bonds_ink(mof5):
    """ChemDraw's own convention, and the one asked for: an oxygen's
    and a zinc's letters in their colours, every bond and every carbon
    black or the cue's grey.  A coloured bond would be half the wrong
    colour, since ChemDraw cannot split one."""
    from xtal.core import elements as el
    _model, _p, root = _camera_view(
        mof5, (0.3, 0.4, -1.0),
        cdxml.DrawOptions(color_by_element=True))
    colours = _colours(root)
    assert all(x.get("color") is None for x in bonds(root))
    by_element = {}
    for n in nodes(root):
        symbol = el.symbol_from_z(int(n.get("Element", 6)))
        by_element.setdefault(symbol, set()).add(_rgb(n, colours))
        s = n.find("t/s")
        if s is not None:
            assert s.get("color") == n.get("color")
    assert by_element["C"] == {(0.0, 0.0, 0.0)}
    for symbol in ("O", "Zn"):
        r, g, b = el.color(symbol)
        assert by_element[symbol] == {
            tuple(float(cdxml._num(v / 255)) for v in (r, g, b))}
    # With the cue on, a label is its colour faded by its depth, and
    # a bond still the ink's grey.
    _model, _p, cued = _camera_view(
        mof5, (0.3, 0.4, -1.0),
        cdxml.DrawOptions(depth_cue=_CUE, color_by_element=True))
    colours = _colours(cued)
    assert all(_is_ink(_rgb(x, colours)) for x in bonds(cued))
    oxygens = {_rgb(n, colours) for n in nodes(cued)
               if n.get("Element") == "8"}
    assert len(oxygens) > 2
    assert all(r == 1.0 for r, _g, _b in oxygens)


def test_a_hand_chosen_element_colour_is_the_one_written(mof5):
    """A colour set in the Style panel is ``ViewSettings.color_for``'s
    answer, and the export must write that one and not the palette's
    -- a page that disagrees with the window was not chosen by anyone.
    """
    settings = ViewSettings(element_colors={"O": (0, 128, 0)})
    colors = {e: settings.color_for(e)
              for e in set(cdxml.structure_elements(mof5))}
    _model, _p, root = _camera_view(
        mof5, (0.3, 0.4, -1.0),
        cdxml.DrawOptions(color_by_element=True, element_colors=colors))
    colours = _colours(root)
    oxygens = {_rgb(n, colours) for n in nodes(root)
               if n.get("Element") == "8"}
    assert oxygens == {(0.0, float(cdxml._num(128 / 255)), 0.0)}


def test_the_colour_table_stays_short_on_mfu4l():
    """Hundreds of atoms at every depth: rounded to the cue's levels,
    the table is at most the levels of grey and of each coloured
    element, not a colour per atom -- ChemDraw lists every entry in
    its colour menu."""
    structure = read_cif(ROOT / "resources" / "samples" / "MFU4l.cif")
    _model, _p, root = _camera_view(
        structure, (0.3, 0.4, -1.0),
        cdxml.DrawOptions(cdxml.SKELETAL, depth_cue=_CUE,
                          color_by_element=True))
    colours = _colours(root)
    elements = {e for e in cdxml.structure_elements(structure)
                if e not in ("C", "H")}
    assert len(colours) <= 2 + cdxml.DEPTH_LEVELS * (1 + len(elements))
    greys = [c for c in colours.values() if _is_ink(c)]
    assert len(greys) <= cdxml.DEPTH_LEVELS + 1     # and the white


# -- Wedges, the cell and hydrogens ----------------------------------

def a_tilted_bromide():
    """CCl3Br with its C-Br tilted most of the way out of the page and
    the three C-Cl lying within 20 degrees of it."""
    tet = 1.77
    chlorines = [(tet * 0.943 * np.cos(t), tet * 0.943 * np.sin(t),
                  -tet / 3) for t in np.radians([30, 150, 270])]
    return a_box(["C", "Br", "Cl", "Cl", "Cl"],
                 [(0, 0, 0), (0.5, 0.0, 1.87)] + chlorines)


def _written(structure, options, direction=(0, 0, -1), up=(0, 1, 0),
             style="skeletal", **settings):
    _model, _p, root = _camera_view(structure, direction, options,
                                    style=style, **settings)
    return root


def _displayed(root):
    """``[(Display, element of B, element of E)]`` for every wedge."""
    element = {n.get("id"): n.get("Element") or "6" for n in nodes(root)}
    return [(b.get("Display"), element[b.get("B")], element[b.get("E")])
            for b in bonds(root) if b.get("Display")]


def test_a_bond_tilted_towards_the_viewer_is_a_wedge_from_its_centre_end():
    """The C-Br comes at the viewer: a solid wedge, narrow at the
    carbon, as the window draws it.  Seen from behind it goes away,
    hashed, still from the carbon -- and the C-Cl, tilted less than
    30 degrees, stay lines either way."""
    skeletal = cdxml.DrawOptions(cdxml.SKELETAL)
    front = _displayed(_written(a_tilted_bromide(), skeletal))
    assert front == [("WedgeBegin", "6", "35")]
    back = _displayed(_written(a_tilted_bromide(), skeletal,
                               direction=(0, 0, 1)))
    assert back == [("WedgedHashBegin", "6", "35")]


def test_acs_writes_no_wedges_unless_asked():
    """ACS is the file as it always was, lines only; the option turns
    the Skeletal rule on for it, and off for Skeletal."""
    bromide = a_tilted_bromide()
    assert _displayed(_written(bromide, cdxml.DrawOptions())) == []
    assert _displayed(_written(
        bromide, cdxml.DrawOptions(wedges=True))) == [
            ("WedgeBegin", "6", "35")]
    assert _displayed(_written(
        bromide, cdxml.DrawOptions(cdxml.SKELETAL, wedges=False))) == []


def test_wedges_are_where_the_skeletal_style_draws_them(mof5):
    """MOF-5 from a tilted camera: every bond the window wedges is
    wedged on the page, the same way round and the same kind, and no
    other it draws.  Two rules would draw two pictures.  A bond the
    window draws no ink for -- a short C-O hidden under both labels --
    is still wedged on the page by the same rule, where ChemDraw lays
    its labels out afresh.  A Zn-O is dative, and never a wedge."""
    from scipy.spatial import cKDTree

    from xtal.view import sketch
    direction, up = (0.45, 0.3, -1.0), (0, 1, 0)
    model, _p, root = _camera_view(
        mof5, direction, cdxml.DrawOptions(cdxml.SKELETAL),
        style="skeletal")
    positions = np.asarray(model.positions, float)
    tree = cKDTree(positions)

    drawn = sketch.sketch_model(model, direction, up)
    starts = np.asarray(model.bond_starts, float)
    mids = np.asarray(model.bond_ends, float)
    centre_first = np.asarray(model.bond_from_centre, bool)
    screen, inked = set(), set()
    for halves, kind in ((drawn.wedge_half, "WedgeBegin"),
                         (drawn.hash_half, "WedgedHashBegin"),
                         (drawn.line_half, None)):
        for h in set(np.asarray(halves).tolist()):
            gap, far = tree.query(2 * mids[h] - starts[h])
            if gap > 1e-3:
                continue                    # a stub, off the page
            near = tree.query(starts[h])[1]
            centre, other = ((near, far) if centre_first[h]
                             else (far, near))
            inked.add(frozenset((int(near), int(far))))
            if kind:
                screen.add((kind, int(centre), int(other)))
    assert len({k for k, _c, _o in screen}) == 2

    # Each node back to its atom: xyz is the camera frame, scaled.
    d, right, upward = sketch.camera_axes(direction, up)
    frame = np.column_stack([positions @ right, -(positions @ upward),
                             -(positions @ d)])
    written = nodes(root)
    xyz = np.array([n.get("xyz").split() for n in written], float)
    scale = np.std(xyz[:, 0]) / np.std(frame[:, 0])
    offset = xyz.mean(axis=0) - scale * frame.mean(axis=0)
    gap, atom = cKDTree(scale * frame + offset).query(xyz)
    assert gap.max() < 1e-2
    atom_of = {n.get("id"): int(a) for n, a in zip(written, atom,
                                                    strict=True)}
    page = {(b.get("Display"), atom_of[b.get("B")], atom_of[b.get("E")])
            for b in bonds(root) if b.get("Display")}
    elements = cdxml.structure_elements(mof5)
    zinc = {i for i, a in enumerate(model.atom_index)
            if elements[a] == "Zn"}
    screen = {w for w in screen if not zinc & set(w[1:])}
    assert {w for w in page if frozenset(w[1:]) in inked} == screen
    assert not any(b.get("Display") for b in bonds(root)
                   if b.get("Order") == "dative")


def _formula(root):
    """What ChemDraw counts: each node's element and its hydrogens,
    stated, or for an unlabelled carbon what its valence leaves."""
    from collections import Counter
    order = {"1": 1, "1.5": 1.5, "2": 2, "3": 3}
    valence = Counter()
    for b in bonds(root):
        for end in (b.get("B"), b.get("E")):
            valence[end] += order[b.get("Order")]
    count = Counter()
    for n in nodes(root):
        z = n.get("Element") or "6"
        count[z] += 1
        if n.get("NumHydrogens") is not None:
            count["1"] += int(n.get("NumHydrogens"))
        elif z == "6":
            count["1"] += int(4 - valence[n.get("id")])
    return count


@pytest.mark.parametrize("style", ["ball_stick", "skeletal"])
def test_drawing_the_hydrogens_keeps_the_formula(style):
    """Methylamine with its hydrogens drawn is still CH5N: five H
    nodes, each bonded, and the nitrogen no longer counting its two in
    a label -- or ChemDraw would count them twice."""
    folded = _written(methylamine(), cdxml.DrawOptions(), (1, 0.3, -1),
                      style=style)
    drawn = _written(methylamine(),
                     cdxml.DrawOptions(fold_hydrogens=False),
                     (1, 0.3, -1), style=style)
    assert _formula(folded) == _formula(drawn) == {"6": 1, "7": 1,
                                                   "1": 5}
    hydrogens = [n for n in nodes(drawn) if n.get("Element") == "1"]
    assert len(hydrogens) == 5
    assert all(label(n) == "H" for n in hydrogens)
    assert len(bonds(drawn)) == 6
    nitrogen = next(n for n in nodes(drawn) if n.get("Element") == "7")
    assert label(nitrogen) == "N"
    assert nitrogen.get("NumHydrogens") == "0"
    # Each hydrogen sits a bond's length from its atom on the page.
    lengths = np.linalg.norm(np.subtract(*_bond_ends(drawn)), axis=1)
    assert lengths.min() > 5.0


def test_without_the_cell_no_graphic_is_written(mof5):
    """The cell box is an option: off, no line is written and the page
    is the molecules' own size."""
    model, projection, root = _camera_view(mof5, (0, 0, -1),
                                           cdxml.DrawOptions())
    assert len(root.findall(".//graphic")) == 12
    options = cdxml.DrawOptions(cell=False)
    bare = ET.fromstring(_body(cdxml.cdxml_string(
        model, projection, mof5, options=options)))
    assert bare.findall(".//graphic") == []
    assert len(nodes(bare)) == len(nodes(root))
    assert cdxml.summarise(model, projection, mof5,
                           options=options).cell_lines == 0


# -- What ChemDraft reads back ------------------------------------------

def test_every_atom_states_its_hydrogens_so_a_cut_ring_is_not_filled_up():
    """A carbon with its neighbours outside the view was filled up by
    valence on import: benzene cut by the view came into ChemDraft as
    propene.  Every non-hydrogen node says how many it has."""
    root = _written(methylamine(), cdxml.DrawOptions(), (1, 0.3, -1))
    carbon = next(n for n in nodes(root) if n.get("Element") is None)
    assert carbon.get("NumHydrogens") == "3"
    assert all(n.get("NumHydrogens") is not None for n in nodes(root)
               if n.get("Element") != "1")


def test_a_metal_contact_is_written_dative_from_its_donor(mof5):
    """Zn-O single bonds were a valence warning on every oxygen;
    ChemDraft reads ``dative`` as a coordination bond.  B is the
    oxygen, the donor."""
    _model, _projection, root, summary = view(mof5, boundary="bonded")
    element = {n.get("id"): n.get("Element") for n in nodes(root)}
    dative = [b for b in bonds(root) if b.get("Order") == "dative"]
    assert dative and summary.dative_bonds == len(dative)
    assert {(element[b.get("B")], element[b.get("E")])
            for b in dative} == {("8", "30")}
    assert all("30" not in (element[b.get("B")], element[b.get("E")])
               for b in bonds(root) if b.get("Order") != "dative")


def _charges_by_element(root):
    charge = {}
    for n in nodes(root):
        charge.setdefault(n.get("Element"), set()).add(n.get("Charge"))
    return charge


def test_a_chloride_on_sodium_carries_the_bond_it_is_short(halite):
    """A dative bond uses none of its donor's valence, so a neutral
    chloride is a bond short and ChemDraft flagged every one."""
    _model, _projection, root, _summary = view(
        halite, (1, 0.3, -1), style="ball_stick", boundary="bonded")
    assert _charges_by_element(root)["17"] == {"-1"}
    assert {b.get("Order") for b in bonds(root)} == {"dative"}


def test_a_common_oxidation_state_is_decided_over_the_cell_not_the_view(
        halite):
    """This view holds more Na than Cl, and balancing what it happened
    to show stripped the sodium of its charge and kept the chloride's
    -- HKUST-1 came out -96 that way.  The cell is neutral, so every
    sodium is Na+ in any view."""
    _model, _projection, root, summary = view(
        halite, (1, 0.3, -1), style="ball_stick", boundary="bonded")
    sodium = [n for n in nodes(root) if n.get("Element") == "11"]
    assert 2 * len(sodium) > len(nodes(root))
    assert _charges_by_element(root) == {"11": {"1"}, "17": {"-1"}}
    assert summary.assumed_states == (("Na", 1),)
    assert summary.unbalanced is None


def test_a_cell_the_common_states_do_not_balance_has_no_guessed_charge(
        halite):
    """A ligand's charge kept beside a stripped metal is a charge
    nobody stated.  Halite with its sodium made magnesium, which is
    found only as Mg2+: neither the metal nor the chloride is charged,
    and the summary says what the cell came to.  (A cell of metals
    alone, which this test once made by turning the chlorides into
    sodium, is a metal and has no states to guess.)"""
    for site in halite.sites:
        if site.element == "Na":
            site.element = "Mg"
    _model, _projection, root, summary = view(
        halite, (1, 0.3, -1), style="ball_stick", boundary="bonded")
    assert all(n.get("Charge") is None for n in nodes(root))
    assert summary.unbalanced and summary.unbalanced > 0
    assert "no charges guessed" in summary.text


def test_an_oxidation_state_the_file_states_is_written_unbalanced_or_not(
        halite):
    for site in halite.sites:
        site.charge = 1.0 if site.element == "Na" else -1.0
    _model, _projection, root, summary = view(
        halite, (1, 0.3, -1), style="ball_stick", boundary="bonded")
    assert _charges_by_element(root) == {"11": {"1"}, "17": {"-1"}}
    assert summary.unbalanced is None


def test_mof5_s_oxygens_carry_the_bonds_their_zinc_does_not_count(mof5):
    """The oxo is O2-, a carboxylate's single-bonded oxygen O-, its
    double-bonded one neutral, and the zinc Zn2+: the drawing
    balances, so the common state stays, and ChemDraft flagged only
    the atoms cut at the edge."""
    _model, _projection, root, summary = view(mof5, boundary="bonded")
    assert summary.assumed_states == (("Zn", 2),)
    assert sum(int(n.get("Charge") or 0) for n in nodes(root)) == 0
    by_id = {n.get("id"): n for n in nodes(root)}
    orders = {i: [] for i in by_id}
    for b in bonds(root):
        orders[b.get("B")].append(b.get("Order"))
        orders[b.get("E")].append(b.get("Order"))
    for i, n in by_id.items():
        own = sorted(o for o in orders[i] if o != "dative")
        if n.get("Element") == "30":
            assert n.get("Charge") == "2"
        elif n.get("Element") == "8" and "dative" in orders[i]:
            expected = {(): "-2", ("1",): "-1", ("2",): None}[tuple(own)]
            assert n.get("Charge") == expected
        else:
            assert n.get("Charge") is None


@pytest.mark.parametrize("first, second, donor", [
    ("Zn", "O", 1), ("Cl", "Na", 0), ("Pt", "N", 1), ("Fe", "C", None),
    ("Ni", "H", None), ("C", "O", None)])
def test_only_n_o_s_p_and_halogens_give_a_metal_a_dative_bond(
        first, second, donor):
    """Metal to carbon and metal to hydride are an organometallic's
    own bonds: written dative, a ferrocene's Fe-C lost the carbons a
    bond each."""
    assert cdxml._is_dative(first, second, 1.0) == donor
    assert cdxml._is_dative(first, second, 2.0) is None


def test_oxidation_states_are_superscripts_tied_to_their_atom(halite):
    """A free caption was left behind when its atom moved, and set in
    plain text read as ``NaI``.  Asked for, the numeral is an object
    tag inside its node, in CDXML's superscript face."""
    for site in halite.sites:
        site.charge = 1.0 if site.element == "Na" else -1.0
    options = cdxml.DrawOptions(oxidation_states=True)
    root = _written(halite, options, (1, 0.3, -1),
                    style="ball_stick", boundary="bonded")
    page = root.find("page")
    assert page.findall("t") == []
    for n in nodes(root):
        tag = n.find("objecttag")
        expected = "I" if n.get("Element") == "11" else "-I"
        assert tag.get("Value") == expected
        run = tag.find("t/s")
        assert run.get("face") == "64" and run.text == expected
    plain = _written(halite, cdxml.DrawOptions(), (1, 0.3, -1),
                     style="ball_stick", boundary="bonded")
    assert plain.findall(".//objecttag") == []


def test_the_oxidation_state_choice_is_kept_with_the_rest():
    options = cdxml.DrawOptions(oxidation_states=True)
    data = cdxml.options_to_dict(options)
    assert cdxml.options_from_dict(data).oxidation_states is True
    assert cdxml.options_from_dict({}).oxidation_states is False


@pytest.mark.parametrize("charge, text", [(2, "II"), (-1, "-I"),
                                          (4, "IV"), (9, "9")])
def test_an_oxidation_state_is_written_in_roman_numerals(charge, text):
    assert cdxml._numeral(charge) == text


def test_looking_straight_down_an_axis_is_said(halite):
    """Down c every column of atoms is one dot; true to the view, and
    worth a word, never a change of camera."""
    *_rest, down_c = view(halite, (0, 0, -1))
    *_rest, tilted = view(halite, (0.2, 0.3, -1))
    assert down_c.along == "c" and "straight down c" in down_c.text
    assert tilted.along == ""


def test_a_zif8_drawing_puts_the_imidazolate_s_minus_on_a_nitrogen():
    """Every ring drawn whole has one nitrogen -1 and its C2 in a
    double; ZIF-8's C2 went without, a bond short, for half the
    numberings."""
    structure = read_cif(ROOT / "resources" / "samples" / "ZIF-8.cif")
    _model, _projection, root, summary = view(structure, (1, 0.3, -1),
                                              boundary="bonded")
    charge = {n.get("id"): n.get("Charge") for n in nodes(root)}
    nitrogen = [i for i, n in ((n.get("id"), n) for n in nodes(root))
                if n.get("Element") == "7" and charge[i] is not None]
    assert nitrogen and {charge[i] for i in nitrogen} == {"-1"}
    assert summary.short == 0
    assert summary.unbalanced is None


def test_missing_hydrogens_and_disorder_are_said(mof5):
    """A drawing of a file with no hydrogens, or with every alternative
    of a disorder at once, looked like ChemDraft's mistake."""
    stripped = mof5.copy()
    stripped.sites = [s for s in stripped.sites if s.element != "H"]
    stripped.sites[0].occupancy = 0.5
    stripped.touch()
    *_rest, summary = view(stripped, boundary="bonded")
    assert summary.no_hydrogens and summary.disordered == 1
    assert summary.short > 0
    assert "no hydrogens" in summary.text
    # Not "every alternative at once": a site partly occupied by one
    # atom, a water in a pore, has no alternative to be drawn over.
    assert "1 atom from partly occupied sites" in summary.text
    assert "still a bond short" in summary.text
    *_rest, whole = view(mof5, boundary="bonded")
    assert not whole.no_hydrogens and whole.disordered == 0


def test_carbon_with_nothing_missing_is_not_said_to_lack_hydrogens():
    """Dry ice, diamond and graphite have no hydrogens to leave out,
    and were said to be missing theirs for having carbon and none."""
    *_rest, summary = view(dry_ice(), boundary="bonded")
    assert not summary.no_hydrogens
    assert "no hydrogens" not in summary.text


def test_a_disorder_only_the_folded_hydrogens_carry_is_said(mof5):
    """A disordered methyl's half hydrogens are only ever in its label
    (ZIF-8's ``CH6``), and a count of the atoms drawn said nothing of
    them."""
    halved = mof5.copy()
    for site in halved.sites:
        if site.element == "H":
            site.occupancy = 0.5
    halved.touch()
    *_rest, summary = view(halved, boundary="bonded")
    assert summary.folded_hydrogens and summary.disordered > 0
    assert "from partly occupied sites" in summary.text


def test_a_metal_state_from_the_cell_s_balance_is_said():
    """Rutile with titanium at its common +3 is -2 a cell; +4 is the
    one state it is found in that balances, and the summary says that
    it came from the balance."""
    rutile = read_cif(ROOT / "resources" / "samples" / "simple"
                      / "TiO2.cif")
    _model, _projection, root, summary = view(rutile, (1, 0.3, -1),
                                              style="ball_stick",
                                              boundary="bonded")
    assert summary.from_balance == ("Ti",)
    assert "Ti +4 from charge balance" in summary.text
    assert _charges_by_element(root) == {"22": {"4"}, "8": {"-2"}}


def test_a_bond_written_double_is_never_wedged():
    """Dimethyl sulfone seen down -z with wedges on: an S=O, single on
    the screen and double on the page, was written Order="2" and
    hashed, which ChemDraft reads as a hashed double.  A wedge is a
    single bond both ways."""
    sulfone = a_box(
        ["C", "S", "C", "O", "O", "H", "H", "H", "H", "H", "H"],
        [(1.237, 1.217, -0.055), (0.0, 0.0, -0.433),
         (-1.440, 0.621, 0.400), (0.386, -1.240, 0.211),
         (-0.255, 0.054, -1.859), (0.913, 2.183, -0.446),
         (2.171, 0.914, -0.533), (1.398, 1.262, 1.028),
         (-2.264, -0.073, 0.221), (-1.677, 1.605, -0.004),
         (-1.229, 0.683, 1.469)], a=30.0)
    for direction in ((0, 0, -1), (1, 0, 0), (0.3, 0.2, -1)):
        root = _written(sulfone, cdxml.DrawOptions(wedges=True),
                        direction=direction)
        orders = {b.get("Order") for b in bonds(root)}
        assert "2" in orders
        assert not [b for b in bonds(root)
                    if b.get("Order") == "2" and b.get("Display")]


def test_a_view_that_cuts_the_balancing_charges_says_so():
    """Co-BDP's default view draws four Co2+ and cuts every azolate N
    that balances them: the drawing carries +8 for a cell that is
    neutral, and the summary says why in one clause."""
    co_bdp = read_cif(ROOT / "resources" / "samples" / "prepared"
                      / "Co-BDP.cif")
    *_rest, summary = view(co_bdp)
    assert summary.unbalanced is None and summary.cut_balance == 8
    assert (f"the drawn charges come to +{summary.cut_balance}: the "
            "view cuts off the atoms that balance them") in summary.text


def test_a_metal_carbonyl_is_not_said_to_lack_hydrogens():
    """Cr(CO)6 has no hydrogen to leave out.  Its carbons, drawn C=O
    on a single Cr-C, are a bond short, and that is what is said."""
    rows = [("Cr", (0.0, 0.0, 0.0))]
    for d in np.concatenate((np.eye(3), -np.eye(3))):
        rows += [("C", tuple(d * 1.90)), ("O", tuple(d * 3.04))]
    carbonyl = a_box([e for e, _x in rows], [x for _e, x in rows])
    *_rest, summary = view(carbonyl, (1, 2, 3), style="ball_stick",
                           boundary="bonded")
    assert not summary.no_hydrogens and summary.short == 6
    assert "no hydrogens" not in summary.text
    assert "6 atoms with every bond drawn still a bond short" in (
        summary.text)


def test_a_hidden_hydrogen_is_not_counted_as_drawn():
    """NH4Cl with one hydrogen half there, hidden by Show Only
    Selected and drawn with the hydrogens explicit: it is not on the
    page, and was said to be drawn as though present."""
    tetra = np.array([[1, 1, 1], [-1, -1, 1], [1, -1, -1],
                      [-1, 1, -1]]) / np.sqrt(3)
    salt = a_box(["N", "H", "H", "H", "H", "Cl"],
                 [(0, 0, 0)] + [tuple(1.02 * d) for d in tetra]
                 + [(3.5, 3.5, 3.5)])
    salt.sites[1].occupancy = 0.5
    salt.touch()
    hidden = np.array([False, True, False, False, False, False])
    model = build_scene(salt, ViewSettings(boundary="bonded"),
                        view_direction=(0, 0, -1), hidden=hidden)
    lo, hi = model.bounds()
    projection = projection_from((0, 0, -1), (0, 1, 0), True,
                                 (800, 800), (lo[0], hi[0], lo[1], hi[1],
                                              lo[2], hi[2]))
    summary = cdxml.summarise(
        model, projection, salt, hidden=hidden,
        options=cdxml.DrawOptions(fold_hydrogens=False))
    assert summary.disordered == 0
    assert "from partly occupied sites" not in summary.text
    shown = cdxml.summarise(
        model, projection, salt, options=cdxml.DrawOptions(
            fold_hydrogens=False),
        hidden=np.zeros(6, bool))
    assert shown.disordered == 1


def test_a_folded_hidden_hydrogen_is_said_as_its_label_has_it():
    """The same NH4Cl with the hydrogens folded: the label is NH4, the
    hidden half hydrogen in it, and the summary said it was left out
    and drawn from no partly occupied site."""
    tetra = np.array([[1, 1, 1], [-1, -1, 1], [1, -1, -1],
                      [-1, 1, -1]]) / np.sqrt(3)
    salt = a_box(["N", "H", "H", "H", "H", "Cl"],
                 [(0, 0, 0)] + [tuple(1.02 * d) for d in tetra]
                 + [(3.5, 3.5, 3.5)])
    salt.sites[1].occupancy = 0.5
    salt.touch()
    hidden = np.array([False, True, False, False, False, False])
    *_rest, root, summary = view(salt, (1, 2, 3), hidden=hidden,
                                 boundary="bonded")
    labels = {n.get("Element"): n.get("NumHydrogens")
              for n in nodes(root)}
    assert labels["7"] == "4"
    assert summary.hidden == 0 and summary.disordered == 1
    assert "hidden" not in summary.text


def test_a_drawn_disorder_or_a_lone_ion_is_not_a_view_s_cut():
    """A sodium beside two half chlorides, all drawn, comes to -1
    because both alternatives are drawn, and a zinc stated +2 with
    nothing else in the cell to +2: neither is a view cutting off what
    balances it, which was said of both."""
    salt = a_box(["Na", "Cl", "Cl"], [(0, 0, 0), (2.8, 0, 0),
                                       (-2.8, 0, 0)])
    salt.sites[1].occupancy = salt.sites[2].occupancy = 0.5
    salt.sites[0].charge, salt.sites[1].charge = 1.0, -1.0
    salt.sites[2].charge = -1.0
    salt.touch()
    zinc = a_box(["Zn"], [(0, 0, 0)])
    zinc.sites[0].charge = 2.0
    zinc.touch()
    for structure in (salt, zinc):
        *_rest, summary = view(structure, (1, 2, 3), boundary="bonded")
        assert summary.cut_balance == 0
        assert "cuts off" not in summary.text


def test_a_neutral_pair_hidden_beside_a_drawn_disorder_is_no_cut():
    """The sodium and both half chlorides drawn, and a whole Na+ Cl-
    pair hidden: the drawn charges come to nothing counted by
    occupancy, and the pair left out to nothing, so the view has cut
    nothing that balances them -- the -1 was said to be its cut."""
    salt = a_box(["Na", "Cl", "Cl", "Na", "Cl"],
                 [(0, 0, 0), (2.8, 0, 0), (-2.8, 0, 0), (0, 5, 5),
                  (2.8, 5, 5)])
    salt.sites[1].occupancy = salt.sites[2].occupancy = 0.5
    salt.touch()
    hidden = np.array([False, False, False, True, True])
    *_rest, summary = view(salt, (1, 2, 3), boundary="bonded",
                           hidden=hidden)
    assert summary.cut_balance == 0 and summary.charges == 3
    hidden = np.array([False, False, True, True, True])
    *_rest, summary = view(salt, (1, 2, 3), boundary="bonded",
                           hidden=hidden)
    assert summary.cut_balance == 0.5


def test_a_carbene_is_written_dative_to_its_copper():
    """The NHC-CuCl model through the writer: the carbon's bond to
    copper is written dative, from the carbon, and the copper +1, as
    the cell decided.  The writer's own rule makes a carbon's bond to a
    metal the metal's own: written single, the copper lost its +1 and
    the carbon its lone pair."""
    ring_ = [(1.15 * np.cos(t), 1.15 * np.sin(t), 0.0)
             for t in np.arange(5) * 2 * np.pi / 5]
    elements = ["C", "N", "C", "C", "N"]
    cart = list(ring_)
    for j, r in [(1, 2.16), (4, 2.16), (2, 2.20), (3, 2.20)]:
        elements.append("H")
        cart.append(tuple(np.array(ring_[j]) * r / 1.15))
    elements += ["Cu", "Cl"]
    cart += [(3.00, 0.0, 0.0), (5.13, 0.0, 0.0)]
    nhc = a_box(elements, cart, a=20.0)
    *_rest, root, summary = view(nhc, (1, 2, 3), style="ball_stick",
                                 boundary="bonded")
    by_id = {n.get("id"): n for n in nodes(root)}
    dative = [(by_id[b.get("B")].get("Element", "6"),
               by_id[b.get("E")].get("Element", "6"))
              for b in bonds(root) if b.get("Order") == "dative"]
    assert ("6", "29") in dative
    charges = _charges_by_element(root)
    assert charges["29"] == {"1"} and charges["17"] == {"-1"}
    assert charges[None] == {None} and charges["7"] == {None}
    assert sorted(b.get("Order") for b in bonds(root)
                  if b.get("Order") == "2") == ["2"]


def test_a_metal_state_the_balance_cannot_settle_is_said():
    """A vanadyl's oxygen at 1.95 A could be a hydroxide missing its
    hydrogen; it is a bond short, so no state for the vanadium is
    taken from the balance, and the summary says what held it back."""
    from tests.test_kekule import _vanadyl
    *_rest, summary = view(_vanadyl(1.95), (1, 2, 3), style="ball_stick",
                           boundary="bonded")
    assert summary.withheld == ("short", 1)
    assert summary.from_balance == ()
    assert ("no metal state taken from the balance while 1 atom is a "
            "bond short") in summary.text
