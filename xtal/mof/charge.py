"""
xtal.mof.charge
===============
Whether a single metal can carry the charge its linkers leave it.

The sums are PORMAKE2's (``OxidationChecker`` in the vendored
``checker.py``): the charge each linker end states, gathered over the
net onto each kind of node, against its table of the oxidation states
a metal is found in, and the donor atoms against its table of the most
a metal takes.  This module only says what they came to.

``OxidationChecker.check`` itself is not called, for two reasons.  It
looks at blocks whose name starts with ``M`` and passes every other
one, and a metal whose shape is held (``held-Zn_T4``) is not one; and
it stops at the first thing wrong, where a zinc with four chelating
carboxylates has two.

**A screen, and never a refusal.**  The numbers are averages over a
kind of node, counter-ions are not counted, and a rare state is still
a state.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MetalCheck:
    """One kind of single-metal node that PORMAKE2's tables query."""

    block: str
    metal: str
    #: The charge the linkers ask of each metal, when no state in
    #: ``states`` is it; ``None`` when one is, or when a block states
    #: no charge and there is nothing to ask.
    asked: float | None
    #: The oxidation states PORMAKE2's table allows the metal.
    states: tuple[float, ...]
    #: Donor atoms round each metal, when there are more than
    #: ``limit``; ``None`` when there are not.
    donors: float | None
    limit: int

    @property
    def allowed(self) -> str:
        """``+2``, or ``+1, +2 or +3``."""
        said = [f"{state:+g}" for state in self.states]
        return " or ".join([", ".join(said[:-1]), said[-1]]
                           if said[1:] else said)

    def brief(self) -> str:
        """A clause for the verdict line."""
        said = []
        if self.asked is not None:
            said.append(f"{self.metal} left at {_signed(self.asked)} "
                        f"where {self.allowed} is allowed")
        if self.donors is not None:
            said.append(f"{self.donors:g} donor atoms per {self.metal} "
                        f"where {self.limit} is the limit")
        return ", ".join(said)

    def sentence(self) -> str:
        """What is wrong, and how far to believe it.

        The status bar shows the first hundred characters, so the
        metal and the two numbers come before the caveat.
        """
        said = []
        if self.asked is not None:
            asks = ("the linkers are neutral, which leaves "
                    f"{self.metal} at 0" if not self.asked else
                    f"the linkers ask {_signed(self.asked)} of each "
                    f"{self.metal}")
            said.append(
                f"the charges do not balance: {asks}, and PORMAKE2's "
                f"table allows {self.allowed}.  The table is a screen "
                f"from occurrence statistics (states seen at least 1 % "
                f"of the time) and counts no counter-ions, so this is "
                f"not proof the framework cannot exist")
        if self.donors is not None:
            said.append(
                f"too many donor atoms: {self.donors:g} round each "
                f"{self.metal}, and PORMAKE2's table stops at "
                f"{self.limit}.  That too is a screen and not proof; a "
                f"linker with fewer donors at each end, or a net with "
                f"fewer connections, would come under it")
        return ".  ".join(s[0].upper() + s[1:] if i else s
                          for i, s in enumerate(said))


def _signed(charge: float) -> str:
    return f"{charge:+g}" if charge else "0"


def metal_checks(framework, node_bbs, edge_bbs
                 ) -> tuple[MetalCheck, ...]:
    """Every kind of single metal in a PORMAKE2 build that its tables
    query, in node order.  Empty for a framework they pass.

    ``node_bbs`` and ``edge_bbs`` are the catalogue's blocks by slot.
    The charge is left alone when any block but the metals states
    none: only PORMAKE2's linkers do, and a sum with a guess in it is
    a guess.  The donor counts need no such rule.  A block that is not
    a linker adds nothing to them, so a count over the limit is over
    it whatever that block brings.
    """
    from xtal.mof.pormake2.checker import OxidationChecker

    topology = framework.info["topology"]
    drawn = framework.info["drawn_bbs"]
    linkers = {tuple(topology.edge_types[e]): drawn[int(e)]
               for e in topology.edge_indices}
    checker = OxidationChecker()
    charges = checker._required_charge_by_node_type(topology, linkers)
    loads = checker._coordination_load_by_node_type(topology, linkers)
    stated = all(block.stated_charge is not None
                 for block in (*node_bbs.values(), *edge_bbs.values())
                 if block.ends != "metal")
    found = []
    for kind, block in sorted(node_bbs.items()):
        if block.ends != "metal":
            continue
        metal = block.body_symbols[0]
        states = tuple(checker.prob_states.get(metal, {}).get(
            "allowed_integer", ()))
        # `+ 0.0` because the checker negates a sum, and -0 is
        # formatted with its sign.
        charge = float(charges.get(kind, 0.0)) + 0.0
        limit = checker.metal_coordination.get(metal, {}).get(
            "max_donor_coordination", 0)
        load = float(loads.get(kind, 0.0))
        asked = (charge if stated and states
                 and not checker._allowed_oxidation(metal, charge)
                 else None)
        donors = load if limit and load > limit + checker.tol else None
        check = MetalCheck(block.name, metal, asked, states, donors,
                           limit)
        if (asked is not None or donors is not None) \
                and check not in found:
            found.append(check)
    return tuple(found)


__all__ = ["MetalCheck", "metal_checks"]
