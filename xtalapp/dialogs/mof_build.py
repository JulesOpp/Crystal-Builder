"""
xtalapp.dialogs.mof_build
=========================
Pick a net, then pick something to put on every slot it has.

This is the dialog :attr:`xtal.modules.registry.Action.dialog` names,
and it exists because the generated form cannot ask this question.
:class:`~xtal.params.Param` is a flat, static list on purpose -- the
registry says so and gives the reason -- and a MOF build's parameters
are neither: **how many** node slots there are, and **what
coordination number** each demands, is decided by the topology, and
only a building block with that many connection points may go in one.
So the topology is picked first and the rest of the form is built from
it.

Everything it hands back is the same ``values`` dict the generated
form would have produced, so :func:`xtal.modules.mof.build_framework`
never learns which asked.  The run folder, the worker thread, Stop and
``xtal run`` are all untouched.

Three things it does that are worth stating.

**It shows the pieces rather than naming them.**  A three-letter RCSR
symbol is exact and means nothing until you have memorised it, and
``N59`` means less than that; a list of 210 six-connected blocks by
name is one nobody can choose from.  Both are drawn --
:mod:`xtalapp.dialogs.mof_preview` -- and the vertices of the net are
coloured by node type in the same order the slot rows ask about them,
so "node 2" in the form and the orange vertices in the picture are
visibly the same thing.

**It never imports PORMAKE.**  The catalogue is read from the files,
which takes half a second for the whole 3.7 MB of it.  The import used
to take ten seconds -- ``jax`` and ``pymatgen``, both gone now that it
is vendored -- and a dialog that pauses before appearing is one people
stop opening, so it still reads files rather than asking a builder.
See :mod:`xtal.mof.catalog`.

**It does not identify the net it is showing.**  Naming a net against
the RCSR is a walk over ten shells and a smallest-ring search at every
angle, which is milliseconds for **pcu** and half a minute for the
worst net in the database -- far too slow for something that happens
on every click in a list of 2399.  The identification is part of the
*run*, where it is a check on what was built rather than a label on
what was picked, and it appears in the report.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from xtal.ff.registry import ENGINES
from xtal.modules.mof import PARAMS
from xtal.mof import Catalog, decorate, merged, metal_nodes
from xtal.mof.build import BuildRequest
from xtal.mof.catalog import CatalogError, matches_search, role_names
from xtal.mof.ends import ENDS, barred, refusal
from xtal.mof.orient import ENERGY
from xtal.mof.rotation import said
from xtal.references import (
    MERGED_NETS,
    PACS,
    PORMAKE,
    RCSR,
    SUPERTETRAHEDRA,
    rcsr_net,
)
from xtalapp import manual
from xtalapp.dialogs.answered import answered
from xtalapp.dialogs.linker_set_box import LinkerSetBox
from xtalapp.dialogs.mof_preview import (
    ORBIT_COLORS,
    BlockPreview,
    NetPreview,
    reset_view_row,
)
from xtalapp.dialogs.partition_box import PartitionBox
from xtalapp.dialogs.supertetrahedra_box import OFFERED as ST_FIRST
from xtalapp.dialogs.supertetrahedra_box import SupertetrahedraBox
from xtalapp.docks.columns import Collapsible
from xtalapp.docks.ff_panel import panel_engine, panel_options
from xtalapp.widgets.choices import set_choice_enabled
from xtalapp.widgets.links import SourceLinks
from xtalapp.widgets.net_search import NetSearch, add_row, net_list
from xtalapp.widgets.tone import HINT, WARNING, set_tone

#: What an edge slot offers instead of a linker.  A net has edges
#: whether or not anything is put on them, and PORMAKE builds an empty
#: one as a direct bond between the two nodes -- which is a real
#: answer and worth naming rather than reaching by leaving a box
#: blank.
NO_LINKER = "(none -- join the nodes directly)"

#: How wide the line naming the engine is: the engine on one line, and
#: the reason one cannot run on two or three.
_ENGINE_LINE = 420

#: The orientation rule, read off the module rather than restated.
#: Its labels and its help are the ones ``xtal run --help`` prints and
#: the ones the generated form would have shown, which is the whole
#: point of a :class:`~xtal.params.Param`: a rule added there reaches
#: this dialog without this file being edited.
_ORIENTATIONS = next(p for p in PARAMS if p.name == "orientation")
_ANGLE_STEP = next(p for p in PARAMS if p.name == "angle_step")
_SPACING = next(p for p in PARAMS if p.name == "spacing")
_OFFSET = next(p for p in PARAMS if p.name == "offset")
_INTERPENETRATION = next(p for p in PARAMS
                         if p.name == "interpenetration")

#: The size the dialog asks for, and the share of the screen it may
#: take when the screen is smaller.  Every section folds and the whole
#: of it scrolls, so nothing below the net picture has to fit: the
#: dialog used to open 780 px tall with a 320 px floor on the slot
#: rows, and on a laptop the Build button was below the screen.
PREFERRED_SIZE = (900, 780)
SCREEN_SHARE = 0.9

#: How tall the net list and picture are kept.  Inside a scroll area a
#: section is only as tall as its minimum, and a list of 2399 nets
#: squeezed to its minimum shows two of them.
TOPOLOGY_HEIGHT = 280


class MofBuildDialog(QDialog):
    """A topology, a block per node slot, a linker per edge type.

    One class for every MOF builder entry, each a subclass naming its
    :attr:`MODE`: the general builder, and one each for pore
    partitioning, supertetrahedra and linker sets.  A mode decides the
    nets the list offers and the one section shown under the rows; the
    rows, the folders and the values handed back are the same, so
    every entry builds through :func:`xtal.modules.mof.build_framework`.
    The sections were folds of the one dialog, where nobody found them
    and a section left set on one net followed the user to the next.
    """

    #: ``"general"``, ``"pacs"``, ``"st"`` or ``"sets"``.
    MODE = "general"
    #: The net shown when nothing was picked before.
    FIRST = "pcu"
    #: And the blocks on it, as ``BuildRequest`` spells them: ones its
    #: section is for, so it is live the moment the dialog opens.
    FIRST_BLOCKS = ("N16", "E14")
    #: The papers an entry's own feature comes from, cited above
    #: PORMAKE's and the RCSR's.
    SOURCES: tuple = ()

    def __init__(self, module, action, parent=None, initial=None):
        super().__init__(parent)
        self.module = module
        self.action = action
        self.setWindowTitle(f"{module.label}: "
                            f"{action.label.rstrip('.')}")
        self._settings = getattr(parent, "settings", None)
        # Where a block drawn on a slot row is written, and one more
        # folder for the catalogue to read.  A block belongs with the
        # frameworks it was drawn for; the "Extra building blocks"
        # folder below is still read, and is still where a collection
        # somebody curates outside this application lives.
        self._blocks = getattr(getattr(parent, "workspace", None),
                               "blocks", None)
        #: Where a drawn block goes when there is nowhere else -- see
        #: :meth:`_draw_into`.  Made on demand, so a dialog nobody
        #: draws in leaves no directory behind.
        self._scratch: str | None = None
        self._rows: list[_SlotRow] = []
        #: The net built on, and the one picked in the list: the same
        #: unless the supertetrahedra section decorated it.
        self._topology = None
        self._listed = None
        #: Set while one row's block is copied into its like rows.
        self._propagating = False

        given = dict(action.coerce(initial or {}))
        #: Whether a net was asked for, before the defaults filled one
        #: in: with none, the mode's own net and blocks are shown.
        self._fresh = not (initial or {}).get("topology")
        self.topology_dir = _FolderEdit(
            "Extra topologies", self,
            given.get("topology_dir") or self._remembered(
                "mof_topology_dir"))
        self.bb_dir = _FolderEdit(
            "Extra building blocks", self,
            given.get("bb_dir") or self._remembered("mof_bb_dir"))
        self.catalog = self._catalog()

        self._build_ui()
        self._fill_topologies()
        self._restore(given)

    # -- construction --------------------------------------------------

    def _build_ui(self) -> None:
        # The Net builder's search too: see NetSearch for why it is
        # one widget.  The name field and the boxes keep the names
        # they had here.
        self.search = NetSearch(self)
        self.search.three_d.setToolTip(
            "Nets periodic in three directions -- all of PORMAKE's")
        self.search.changed.connect(self._apply_filter)
        self.filter = self.search.name
        self.three_d = self.search.three_d
        self.two_d = self.search.two_d

        self.topologies = net_list(self)
        self.topologies.currentItemChanged.connect(
            self._on_topology_changed)

        self.net_preview = NetPreview(self, minimum=(260, 210))
        self.details = QLabel(self)
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.RichText)
        self.details.setAlignment(Qt.AlignTop)
        # The chosen net's page in the RCSR, where it has one: PORMAKE's
        # nets are the RCSR's, but not every derived name (pcu-a) or a
        # net of somebody's own has a page there.
        self.net_links = SourceLinks((), self)

        left = self.net_list = QWidget(self)
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.search)
        column.addWidget(self.topologies, 1)

        right = QWidget(self)
        column = QVBoxLayout(right)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.net_preview, 1)
        column.addLayout(reset_view_row(self.net_preview))
        column.addWidget(self.details)
        column.addWidget(self.net_links)

        top = QSplitter(Qt.Horizontal, self)
        top.addWidget(left)
        top.addWidget(right)
        top.setStretchFactor(1, 1)
        top.setMinimumHeight(TOPOLOGY_HEIGHT)

        self.composition = QLineEdit(self)
        self.composition.setPlaceholderText(
            "Search building blocks -- N59, 6C 4N 3Zn, azolate or "
            "v2:E40")
        self.composition.setToolTip(
            "A count and a symbol asks for exactly that many -- "
            "6C.  A bare symbol asks only that it be present -- Zn.  "
            "Any other word must be in the block's name -- N59 -- or "
            "in PORMAKE2's own name for it -- v2:E40 -- or be what "
            "binds at its ends -- azolate, carboxylate, pyridine -- or "
            "a single metal's shape -- tetrahedral.  "
            "Every word in the box is ANDed together.  The block "
            "already chosen in a row stays chosen.")
        self.composition.textChanged.connect(self._apply_composition)

        # Two boxes rather than a three-way choice, as the kinds are
        # offered when descending to a subgroup: "both" is both boxes
        # ticked, and the counts say before anything is clicked
        # whether the second kind is worth asking for at all.
        self.monodentate = QCheckBox(self)
        self.monodentate.setToolTip(
            "Blocks whose every connection point hangs off one atom "
            "-- all of PORMAKE's")
        self.polydentate = QCheckBox(self)
        self.polydentate.setToolTip(
            "Blocks with a connection point that hangs off more than "
            "one atom -- a chelate, as in MFU-4l or Ni3(HITP)2")
        for box in (self.monodentate, self.polydentate):
            box.setChecked(True)
            box.toggled.connect(self._on_denticity)
        self._count_denticity()

        search = QHBoxLayout()
        search.setContentsMargins(0, 0, 0, 0)
        search.addWidget(self.composition, 1)
        search.addWidget(self.monodentate)
        search.addWidget(self.polydentate)

        self.slots_box = QWidget(self)
        self.slots_layout = QVBoxLayout(self.slots_box)
        self.slots_layout.setContentsMargins(0, 0, 0, 0)

        blocks = QWidget(self)
        column = QVBoxLayout(blocks)
        column.setContentsMargins(0, 0, 0, 0)
        column.addLayout(search)
        column.addWidget(self.slots_box)

        self.repeat = QLineEdit(self)
        self.repeat.setPlaceholderText("1x1x1")
        self.repeat.setToolTip(
            "Tile the net before anything is placed on it -- 2x2x2, "
            "or 2 for the same in all three.  The same material in a "
            "larger cell.")
        self.orientation = QComboBox(self)
        for value, label in _ORIENTATIONS.values_and_labels():
            self.orientation.addItem(label, value)
        self.orientation.setToolTip(_ORIENTATIONS.help)
        self.angle_step = QDoubleSpinBox(self)
        self.angle_step.setRange(float(_ANGLE_STEP.minimum),
                                 float(_ANGLE_STEP.maximum))
        self.angle_step.setSingleStep(float(_ANGLE_STEP.step))
        self.angle_step.setDecimals(int(_ANGLE_STEP.decimals))
        self.angle_step.setSuffix(_ANGLE_STEP.suffix)
        self.angle_step.setValue(float(_ANGLE_STEP.default))
        self.angle_step.setToolTip(_ANGLE_STEP.help)
        self.engine_line = QLabel(self)
        self.engine_line.setWordWrap(True)
        self.engine_line.setFixedWidth(_ENGINE_LINE)
        self.engine_line.setToolTip(
            "The Force Field panel's engine, with the options set "
            "there. Choose another in that panel.")
        self.orientation.currentIndexChanged.connect(
            self._on_orientation)

        # A layer net's two rows, there for every net and enabled for
        # the layers: rows that appear and vanish as the list is
        # scrolled move the Build button under the cursor.
        self.spacing = QLineEdit(self)
        self.spacing.setPlaceholderText("3.4")
        self.spacing.setToolTip(_SPACING.help)
        self.offset = QLineEdit(self)
        self.offset.setPlaceholderText("0, 0")
        self.offset.setToolTip(_OFFSET.help)

        self.interpenetration = QSpinBox(self)
        self.interpenetration.setRange(int(_INTERPENETRATION.minimum),
                                       int(_INTERPENETRATION.maximum))
        self.interpenetration.setValue(1)
        self.interpenetration.setSpecialValueText("none")
        self.interpenetration.setSuffix("-fold")
        self.interpenetration.setToolTip(_INTERPENETRATION.help)

        how = QWidget(self)
        form = QFormLayout(how)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("Repeat the net", self.repeat)
        form.addRow("Node orientation", self.orientation)
        form.addRow("Angle step", self.angle_step)
        form.addRow("Ranked with", self.engine_line)
        form.addRow("Layer spacing (A)", self.spacing)
        form.addRow("Stacking offset", self.offset)
        form.addRow("Interpenetration", self.interpenetration)

        self.partition = PartitionBox(self)
        self.partition.use_linker.connect(self._use_linker)
        self.partition.use_node.connect(self._use_node)
        self.partition.blocks_folder = self._draw_into
        self.linker_sets = LinkerSetBox(self)
        self.linker_sets.use_block.connect(self._use_block)
        self.supertetrahedra = SupertetrahedraBox(self)
        self.supertetrahedra.net_changed.connect(self._on_decoration)
        self.supertetrahedra.use_block.connect(self._use_block)
        self.supertetrahedra.use_net.connect(self._select)

        folders = QWidget(self)
        form = QFormLayout(folders)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow(self.topology_dir.label, self.topology_dir)
        form.addRow(self.bb_dir.label, self.bb_dir)
        self.topology_dir.changed.connect(self._reread)
        self.bb_dir.changed.connect(self._reread)

        self.topology_fold = Collapsible("Topology", top, parent=self)
        self.blocks_fold = Collapsible("Building blocks", blocks,
                                       parent=self)
        self.how_fold = Collapsible("How it is built", how, parent=self)
        self.partition_fold = Collapsible("Partition pores",
                                          self.partition, parent=self)
        self.sets_fold = Collapsible("Linker sets", self.linker_sets,
                                     parent=self)
        self.st_fold = Collapsible("Supertetrahedra",
                                   self.supertetrahedra, parent=self)
        self.folders_fold = Collapsible(
            "Your own topologies and building blocks", folders,
            parent=self)
        self.topology_fold.set_open(True)
        self.blocks_fold.set_open(True)
        # Open unless there is nothing in it: a folder that was named
        # last time is a folder whose blocks are in every list below,
        # and that should not be hidden.
        self.folders_fold.set_open(bool(self.topology_dir.text()
                                        or self.bb_dir.text()))

        feature = {"pacs": self.partition_fold, "st": self.st_fold,
                   "sets": self.sets_fold}.get(self.MODE)
        for fold in (self.partition_fold, self.st_fold, self.sets_fold):
            if fold is not feature:
                fold.hide()
        if feature is not None:
            feature.set_open(True)
        if self.MODE == "pacs":
            # One net: its picture and what it is, and no list.
            self.net_list.hide()
        if self.MODE == "st":
            # Every net here is built of supertetrahedra.
            self.supertetrahedra.decorate.hide()

        body = QWidget(self)
        sections = QVBoxLayout(body)
        for fold in (self.topology_fold, self.blocks_fold, feature,
                     self.how_fold, self.folders_fold):
            if fold is not None:
                sections.addWidget(fold)
        # The net list takes whatever height is spare while it is
        # open, and gives it back when it is folded away.
        sections.setStretchFactor(self.topology_fold, 1)
        self.topology_fold.toggled.connect(
            lambda open_: sections.setStretchFactor(
                self.topology_fold, 1 if open_ else 0))
        sections.addStretch(0)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(body)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok |
                                   QDialogButtonBox.Cancel)
        manual.add_help_button(buttons, "frameworks/mof-builder")
        self.build_button = buttons.button(QDialogButtonBox.Ok)
        self.build_button.setText("Build")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        # Where the builder and its nets come from, outside the scroll
        # so that it is there whichever section is open.
        self.sources = SourceLinks(self.SOURCES + PORMAKE + RCSR, self)

        layout = QVBoxLayout(self)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.sources)
        # Outside the scroll as well: the row that says why may be
        # below the net list, and Build greyed with nothing on screen
        # to say so is a dead button.
        self.waiting = QLabel(self)
        self.waiting.setWordWrap(True)
        set_tone(self.waiting, WARNING)
        self.waiting.hide()
        layout.addWidget(self.waiting)
        layout.addWidget(buttons)
        self._fit_to_screen()

    def _fit_to_screen(self) -> None:
        """The preferred size, or as much of the screen as there is.

        The screen the parent window is on, because that is where the
        dialog opens; the primary one when there is no parent.
        """
        width, height = PREFERRED_SIZE
        screen = (self.parent().screen() if self.parent() is not None
                  else self.screen())
        if screen is not None:
            room = screen.availableGeometry()
            width = min(width, int(room.width() * SCREEN_SHARE))
            height = min(height, int(room.height() * SCREEN_SHARE))
        self.resize(width, height)

    def _count_denticity(self) -> None:
        """Label the two boxes with how many blocks each kind has."""
        blocks = self.catalog.building_blocks()
        poly = sum(1 for block in blocks if block.is_polydentate)
        self.monodentate.setText(f"Monodentate ({len(blocks) - poly})")
        self.polydentate.setText(f"Polydentate ({poly})")

    def _denticity(self) -> tuple[bool, bool]:
        return (self.monodentate.isChecked(),
                self.polydentate.isChecked())

    def _on_denticity(self, checked: bool) -> None:
        """Keep at least one kind ticked, then narrow every row.

        Unticking the last one ticks the other instead: two empty
        boxes would empty every list with nothing on screen to say
        why.
        """
        if not checked and not any(self._denticity()):
            other = (self.polydentate if self.sender() is
                     self.monodentate else self.monodentate)
            other.setChecked(True)
            return
        for row in self._rows:
            row.set_denticity(*self._denticity())

    def _remembered(self, name: str) -> str:
        return str(getattr(self._settings, name, "") or "")

    def _catalog(self) -> Catalog:
        return Catalog.default(self.topology_dir.text(),
                               self.bb_dir.text(),
                               also_blocks=(self._blocks,)
                               if self._blocks else ())

    def _draw_into(self) -> str:
        """Where the Draw button on a slot row writes.

        The workspace, when there is one -- a block drawn for a
        framework is part of that framework's making and belongs in
        the tree beside it, and this is also what lets Draw work at
        all without first naming a folder somewhere, which is what it
        used to demand.  The named folder is the fallback and is read
        either way.

        **There is always somewhere**, which is the last way Draw
        could refuse to save what somebody had just drawn.  With no
        workspace -- the folder-could-not-be-made path -- and no
        folder named, the block goes into a directory of this
        dialog's own, which :meth:`values` then hands the run as its
        extra blocks folder.  It lasts as long as the dialog, which is
        as long as it needs to: the build that reads it is started
        from here.
        """
        if self._blocks is not None:
            return str(self._blocks)
        if self.bb_dir.text().strip():
            return self.bb_dir.text()
        if self._scratch is None:
            self._scratch = tempfile.mkdtemp(prefix="xtal-blocks-")
        return self._scratch

    def _reread(self) -> None:
        """A folder was named, so read everything again.

        The whole catalogue rather than the one folder that changed:
        a file in a later directory replaces one of PORMAKE's of the
        same name, so what is in the list depends on all of them.
        Half a second, and only when a path is edited.
        """
        name = self._topology.name if self._topology else ""
        self.catalog = self._catalog()
        self._count_denticity()
        self._fill_topologies()
        self._apply_filter()
        if not self._select(name):
            self.topologies.setCurrentRow(0)

    # -- the topology list ---------------------------------------------

    def _offers(self, topology) -> bool:
        """Whether this builder lists ``topology``: pacs is acs alone,
        supertetrahedra stand on a 4-connected 3-periodic net, and a
        linker set is worked out on the nets
        :func:`xtal.mof.merged.set_nets` records."""
        if self.MODE == "pacs":
            return topology.name == "acs"
        if self.MODE == "st":
            return (set(topology.coordinations) == {4}
                    and not topology.is_layer)
        if self.MODE == "sets":
            return topology.name in merged.set_nets()
        return True

    def _fill_topologies(self) -> None:
        self.topologies.clear()
        offered = [t for t in self.catalog.topologies()
                   if self._offers(t)]
        if self.MODE == "st":
            # The zeolites the decoration was measured on, first.
            offered.sort(key=lambda t: t.name not in ST_FIRST)
        for topology in offered:
            add_row(self.topologies,
                    f"{topology.name}    {topology.summary()}",
                    topology.facts(), topology.is_layer)
        self.search.count(self.topologies)

    def _apply_filter(self) -> None:
        self.search.narrow(self.topologies)

    def _select(self, name: str) -> bool:
        for index in range(self.topologies.count()):
            item = self.topologies.item(index)
            if item.data(Qt.UserRole) == name:
                self.topologies.setCurrentItem(item)
                self.topologies.scrollToItem(item)
                return True
        return False

    def _on_topology_changed(self, current, _previous=None) -> None:
        if current is None:
            return
        self._listed = self.catalog.topology(current.data(Qt.UserRole))
        self.net_links.set_references(_rcsr_page(self._listed))
        self.supertetrahedra.set_net(self.catalog, self._listed)
        if self.MODE == "st":
            # Straight to the decoration: showing the net listed first
            # built its rows only to throw them away.
            self.supertetrahedra.decorate.setChecked(True)
            if self.supertetrahedra.name():
                return
        self._show(self._listed)

    def _on_decoration(self, name: str) -> None:
        """The supertetrahedra section changed the net built on: its
        decoration, a window filled, or back to the net listed.  The
        rows keep their blocks where a slot of that number still takes
        them -- a trimer and a face survive a window being filled."""
        self._show(self.catalog.topology(name) if name else self._listed,
                   carry=True)

    def _show(self, topology, carry: bool = False) -> None:
        """Build on ``topology``: its picture, its rows."""
        kept = self._node_blocks() if carry else {}
        self._topology = topology
        self.net_preview.set_topology(topology)
        self._rebuild_slots()
        for row in self._rows:
            if not row.slot.is_edge and row.slot.key in kept:
                row.set_block(kept[row.slot.key])
        layered = topology.is_layer
        self.spacing.setEnabled(layered)
        self.offset.setEnabled(layered)

    # -- the slots -----------------------------------------------------

    def _rebuild_slots(self) -> None:
        """One row per slot, from the topology that was just picked.

        Thrown away and made again rather than updated: the number of
        rows and what each may contain both change with the topology,
        and a row left over from the previous net is a row whose
        contents no longer fit anything.

        Hidden before ``deleteLater``: the rows the dialog's
        constructor makes are let go from inside the menu's handler,
        and a deferred delete posted there is not delivered by the
        modal loop ``exec`` runs -- the old row's picture stayed on
        screen, a white box behind "Node 1, 6-connected".  Hidden and
        never unparented: a row with no parent belongs to its Python
        wrapper, which ``self._rows = []`` then destroys at once, from
        inside a signal of one of its own children and with the
        deferred delete still queued for it -- a segfault on Linux.
        """
        while self.slots_layout.count():
            item = self.slots_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._rows = []
        self._slots = ()
        try:
            slots = self._topology.slots()
        except Exception as exc:                    # noqa: BLE001
            self._refuse(f"{self._topology.name} cannot be built on: "
                         f"{exc}")
            return
        self._slots = slots
        roles = decorate.roles(self._topology)
        for slot in slots:
            # A filled net's trimer is 7- to 9-connected, and the
            # build makes that twin from the 6-c trimer picked here.
            also = ((6,) if roles.get(slot.key) == "trimer"
                    and slot.coordination > 6 else ())
            # Its search and denticity given before the combo is
            # filled, so 212 entries are added once a row, not twice.
            row = _SlotRow(slot, self.catalog, self._draw_into(),
                           self.slots_box, also=also,
                           composition=self.composition.text(),
                           denticity=self._denticity(),
                           only=self._only(slot))
            row.drawn.connect(self._on_block_drawn)
            row.changed.connect(self._on_row_changed)
            self.slots_layout.addWidget(row)
            self._rows.append(row)
        # So that one row does not stretch to fill a box sized for
        # five: a net with two node types and one edge type is the
        # common case and its rows belong at the top.
        self.slots_layout.addStretch(1)
        self._describe(slots)
        self._update_ends()
        self._update_partition()

    def _only(self, slot) -> frozenset | None:
        """The catalogue blocks a slot may offer, or ``None`` for every
        one that fits its count.  pacs's trimer row offers only the
        trimers a partitioned build can take
        (:func:`xtal.mof.partition.compatible_nodes`): the other 200
        six-connected blocks are refused at Build.  What is drawn on
        the row is offered whatever it is."""
        if self.MODE != "pacs" or slot.is_edge:
            return None
        from xtal.mof import partition

        return frozenset(n.name for n in
                         partition.compatible_nodes(self.catalog))

    def _on_row_changed(self) -> None:
        """A row's block changed: on a decorated net, the same block
        in every other trimer or face slot when that is asked for."""
        row = self.sender()
        if (not self._propagating and isinstance(row, _SlotRow)
                and self.supertetrahedra.same_blocks()):
            roles = decorate.roles(self._topology)
            role = roles.get(row.slot.key)
            if role in ("trimer", "face") and not row.slot.is_edge:
                self._propagating = True
                try:
                    for other in self._rows:
                        if (other is not row and not other.slot.is_edge
                                and roles.get(other.slot.key) == role):
                            other.set_block(row.block())
                finally:
                    self._propagating = False
        if not self._propagating:
            self._update_ends()
            self._update_partition()

    def _update_ends(self) -> None:
        """Grey what cannot be joined in every row, and say what the
        blocks already chosen cannot be.

        **Nothing is changed but what was clicked.**  A metal chosen
        over a carbon linker leaves that linker in its row, greyed and
        with the reason under it, and Build waits: taken off instead,
        going back to the cluster would have lost it.
        """
        chosen = {row.slot.key: row.chosen() for row in self._rows}
        nodes = {row.slot.key: chosen[row.slot.key]
                 for row in self._rows if not row.slot.is_edge}
        edges = {row.slot.key: chosen[row.slot.key]
                 for row in self._rows
                 if row.slot.is_edge and chosen[row.slot.key]}
        linkers = {b.ends for b in self.catalog.fitting(2)}
        for row in self._rows:
            row.set_barred(barred(row.slot, self._slots, nodes, linkers))
        name = self._topology.name
        why = refusal(name, self._slots, nodes, edges)
        for row in self._rows:
            # Under the linker row whose joint it is: every joint is
            # one edge's.
            row.say(refusal(name, (row.slot,), nodes, edges)
                    if why and row.slot.is_edge else "")
        stuck = [row.slot.label for row in self._rows
                 if not row.problem.isHidden()]
        self.waiting.setText(
            f"Nothing can be built yet: {', '.join(stuck)} cannot be "
            f"joined.")
        self.waiting.setVisible(bool(why))
        self.build_button.setEnabled(not why)
        self.build_button.setToolTip(why)

    def _update_partition(self) -> None:
        """Tell the partition and linker-set sections what is chosen
        above them."""
        # Only the section this entry shows: a linker set's plan scans
        # the net's free coordinates, 4 s on mtn-st, and the
        # supertetrahedra builder was paying it on every click for a
        # section nobody could see.
        if self.MODE == "pacs":
            node = next((r.block() for r in self._rows
                         if not r.slot.is_edge), "")
            linker = next((r.block() for r in self._rows
                           if r.slot.is_edge), "")
            self.partition.set_framework(
                self.catalog,
                self._topology.name if self._topology else "",
                node, linker)
        elif self.MODE == "sets":
            self.linker_sets.set_framework(self.catalog, self._topology,
                                           self._node_blocks())
        elif self.MODE == "st":
            self.supertetrahedra.set_blocks(self._topology,
                                            self._node_blocks())

    def _node_blocks(self) -> dict:
        return {r.slot.key: r.block() for r in self._rows
                if not r.slot.is_edge}

    def _use_node(self, name: str) -> None:
        """A compatible node was clicked: on acs, in the node row."""
        if self._topology is None or self._topology.name != "acs":
            self._select("acs")
        for row in self._rows:
            if not row.slot.is_edge:
                row.set_block(name)
                return

    def _use_linker(self, name: str) -> None:
        """A suggested linker was clicked: put it on the edge row.

        A generated one is not a block yet, so it is built and written
        where a drawn block would be, and every row reread -- the same
        path as :meth:`_on_block_drawn`.
        """
        if not self._ensure_block(name):
            return
        for row in self._rows:
            if row.slot.is_edge:
                row.set_block(name)
                return

    def _use_block(self, key: int, name: str) -> None:
        """A linker set's block was clicked: in its node row."""
        if not self._ensure_block(name):
            return
        for row in self._rows:
            if not row.slot.is_edge and row.slot.key == key:
                row.set_block(name)
                return

    def _ensure_block(self, name: str) -> bool:
        """Whether ``name`` is a block, writing a generated one where a
        drawn block would go and rereading every row if it was not."""
        from xtal.mof import linkers

        try:
            self.catalog.building_block(name)
            return True
        except Exception:                           # noqa: BLE001
            made = linkers.generated(name)
            if made is None:
                return False
            linkers.write_block(made, self._draw_into())
            self.catalog = self._catalog()
            for row in self._rows:
                row.refresh(self.catalog)
            return True

    def _refuse(self, why: str) -> None:
        self.details.setText(
            f"<b>{self._topology.name}</b><br>{why}")
        self.waiting.hide()
        self.build_button.setEnabled(False)
        self.build_button.setToolTip("")

    def _apply_composition(self, text: str) -> None:
        for row in self._rows:
            row.set_composition(text)

    def _on_block_drawn(self, name: str) -> None:
        """A block was sketched and written from inside one row.

        Every row is reread and not only the one that asked: a block
        fits every slot of its own coordination, so a linker drawn
        for one edge belongs, just as much, in every other edge row
        of the same net.  The row that asked gets it selected as
        well -- drawing a node for an empty slot and then having to
        find it in a combo box afterwards would be the "with nothing
        further clicked" rule broken for the one feature that most
        wants it.
        """
        self.catalog = self._catalog()
        self._count_denticity()
        sender = self.sender()
        for row in self._rows:
            row.refresh(self.catalog)
        if isinstance(sender, _SlotRow):
            sender.set_block(name)
        # The tree behind this dialog is now out of date, and it will
        # not be refreshed by the build if the build is cancelled --
        # which is exactly what somebody who came here to draw a block
        # is about to do.
        refresh = getattr(self.parent(), "refresh_workspace", None)
        if refresh is not None:
            refresh()

    def _describe(self, slots) -> None:
        topology = self._topology
        net = topology.net()
        lines = [f"<b>{topology.name}</b> &nbsp; {topology.group}",
                 f"{net.n_vertices} vertices and {len(net.edges)} "
                 f"edges in the cell"]
        roles = decorate.roles(topology)
        for index, coordination in enumerate(topology.coordinations):
            colour = ORBIT_COLORS[index % len(ORBIT_COLORS)].name()
            lines.append(
                f"<span style='color:{colour}'>&#9679;</span> "
                f"node {index + 1}: {coordination}-connected"
                f"{_role(roles.get(index), coordination)}")
        edges = [s for s in slots if s.is_edge]
        lines.append(f"{len(edges)} kind(s) of edge")
        if topology.is_layer:
            lines.append("a layer: its sheets are stacked at the "
                         "spacing below")
        self.details.setText("<br>".join(lines))

    def _engine(self) -> tuple[str, dict]:
        """The Force Field panel's engine and its options: this dialog
        reads one and never configures one, as a scan does."""
        name = panel_engine(self.parent())
        return name, panel_options(self.parent(), name)

    def _on_orientation(self, *_args) -> None:
        """The two rows only *By energy* reads, greyed for the others
        and not hidden, as the layer rows are."""
        by_energy = self.orientation.currentData() == ENERGY
        self.angle_step.setEnabled(by_energy)
        self.engine_line.setEnabled(by_energy)
        name, options = self._engine()
        entry = ENGINES.get(name)
        options = entry.coerce(options)
        ready = entry.availability(**options)
        text = f"{said(name, options)}, the Force Field panel's engine"
        if not ready.ok:
            reason = ready.reason or f"{entry.label} is not available"
            text = (f"{reason}.  The clearance between linkers will "
                    f"rank them instead")
        self.engine_line.setText(text)
        # A form row is as high as the label's hint, which is worked
        # out at a width of its own choosing: a reason two lines long
        # was drawn in one line's height, cut top and bottom.
        self.engine_line.setMinimumHeight(
            self.engine_line.heightForWidth(_ENGINE_LINE))

    # -- values --------------------------------------------------------

    def _restore(self, given: dict) -> None:
        """Show what was picked last time, as far as it still fits.

        A saved set names a topology and some blocks, and the blocks
        only mean anything against that topology -- so the topology is
        selected first, which rebuilds the rows, and then each row is
        told what it held.  A block that no longer fits its slot is
        left out rather than refused: the parameters outlive the
        catalogue they were chosen from.
        """
        self.repeat.setText(str(given.get("repeat") or ""))
        self.spacing.setText(str(given.get("spacing") or ""))
        self.offset.setText(str(given.get("offset") or ""))
        try:
            fold = int(given.get("interpenetration") or 1)
        except (TypeError, ValueError):
            fold = 1
        self.interpenetration.setValue(fold)
        wanted_rule = str(given.get("orientation") or "")
        at = self.orientation.findData(wanted_rule)
        if at < 0:
            at = self.orientation.findData(_ORIENTATIONS.default)
        self.orientation.setCurrentIndex(max(at, 0))
        self.angle_step.setValue(float(given.get("angle_step")
                                       or _ANGLE_STEP.default))
        self._on_orientation()
        # Folded away unless last time's answer was not the default:
        # a 2x2x2 repeat hidden under a closed arrow builds eight
        # times the cell nobody remembers asking for.  The default by
        # name and never by position -- the rules were reordered when
        # `consistent` became it.
        self.how_fold.set_open(
            bool(self.repeat.text().strip(" 1x") or
                 self.spacing.text() or self.offset.text())
            or fold > 1
            or self.orientation.currentData() != _ORIENTATIONS.default)
        wanted = str((not self._fresh and given.get("topology"))
                     or self.FIRST)
        # A net re-embedded for a linker set is listed as its parent,
        # and so is a net decorated with supertetrahedra.
        moved = merged.parse(wanted)
        spelled = decorate.parse(wanted)
        listed = (moved[0] if moved else
                  spelled[0] if spelled else wanted)
        if not self._select(listed) and not self._select(self.FIRST):
            self.topologies.setCurrentRow(0)
        built_on = listed
        if (spelled and self.MODE == "st"
                and self.supertetrahedra.set_value(wanted)):
            built_on = wanted
            self.st_fold.set_open(True)
        elif self.MODE == "st" and self._topology is not None:
            # Decorated as it was picked: the rows are its own.
            built_on = self._topology.name
        nodes, edges = given.get("nodes", ""), given.get("edges", "")
        if self._fresh and not nodes and not edges:
            nodes, edges = self.FIRST_BLOCKS
        try:
            request = BuildRequest.parse(built_on, nodes, edges)
        except Exception:                           # noqa: BLE001
            return
        if self._topology is None or self._topology.name != built_on:
            return
        for row in self._rows:
            row.set_block(request.block_for(row.slot))
        if moved and self.MODE == "sets":
            self.linker_sets.adopt(wanted, self._node_blocks())
            self.sets_fold.set_open(True)
            self._update_partition()
        if self.MODE == "pacs":
            self.partition.set_value(str(given.get("partition") or ""))

    def values(self) -> dict:
        nodes, edges = [], []
        for row in self._rows:
            chosen = row.block()
            if not chosen:
                continue
            (edges if row.slot.is_edge else nodes).append(
                f"{row.slot.token}={chosen}")
        name = self._topology.name if self._topology else ""
        if self.MODE == "sets":
            name = (self.linker_sets.embedded(name, self._node_blocks())
                    or name)
        engine, options = self._engine()
        values = self.action.coerce({
            "topology": name,
            "nodes": ",".join(nodes),
            "edges": ",".join(edges),
            "repeat": self.repeat.text().strip() or "1x1x1",
            "orientation": self.orientation.currentData(),
            "angle_step": self.angle_step.value(),
            "engine": engine,
            "interpenetration": self.interpenetration.value(),
            "partition": (self.partition.value()
                          if self.MODE == "pacs" else ""),
            # Only for a layer net, so that a spacing typed while hcb
            # was selected does not follow the user to pcu and get
            # the build refused for a box they can no longer edit.
            "spacing": self._stacking(self.spacing),
            "offset": self._stacking(self.offset),
            "topology_dir": self.topology_dir.text(),
            # The scratch folder only ever exists when there was no
            # workspace and no folder named, which is exactly when the
            # run would otherwise have nowhere to read a drawn block
            # from.  It never overwrites a folder the user typed.
            "bb_dir": self.bb_dir.text() or (self._scratch or ""),
        })
        if values["orientation"] == ENERGY:
            # Beside the declared ones: which options there are is the
            # engine's to say, as in a scan.
            values["engine_options"] = options
        return values

    def _stacking(self, edit: QLineEdit) -> str:
        if self._topology is None or not self._topology.is_layer:
            return ""
        return edit.text().strip()

    def accept(self) -> None:
        if self._settings is not None:
            self._settings.mof_topology_dir = self.topology_dir.text()
            self._settings.mof_bb_dir = self.bb_dir.text()
        super().accept()

    @classmethod
    def ask(cls, module, action, parent=None, initial=None):
        """The values to run with, or ``None`` if it was cancelled.

        The same contract as
        :meth:`xtalapp.dialogs.module_form.ModuleDialog.ask`, which is
        the whole of what ``Action.dialog`` promises.
        """
        with answered(cls(module, action, parent, initial)) as dialog:
            if dialog.exec() != QDialog.Accepted:
                return None
            return dialog.values()


