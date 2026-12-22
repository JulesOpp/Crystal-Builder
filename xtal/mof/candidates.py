"""
xtal.mof.candidates
===================
The frameworks a synthesis forecast names, put together from the
catalogue and tried with the builder.

:mod:`xtal.mof.precedent` says which nodes and nets the nearest
published syntheses formed; this turns that into builds.  Three steps,
each a function a test can call alone:

* **the linker as a block** (:mod:`xtal.mof.typed_linker`): its
  connection points where its donors meet the metal.  A carboxylate is
  the node's in this catalogue -- PORMAKE's N16 is Zn4O(CO2)6 and its
  E14 is the phenylene between -- and so are a pyrazolate and a
  tetrazolate ring; a pyridyl or an imidazolate is the linker's own,
  with a point on each nitrogen.  Two points make an edge; three or
  more make an organic node, as BTC is in HKUST-1, joined to the metal
  directly;
* **the candidates** (:func:`plan`): each voted net the catalogue has,
  with each voted node, filled with catalogue clusters whose metals are
  exactly the node's (``Zr6``), whose connections are the slot's and
  whose every donor is the linker's -- or, for a donor that meets one
  metal at a time, with that metal alone in the slot's own shape, a
  tetrahedron on sod and a square on sql.  Ranked by the product of the
  two shares, which is the vote's own estimate of the pair, with a node
  that cannot hold the salt's oxidation state after every one that can
  (:mod:`xtal.mof.oxidation`).  Two are tried that no vote for a net
  names, each saying so: a chain of one metal (:func:`_rod`), which
  MOFid takes apart, and a 12-connected cluster on fcu
  (:func:`_on_fcu`);
* **the trial** (:func:`attempt`): each built in rank order until the
  time runs out, and kept only if the builder reads back the net it
  was asked for.

A build that comes out is a starting geometry on a net the precedents
made with these metals and this linker -- not a prediction that it is
the phase that forms, and the report says so.
"""

from __future__ import annotations

import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from xtal.mof import analogue, oxidation, precedent
from xtal.mof import typed_linker as tl
from xtal.mof.typed_linker import LinkerBlock, linker_block, write_linker

#: Voted nets and nodes considered, best first.  Past five of either
#: the shares are a few percent each, and the product of two is noise.
NETS = 5
NODES = 5

#: Catalogue blocks tried for one node in one slot.  The plain
#: carboxylate clusters come first, and two of them are usually two
#: drawings of the same cluster (N14 and N15 are both Zr6(CO2)6).
BLOCKS = 2

#: Seconds of test-building before the rest are listed untried.  A
#: build is about a second on pcu, fcu or tbo; naming what came out is
#: the slow half on an unusual net.
BUDGET = 30.0

#: The shipped rod family of M(pz)2 chains, the pattern its rods go on
#: and the net its points of extension are read back as.
PYRAZOLATE_ROD = "MBDP"
ROD_PATTERN = "sql"
ROD_NET = "snp"

#: Where a 12-connected cluster goes that fits no voted net: UiO-66's
#: net and MIL-125's.
CLOSE_PACKED = "fcu"


# ======================================================================
#  THE CANDIDATES
# ======================================================================

