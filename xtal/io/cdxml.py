"""
xtal.io.cdxml
=============
The view, written as ChemDraw chemistry.

ChemDraw's page is flat: a CDXML node is placed by a 2D point ``p``,
in points, with y running down the page.  So this writes a *picture
of the current view* -- the scene model projected through the camera
-- but as chemistry rather than as drawing: one ``n`` per atom and one
``b`` per bond, carbons unlabelled, heteroatoms by symbol and the
hydrogens folded into their labels exactly as the Skeletal style
folds them (:func:`xtal.view.sketch.fold`), so ChemDraw can count the
formula, select a molecule and redraw it in its own style.  Each atom
also carries ``xyz``, its position in the camera's frame at the
page's scale, which Chem3D reads as 3D and ChemDraft keeps as depth.

It is a view and not a structure, which is why it is not a
:class:`~xtal.io.registry.Format`: what is written is what is drawn.
A hidden atom is not drawn and is not written; a bond whose far end is
not drawn is left out and counted; markers, net edges, polyhedra, ring
faces, pores, labels and the legend are view state with no CDXML
chemistry to be, and the summary says which were on screen.  Nothing
here perceives: the labels and orders are read off the stored graph.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

import numpy as np

from xtal.core import bonding, kekule
from xtal.core import elements as el
from xtal.io import atomic
from xtal.view import scene as scene_model
from xtal.view import sketch

#: ChemDraw's ACS 1996 bond length, in points.
ACS_BOND_LENGTH = 14.4
#: Round the drawing, in points.
MARGIN = 18.0
#: The label font, as ChemDraw's ACS style sets it.
LABEL_SIZE = 10.0
#: How far a half-bond's start may sit from its atom and still be it.
_SAME_POINT = 1e-3
#: CDXML's ``face`` for a formula: digits are set as subscripts.
_FORMULA_FACE = 96
_FONT_ID = 3
#: How many greys a depth cue is rounded to, so that ChemDraw's colour
#: menu lists a handful of greys and not one per atom.
DEPTH_LEVELS = 16
_INK = (0, 0, 0)
_PAPER = (255, 255, 255)
#: CDXML's ``face`` for a superscript run.
_SUPERSCRIPT_FACE = 64


@dataclass(frozen=True)
class DrawStyle:
    """The proportions a drawing is set in, as ChemDraw's document
    settings.

    Written as attributes of ``<CDXML>``, which is where ChemDraw
    keeps a document's style: the drawing opens in these settings,
    and choosing another style in ChemDraw afterwards still restyles
    it.  A width left ``None`` is not written, and ChemDraw uses its
    own default for it.  ``bond_spacing`` is a percentage of the bond
    length; every other length is in points.
    """

    name: str
    label: str
    bond_length: float
    label_size: float
    margin_width: float | None = None
    line_width: float | None = None
    bond_spacing: float | None = None
    hash_spacing: float | None = None
    bold_width: float | None = None

    def attributes(self) -> list[str]:
        """The width attributes this style sets, in the DTD's names."""
        named = (("LineWidth", self.line_width),
                 ("BoldWidth", self.bold_width),
                 ("HashSpacing", self.hash_spacing),
                 ("MarginWidth", self.margin_width),
                 ("BondSpacing", self.bond_spacing))
        return [f'{name}="{_num(value)}"' for name, value in named
                if value is not None]


def _skeletal() -> DrawStyle:
    """The Skeletal style's proportions on ChemDraw's page.

    :mod:`xtal.view.sketch` sizes everything as a fraction of the
    median bond, so at ChemDraw's bond the same fractions give the
    same picture: a label whose *cap* is ``LABEL_HEIGHT`` of a bond is
    a 7 pt font, against ACS's 10, and the clear space round it is
    ``LABEL_PAD``.  The screen's line weight is in pixels, whatever
    the zoom, so it has no page equivalent and ChemDraw's own is kept.
    """
    bond = ACS_BOND_LENGTH
    return DrawStyle(
        name="skeletal", label="Skeletal", bond_length=bond,
        label_size=round(sketch.LABEL_HEIGHT * bond
                         / sketch.CAP_HEIGHT, 1),
        margin_width=round(sketch.LABEL_PAD * bond, 2),
        line_width=0.6,
        bond_spacing=round(100 * sketch.LINE_SEPARATION),
        hash_spacing=round(sketch.HASH_SPACING * bond, 1),
        bold_width=round(sketch.WEDGE_WIDTH * bond, 1))


#: ChemDraw's ACS Document 1996, which is what every file was written
#: in before there was a choice -- and is still written byte for byte.
ACS = DrawStyle(name="acs", label="ACS Document 1996",
                bond_length=ACS_BOND_LENGTH, label_size=LABEL_SIZE)
#: The Skeletal style, brought to the page (:func:`_skeletal`).
SKELETAL = _skeletal()
STYLES = {style.name: style for style in (ACS, SKELETAL)}


@dataclass(frozen=True)
class DrawOptions:
    """How the view is drawn on ChemDraw's page.  The defaults are the
    file this module has always written."""

    style: DrawStyle = ACS
    #: The depth cue's ``(start, end, strength)``, as the view's
    #: :func:`xtal.view.sketch.model_cue` gives it, or ``None``.  The
    #: Skeletal style greys the back of the drawing with it off as
    #: well, as the window does (:data:`xtal.view.sketch.BACK_GREY`);
    #: ACS fades only when it is set.
    depth_cue: tuple[float, float, float] | None = None
    #: Heteroatom labels in their element's colour, as ChemDraw's own
    #: *Color by element* does; bonds and carbons stay ink.
    color_by_element: bool = False
    #: The colour of each element, ``ViewSettings.color_for``'s, so a
    #: colour chosen by hand is the one written.  An element it does
    #: not name takes the palette's.
    element_colors: Mapping[str, tuple] | None = field(
        default=None, hash=False)
    #: A single bond tilted out of the page as a wedge or a hashed
    #: wedge, by the Skeletal style's own rule
    #: (:func:`xtal.view.sketch.wedge_ends`).  ``None`` is the style's
    #: choice: on in Skeletal, as the window draws it, off in ACS.
    wedges: bool | None = None
    #: The cell's edges, as lines behind the drawing.
    cell: bool = True
    #: Hydrogens written into their neighbour's label, as the Skeletal
    #: style folds them.  Off, each is an atom of its own with its
    #: bond, and the label no longer counts it.
    fold_hydrogens: bool = True
    #: Each metal's oxidation state, and any the file states, as a
    #: superscript numeral tied to its atom (``Zn^II``), beside the
    #: formal charges, which are written either way.
    oxidation_states: bool = False

    @property
    def fades(self) -> bool:
        return self.depth_cue is not None or self.style is SKELETAL

    @property
    def draws_wedges(self) -> bool:
        if self.wedges is None:
            return self.style is SKELETAL
        return bool(self.wedges)

    def color_of(self, element: str) -> tuple[int, int, int]:
        if self.element_colors and element in self.element_colors:
            return tuple(int(v) for v in self.element_colors[element])
        return tuple(int(v) for v in el.color(element))


