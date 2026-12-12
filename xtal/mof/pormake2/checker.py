# -*- coding: utf-8 -*-
from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Dict, Optional, Tuple


def load_probability_states(json_path: Optional[Path] = None) -> dict:
    """Load the active oxidation-state compatibility table.

    The bundled table was derived from MOSAEC oxidation-state occurrence
    statistics by retaining positive integer states with probability >= 1%.
    PORMAKE2 uses this derived table as a compatibility screen; it does not run
    the MOSAEC oxidation-state assignment algorithm during generation.
    """
    import json
    if json_path is None:
        json_path = (Path(__file__).parent / "database" / "data" /
                     "oxidation_states" / "allowed_oxidation_states.json")
    json_path = Path(json_path)
    if not json_path.exists():
        raise FileNotFoundError(f"Oxidation-state table not found: {json_path}")
    with json_path.open(encoding="utf-8") as f:
        raw = json.load(f)
    result = {}
    for elem, data in raw.items():
        states = [float(v) for v in data.get("allowed_oxidation_states", [])]
        if states:
            allowed = sorted(set(states))
            result[elem] = {
                "exact_positive": allowed,
                "min": min(allowed),
                "max": max(allowed),
                "allowed_integer": allowed,
            }
    return result



def bb_charge(bb) -> float:
    if bb is None:
        return 0.0
    info = getattr(bb.atoms, 'info', {})
    if 'x_oxidation_states' in info and info['x_oxidation_states']:
        return float(sum(float(v) for v in info['x_oxidation_states']))
    charge = info.get('oxidation_state', None)
    if charge is not None:
        return float(charge)
    n_x = bb.atoms.get_chemical_symbols().count('X')
    return float(-n_x)


def bb_x_oxidation_states(bb) -> Dict[int, float]:
    if bb is None:
        return {}
    info = bb.atoms.info
    if 'x_oxidation_state_map' in info:
        return {int(k): float(v) for k, v in info['x_oxidation_state_map'].items()}
    indices = info.get('x_indices', info.get('cpi', []))
    states = info.get('x_oxidation_states', [])
    return {int(i): float(s) for i, s in zip(indices, states)}


def bb_x_roles(bb) -> Dict[int, str]:
    if bb is None:
        return {}
    info = bb.atoms.info
    if 'x_role_map' in info:
        return {int(k): str(v) for k, v in info['x_role_map'].items()}
    indices = info.get('x_indices', info.get('cpi', []))
    roles = info.get('x_roles', [])
    return {int(i): str(r) for i, r in zip(indices, roles)}


def bb_x_donor_counts(bb) -> Dict[int, int]:
    if bb is None:
        return {}
    info = bb.atoms.info
    if 'x_donor_count_map' in info:
        return {int(k): int(v) for k, v in info['x_donor_count_map'].items()}
    indices = info.get('x_indices', info.get('cpi', []))
    counts = info.get('x_donor_counts', [1] * len(indices))
    return {int(i): int(c) for i, c in zip(indices, counts)}


def bb_metal(bb) -> Optional[str]:
    if bb is None:
        return None
    organic = {"C","H","O","N","S","P","F","Cl","Br","I","X","Si","B","Se","Te","As"}
    for sym in bb.atoms.get_chemical_symbols():
        if sym not in organic:
            return sym
    return None