class PacsBuildDialog(MofBuildDialog):
    """A pore-partitioned MOF: an M3O trimer and a linker on acs, and a
    pyridyl partitioner in its channels (nia-d)."""

    MODE = "pacs"
    FIRST = "acs"
    FIRST_BLOCKS = ("N589", "E14")
    SOURCES = PACS


class SupertetrahedraBuildDialog(MofBuildDialog):
    """A zeolitic MOF: any 4-connected net built of supertetrahedra,
    its windows filled or left open."""

    MODE = "st"
    FIRST = "sod"
    FIRST_BLOCKS = ("0=N589,1=N10", "")
    SOURCES = SUPERTETRAHEDRA


class LinkerSetBuildDialog(MofBuildDialog):
    """A mixed-linker MOF: a net with more than one kind of edge round
    one cluster (sph, a merged net), and a set of linkers that closes
    every edge at one scale."""

    MODE = "sets"
    FIRST = "sph"
    FIRST_BLOCKS = ("0=N573,1=N10,2=N419", "")
    SOURCES = MERGED_NETS


# ======================================================================
#  ONE SLOT
# ======================================================================

#: The block a node slot of each count starts on when nothing chose
#: one.  Taken from the top of the list it was a polydentate block --
#: ``MFU4l_Kuratowski`` sorts first of the six-connected -- on every
#: net a dialog opened that its entry did not name blocks for.
DEFAULT_NODES = {6: "N589"}