def options_to_dict(options: DrawOptions) -> dict:
    """``options`` as plain data, to be kept as a last choice.

    The element colours are left out: they are the view's at the
    moment of drawing (``ViewSettings.color_for``), and a colour kept
    from last week's view would be one nobody chose for this one.
    """
    return {"style": options.style.name,
            "depth_cue": (None if options.depth_cue is None
                          else [float(v) for v in options.depth_cue]),
            "color_by_element": bool(options.color_by_element),
            "wedges": (None if options.wedges is None
                       else bool(options.wedges)),
            "cell": bool(options.cell),
            "fold_hydrogens": bool(options.fold_hydrogens),
            "oxidation_states": bool(options.oxidation_states)}


def options_from_dict(data) -> DrawOptions:
    """:func:`options_to_dict`'s data as :class:`DrawOptions`,
    leniently.

    What was kept may come from a later version, or be edited by
    hand: a style or key this one does not know, or a value of the
    wrong kind, is the default for that field and never a refusal --
    an export that will not open over a preference is worse than one
    in the default style.
    """
    if not isinstance(data, Mapping):
        return DrawOptions()
    chosen = {}
    name = data.get("style")
    style = STYLES.get(name) if isinstance(name, str) else None
    if style is not None:
        chosen["style"] = style
    cue = data.get("depth_cue")
    try:
        if cue is not None:
            start, end, strength = (float(v) for v in cue)
            chosen["depth_cue"] = (start, end, strength)
    except (TypeError, ValueError):
        pass
    for key in ("color_by_element", "cell", "fold_hydrogens",
                "oxidation_states"):
        if isinstance(data.get(key), bool):
            chosen[key] = data[key]
    if isinstance(data.get("wedges"), bool):
        chosen["wedges"] = data["wedges"]
    return DrawOptions(**chosen)


@dataclass(frozen=True)
class Summary:
    """What a CDXML view holds, and what it left out."""

    atoms: int = 0
    bonds: int = 0
    fragments: int = 0
    cell_lines: int = 0
    #: Hydrogens written into a label (or left implicit on a carbon)
    #: rather than drawn.
    folded_hydrogens: int = 0
    #: Bonds whose far end is not drawn: they leave the view.
    dropped_bonds: int = 0
    #: Drawn markers (``X``) left out, and their bonds with them.
    markers: int = 0
    #: Atoms Show Only Selected hid, when the caller said how many,
    #: less the hydrogens a drawn label still holds.
    hidden: int = 0
    #: Written atoms whose site's charge is a computed (fractional)
    #: one, which is not written.
    partial_charges: int = 0
    #: Atoms written with a formal ``Charge``: a coordinated metal or
    #: free ion, and a donor short of the bonds it makes neutral.
    charges: int = 0
    #: Atoms written with an oxidation state numeral.
    oxidation_states: int = 0
    #: ``(element, state)`` for each element whose coordinated metals
    #: were given a state the file did not state: its common one, or
    #: the one the cell's balance asks (:attr:`from_balance`).
    assumed_states: tuple = field(default_factory=tuple)
    #: The elements of :attr:`assumed_states` whose state is the one
    #: the cell's balance asks, their common one not balancing.
    from_balance: tuple = field(default_factory=tuple)
    #: The cell's charge with every metal at its common oxidation state
    #: and the ligands' charges, when that was not zero and so none of
    #: those were written; ``None`` when they were, or none were needed.
    unbalanced: int | float | None = None
    #: Atoms drawn from partly occupied sites, the hydrogens folded
    #: into a label among them: each drawn as though it were there.
    disordered: int = 0
    #: The structure has no hydrogen at all and its carbons are a bond
    #: short: the file left them out.
    no_hydrogens: bool = False
    #: Atoms with every bond drawn that are still a bond short.
    short: int = 0
    #: What the drawn formal charges come to, counted by occupancy,
    #: when the atoms the view cuts off carry the opposite (Co-BDP's
    #: Co2+ with every azolate N cut); else 0.
    cut_balance: int | float = 0
    #: Why a metal's state was not taken from the cell's balance, and
    #: how many atoms say so (:attr:`xtal.core.kekule.Cell.withheld`).
    withheld: tuple = field(default_factory=tuple)
    #: Metals given no state because a bond of their own is drawn
    #: double or more (:attr:`xtal.core.kekule.Cell.unstated`).
    unstated: tuple = field(default_factory=tuple)
    #: Atoms whose bonds take in part of a partly occupied site, so
    #: that their charge, and so every guessed one, is unknown
    #: (:attr:`xtal.core.kekule.Cell.unresolved`).
    unresolved: int = 0
    #: Single bonds from a donor (N, O, S, P, a halogen) to a metal,
    #: written dative.
    dative_bonds: int = 0
    #: The lattice direction the view looks straight down (``c``,
    #: ``[110]``), where atoms behind one another overlap on the page;
    #: ``""`` otherwise.
    along: str = ""
    #: The kinds of view state on screen that CDXML has no chemistry
    #: for, in the words the status bar uses.
    left_out: tuple = field(default_factory=tuple)

    @property
    def text(self) -> str:
        said = [f"{self.atoms} atoms, {self.bonds} bonds"
                + (f" in {self.fragments} fragments"
                   if self.fragments > 1 else "")]
        if self.dropped_bonds:
            said.append(f"{self.dropped_bonds} bonds leaving the view "
                        "left out")
        if self.markers:
            said.append(f"{self.markers} markers left out")
        if self.hidden:
            said.append(f"{self.hidden} hidden atoms left out")
        if self.partial_charges:
            said.append(f"{self.partial_charges} computed charges not "
                        "written (CDXML holds formal charges)")
        common = [(e, q) for e, q in self.assumed_states
                  if e not in self.from_balance]
        if common:
            said.append("metals given their common oxidation state, "
                        "the file stating none: " + ", ".join(
                            f"{e} {_signed(q)}" for e, q in common))
        for e, q in self.assumed_states:
            if e in self.from_balance:
                said.append(f"{e} {_signed(q)} from charge balance, "
                            "its common state not balancing the cell")
        if self.unbalanced is not None:
            said.append("no charges guessed: with common oxidation "
                        "states and its ligands' charges the cell "
                        f"comes out at {_signed(self.unbalanced)}")
        if self.unresolved:
            said.append("no charges guessed: the bonds of "
                        f"{self.unresolved} atom"
                        f"{'s' if self.unresolved != 1 else ''} take in "
                        "part of a partly occupied site, so the charge "
                        "is not known")
        if self.withheld:
            why, many = self.withheld
            one = many == 1
            said.append("no metal state taken from the balance " + {
                "short": f"while {many} atom{' is' if one else 's are'}"
                         " a bond short",
                "hydroxide": f"beside {many} hydroxide{'' if one else 's'}"
                             " on one metal, which a water missing a "
                             "hydrogen looks like",
                "partial": f"while {many} charged atom"
                           f"{' is' if one else 's are'} on partly "
                           "occupied sites"}[why])
        if self.unstated:
            said.append("no oxidation state guessed for "
                        + ", ".join(self.unstated) + ": a bond of its "
                        "own is drawn double or more")
        if self.cut_balance:
            said.append(f"the drawn charges come to "
                        f"{_signed(self.cut_balance)}: the view cuts "
                        "off the atoms that balance them")
        if self.disordered:
            said.append(f"{self.disordered} atom"
                        f"{'s' if self.disordered != 1 else ''} from "
                        "partly occupied sites drawn as though "
                        "present")
        if self.no_hydrogens:
            said.append("the file has no hydrogens, so the atoms that "
                        "carry them are drawn a bond short")
        if self.short:
            said.append(f"{self.short} atom"
                        f"{'s' if self.short != 1 else ''} with every "
                        "bond drawn still a bond short")
        if self.along:
            said.append(f"looking straight down {self.along}, so atoms "
                        "behind one another overlap on the page; turn "
                        "the view a little to see them apart")
        if self.left_out:
            said.append("not written: " + ", ".join(self.left_out))
        return "; ".join(said) + "."

    def __str__(self) -> str:
        return self.text