@dataclass(frozen=True)
class Candidate:
    """One framework to try: a net, a block per slot, and why."""

    net: str
    nodes: tuple[tuple[int, str], ...]      # (node type, block)
    edge: str                               # "" for nodes joined
    node: str                               # the voted node, "Zr6"
    #: Net share x node share; ``None`` where the net is not the
    #: vote's, which has no share to multiply.
    score: float | None
    #: Why the metal source cannot be this node's metal as it stands,
    #: ``holds Fe at +2 at most, and FeCl3 is +3``, or ``""``.
    mismatch: str = ""
    #: Where the net came from when it was not the vote, as a clause.
    basis: str = ""
    #: The shipped rod to build instead of nodes on a net, or ``""``.
    rod: str = ""

    def request(self):
        from xtal.mof.build import BuildRequest

        if self.rod:
            from xtal.mof.rodbuild import RodRequest

            return RodRequest(self.rod, self.net, self.edge)
        nodes = ",".join(f"{k}={name}" for k, name in self.nodes)
        return BuildRequest.parse(self.net, nodes, self.edge)

    @property
    def swapped(self) -> str:
        """Which of its nodes is another metal's cluster, or ``""``."""
        return "; ".join(dict.fromkeys(
            said for _, name in self.nodes
            if (said := analogue.said(name))))

    @property
    def filled(self) -> str:
        """What its slots hold, for a row: ``0=N17``, ``rod=MBDP_Zn``."""
        if self.rod:
            return f"rod={self.rod}"
        return ", ".join(f"{k}={n}" for k, n in self.nodes)

    @property
    def action(self) -> str:
        """The ``xtal run`` action that builds it again."""
        return "mof.rod" if self.rod else "mof.build"

    @property
    def spelled(self) -> str:
        """The parameters :attr:`action` builds it again from."""
        if self.rod:
            return (f"-p rod={self.rod} -p pattern={self.net} "
                    f"-p linker={self.edge}")
        nodes = ",".join(f"{k}={name}" for k, name in self.nodes)
        parts = [f"topology={self.net}", f"nodes={nodes}"]
        if self.edge:
            parts.append(f"edges={self.edge}")
        return " ".join(f"-p {p}" for p in parts)


@dataclass(frozen=True)
class Skipped:
    """A voted net or node nothing could be built for, and why."""

    what: str
    why: str


def metals_of(composition: dict) -> dict:
    return {s: n for s, n in composition.items()
            if s not in precedent.NONMETALS}


def node_metals(formula: str) -> dict:
    """``Zr6`` as ``{'Zr': 6}``; ``CuZn`` as one of each."""
    import re

    return {s: int(n or 1)
            for s, n in re.findall(r"([A-Z][a-z]?)(\d*)", formula)}


#: What a plain cluster holds of each donor, per connection: the atoms
#: of the ring or the carboxylate carbon, and where its point hangs --
#: an atom, or two for a fused triazolate's.  A carboxylate's oxygens
#: are not counted, being indistinguishable from the cluster's own.
_HELD = {
    tl.CARBOXYLATE: ({"C": 1}, 1),
    tl.PYRAZOLATE: ({"C": 3, "N": 2}, 1),
    tl.TETRAZOLATE: ({"C": 1, "N": 4}, 1),
    tl.TRIAZOLATE: ({"C": 2, "N": 3}, 2),
}


def is_plain(block, donor: str = tl.CARBOXYLATE) -> bool:
    """Whether a cluster is metals, what bridges them, and one
    ``donor`` per connection -- the node such a linker meets.  Others
    with the right metals carry pyridines or porphyrins of their own,
    which the typed linker is not."""
    held, members = _HELD[donor]
    n, composition = block.n_connections, block.composition
    if any(composition.get(s, 0) != n * held.get(s, 0)
           for s in ("C", "N")):
        return False
    found = block.members.values()
    if any(len(m) != members for m in found):
        return False
    if donor == tl.CARBOXYLATE or members == 2:
        return True
    # C3N2 is an imidazole as well, and C1N4 could be four cyanamides:
    # the point hangs off the carbon its ring says.
    return all(_hangs_off(block, m[0]) == donor for m in found)


def _hangs_off(block, atom: int) -> str:
    """The azolate ring whose outermost carbon ``atom`` is, read off
    the block's bonds."""
    symbols = block.symbols
    near: dict[int, set] = {}
    for i, j in block.bond_pairs():
        near.setdefault(i, set()).add(j)
        near.setdefault(j, set()).add(i)

    def ring(i):
        return sorted(k for k in near.get(i, ())
                      if symbols[k] in ("C", "N"))

    flanks = ring(atom)
    beside = "".join(symbols[f] for f in flanks)
    # One step past the flanks, the two atoms that close a five-ring.
    far = [[k for k in ring(f) if k != atom and symbols[k] == "N"]
           for f in flanks]
    closed = len(far) == 2 and any(
        b in near.get(a, ()) for a in far[0] for b in far[1])
    if not closed:
        return ""
    return {"NN": tl.TETRAZOLATE, "CC": tl.PYRAZOLATE}.get(beside, "")