class OxidationChecker:
    """Endpoint-aware oxidation and donor-count checker.

    The checker separates topology connection points from true donor count.
    For single-metal M* nodes, the donor load is the sum of linker endpoint
    donor counts connected to each node. A carboxylate endpoint therefore counts
    as 2 even though it is one topology connection point.
    """

    def __init__(
        self,
        metal_coordination_csv: Optional[Path] = None,
        tol: float = 1e-6,
        integer_only: bool = True,
        probability_json_path: Optional[Path] = None,
    ):
        self.integer_only = bool(integer_only)
        self.prob_states = load_probability_states(probability_json_path)
        self.tol = float(tol)
        self.metal_coordination = self._load_coordination_table(metal_coordination_csv)

    def _default_coordination_paths(self):
        return [
            Path(__file__).parent / 'database' / 'data' /
            'metal_donor_coordination_limits.csv',
        ]

    def _load_coordination_table(self, csv_path: Optional[Path]) -> Dict[str, dict]:
        if csv_path is None:
            for p in self._default_coordination_paths():
                if p.exists():
                    csv_path = p
                    break
        out: Dict[str, dict] = {}
        if csv_path is None or not Path(csv_path).exists():
            return out
        with open(csv_path, newline='', encoding='utf-8-sig') as f:
            for row in csv.DictReader(f):
                elem = row.get('element', '').strip()
                if not elem:
                    continue
                raw_max = row.get('max_donor_coordination', '')
                if raw_max in (None, ''):
                    raise ValueError(
                        f"Missing max_donor_coordination for {elem!r} in {csv_path}"
                    )
                out[elem] = {
                    'max_donor_coordination': int(float(raw_max)),
                }
        return out

    def _allowed_oxidation(self, element: str, required: float) -> bool:
        # The active table contains positive integer oxidation states only.
        if self.integer_only and abs(required - round(required)) > self.tol:
            return False
        if required <= 0 + self.tol:
            return False
        allowed = self.prob_states.get(element, {}).get('allowed_integer', [])
        if not allowed:
            return False
        return any(abs(v - required) <= self.tol for v in allowed)

    @staticmethod
    def _node_type_count(topology, node_type: int) -> int:
        return int((topology.node_types[topology.node_indices] == node_type).sum())

    def _edge_endpoint_values(self, topology, edge_index: int, values):
        """Map linker X-order values to the two topology node types of an edge.

        Current convention: for edge types sorted by node type, X0 maps to the
        lower/equal node type and X1 maps to the higher/equal node type. This
        matches the builder's endpoint_permutation=False convention.
        """
        ni, nj = topology.neighbor_list[edge_index]
        ti = topology.node_types[ni.index]
        tj = topology.node_types[nj.index]
        if len(values) == 0:
            return []
        if len(values) == 1:
            return [(ti, values[0]), (tj, values[0])]
        if ti <= tj:
            return [(ti, values[0]), (tj, values[1])]
        return [(ti, values[1]), (tj, values[0])]

    def _required_charge_by_node_type(self, topology, edge_bbs: Dict[Tuple[int, int], object]) -> Dict[int, float]:
        req = defaultdict(float)
        for e in topology.edge_indices:
            et = tuple(topology.edge_types[e])
            bb = edge_bbs.get(et)
            if bb is None:
                continue
            x_states = list(bb_x_oxidation_states(bb).values())
            for node_type, val in self._edge_endpoint_values(topology, e, x_states):
                req[node_type] += float(val)
        for t in list(req):
            count = self._node_type_count(topology, t)
            if count > 0:
                req[t] = -req[t] / count
        return req

    def _coordination_load_by_node_type(self, topology, edge_bbs: Dict[Tuple[int, int], object]) -> Dict[int, float]:
        """Compute per-node-type donor atom load.

        max_donor_coordination is the maximum number of donor
        atoms (O, N, ...) that can coordinate to the metal. One carboxylate
        endpoint contributes donor_count=2 (two O atoms), one pyridine
        contributes donor_count=1. This is distinct from topology connection
        point count (always 1 per X), which is handled by Locator/NodeSelector.
        """
        load = defaultdict(float)
        for e in topology.edge_indices:
            et = tuple(topology.edge_types[e])
            bb = edge_bbs.get(et)
            if bb is None:
                continue
            donor_counts = list(bb_x_donor_counts(bb).values())
            for node_type, val in self._edge_endpoint_values(topology, e, donor_counts):
                load[node_type] += float(val)
        for t in list(load):
            count = self._node_type_count(topology, t)
            if count > 0:
                load[t] = load[t] / count
        return load

    def check(self, topology, node_bbs, edge_bbs):
        required_charge = self._required_charge_by_node_type(topology, edge_bbs)
        donor_load = self._coordination_load_by_node_type(topology, edge_bbs)
        for t, node_bb in node_bbs.items():
            if node_bb is None:
                continue
            name = getattr(node_bb, 'name', '')
            is_single_metal = str(name).startswith('M')
            metal = bb_metal(node_bb)
            req_q = float(required_charge.get(t, 0.0))
            if is_single_metal and metal:
                load = float(donor_load.get(t, 0.0))
                if metal in self.metal_coordination:
                    mx = self.metal_coordination[metal]['max_donor_coordination']
                    if load > mx + self.tol:
                        return False, f'{metal} donor load {load:g} exceeds max coordination {mx}'
                if not self._allowed_oxidation(metal, req_q):
                    allowed = self.prob_states.get(metal, {}).get('allowed_integer', [])
                    return False, f'{metal} requires oxidation {req_q:g}, allowed={allowed}'
            else:
                # Non-M (N-labeled) nodes: skip oxidation check unless the XYZ
                # file contains an *explicit* comment "# explicit_oxidation_state = X".
                # Runtime-inferred oxidation_state (from infer_endpoint_metadata)
                # is intentionally ignored — N-nodes do not carry reliable
                # oxidation data yet and will be annotated manually later.
                explicit_ox = node_bb.atoms.info.get('explicit_oxidation_state')
                if explicit_ox is not None:
                    explicit = float(explicit_ox)
                    if abs(explicit - req_q) > self.tol:
                        return False, (f'Node {name} requires oxidation {req_q:g} '
                                       f'but explicit metadata says {explicit:g}')
        return True, 'ok'