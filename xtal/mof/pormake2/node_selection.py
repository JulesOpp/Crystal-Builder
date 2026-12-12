from __future__ import annotations

from dataclasses import dataclass
import random
from typing import List, Optional, Sequence

from .database import Database
from .locator import Locator
from .checker import bb_metal


# Two blocks fit equally well when they do to the precision their files are
# written at.
RMSD_TIE = 1e-4


@dataclass
class NodeCandidate:
    name: str
    cn: int
    element: str
    rmsd: Optional[float] = None


class NodeSelector:
    """Select node building blocks for topology node slots.

    Single-metal ``M*`` nodes are matched only by connection count. Their
    connection directions are topology-defined during assembly. Non-metal /
    cluster ``N*`` nodes retain the geometric RMSD fit because their rigid
    connection-point geometry is part of the building block.
    """

    def __init__(
        self,
        database: Database,
        locator: Optional[Locator] = None,
        node_names: Optional[Sequence[str]] = None,
    ):
        self.database = database
        self.locator = locator if locator is not None else Locator()
        self._node_names = list(node_names) if node_names is not None else None

    def node_names(self) -> List[str]:
        if self._node_names is not None:
            return sorted(self._node_names)
        return sorted(
            name for name in self.database.building_block_list
            if str(name).startswith(("M", "N"))
        )

    def metal_candidates_for_slot(self, topology, slot_index: int) -> List[NodeCandidate]:
        cn = int(topology.cn[slot_index])
        out = []
        for name in self.node_names():
            if not str(name).startswith("M"):
                continue
            bb = self.database.get_bb(name)
            if bb.n_connection_points == cn:
                out.append(NodeCandidate(
                    name=name, cn=cn, element=bb_metal(bb) or "Unknown", rmsd=None
                ))
        return sorted(out, key=lambda c: c.name)

    def nonmetal_candidates_for_slot(
        self, topology, slot_index: int, rmsd_mode: str = "strict"
    ) -> List[NodeCandidate]:
        target = topology.local_structure(slot_index)
        cn = int(topology.cn[slot_index])
        cutoff = 0.15 if rmsd_mode == "strict" else 0.30
        out = []
        for name in self.node_names():
            if not str(name).startswith("N"):
                continue
            bb = self.database.get_bb(name)
            if bb.n_connection_points != cn:
                continue
            rmsd = float(self.locator.calculate_rmsd(target, bb))
            if rmsd <= cutoff:
                out.append(NodeCandidate(
                    name=name, cn=cn, element=bb_metal(bb) or "Unknown", rmsd=rmsd
                ))
        return sorted(out, key=lambda c: (float(c.rmsd), c.name))

    def _near_best_nonmetal(self, candidates: List[NodeCandidate]) -> List[NodeCandidate]:
        if not candidates:
            return []
        best = float(candidates[0].rmsd)
        # As published: 1e-8, which is what rounding leaves of a perfect fit
        # (2e-8 A on a triangle), so which of several perfect blocks were in
        # the draw, and in what order, differed from one machine to another.
        return sorted((c for c in candidates if float(c.rmsd) <= best + RMSD_TIE),
                      key=lambda c: c.name)

    def candidates_for_slot(
        self, topology, slot_index: int, rmsd_mode: str = "strict", kind: str = "all"
    ) -> List[NodeCandidate]:
        kind = str(kind).lower()
        if kind == "metal":
            return self.metal_candidates_for_slot(topology, slot_index)
        if kind in {"nonmetal", "cluster"}:
            return self.nonmetal_candidates_for_slot(topology, slot_index, rmsd_mode)
        if kind != "all":
            raise ValueError("kind must be 'metal', 'nonmetal', 'cluster', or 'all'")
        return (self.metal_candidates_for_slot(topology, slot_index) +
                self.nonmetal_candidates_for_slot(topology, slot_index, rmsd_mode))

    def choose_for_slot(
        self,
        topology,
        slot_index: int,
        rng: Optional[random.Random] = None,
        rmsd_mode: str = "strict",
        kind: str = "all",
    ) -> Optional[str]:
        rng = rng or random
        kind = str(kind).lower()
        if kind == "metal":
            cands = self.metal_candidates_for_slot(topology, slot_index)
            return rng.choice(cands).name if cands else None
        if kind in {"nonmetal", "cluster"}:
            cands = self.nonmetal_candidates_for_slot(topology, slot_index, rmsd_mode)
            if not cands and rmsd_mode == "strict":
                cands = self.nonmetal_candidates_for_slot(topology, slot_index, "loose")
            near = self._near_best_nonmetal(cands)
            return rng.choice(near).name if near else None
        if kind != "all":
            raise ValueError("kind must be 'metal', 'nonmetal', 'cluster', or 'all'")

        # Mixed pools are category-balanced so the much larger N library does
        # not numerically swamp the canonical M library. Within M, sample
        # uniformly among all same-CN metals; within N, preserve near-best RMSD.
        choices = []
        if self.metal_candidates_for_slot(topology, slot_index):
            choices.append("metal")
        n = self.nonmetal_candidates_for_slot(topology, slot_index, rmsd_mode)
        if not n and rmsd_mode == "strict":
            n = self.nonmetal_candidates_for_slot(topology, slot_index, "loose")
        if n:
            choices.append("nonmetal")
        if not choices:
            return None
        return self.choose_for_slot(
            topology, slot_index, rng=rng, rmsd_mode=rmsd_mode, kind=rng.choice(choices)
        )