#: The picker's groups, one per kind of end, in the order listed.
#: PORMAKE's own first, where every block chosen before PORMAKE2's
#: were there still is.
GROUPS = {"carbon": "Joined by carbon ends",
          "metal": "Single metal",
          "donor": "Joined by donor atoms"}


class _SlotRow(QWidget):
    """What goes in one slot: a label, a choice, and a picture.

    The choice offers only the blocks that fit -- a six-connected slot
    takes a block with six connection points and nothing else fits it
    at all -- because a list that offers the 657 that do not fit is a
    list whose every wrong answer is refused after the fact.  "Draw
    a building block whose connectivity matches this slot" is the
    same rule stated the other way round, and is why the button that
    draws one lives on this row rather than somewhere general: the
    dialog that opens already knows the number to check against.

    The blocks come in three groups, by what they are joined by
    (:data:`GROUPS`), and *Joined by* narrows the row to one of them.
    It is the row's own and not the dialog's, because a framework of
    single metals wants metals in one row and donor atoms in the next.
    What cannot be joined to the rows above is greyed, with the reason
    as its tooltip (:mod:`xtal.mof.ends`).
    """

    #: A block was drawn and written for this row -- the name it was
    #: saved under, PORMAKE's key for it and the file's own stem.
    drawn = Signal(str)                              # noqa: N815
    #: The block in this row changed.
    changed = Signal()                               # noqa: N815

    def __init__(self, slot, catalog: Catalog, folder: str = "",
                 parent=None, also: tuple = (), composition: str = "",
                 denticity: tuple = (True, True),
                 only: frozenset | None = None):
        super().__init__(parent)
        self.slot = slot
        #: The catalogue blocks offered, or ``None`` for all that fit;
        #: one drawn into :attr:`folder` is offered either way.
        self.only = only
        #: Other connection counts this slot offers: a filled net's
        #: trimer slot takes the 6-c trimer its twin is made from.
        self.also = tuple(also)
        self.folder = str(folder or "")
        self._catalog = catalog
        self._composition = str(composition or "")
        self._denticity = (bool(denticity[0]), bool(denticity[1]))
        #: Kind of end -> why this row cannot take it, from the dialog.
        self._barred: dict[str, str] = {}
        #: Kind of end -> its entries in the combo; ``""`` is "no
        #: linker".
        self._entries: dict[str, list[int]] = {}
        #: The chosen block, where the search does not match it.
        self._aside = ""
        self.combo = QComboBox(self)
        # As wide as the row gives it, not as its longest entry: 212
        # entries held every builder's rows at 715 px, past the
        # dialog's width on a laptop.
        self.combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(16)
        self.draw_button = QPushButton("Draw...", self)
        self.draw_button.setToolTip(
            "Sketch a new building block for this slot -- checked "
            "against its connectivity before it can be saved")
        self.draw_button.clicked.connect(self._draw)
        # Fixed, not expanding: three slot rows sharing a scroll area
        # should each be a picture and a combo box, not a third of
        # whatever height the dialog happens to be.
        self.preview = BlockPreview(self, minimum=(190, 140))
        self.preview.setFixedSize(190, 140)
        self.combo.currentIndexChanged.connect(self._on_changed)

        self.joined_by = QComboBox(self)
        self.joined_by.addItem("Any ends", "")
        for kind, name in ENDS.items():
            if kind != "metal" or not slot.is_edge:
                self.joined_by.addItem(name.capitalize(), kind)
        self.joined_by.setToolTip(
            "List only the blocks joined one way.  Carbon ends join "
            "carbon ends; donor atoms bind a single metal.")
        self.joined_by.currentIndexChanged.connect(self._rebuild)

        heading = QLabel(f"<b>{slot.label}</b>", self)
        self.count = QLabel(self)
        set_tone(self.count, HINT)
        self.problem = QLabel(self)
        self.problem.setWordWrap(True)
        set_tone(self.problem, WARNING)
        self.problem.hide()

        picker = QHBoxLayout()
        picker.setContentsMargins(0, 0, 0, 0)
        picker.addWidget(self.combo, 1)
        picker.addWidget(self.joined_by)
        picker.addWidget(self.draw_button)

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 4, 0, 4)
        grid.addWidget(heading, 0, 0)
        grid.addLayout(picker, 1, 0)
        grid.addWidget(self.count, 2, 0)
        grid.addWidget(self.problem, 3, 0)
        grid.addWidget(self.preview, 0, 1, 4, 1)
        grid.setColumnStretch(0, 1)
        self._rebuild()

    def _fitting(self) -> list:
        """Every block that fits this slot: the coordination rule
        (:meth:`Catalog.fitting`) and :attr:`only`."""
        found = list(self._catalog.fitting(self.slot.coordination))
        for count in self.also:
            found += self._catalog.fitting(count)
        if self.only is not None:
            found = [b for b in found
                     if b.name in self.only or self._drawn_here(b)]
        return found

    def _narrowed(self, found: list) -> list:
        """Those of ``found`` that answer the search box, the denticity
        boxes and *Joined by*: "offer only what could be right", as the
        coordination rule is."""
        kind = self.joined_by.currentData()
        if kind:
            found = [b for b in found if b.ends == kind]
        mono, poly = self._denticity
        if not (mono and poly):
            found = [b for b in found if b.is_polydentate == poly]
        query = self._composition.strip()
        if query:
            found = [b for b in found if matches_search(b, query)]
        return found

    def shown_smiles(self) -> str:
        """The block in the picture as a starred SMILES, for Draw to
        start from; ``""`` for none, or one RDKit cannot write."""
        from xtal.build.chem import block_smiles

        name = self.block()
        if not name:
            return ""
        try:
            block = self._catalog.building_block(name)
        except Exception:                           # noqa: BLE001
            return ""
        return block_smiles(block.symbols, block.bonds)

    def _drawn_here(self, block) -> bool:
        if not self.folder:
            return False
        try:
            return Path(block.path).resolve().is_relative_to(
                Path(self.folder).resolve())
        except (OSError, TypeError, ValueError):
            return False

    def _on_changed(self, *_args) -> None:
        self.preview.set_block(self.chosen())
        self.changed.emit()

    def block(self) -> str:
        return str(self.combo.currentData() or "")

    def chosen(self):
        """The block itself, read from this row's own catalogue, or
        ``None``."""
        name = self.block()
        return self._catalog.building_block(name) if name else None

    def set_block(self, name: str) -> bool:
        index = self.combo.findData(str(name or ""))
        if index < 0 and str(name).startswith("v2:"):
            # The paper's name, as a command line may have spelled it.
            try:
                index = self.combo.findData(
                    self._catalog.building_block(name).name)
            except CatalogError:
                pass
        if index >= 0:
            self.combo.setCurrentIndex(index)
        return index >= 0

    def _rebuild(self, *_args) -> None:
        """Repopulate the combo from :meth:`_fitting`, keeping
        whatever was chosen if it still fits.

        **Kept though the search no longer matches it**, at the top of
        the list: ``azolate`` typed for the linker used to empty the
        zinc out of the node row, which no azolate is, so two rows
        could not be searched for one after the other.

        The one place the combo is ever filled, called from
        construction and from every reason the fitting list can
        change: a folder edited, a block drawn, or the composition
        search box typed into.  Rebuilt rather than diffed -- 210
        combo entries is nothing to repopulate, and a diff would be
        more code for a saving nobody would see.
        """
        kept = self.block()
        fits = self._fitting()
        fitting = _ordered(self._narrowed(fits))
        shown = {b.name for b in fitting}
        self.combo.blockSignals(True)
        self.combo.clear()
        self._entries = {}
        if self.slot.is_edge:
            # A net has edges whether or not anything is put on them,
            # and PORMAKE builds an empty one as a direct bond between
            # the two nodes.  That is a real answer -- it is what a
            # framework with no linker is -- so it is offered rather
            # than reached by leaving a box blank.
            self.combo.addItem(NO_LINKER, "")
            self._entries[""] = [0]
        self._aside = next((b.name for b in fits if b.name == kept
                            and kept not in shown), "")
        if self._aside:
            self._head("Chosen, and not in this search")
            self._add(self._catalog.building_block(kept))
        group = None
        for block in fitting:
            if block.ends != group:
                group = block.ends
                self._head(GROUPS[group])
            self._add(block)
        self._grey(self._barred)
        self.combo.blockSignals(False)
        if not kept and not self.slot.is_edge:
            kept = self._default(fitting)
        if not self.set_block(kept):
            # Not the first entry, which is a group's name.
            self.combo.setCurrentIndex(-1)
        self.joined_by.setVisible(
            len({b.ends for b in fits}) > 1
            or bool(self.joined_by.currentData()))
        self._on_changed()

    def _head(self, title: str) -> None:
        """The name of a group, which is no choice."""
        self.combo.addItem(title)
        at = self.combo.count() - 1
        set_choice_enabled(self.combo, at, False)
        font = self.combo.font()
        font.setBold(True)
        self.combo.setItemData(at, font, Qt.FontRole)

    def _add(self, block) -> None:
        self.combo.addItem(_line(block), block.name)
        self._entries.setdefault(block.ends, []).append(
            self.combo.count() - 1)

    def set_barred(self, why: dict) -> None:
        """Grey the kinds of end in ``why``, each with its reason."""
        changed = {kind for kind in (*ENDS, "")
                   if why.get(kind) != self._barred.get(kind)}
        if changed:
            self._barred = dict(why)
            self.combo.blockSignals(True)
            self._grey(changed)
            self.combo.blockSignals(False)

    def _grey(self, kinds) -> None:
        """Make the entries of these kinds what :attr:`_barred` says,
        and count what is left.  Only these: greying 580 entries again
        at every click was most of what a click cost."""
        for kind in kinds:
            why = self._barred.get(kind)
            for at in self._entries.get(kind, ()):
                set_choice_enabled(self.combo, at, not why)
                self.combo.setItemData(at, why, Qt.ToolTipRole)
        counts = {kind: len(at) for kind, at in self._entries.items()
                  if kind}
        if self._aside:
            counts[self._catalog.building_block(self._aside).ends] -= 1
        fit = sum(counts.values())
        joined = sum(n for kind, n in counts.items()
                     if kind not in self._barred)
        said = f"{fit} block(s) fit"
        if joined < fit:
            said += f", {joined} can be joined"
        if self._aside:
            said += ", besides the one chosen"
        self.count.setText(said)

    def say(self, problem: str) -> None:
        """Why the blocks chosen cannot meet across this edge."""
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))

    def _default(self, fitting) -> str:
        """What a node row starts on: :data:`DEFAULT_NODES` where it is
        offered, else the first monodentate carbon-ended block, else
        the first.  Carbon-ended, because PORMAKE2's ``M1`` sorts
        ahead of every cluster and meets none of PORMAKE's linkers."""
        fitting = [b for b in fitting if b.ends not in self._barred]
        names = [b.name for b in fitting]
        chosen = DEFAULT_NODES.get(self.slot.coordination)
        if chosen in names:
            return chosen
        mono = next((b.name for b in fitting
                     if not b.is_polydentate and b.ends == "carbon"), "")
        return mono or (names[0] if names else "")

    def refresh(self, catalog: Catalog) -> None:
        """Reread against a catalogue that has changed -- a folder
        was edited, or a block was just drawn."""
        self._catalog = catalog
        self._rebuild()

    def set_composition(self, query: str) -> None:
        """Narrow the combo to blocks whose composition answers
        *query* -- see :func:`xtal.mof.catalog.matches_composition`."""
        self._composition = str(query or "")
        self._rebuild()

    def set_denticity(self, mono: bool, poly: bool,
                      rebuild: bool = True) -> None:
        """Offer monodentate blocks, polydentate ones, or both."""
        self._denticity = (bool(mono), bool(poly))
        if rebuild:
            self._rebuild()

    def _draw(self) -> None:
        from xtalapp.dialogs.draw_block import DrawBlockDialog
        written = DrawBlockDialog.ask(self.slot, self.folder, self,
                                      smiles=self.shown_smiles())
        if written is not None:
            self.drawn.emit(written.stem)