def write(model, projection, structure, path, *,
          bond_length: float | None = None, bond_rules=None,
          hidden=None, options: DrawOptions | None = None) -> Summary:
    """Write the view as CDXML to ``path``; returns what it held.

    ``model`` is the :class:`~xtal.view.scene.SceneModel` on screen,
    ``projection`` the :class:`~xtal.view.projection.Projection` it is
    seen through, and ``structure`` the crystal it was built from, for
    the chemistry: the stored graph, its bond orders and the sites'
    charges.  ``bond_rules`` must be the rules the scene was built
    with, or the bonds will not be found.  ``hidden`` is only counted.
    ``options`` chooses the style; ``bond_length``, given, overrides
    the style's bond and nothing else.
    """
    text, summary = _document(model, projection, structure,
                              bond_length=bond_length,
                              bond_rules=bond_rules, hidden=hidden,
                              options=options)
    atomic.write_text(path, text, encoding="utf-8")
    return summary


def cdxml_string(model, projection, structure, *,
                 bond_length: float | None = None, bond_rules=None,
                 hidden=None, options: DrawOptions | None = None) -> str:
    """The CDXML :func:`write` would write, as text."""
    return _document(model, projection, structure,
                     bond_length=bond_length, bond_rules=bond_rules,
                     hidden=hidden, options=options)[0]


def summarise(model, projection, structure, *,
              bond_length: float | None = None, bond_rules=None,
              hidden=None, options: DrawOptions | None = None
              ) -> Summary:
    """What :func:`write` would hold and leave out, without writing."""
    return _document(model, projection, structure,
                     bond_length=bond_length, bond_rules=bond_rules,
                     hidden=hidden, options=options)[1]


# ----------------------------------------------------------------------
#  WHAT IS WRITTEN
# ----------------------------------------------------------------------

@dataclass
class _View:
    """The chemistry of the view, before it is placed on a page."""

    atoms: np.ndarray           # drawn-atom indices written, in order
    bonds: list                 # (node a, node b, order) over ``atoms``
    dropped: int
    markers: int
    folded: int
    #: Per bond, its index in the graph's bonds.
    graph_bonds: list = field(default_factory=list)