def node_blocks(catalog, metals: dict, coordination: int,
                donor: str = tl.CARBOXYLATE) -> list:
    """Catalogue clusters of exactly these metals and connections that
    a ``donor`` linker meets, by name.

    Only plain ones.  Preferring them and falling back on the rest
    put a zinc porphyrin (N2) and a tris-pyridyl zinc (N151) on the
    first rows of Zn + BDC: the right metal, the right count, and a
    node the typed linker cannot make.  A slot nothing plain fits is
    skipped, with the reason, instead.
    """
    found = [b for b in catalog.fitting(coordination)
             if b.has_metal and metals_of(b.composition) == metals
             and is_plain(b, donor)]
    found.sort(key=lambda b: b.name)
    return found


def _voted_nodes(forecast: precedent.Forecast, donor: str) -> list:
    """The voted nodes as ``(formula, share)``, best first, with every
    lone metal read for what it is when a nitrogen meets it.

    Two things are true of a lone metal there and not of a
    carboxylate's.  It is the typed one: ZIF-8's precedents voted Zn
    for ZIF-67's synthesis, where a single Co takes the same place.
    And for an azolate that bridges, it is a cluster MOFid took apart:
    a ring between two metals is the linker's, so nothing is left to
    hold them together, and MFU-4l's Zn5Cl4 is written as ``Cl[Zn]``
    and ``[Zn]``.
    """
    if donor == tl.CARBOXYLATE:
        return [(n.value, n.share) for n in forecast.nodes]
    shares: dict[str, float] = {}
    for node in forecast.nodes:
        value = forecast.query.salt.metal if _is_lone(node.value) \
            else node.value
        shares[value] = shares.get(value, 0.0) + node.share
    return sorted(shares.items(), key=lambda kv: (-kv[1], kv[0]))


def _is_lone(formula: str) -> bool:
    return sum(node_metals(formula).values()) == 1


def _fillings(catalog, topology, slot, formula: str, donor: str,
              blocks: int) -> list[str]:
    """The blocks to try for one voted node in one slot, by name."""
    metals = node_metals(formula)
    if donor in tl.ONE_METAL:
        if not _is_lone(formula):
            return []
        name = tl.metal_node(next(iter(metals)),
                             tl.slot_shape(topology, slot.key))
        return [name] if name else []
    found = node_blocks(catalog, metals, slot.coordination, donor)
    if donor != tl.CARBOXYLATE and _is_lone(formula):
        found = sorted(
            (b for b in catalog.fitting(slot.coordination)
             if set(metals_of(b.composition)) == set(metals)
             and is_plain(b, donor)), key=lambda b: b.name)
    return [b.name for b in found[:blocks]]


def _made_of(catalog, names, formula: str) -> str:
    """What a candidate's metal blocks are: the voted formula, or for
    a lone metal the clusters it was filled with -- Zn5, not the Zn
    MOFid left of it -- since two of those are two frameworks."""
    if not _is_lone(formula):
        return formula
    found = []
    for name in names:
        metals = metals_of(catalog.building_block(name).composition)
        label = "".join(f"{s}{n if n > 1 else ''}"
                        for s, n in sorted(metals.items()))
        if label not in found:
            found.append(label)
    return "/".join(found)


def _unfit(node: str, donor: str, where) -> str:
    """Why a voted node has nothing to try on the nets ``where``."""
    nets = ", ".join(where)
    if donor in tl.ONE_METAL:
        if _is_lone(node):
            return f"no shape of one metal's bonds fits {nets}"
        return (f"a cluster, and a node is built as one bare metal for "
                f"a linker that binds by {donor} nitrogens")
    exactly = "" if donor != tl.CARBOXYLATE and _is_lone(node) \
        else "exactly "
    return (f"no {donor} cluster of {exactly}{node} in the catalogue "
            f"for {nets}")


def _mismatch(catalog, names, donor: str, salt) -> str:
    """The clause for the first of a candidate's metal blocks whose
    metal cannot be in as high a state as the salt states."""
    if salt.oxidation is None:
        return ""
    for name in names:
        holds = oxidation.held(catalog.building_block(name), donor)
        if holds is None or holds.metal != salt.metal:
            continue
        most = oxidation.too_high(salt.oxidation, holds)
        if most is not None:
            return oxidation.clause(salt.metal, most, salt.text,
                                    salt.oxidation)
    return ""


