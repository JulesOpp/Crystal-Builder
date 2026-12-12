"""
xtal.mof.ends
=============
Which blocks may meet, for the build and for the window that offers
them.

A joint is made where two blocks' connection points come together, and
there are two ways one is chemistry (:data:`JOINS`): a carbon on a
carbon, PORMAKE's convention, and the donor atoms of a linker on a lone
metal, PORMAKE2's.  What a block brings is
:attr:`xtal.mof.catalog.BuildingBlock.ends`.

**One rule, asked two ways.**  :func:`refusal` is what the build raises
with the blocks all chosen, and :func:`barred` is what the picker greys
while they are being chosen.  Both go through :func:`meet`, so a block
the picker offers is never one the build turns down for its ends.

**The picker reads from the top down.**  A row is barred only by the
node rows *above* it, never by one below.  Greying against every
neighbour at once is a trap: a cluster bars the donor linker, the
carbon linker bars the metal, and from MOF-5 there is no first click
that leads to ZIF-8.  Read downwards the first node is always free, and
what is under it follows.
"""

from __future__ import annotations

#: The ends that may meet at a joint.
JOINS = (frozenset({"carbon"}), frozenset({"donor", "metal"}))

#: Every kind of end, in the order a picker lists them, and what one is
#: called on its own.
ENDS = {"carbon": "carbon ends",
        "metal": "single metal",
        "donor": "donor atoms"}

#: The same as the end of "... connection points are".
_ARE = {"carbon": "carbon ends",
        "donor": "donor atoms, which bind a single metal",
        "metal": "a single metal, which donor atoms bind"}


def meet(one: str, other: str) -> bool:
    """Whether these two ends make a joint."""
    return frozenset({one, other}) in JOINS


def _edges(slots):
    return [slot for slot in slots if slot.is_edge]


def refusal(name: str, slots, nodes: dict, edges: dict) -> str:
    """Why these blocks cannot be built on the net ``name``, naming the
    first two that cannot meet, or ``""``.

    ``nodes`` and ``edges`` are slot key -> block, as the build resolves
    them.  An edge left out of ``edges`` has no linker, so its two nodes
    meet each other; a node left out is not chosen yet and is not asked
    about.
    """
    for slot in _edges(slots):
        a, b = (nodes.get(key) for key in slot.key)
        linker = edges.get(slot.key)
        pairs = ([(a, b)] if linker is None
                 else [(linker, a), (linker, b)])
        for one, other in pairs:
            if (one is None or other is None
                    or meet(one.ends, other.ends)):
                continue
            return (
                f"{one.name}'s connection points are {_ARE[one.ends]}, "
                f"and {other.name}'s are {_ARE[other.ends]}: on {name} "
                f"they would meet, and a joint pairs carbon with carbon "
                f"or donor atoms with a single metal")
    return ""


def barred(slot, slots, nodes: dict, linkers=ENDS) -> dict[str, str]:
    """Kind of end -> why a block with it cannot go in ``slot``, given
    the nodes chosen above it.  What may go there is not in it.

    For an edge slot ``""`` is a key too: no linker, where the two nodes
    would meet each other.  For a node slot a kind is barred when *no*
    answer on the edges it shares would do -- neither leaving one empty
    nor any linker, of the ends in ``linkers`` (those of the
    two-connected blocks there are) -- because the linker rows are below
    it and still to be chosen.
    """
    if slot.is_edge:
        return _barred_edge(slot, nodes)
    out = {}
    for kind in ENDS:
        for edge in _edges(slots):
            if slot.key not in edge.key:
                continue
            a, b = edge.key
            far = b if a == slot.key else a
            if far == slot.key:
                name, ends = "", kind
            elif far < slot.key and nodes.get(far) is not None:
                name, ends = nodes[far].name, nodes[far].ends
            else:
                continue
            if meet(kind, ends) or any(
                    meet(kind, linker) and meet(linker, ends)
                    for linker in linkers):
                continue
            out[kind] = (
                f"Cannot be joined to {name} on node {far + 1}, whose "
                f"connection points are {_ARE[ends]}. Change node "
                f"{far + 1} first." if name else
                f"This net joins node {far + 1} to itself, and no "
                f"linker joins {ENDS[kind]} to {ENDS[kind]}.")
            break
    return out


def _barred_edge(slot, nodes: dict) -> dict[str, str]:
    a, b = (nodes.get(key) for key in slot.key)
    out = {}
    for kind in ENDS:
        for key, node in zip(slot.key, (a, b), strict=True):
            if node is not None and not meet(kind, node.ends):
                out[kind] = (
                    f"Cannot be joined to {node.name} on node {key + 1}, "
                    f"whose connection points are {_ARE[node.ends]}. "
                    f"Change node {key + 1} first.")
                break
    if a is not None and b is not None and not meet(a.ends, b.ends):
        both = (f"{a.name} would meet itself" if slot.key[0] ==
                slot.key[1] else f"{a.name} would meet {b.name}")
        out[""] = (f"With no linker {both}, and a joint pairs carbon "
                   f"with carbon or donor atoms with a single metal.")
    return out


__all__ = ["ENDS", "JOINS", "barred", "meet", "refusal"]