def _document(model, projection, structure, *, bond_length,
              bond_rules, hidden, options) -> tuple[str, Summary]:
    options = options or DrawOptions()
    style = options.style
    if bond_length is None:
        bond_length = style.bond_length
    elements = structure_elements(structure)
    graph = bonding.graph(structure, bond_rules)
    ends = (np.array([(b.i, b.j) for b in graph.bonds], int)
            if graph.bonds else np.zeros((0, 2), int))
    folding = sketch.fold(elements, ends)
    orders = (bonding.orders(structure, bond_rules)
              if graph.bonds else np.zeros(0))
    view = _chemistry(model, graph, elements, folding, orders)
    on_p1 = np.asarray(model.atom_index, int)[view.atoms]
    # The orders the screen drew, before Kekule turns an aromatic bond
    # single: a wedge is decided on these, as the window decides it.
    drawn_orders = [order for _a, _b, order in view.bonds]
    # Which bonds are double, and every formal charge, are the cell's
    # and decided once over it: a view cuts rings and ligands, and
    # each copy of a bond is written as the cell has it.
    cell = cell_chemistry(structure, bond_rules)
    view.bonds = [(a, b, float(cell.orders[g]) if g >= 0 else order)
                  for (a, b, order), g in zip(view.bonds,
                                              view.graph_bonds,
                                              strict=True)]

    positions = np.asarray(model.positions, float).reshape(-1, 3)
    world = positions[view.atoms]
    first = np.array([a for a, _b, _o in view.bonds], int)
    second = np.array([b for _a, b, _o in view.bonds], int)
    angstrom = sketch.bond_scale(world[first],
                                 0.5 * (world[first] + world[second]))
    scale = bond_length / angstrom           # points per Angstrom

    # What each atom is called on the page: the window's folding, or
    # with the hydrogens drawn, none -- and the hydrogens then join
    # the drawing after the scale is set, so an X-H does not shorten
    # the median bond the page is measured by.
    shown = folding
    if not options.fold_hydrogens:
        shown = sketch.fold(elements, ends, fold_hydrogens=False)
        world, on_p1, extra = _hydrogens_drawn(
            structure, graph, folding, world, on_p1, hidden)
        view.bonds = view.bonds + extra
        drawn_orders += [1.0] * len(extra)
        view.folded = 0

    cell_starts, cell_ends = ((model.cell_starts, model.cell_ends)
                              if options.cell
                              else (np.zeros((0, 3)), np.zeros((0, 3))))
    page_xy, xyz = _place(world, projection, scale)
    cell_a = _page_points(cell_starts, projection, scale,
                          world, page_xy)
    cell_b = _page_points(cell_ends, projection, scale,
                          world, page_xy)
    cell_z = (_depths(cell_starts, projection, scale, world),
              _depths(cell_ends, projection, scale, world))

    everything = [page_xy, cell_a, cell_b]
    points = np.vstack([p for p in everything if len(p)] or
                       [np.zeros((1, 2))])
    shift = MARGIN - points.min(axis=0)
    page_xy, cell_a, cell_b = (p + shift for p in everything)
    xyz[:, :2] += shift
    width, height = points.max(axis=0) - points.min(axis=0) + 2 * MARGIN

    p1_atoms = on_p1
    fragments = _components(len(p1_atoms), view.bonds)
    degree = np.bincount(
        np.array([e for a, b, _o in view.bonds for e in (a, b)], int),
        minlength=len(p1_atoms))
    # A wedge is a single bond as the screen drew it and as it is
    # written: a sulfone's S=O, single on the screen, came out a
    # hashed double.
    begins, display = _wedges(
        options, world, p1_atoms, view.bonds,
        [max(d, o) for d, (_a, _b, o) in zip(drawn_orders, view.bonds,
                                             strict=True)],
        elements, shown, projection)
    donors = _dative(view.bonds, p1_atoms, elements,
                     [bool(cell.dative[g]) if g >= 0 else None
                      for g in view.graph_bonds])
    charges, states, short = _drawn_charges(
        cell, p1_atoms, view.bonds, donors, shown.hydrogens)
    if not options.oxidation_states:
        states = [None] * len(p1_atoms)

    # How far towards the paper each thing is faded: an atom at its
    # own position, a bond and a cell line at its middle, because
    # ChemDraw gives a bond one colour.  The window's own fade, so the
    # page is grey where the screen was.
    paint = _Paint(options, model, projection)
    atom_fade = paint.fade(world)
    bond_fade = paint.fade(np.array(
        [0.5 * (world[a] + world[b]) for a, b, _o in view.bonds]
        ).reshape(-1, 3))
    cell_fade = paint.fade(0.5 * (
        np.asarray(cell_starts, float).reshape(-1, 3)
        + np.asarray(cell_ends, float).reshape(-1, 3)))
    bond_index = {(a, b): k for k, (a, b, _o) in enumerate(view.bonds)}

    out = _Writer()
    out.line('<?xml version="1.0" encoding="UTF-8"?>')
    out.line('<!DOCTYPE CDXML SYSTEM '
             '"http://www.cambridgesoft.com/xml/cdxml.dtd">')
    out.line(f'<CDXML CreationProgram="Crystal Builder" '
             f'BoundingBox="{_box(0, 0, width, height)}" '
             f'BondLength="{_num(bond_length)}" '
             + "".join(f"{a} " for a in style.attributes())
             + f'LabelFont="{_FONT_ID}" '
             f'LabelSize="{_num(style.label_size)}" '
             f'LabelFace="{_FORMULA_FACE}">')
    table_at = out.reserve()
    out.line('<fonttable>')
    out.line(f'<font id="{_FONT_ID}" charset="iso-8859-1" '
             'name="Arial"/>')
    out.line('</fonttable>')
    out.line(f'<page id="{out.next_id()}" '
             f'BoundingBox="{_box(0, 0, width, height)}">')
    # The cell first, so ChemDraw puts it behind the molecules.
    for a, b, za, zb, f in zip(cell_a, cell_b, *cell_z, cell_fade,
                               strict=True):
        out.line(f'<graphic id="{out.next_id()}" GraphicType="Line" '
                 f'BoundingBox="{_box(*a, *b)}" '
                 f'Tail3D="{_num(a[0])} {_num(a[1])} {_num(za)}" '
                 f'Head3D="{_num(b[0])} {_num(b[1])} {_num(zb)}"'
                 f'{paint.attribute(_INK, f)}/>')
    for members, bonds in fragments:
        ids = {}
        corner = page_xy[members]
        out.line(f'<fragment id="{out.next_id()}" BoundingBox="'
                 f'{_box(*corner.min(axis=0), *corner.max(axis=0))}">')
        for k in members:
            ids[k] = out.next_id()
            atom = int(p1_atoms[k])
            symbol = elements[atom]
            text = _text(shown, elements, atom, int(degree[k]))
            color = paint.attribute(paint.label_color(symbol),
                                    atom_fade[k])
            tag = ("" if states[k] is None else _oxidation_state(
                page_xy[k], text, symbol, states[k], style.label_size,
                color))
            out.line(_node(ids[k], page_xy[k], xyz[k], symbol, text,
                           int(shown.hydrogens[atom]), charges[k],
                           style.label_size, color, tag))
        for a, b, order in bonds:
            k = bond_index[(a, b)]
            if k in donors:
                # A dative bond is written from its donor, and is
                # never a wedge.
                begin = donors[k]
                end = b if begin == a else a
                written_order, shape = "dative", ""
            else:
                # A wedge's B is its narrow end, the bond's centre.
                begin, end = (a, b) if begins[k] else (b, a)
                written_order, shape = _order(order), display[k]
            out.line(f'<b id="{out.next_id()}" B="{ids[begin]}" '
                     f'E="{ids[end]}" Order="{written_order}"'
                     f'{shape}'
                     f'{paint.attribute(_INK, bond_fade[k])}/>')
        out.line('</fragment>')
    out.line('</page>')
    out.line('</CDXML>')
    out.fill(table_at, paint.table())

    # A hydrogen folded into a drawn label is on the page, hidden or
    # not: NH4 was written with a hidden half hydrogen in it while the
    # summary said it was left out.
    written = {int(a) for a in p1_atoms}
    in_labels = ({h for b in graph.bonds
                  for h, heavy in ((b.i, b.j), (b.j, b.i))
                  if folding.hidden[h] and heavy in written}
                 if options.fold_hydrogens else set())
    summary = Summary(
        atoms=len(p1_atoms), bonds=len(view.bonds),
        fragments=len(fragments), cell_lines=len(cell_a),
        folded_hydrogens=view.folded, dropped_bonds=view.dropped,
        markers=view.markers,
        hidden=0 if hidden is None else int(np.count_nonzero(
            [h and a not in in_labels for a, h in enumerate(hidden)])),
        partial_charges=_partial(structure, p1_atoms),
        charges=sum(bool(c) for c in charges),
        oxidation_states=sum(c is not None for c in states),
        assumed_states=cell.assumed, from_balance=cell.from_balance,
        unbalanced=cell.unbalanced,
        disordered=_disordered(structure, p1_atoms, in_labels),
        no_hydrogens=_no_hydrogens(elements, cell, graph), short=short,
        cut_balance=_cut_balance(cell, charges, p1_atoms),
        withheld=cell.withheld, unstated=cell.unstated,
        unresolved=cell.unresolved,
        dative_bonds=len(donors),
        along=_looking_along(structure, projection),
        left_out=_left_out(model))
    return out.text(), summary