def _rod(forecast: precedent.Forecast, linker: LinkerBlock,
         voted) -> Candidate | None:
    """The chain a two-ended pyrazolate makes with a metal there is a
    shipped rod of, when a lone metal is the likeliest node.

    Zn(BDP) is tetrahedral zincs bridged into a chain, and MOFid,
    which has no word for one, writes it as single metals on dmd: no
    voted net builds it, and no cluster in the catalogue is it.
    """
    from xtal.mof.rod import shipped

    salt = forecast.query.salt
    name = f"{PYRAZOLATE_ROD}_{salt.metal}"
    if linker.donor != tl.PYRAZOLATE or not linker.edge \
            or not voted or not _is_lone(voted[0][0]) \
            or name not in shipped():
        return None
    # Two pyrazolates to a metal, so it is +2 and nothing else.
    other = oxidation.clause(salt.metal, 2, salt.text, salt.oxidation) \
        if (salt.oxidation or 0) > 2 else ""
    return Candidate(
        net=ROD_PATTERN, nodes=((0, name),), edge=linker.edge,
        node=f"{salt.metal} chain", score=None, mismatch=other, rod=name,
        basis="a rod, on the net of Zn(BDP) and Co(BDP) and not a "
              "voted one")


def _on_fcu(forecast: precedent.Forecast, linker: LinkerBlock, catalog,
            formulas, blocks: int) -> list[Candidate]:
    """Voted clusters that fit no voted net, on fcu where they have
    its twelve connections.

    MIL-125 is Ti8 on fcu and is not among the precedents, whose two
    Ti8 frameworks are sql: TiCl4 with BDC, its own recipe, built
    nothing.
    """
    if not linker.is_edge or linker.donor in tl.ONE_METAL \
            or CLOSE_PACKED not in {t.name for t in catalog.topologies()}:
        return []
    topology = catalog.topology(CLOSE_PACKED)
    slot = next(s for s in topology.slots() if not s.is_edge)
    out = []
    for formula in formulas:
        if _is_lone(formula):
            continue
        for name in _fillings(catalog, topology, slot, formula,
                              linker.donor, blocks):
            out.append(Candidate(
                net=CLOSE_PACKED, nodes=((slot.key, name),),
                edge=linker.edge, node=formula, score=None,
                mismatch=_mismatch(catalog, (name,), linker.donor,
                                   forecast.query.salt),
                basis=f"on fcu for {formula}'s "
                      f"{slot.coordination} connections and not by "
                      f"the vote"))
    return out