def _role(role: str | None, coordination: int) -> str:
    """What a decorated net's node is, after its count."""
    if role == "trimer":
        return (" -- an M3O trimer" if coordination == 6 else
                f" -- an M3O trimer, {coordination - 6} open site(s) "
                f"taken: pick the 6-connected one")
    if role == "face":
        return " -- a supertetrahedron's face"
    if role:
        return f" -- fills the {role}s"
    return ""


def _rcsr_page(topology) -> tuple:
    """The RCSR's page for this net, or nothing where it has none."""
    from xtal.analysis import rcsr

    try:
        entry = rcsr.nets()[topology.name]
    except KeyError:
        return ()
    return (rcsr_net(entry.name, entry.dimension),)


def _ordered(blocks) -> list:
    """By group (:data:`GROUPS`), then metals first, then by name, the
    numbers in a name counted; the single metals whose shape is held
    come ahead of PORMAKE2's, whose angles are the net's.

    A node slot is nearly always a metal cluster and an edge slot
    nearly always is not, so putting the metals at the top of both
    lists puts the likely answer where it can be found -- and, in a
    list of 210, "likely" is worth a great deal.  PORMAKE names its
    blocks N1 to N719, and sorted as text N10 and N100 come before
    N2, so a block looked for by its number is not where it should be.
    """
    groups = list(GROUPS)
    return sorted(blocks, key=lambda b: (
        groups.index(b.ends), not b.has_metal,
        b.ends == "metal" and not metal_nodes.is_held(b),
        _natural(b.name)))