class _Paint:
    """The colours a drawing is written in, and its colour table.

    The table is built in first use, from index 2 -- ChemDraw's first
    two entries are white and black, written before there was any
    colour and kept so -- and ink at the front of the drawing is
    written with no ``color`` at all, which is the file as it was.
    """

    def __init__(self, options: DrawOptions, model, projection):
        self.options = options
        self.colors: list = [_PAPER, _INK]
        self._model = model
        self._direction = -_frame(projection)[2]

    def fade(self, points) -> np.ndarray:
        """The fraction towards the paper at each point, rounded to
        :data:`DEPTH_LEVELS`; zero where the drawing does not fade.

        :func:`xtal.view.sketch.fade` with the eye at the origin, as
        the SVG export asks it: a fade measures depth along the view
        and is the same wherever along it the eye is put.
        """
        points = np.asarray(points, float).reshape(-1, 3)
        if not self.options.fades or not len(points):
            return np.zeros(len(points))
        fraction = sketch.fade(self._model.positions, self._model.radii,
                               points, np.zeros(3), self._direction,
                               self.options.depth_cue)
        steps = DEPTH_LEVELS - 1
        return np.round(np.asarray(fraction, float) * steps) / steps

    def label_color(self, symbol: str) -> tuple:
        if (self.options.color_by_element
                and symbol not in ("C", "H")):
            return self.options.color_of(symbol)
        return _INK

    def attribute(self, color, fraction) -> str:
        """`` color="N"`` for ``color`` faded by ``fraction``, or
        nothing for unfaded ink."""
        color = tuple(int(v) for v in scene_model.fade_towards(
            color, _PAPER, float(fraction))[0])
        if color == _INK:
            return ""
        if color not in self.colors:
            self.colors.append(color)
        return f' color="{self.colors.index(color) + 2}"'

    def table(self) -> list:
        return (['<colortable>']
                + [f'<color r="{_num(r / 255)}" g="{_num(g / 255)}" '
                   f'b="{_num(b / 255)}"/>' for r, g, b in self.colors]
                + ['</colortable>'])


#: CDXML's ``Display`` for a wedge towards the viewer and a hashed one
#: away, each with ``B`` at its narrow end.
_DISPLAY = {1: ' Display="WedgeBegin"', -1: ' Display="WedgedHashBegin"'}


def _wedges(options, world, p1_atoms, bonds, orders, elements, shown,
            projection) -> tuple[np.ndarray, list]:
    """Per bond, whether its first node is where it is written from,
    and its ``Display``: the window's own wedges
    (:func:`xtal.view.sketch.wedge_ends`), grown from the end
    :func:`xtal.view.sketch.centres` picks.

    The line of sight is the camera's direction, as the fade's is;
    the screen reads it at each half under perspective, where a bond
    within a hair of the tilt may then be drawn otherwise.
    """
    n = len(bonds)
    begins = np.ones(n, bool)
    display = [""] * n
    if not options.draws_wedges or not n:
        return begins, display
    a = np.array([x for x, _y, _o in bonds], int)
    b = np.array([y for _x, y, _o in bonds], int)
    from_a = sketch.centres(elements, shown.degree,
                            np.column_stack([p1_atoms[a], p1_atoms[b]]))
    sight = np.tile(-_frame(projection)[2], (n, 1))
    kind = sketch.wedge_ends(world[b] - world[a], from_a, sight, orders)
    for k in np.flatnonzero(kind):
        begins[k] = bool(from_a[k])
        display[k] = _DISPLAY[int(kind[k])]
    return begins, display


def _hydrogens_drawn(structure, graph, folding, world, on_p1, hidden):
    """``(world, on_p1, bonds)`` with every folded hydrogen of a
    written atom added as an atom of its own, bonded to it.

    A hydrogen folded into a label is not in the scene at all, so it
    is put where the bond the graph states puts it: the parent's drawn
    position plus the bond, which follows the parent into whichever
    image of it the view drew.  One a Show Only Selected set hides
    stays out, as it is out of the picture.
    """
    from xtal.core import p1
    cell = p1.expand(structure)
    frac, lattice = cell.frac, cell.lattice
    hidden = (np.asarray(hidden, bool)
              if hidden is not None and len(hidden) == len(frac)
              else np.zeros(len(frac), bool))
    riding: dict = {}
    for bond in graph.bonds:
        run = (lattice.to_cart(frac[bond.j] + np.asarray(bond.image))
               - lattice.to_cart(frac[bond.i]))
        for h, heavy, sign in ((bond.j, bond.i, 1.0),
                               (bond.i, bond.j, -1.0)):
            if (folding.hidden[h] and not folding.hidden[heavy]
                    and not hidden[h]):
                riding.setdefault(int(heavy), []).append(
                    (int(h), sign * run))
    points, atoms, bonds = [world], [on_p1], []
    node = len(on_p1)
    for k, atom in enumerate(on_p1):
        for h, run in riding.get(int(atom), ()):
            points.append((world[k] + run)[None])
            atoms.append(np.array([h], int))
            bonds.append((k, node, 1.0))
            node += 1
    return (np.vstack(points).reshape(-1, 3),
            np.concatenate(atoms).astype(int), bonds)


def structure_elements(structure) -> tuple:
    """One symbol per atom of the P1 cell."""
    from xtal.core import p1
    return tuple(p1.expand(structure).elements)