def plan(forecast: precedent.Forecast, linker: LinkerBlock, catalog,
         nets: int = NETS, nodes: int = NODES,
         blocks: int = BLOCKS) -> tuple[list[Candidate], list[Skipped]]:
    """Every candidate the vote names, best first, and what was not.

    A net gets the linker in its two-connected edges when the linker
    has two points, and in its node slots of the linker's
    topicity otherwise; every other node slot gets a metal block.  A
    net with no slot for the linker, or a node with no block, is
    *skipped* with the reason -- said, because a voted net that cannot
    be tried is something the person should know was not.

    Only nodes that hold the typed metal are tried.  The precedents of
    a metal seldom met with a linker are another metal's, and TiCl4
    with BDC opened a zinc framework.

    A candidate whose node cannot hold the oxidation state the salt
    states goes after every one that can, and is not left out:
    metals change state in the pot, and MIL-101's chromium(III) is
    made from CrO3.

    A rod (:func:`_rod`) goes before what the vote names and a cluster
    put on fcu for its connections (:func:`_on_fcu`) after it.
    """
    have = {t.name for t in catalog.topologies()}
    metal = forecast.query.salt.metal
    every = _voted_nodes(forecast, linker.donor)
    # Before the cut to ``nodes``, so that a precedent's zinc does not
    # take the place of a titanium cluster further down the vote.
    voted = [(f, s) for f, s in every if metal in node_metals(f)]
    others = [f for f, _ in every[:nodes] if metal not in node_metals(f)]
    out, skipped = [], []
    # One row per node, not per net and node: "Zr" missing from five
    # nets is one fact, and five rows of it buried the builds.
    unfit: dict[str, list[str]] = {}
    for net_share in forecast.nets[:nets]:
        net = net_share.value
        if net not in have:
            skipped.append(Skipped(net, "not in the builder's nets"))
            continue
        topology = catalog.topology(net)
        slots = topology.slots()
        node_slots = [s for s in slots if not s.is_edge]
        edge_slots = [s for s in slots if s.is_edge]
        if linker.is_edge:
            if not edge_slots:
                skipped.append(Skipped(net, "has no edge for a "
                                            "ditopic linker"))
                continue
            organic, metal_slots = [], node_slots
        else:
            organic = [s for s in node_slots
                       if s.coordination == linker.topicity]
            metal_slots = [s for s in node_slots if s not in organic]
            if not organic or not metal_slots:
                skipped.append(Skipped(
                    net, f"has no {linker.topicity}-connected node "
                         f"beside a metal one for this linker"))
                continue
        for formula, share in voted[:nodes]:
            options = {}
            for slot in metal_slots:
                found = _fillings(catalog, topology, slot, formula,
                                  linker.donor, blocks)
                if not found:
                    break
                options[slot.key] = found
            if len(options) < len(metal_slots):
                needs = sorted({s.coordination for s in metal_slots})
                unfit.setdefault(formula, []).append(
                    f"{net} ({'/'.join(map(str, needs))}-c)")
                continue
            for choice in _choices(options):
                assigned = dict(choice)
                made_of = _made_of(catalog, assigned.values(), formula)
                other = _mismatch(catalog, assigned.values(),
                                  linker.donor, forecast.query.salt)
                for slot in organic:
                    assigned[slot.key] = linker.name
                out.append(Candidate(
                    net=net,
                    nodes=tuple(sorted(assigned.items())),
                    edge=linker.edge,
                    node=made_of,
                    score=round(net_share.share * share, 4),
                    mismatch=other))
    for node, where in unfit.items():
        skipped.append(Skipped(node, _unfit(node, linker.donor, where)))
    if others:
        skipped.append(Skipped(
            ", ".join(others),
            f"no {metal} in it: voted by precedents of another metal"))
    out.sort(key=lambda c: (-c.score, c.net, c.nodes))
    fitted = {c.node for c in out}
    out += _on_fcu(forecast, linker, catalog,
                   [f for f, _ in voted[:nodes] if f not in fitted],
                   blocks)
    chain = _rod(forecast, linker, voted)
    if chain is not None:
        out.insert(0, chain)
    out.sort(key=lambda c: bool(c.mismatch))
    return out, skipped


def write_analogues(forecast: precedent.Forecast, linker: LinkerBlock,
                    catalog, folder, nets: int = NETS,
                    nodes: int = NODES, blocks: int = BLOCKS) -> list:
    """The swapped clusters :func:`plan` would want, written to
    ``folder``: one for each voted node of the typed metal and slot of
    a voted net that no cluster of its own fits, and nothing where one
    does.  Returns the paths, empty for nearly every metal."""
    metal = forecast.query.salt.metal
    other = analogue.STAND_IN.get(metal)
    if other is None or linker.donor in tl.ONE_METAL:
        return []
    have = {t.name for t in catalog.topologies()}
    slots = {s.coordination for net in forecast.nets[:nets]
             if net.value in have
             for s in catalog.topology(net.value).slots()
             if not s.is_edge}
    voted = [node_metals(f)
             for f, _ in _voted_nodes(forecast, linker.donor)
             if metal in node_metals(f)][:nodes]
    written = []
    for metals in voted:
        # A lone metal is not a cluster to swap one into.
        if set(metals) != {metal} or metals[metal] < 2:
            continue
        for n in sorted(slots):
            if node_blocks(catalog, metals, n, linker.donor):
                continue
            stand_in = node_blocks(catalog, {other: metals[metal]}, n,
                                   linker.donor)
            written += [analogue.write_swapped(b, metal, folder)
                        for b in stand_in[:blocks]]
    return written


def _choices(options: dict):
    """One block per slot, every combination, first blocks first."""
    import itertools

    keys = sorted(options)
    for picked in itertools.product(*(options[k] for k in keys)):
        yield tuple(zip(keys, picked, strict=True))


# ======================================================================
#  THE TRIAL
# ======================================================================