def _line(block) -> str:
    """A block in a row's list: its name, what it is joined by, and
    what it is made of."""
    if block.ends == "metal":
        return f"{block.name}    {metal_nodes.label(block)}"
    ends = ENDS[block.ends]
    roles = ", ".join(role_names(block)) if block.ends == "donor" else ""
    if roles:
        ends = f"{ends} ({roles})"
    return f"{block.name}    {block.summary()}  ·  {ends}"


def _natural(name: str) -> tuple:
    """*name* split so its digit runs compare as numbers."""
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part)
                 for part in re.split(r"(\d+)", name) if part)


class _FolderEdit(QWidget):
    """A directory, and the button nobody wants to type one without."""

    changed = Signal()

    def __init__(self, title: str, parent=None, initial: str = ""):
        super().__init__(parent)
        self.label = QLabel(title, parent)
        self.edit = QLineEdit(str(initial or ""), self)
        self.edit.setPlaceholderText(
            "a folder of your own files, read alongside PORMAKE's")
        self.edit.editingFinished.connect(self.changed)
        button = QPushButton("Browse...", self)
        button.clicked.connect(self._browse)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.edit, 1)
        layout.addWidget(button)

    def _browse(self) -> None:                      # pragma: no cover
        chosen = QFileDialog.getExistingDirectory(
            self, self.label.text(), self.edit.text() or
            str(Path.home()))
        if chosen:
            self.edit.setText(chosen)
            self.changed.emit()

    def text(self) -> str:
        return self.edit.text().strip()