def cell_chemistry(structure, bond_rules=None) -> kekule.Cell:
    """The cell's written bond orders and formal charges, which every
    drawing of ``structure`` takes its own from
    (:func:`xtal.core.kekule.of_cell`): the stored graph and orders,
    the pi bonds each atom's shape allows, the file's charges, the
    sites' occupancies, by which the cell's balance is counted, and the
    bonds' lengths, which decide between structures that cost the
    same."""
    from xtal.core import p1
    from xtal.ff.charges.eqeq import CHARGE_CENTRES
    graph = bonding.graph(structure, bond_rules)
    elements = structure_elements(structure)
    orders, capacity, lengths = np.zeros(0), None, None
    if graph.bonds:
        orders = bonding.orders(structure, bond_rules)
        lengths = bonding.lengths(structure, graph.bonds)
        capacity = bonding.pi_capacity(structure, bond_rules)
        if len(capacity) != len(elements):
            capacity = None
    stated, _fractional = _charges(structure)
    occupancy = [structure.sites[int(s)].occupancy
                 for s in p1.expand(structure).site_idx]
    return kekule.of_cell(graph, orders, elements, stated,
                          CHARGE_CENTRES, capacity=capacity,
                          occupancy=occupancy, lengths=lengths)


def _chemistry(model, graph, elements, folding, orders) -> _View:
    """Which drawn atoms and bonds are chemistry, and which are not.

    The scene draws each bond as two halves, adjacent, and a bond that
    leaves the picture as one half on its own (a stub) after them; a
    half names its atom only by where it starts, so that is how it is
    found again.
    """
    atom_index = np.asarray(model.atom_index, int)
    n = len(atom_index)
    marker = np.array([el.is_dummy(elements[a]) for a in atom_index],
                      bool)
    folded = np.array([bool(folding.hidden[a]) for a in atom_index],
                      bool)
    kept = ~(marker | folded)
    node_of = np.full(n, -1, int)
    node_of[kept] = np.arange(int(kept.sum()))

    index_of = {b.key(): k for k, b in enumerate(graph.bonds)}
    starts = np.asarray(model.bond_starts, float).reshape(-1, 3)
    mids = np.asarray(model.bond_ends, float).reshape(-1, 3)
    keys = np.asarray(model.bond_keys, int).reshape(-1, 5)
    owner = _owners(np.asarray(model.positions, float).reshape(-1, 3),
                    starts)

    bonds, dropped, graph_bonds = [], 0, []
    k = 0
    while k < len(starts):
        whole = (k + 1 < len(starts)
                 and (keys[k] == keys[k + 1]).all()
                 and np.allclose(mids[k], mids[k + 1], atol=_SAME_POINT)
                 and owner[k] != owner[k + 1])
        a = owner[k]
        b = owner[k + 1] if whole else -1
        k += 2 if whole else 1
        if a < 0 or not kept[a]:
            continue                # a marker's, a folded H's, or none
        if not whole:
            near = int(atom_index[a])
            far = int(keys[k - 1][1] if keys[k - 1][0] == near
                      else keys[k - 1][0])
            # A folded hydrogen is in the label, and a marker is
            # counted as one; neither is a bond leaving the view.
            if not (folding.hidden[far] or el.is_dummy(elements[far])):
                dropped += 1
            continue
        if b < 0 or not kept[b]:
            continue
        key = keys[k - 2]
        index = index_of.get(
            (int(key[0]), int(key[1]), tuple(int(v) for v in key[2:])),
            -1)
        order = (float(orders[index]) if 0 <= index < len(orders)
                 else 1.0)
        bonds.append((int(node_of[a]), int(node_of[b]), order))
        graph_bonds.append(index)

    atoms = np.flatnonzero(kept)
    return _View(atoms=atoms, bonds=bonds, dropped=dropped,
                 markers=int(marker.sum()),
                 folded=int(sum(int(folding.hydrogens[atom_index[i]])
                                for i in atoms)),
                 graph_bonds=graph_bonds)


def _owners(positions, starts) -> np.ndarray:
    """The drawn atom each half-bond starts at, -1 where none does."""
    if not len(starts) or not len(positions):
        return np.full(len(starts), -1, int)
    from scipy.spatial import cKDTree
    distance, index = cKDTree(positions).query(starts)
    return np.where(distance < _SAME_POINT, index, -1)


def _components(n, bonds) -> list:
    """``(members, bonds)`` per connected component, in node order."""
    parent = list(range(n))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b, _order in bonds:
        parent[root(a)] = root(b)
    groups: dict = {}
    for i in range(n):
        groups.setdefault(root(i), ([], []))[0].append(i)
    for bond in bonds:
        groups[root(bond[0])][1].append(bond)
    return [(np.array(m, int), b) for m, b in groups.values()]


def _text(folding, elements, atom, degree) -> str:
    """The atom's label in this view.  A carbon left implicit is
    where lines meet, so one whose every bond left the view is written
    out, or ChemDraw would show it as methane."""
    text = folding.text[atom]
    if text or degree or elements[atom] != "C":
        return text
    n_h = int(folding.hydrogens[atom])
    return "C" + ("" if not n_h else "H" if n_h == 1 else f"H{n_h}")


def _charges(structure) -> tuple[list, int]:
    """A whole-number charge per P1 atom, the file's, or None; and how
    many sites carry a computed one, which is not written."""
    from xtal.core import p1
    per_site, partial = [], 0
    for site in structure.sites:
        charge = site.charge
        if charge is None:
            per_site.append(None)
        elif abs(charge - round(charge)) > 1e-6:
            per_site.append(None)
            partial += 1
        else:
            per_site.append(int(round(charge)) or None)
    return ([per_site[int(s)] for s in p1.expand(structure).site_idx],
            partial)


def _is_dative(first, second, order) -> int | None:
    """Which of the two symbols is the donor, 0 or 1, when a bond of
    ``order`` between them is a coordination bond; else ``None``."""
    return kekule.dative_side(first, second, order)


def _dative(bonds, p1_atoms, elements, cell_dative=()) -> dict:
    """``{bond: donor node}`` for each single bond from a donor (N, O,
    S, P, a halogen) to a metal: a coordination bond, which ChemDraft
    reads as one and does not hold against the donor's valence.
    Written as a single bond, every carboxylate oxygen on MOF-5's zinc
    and every chloride of halite was a valence warning.  A metal to
    carbon or to hydride is not one: an organometallic's bonds are
    its own -- except a carbene's on a metal, which ``cell_dative``
    (per bond, the cell's word where it has one) says is dative."""
    donors = {}
    for k, (a, b, order) in enumerate(bonds):
        first, second = (elements[int(p1_atoms[a])],
                         elements[int(p1_atoms[b])])
        side = _is_dative(first, second, order)
        said = cell_dative[k] if k < len(cell_dative) else None
        if said is not None and said != (side is not None):
            side = (None if not said
                    else int(kekule.is_metal(first)))
        if side is not None:
            donors[k] = (a, b)[side]
    return donors