@dataclass
class Attempt:
    """One candidate, tried."""

    candidate: Candidate
    built: bool = False
    confirmed: bool = False     # the net read back is the one asked
    verdict: str = ""
    atoms: int = 0
    overlaps: int = 0
    #: The closest overlapping pair, as the builder names it --
    #: ``(0.53, "Zn12 (N153)", "Zn13 (N153)")`` -- or ``None``.
    closest: tuple | None = None
    #: A charge the linkers leave on a lone metal that PORMAKE2's table
    #: does not allow it, as a clause, or ``""``: a warning beside the
    #: result, never a reason not to open it.
    charge: str = ""
    seconds: float = 0.0
    structure: object = field(default=None, repr=False)

    @property
    def status(self) -> str:
        if not self.built:
            return "did not build"
        if not self.confirmed:
            return "built, a different net"
        if self.closest is not None:
            distance, one, other = self.closest
            return (f"built, not opened: {_atom(one)} {distance:.2f} A "
                    f"from {_atom(other)}")
        return "built, not opened: atoms overlap" if self.overlaps \
            else "built"


@dataclass
class Trial:
    attempts: list[Attempt]
    untried: list[Candidate]
    skipped: list[Skipped]
    linker: LinkerBlock | None = None
    #: How many builds were asked for; once that many came out clean
    #: the rest were left, and that is why they are untried.
    wanted: int = 1

    @property
    def best(self) -> Attempt | None:
        """The highest-ranked build that is the net it was asked to
        be with nothing overlapping."""
        chosen = self.chosen(1)
        return chosen[0] if chosen else None

    def chosen(self, n: int) -> list[Attempt]:
        """The ``n`` builds to open, best first: one per net and voted
        node, the clean confirmed ones in rank order.  One per pair
        because the catalogue draws one cluster twice (N14 and N15 are
        both Zr6(CO2)6), and two drawings of UiO-66 are not two
        frameworks.

        A build with atoms overlapping is never opened, even when too
        few are clean: a sheet of paddlewheels stacked 3.4 A apart put
        Zn 0.53 A from Zn, and a tab of that is not a starting
        geometry for anything.  It stays a row of the table, with the
        pair that collided and the line that rebuilds it."""
        out, seen = [], set()
        for tried in self.attempts:
            if not tried.confirmed or tried.overlaps:
                continue
            key = _key(tried.candidate)
            if key not in seen:
                seen.add(key)
                out.append(tried)
        return out[:max(int(n), 0)]

    def why_untried(self, candidate: Candidate) -> str:
        if candidate.mismatch:
            return f"not tried: the node {candidate.mismatch}"
        built = _clean(self.attempts)
        if _key(candidate) in built:
            return (f"not tried: {candidate.net} with {candidate.node} "
                    f"already built")
        if len(built) >= self.wanted:
            return ("not tried: one built as asked" if self.wanted == 1
                    else f"not tried: {self.wanted} built as asked")
        return "not tried: out of time"


def _charge(checks) -> str:
    """The builder's charge warning for a row.  A metal left at 0 is
    not one: neutral linkers leave every metal there, and the table's
    note on the counter-ions not drawn says it once."""
    return "; ".join(dict.fromkeys(
        f"{c.metal} left at {c.asked:+g} where {c.allowed} is allowed"
        for c in checks if c.asked))


def _atom(name: str) -> str:
    """``"Zn12 (N153)"`` -> ``"Zn"``: the element, which is what a
    person reading the row needs, and not a label of a cell they never
    saw."""
    label = str(name).split()[0] if str(name).split() else str(name)
    return label.rstrip("0123456789_") or label


def _key(candidate: Candidate) -> tuple[str, str]:
    return candidate.net, candidate.node


def _clean(attempts) -> set:
    """The net and voted node of every clean confirmed build."""
    return {_key(a.candidate) for a in attempts
            if a.confirmed and not a.overlaps}


def attempt(candidates, catalog, directory=None, budget: float = BUDGET,
            log=None, cancelled=lambda: False,
            wanted: int | None = None) -> tuple[list, list]:
    """Build candidates in order until ``budget`` seconds are spent,
    or until ``wanted`` of them have come out clean.

    Returns ``(attempts, untried)``.  The budget is checked between
    builds, never during one -- PORMAKE builds in a single call with
    nothing to poll -- so the last build may finish past it.  Only a
    confirmed build keeps its structure; the rest are a line each.
    Stopping at ``wanted`` is what makes asking for one build cost
    one build: the candidates are best first, so the first clean one
    is the one that would have been opened anyway.  With ``wanted``
    a second drawing of a net and node already built clean is passed
    over, since it would only be opened as the same framework.

    A candidate that cannot hold the salt's oxidation state is never
    built: it would not be opened, and its row has the line that
    builds it for a person who knows the metal changes state.
    """
    from xtal.mof.build import build

    holder = None
    if directory is None:
        holder = tempfile.TemporaryDirectory(prefix="synthesis-")
        directory = holder.name
    start = time.perf_counter()
    attempts, untried = [], []
    try:
        for candidate in candidates:
            built = _clean(attempts)
            if candidate.mismatch:
                untried.append(candidate)
                continue
            if attempts and ((wanted is not None
                              and (len(built) >= wanted
                                   or _key(candidate) in built))
                             or time.perf_counter() - start > budget
                             or cancelled()):
                untried.append(candidate)
                continue
            begun = time.perf_counter()
            tried = Attempt(candidate)
            folder = Path(directory) / f"{len(attempts) + 1:02d}"
            folder.mkdir(parents=True, exist_ok=True)
            try:
                outcome = _chained(candidate, folder, catalog) \
                    if candidate.rod \
                    else build(candidate.request(), folder, catalog)
            except Exception as exc:                # noqa: BLE001
                # PORMAKE's locator raises what it raises -- an
                # assertion, an index error -- on a block that cannot
                # be placed; any of it is this candidate failing, and
                # the next one is still worth trying.
                tried.verdict = str(exc) or type(exc).__name__
            else:
                tried.built = True
                tried.confirmed = outcome.net_name == ROD_NET \
                    if candidate.rod else outcome.net_agrees
                tried.verdict = outcome.verdict()
                tried.atoms = outcome.n_atoms
                tried.overlaps = len(outcome.overlaps)
                tried.charge = "" if candidate.rod \
                    else _charge(outcome.charges)
                if outcome.overlaps:
                    tried.closest = tuple(outcome.overlaps[0])
                if tried.confirmed:
                    tried.structure = outcome.structure
            tried.seconds = round(time.perf_counter() - begun, 2)
            if log is not None:
                log(f"{candidate.net} with "
                    f"{', '.join(n for _, n in candidate.nodes)}: "
                    f"{tried.status} ({tried.seconds:.1f} s)")
            attempts.append(tried)
    finally:
        if holder is not None:
            holder.cleanup()
    return attempts, untried


def _chained(candidate: Candidate, folder, catalog):
    """A rod candidate, built with the linker block where the
    catalogue read it from."""
    from xtal.mof import rodbuild

    where = catalog.building_block(candidate.edge).path.parent
    return rodbuild.build(candidate.request(), folder, folders=(where,))


def trial(forecast: precedent.Forecast, catalog_for, folder=None,
          budget: float = BUDGET, log=None,
          cancelled=lambda: False, wanted: int = 1) -> Trial:
    """The whole of it: the linker written, the plan, the builds.

    ``catalog_for(blocks_folder)`` is handed the folder the linker
    block was written to and returns the catalogue to build from, so
    the module can add the workspace's own blocks and a test can hand
    a catalogue of its own.  ``folder`` keeps the linker block (the
    workspace's ``blocks/``, so ``xtal run mof.build`` finds it again);
    ``None`` writes it to a temporary folder that goes with the run.
    ``wanted`` is how many clean builds to stop at.
    """
    linker = linker_block(forecast.query.linkers[0][0])
    holder = None
    if folder is None:
        holder = tempfile.TemporaryDirectory(prefix="synthesis-blocks-")
        folder = holder.name
    try:
        write_linker(linker, folder)
        catalog = catalog_for(Path(folder))
        if write_analogues(forecast, linker, catalog, folder):
            catalog = catalog_for(Path(folder))
        candidates, skipped = plan(forecast, linker, catalog)
        attempts, untried = attempt(candidates, catalog, budget=budget,
                                    log=log, cancelled=cancelled,
                                    wanted=wanted)
    finally:
        if holder is not None:
            holder.cleanup()
    return Trial(attempts, untried, skipped, linker, wanted=wanted)