def _drawn_charges(cell, p1_atoms, bonds, donors, hydrogens
                   ) -> tuple[list, list, int]:
    """Per written atom: the cell's formal charge, where every bond of
    the atom's own is drawn, and its oxidation state; and how many
    atoms with every bond drawn are still a bond short.

    A charge on an atom the view cuts would hide why it is short --
    the cut, not the chemistry -- so it is left off.  An oxidation
    state is never a formal charge elsewhere: sulfate's S(VI) has
    none.
    """
    n = len(p1_atoms)
    drawn = np.zeros(n, int)
    for k, (a, b, _order) in enumerate(bonds):
        if k not in donors:
            drawn[a] += 1
            drawn[b] += 1
    charges, states, short = [None] * n, [None] * n, 0
    for k in range(n):
        atom = int(p1_atoms[k])
        states[k] = cell.states[atom]
        if drawn[k] + int(hydrogens[atom]) != cell.covalent[atom]:
            continue
        charges[k] = cell.charges[atom]
        short += bool(cell.short[atom])
    return charges, states, short


def _cut_balance(cell, charges, p1_atoms) -> int | float:
    """What the drawn charges come to, counted by occupancy, where that
    is not zero and the cell's charges the drawing leaves off come to
    the opposite: the view cut off the atoms holding them.  0 otherwise
    -- a disorder's two half chlorides drawn beside their sodium come to
    nothing, and a lone ion the file states has nothing cut."""
    w = cell.weights
    drawn = {int(a) for q, a in zip(charges, p1_atoms, strict=True) if q}
    held = sum(cell.charges[a] * w[a] for a in drawn)
    left = sum(q * w[a] for a, q in enumerate(cell.charges)
               if q and a not in drawn)
    if abs(held) < 1e-3 or abs(held + left) > 1e-3:
        return 0
    page = round(float(sum(q * w[int(a)] for q, a in zip(
        charges, p1_atoms, strict=True) if q)), 2)
    return int(page) if page.is_integer() else page


def _disordered(structure, p1_atoms, in_labels=()) -> int:
    """How many drawn atoms are from partly occupied sites, every
    alternative of a disorder drawn at once over the others: the
    written ones, and the hydrogens folded into their labels.  A
    disordered methyl's six half hydrogens are only ever in its label
    (ZIF-8's ``CH6``), so counting drawn atoms said nothing of it.  A
    hydrogen Show Only Selected hid is written in neither, unless a
    label holds it."""
    from xtal.core import p1
    site = p1.expand(structure).site_idx
    drawn = {int(a) for a in p1_atoms}
    return sum(1 for a in drawn | set(in_labels)
               if structure.sites[int(site[a])].occupancy < 1.0 - 1e-6)


def _partial(structure, p1_atoms) -> int:
    """How many written atoms have a computed (fractional) charge on
    their site, which is not written: a hidden or undrawn one is not
    an omission from this drawing."""
    from xtal.core import p1
    site = p1.expand(structure).site_idx
    return sum(1 for a in p1_atoms
               if (q := structure.sites[int(site[int(a)])].charge)
               is not None and abs(q - round(q)) > 1e-6)


def _no_hydrogens(elements, cell, graph) -> bool:
    """No hydrogen anywhere, and carbons a bond short for it: the file
    left them out.  Diamond, graphite and CO2 have none to leave, and a
    carbon on a metal -- a carbonyl's -- none it lost: that it is
    short is said, not blamed on hydrogens."""
    if set(elements) & {"H", "D"}:
        return False
    on_metal = {x for b in graph.bonds for x, y in ((b.i, b.j), (b.j, b.i))
                if kekule.is_metal(elements[y])}
    return any(cell.short[a] for a, s in enumerate(elements)
               if s == "C" and a not in on_metal)


def _signed(charge) -> str:
    return f"{charge:+g}"


_ROMAN = ("", "I", "II", "III", "IV", "V", "VI", "VII", "VIII")


def _numeral(charge: int) -> str:
    """An oxidation state as it is written beside an element: ``II``,
    ``-I``; past VIII in figures."""
    n = abs(int(charge))
    text = _ROMAN[n] if n < len(_ROMAN) else str(n)
    return ("-" if charge < 0 else "") + text


def _oxidation_state(p, text, symbol, state, size=LABEL_SIZE,
                     color="") -> str:
    """The oxidation state as an object tag on its atom, a superscript
    numeral at the right of the label (``Zn^II``): a tag moves with
    its atom, where a free caption was left behind when it moved."""
    height = sketch.CAP_HEIGHT * size
    own = sketch.text_width(symbol, height)
    total = sketch.text_width(text or symbol, height)
    if not text or text.startswith(symbol):
        right = p[0] - own / 2 + total
    elif text.endswith(symbol):
        right = p[0] + own / 2
    else:
        right = p[0] + total / 2
    numeral = escape(_numeral(state))
    corner = (right + 0.05 * size, p[1] + height / 2)
    return (f'<objecttag TagType="String" Name="oxidation state" '
            f'Value="{numeral}">'
            f'<t p="{_num(corner[0])} {_num(corner[1])}">'
            f'<s font="{_FONT_ID}" size="{_num(size)}" '
            f'face="{_SUPERSCRIPT_FACE}"{color}>{numeral}</s></t>'
            f'</objecttag>')


def _looking_along(structure, projection, degrees=1.0) -> str:
    """The short lattice direction the camera looks down, within
    ``degrees``, or ``""``.  Down one, every column of atoms is one
    dot on the page -- a true picture of that view, and rarely the
    one wanted in a drawing."""
    import itertools
    towards = _frame(projection)[2]
    matrix = np.asarray(structure.lattice.matrix, float)
    names = {(1, 0, 0): "a", (0, 1, 0): "b", (0, 0, 1): "c"}
    found = []
    for uvw in itertools.product((-1, 0, 1), repeat=3):
        first = next((v for v in uvw if v), 0)
        if first <= 0:
            continue                # zero, or the same line reversed
        vector = np.asarray(uvw, float) @ matrix
        cosine = abs(vector @ towards) / np.linalg.norm(vector)
        if cosine >= np.cos(np.radians(degrees)):
            found.append((sum(map(abs, uvw)), uvw))
    if not found:
        return ""
    uvw = min(found)[1]
    return names.get(uvw) or "[" + "".join(
        (f"-{-v}" if v < 0 else str(v)) for v in uvw) + "]"


def _left_out(model) -> tuple:
    said = []
    for name, present in (
            ("net edges", model.n_topology_edges),
            ("polyhedra", model.n_polyhedron_faces),
            ("ring faces", model.n_ring_faces),
            ("pores", model.n_pore_spheres + model.n_pore_edges
             + model.n_pore_surface_faces),
            ("planes", model.n_plane_faces),
            ("occupancy pies", model.n_pie_faces),
            ("labels", len(model.labels)),
            ("legend", len(model.legend))):
        if present:
            said.append(name)
    return tuple(said)


# ----------------------------------------------------------------------
#  WHERE IT GOES ON THE PAGE
# ----------------------------------------------------------------------

def _frame(projection):
    """The camera's ``(right, up, towards)`` in world space."""
    right = np.asarray(projection.right, float)
    right = right / np.linalg.norm(right)
    if projection.direction is not None:
        direction = np.asarray(projection.direction, float)
    else:
        # The depth row of a world-to-clip matrix is a positive
        # multiple of the view direction, parallel or perspective.
        direction = np.asarray(projection.matrix, float)[2, :3]
    direction = direction / np.linalg.norm(direction)
    up = np.cross(right, direction)
    return right, up / np.linalg.norm(up), -direction


def _points_per_pixel(projection, world, scale) -> float:
    """Points per display pixel, so that a length at the middle of the
    drawing is ``scale`` points to the Angstrom across the screen."""
    centre = (world.mean(axis=0) if len(world) else np.zeros(3))
    pixels = float(projection.radii_at(centre[None], np.ones(1))[0])
    return scale / pixels if pixels > 1e-12 else scale


def _place(world, projection, scale):
    """``(p, xyz)`` per atom, in points, before the margin is added.

    ``p`` is the projected point.  ``xyz`` is the atom in the camera's
    frame -- x right, y down the page, z towards the viewer, which is
    ChemDraft's depth -- at ``scale`` points to the Angstrom, placed so
    that under a parallel camera its x and y are exactly ``p``: that
    agreement is how ChemDraft knows the z is the same atom's depth.
    """
    if not len(world):
        return np.zeros((0, 2)), np.zeros((0, 3))
    ppp = _points_per_pixel(projection, world, scale)
    xy, _depth = projection.to_display(world)
    page = xy * ppp
    xyz = _camera(world, projection, scale)
    centre = world.mean(axis=0)
    here = projection.to_display(centre[None])[0][0] * ppp
    there = _camera(centre[None], projection, scale)[0]
    xyz[:, :2] += here - there[:2]
    xyz[:, 2] -= there[2]
    return page, xyz


def _camera(points, projection, scale) -> np.ndarray:
    right, up, towards = _frame(projection)
    points = np.asarray(points, float).reshape(-1, 3)
    return scale * np.column_stack(
        [points @ right, -(points @ up), points @ towards])


def _page_points(points, projection, scale, world, page_xy):
    points = np.asarray(points, float).reshape(-1, 3)
    if not len(points):
        return np.zeros((0, 2))
    anchor = world if len(world) else points
    xy, _depth = projection.to_display(points)
    return xy * _points_per_pixel(projection, anchor, scale)


def _depths(points, projection, scale, world):
    points = np.asarray(points, float).reshape(-1, 3)
    if not len(points):
        return np.zeros(0)
    centre = (world if len(world) else points).mean(axis=0)
    return (_camera(points, projection, scale)[:, 2]
            - _camera(centre[None], projection, scale)[0, 2])


# ----------------------------------------------------------------------
#  CDXML
# ----------------------------------------------------------------------

class _Writer:
    def __init__(self):
        self._lines: list = []
        self._id = 0

    def next_id(self) -> int:
        self._id += 1
        return self._id

    def line(self, text: str) -> None:
        self._lines.append(text)

    def reserve(self) -> int:
        """A place for lines only known once the rest is written."""
        self._lines.append([])
        return len(self._lines) - 1

    def fill(self, at: int, lines: list) -> None:
        self._lines[at] = "\n".join(lines)

    def text(self) -> str:
        return "\n".join(self._lines) + "\n"


def _num(value) -> str:
    text = f"{float(value):.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _box(x0, y0, x1, y1) -> str:
    return " ".join(_num(v) for v in (x0, y0, x1, y1))


def _order(order: float) -> str:
    """A CDXML ``Order``: whole or half, never below a half bond."""
    halves = max(1, int(round(2 * float(order))))
    return str(halves // 2) if halves % 2 == 0 else f"{halves / 2:g}"


def _node(node_id, p, xyz, symbol, text, n_h, charge,
          size=LABEL_SIZE, color="", tag="") -> str:
    attrs = [f'id="{node_id}"', f'p="{_num(p[0])} {_num(p[1])}"',
             f'xyz="{_num(xyz[0])} {_num(xyz[1])} {_num(xyz[2])}"']
    if symbol != "C":
        attrs.append(f'Element="{el.element(symbol).z}"')
    if charge:
        attrs.append(f'Charge="{charge}"')
    # Every atom states its hydrogens, labelled or not, so the formula
    # read back is the graph's: a carbon whose neighbours are outside
    # the view is otherwise filled up by valence, and a ring the view
    # cuts came into ChemDraft as propene.
    if symbol != "H":
        attrs.append(f'NumHydrogens="{n_h}"')
    inside = (_label(p, text, symbol, size, color) if text else "") + tag
    if not inside:
        return f'<n {" ".join(attrs)}{color}/>'
    return f'<n {" ".join(attrs)}{color}>{inside}</n>'


def _label(p, text, symbol, size=LABEL_SIZE, color="") -> str:
    """The label's text, set as ChemDraw sets one: the element's own
    letters over the atom, the hydrogens trailing off to one side."""
    height = sketch.CAP_HEIGHT * size
    own = sketch.text_width(symbol, height)
    total = sketch.text_width(text, height)
    if text.startswith(symbol):
        left, justify = own / 2, "Left"
    elif text.endswith(symbol):
        left, justify = total - own / 2, "Right"
    else:
        left, justify = total / 2, "Center"
    corner = (p[0] - left, p[1] + height / 2)
    return (f'<t p="{_num(corner[0])} {_num(corner[1])}" '
            f'LabelJustification="{justify}">'
            f'<s font="{_FONT_ID}" size="{_num(size)}" '
            f'face="{_FORMULA_FACE}"{color}>{escape(text)}</s></t>')


__all__ = ["ACS", "ACS_BOND_LENGTH", "DEPTH_LEVELS", "SKELETAL", "STYLES",
           "DrawOptions", "DrawStyle", "Summary", "cdxml_string",
           "options_from_dict", "options_to_dict", "summarise",
           "write"]
