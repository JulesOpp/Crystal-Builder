from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np


MetadataDict = Dict[str, object]


def parse_metadata_lines(lines: Sequence[str]) -> MetadataDict:
    meta: MetadataDict = {}
    for raw in lines:
        line = raw.strip()
        if not line.startswith('#') or '=' not in line:
            continue
        key, value = line[1:].split('=', 1)
        key = key.strip().lower()
        value = value.strip()
        if key == 'charge':
            try:
                meta['charge'] = float(value)
            except Exception:
                pass
        elif key in {'x_roles', 'x_role'}:
            meta['x_roles'] = [v.strip() for v in value.split(',') if v.strip()]
        elif key in {'x_oxidation_states', 'x_oxidation_state'}:
            vals = []
            for v in value.split(','):
                v = v.strip()
                if not v:
                    continue
                try:
                    vals.append(float(v))
                except Exception:
                    pass
            if vals:
                meta['x_oxidation_states'] = vals
        elif key in {'x_donor_counts', 'x_donor_count'}:
            vals = []
            for v in value.split(','):
                v = v.strip()
                if not v:
                    continue
                try:
                    vals.append(int(float(v)))
                except Exception:
                    pass
            if vals:
                meta['x_donor_counts'] = vals
        elif key == 'x_indices':
            vals = []
            for v in value.split(','):
                v = v.strip()
                if not v:
                    continue
                try:
                    vals.append(int(v))
                except Exception:
                    pass
            if vals:
                meta['x_indices'] = vals
    return meta


def serialize_metadata(x_indices: Sequence[int], x_roles: Sequence[str], x_oxidation_states: Sequence[float], x_donor_counts: Sequence[int], charge: float) -> List[str]:
    return [
        '# x_indices = ' + ','.join(str(int(v)) for v in x_indices),
        '# x_roles = ' + ','.join(str(v) for v in x_roles),
        '# x_oxidation_states = ' + ','.join(_fmt_num(v) for v in x_oxidation_states),
        '# x_donor_counts = ' + ','.join(str(int(v)) for v in x_donor_counts),
        '# charge = ' + _fmt_num(charge),
    ]


def _fmt_num(v: float) -> str:
    if abs(v - round(v)) < 1e-8:
        return str(int(round(v)))
    return f"{v:.3f}".rstrip('0').rstrip('.')


def build_graph(symbols: Sequence[str], bonds: Optional[np.ndarray]) -> Dict[int, List[int]]:
    g: Dict[int, List[int]] = defaultdict(list)
    if bonds is None:
        return g
    for i, j in bonds:
        i = int(i); j = int(j)
        g[i].append(j)
        g[j].append(i)
    return g


def _shortest_path_len(graph: Dict[int, List[int]], start: int, goal: int, banned: Tuple[int, int]) -> Optional[int]:
    from collections import deque
    q = deque([(start, 0)])
    seen = {start}
    while q:
        node, dist = q.popleft()
        for nb in graph.get(node, []):
            if (node == banned[0] and nb == banned[1]) or (node == banned[1] and nb == banned[0]):
                continue
            if nb == goal:
                return dist + 1
            if nb not in seen:
                seen.add(nb)
                q.append((nb, dist + 1))
    return None


def cycle_lengths_for_atom(graph: Dict[int, List[int]], atom_index: int, allowed: Optional[set]=None) -> List[int]:
    lengths = []
    for nb in graph.get(atom_index, []):
        if allowed is not None and (atom_index not in allowed or nb not in allowed):
            continue
        length = _shortest_path_len(graph, atom_index, nb, (atom_index, nb))
        if length is not None:
            lengths.append(length + 1)
    return sorted(set(lengths))


def infer_endpoint_metadata(symbols: Sequence[str], positions: np.ndarray, bonds: Optional[np.ndarray], bond_types: Optional[Sequence[str]], explicit: Optional[MetadataDict]=None) -> MetadataDict:
    explicit = dict(explicit or {})
    x_indices = [i for i, s in enumerate(symbols) if s == 'X']
    graph = build_graph(symbols, bonds)
    heavy_allowed = {i for i, s in enumerate(symbols) if s not in {'H', 'X'}}

    x_roles: List[str] = []
    x_states: List[float] = []
    x_donors: List[int] = []
    endpoint_ring_ids: List[Optional[Tuple[int, ...]]] = []

    def _find_carboxylate(o_idx: int) -> Optional[Tuple[int, int, int]]:
        carbons = [n for n in graph.get(o_idx, []) if symbols[n] == 'C']
        if len(carbons) != 1:
            return None
        c = carbons[0]
        other_os = [n for n in graph.get(c, []) if symbols[n] == 'O' and n != o_idx]
        if len(other_os) != 1:
            return None
        return o_idx, c, other_os[0]

    def _same_ring_signature(n_idx: int) -> Optional[Tuple[int, ...]]:
        rings = []
        for nb in graph.get(n_idx, []):
            if nb not in heavy_allowed:
                continue
            path_len = _shortest_path_len(graph, n_idx, nb, (n_idx, nb))
            if path_len is None:
                continue
            ring_len = path_len + 1
            if ring_len not in (5, 6):
                continue
            rings.append((ring_len, nb))
        cycle_lengths = cycle_lengths_for_atom(graph, n_idx, heavy_allowed)
        if 5 in cycle_lengths:
            return (5,)
        if 6 in cycle_lengths:
            return (6,)
        return None

    for x in x_indices:
        neighs = [n for n in graph.get(x, []) if symbols[n] != 'X']
        if len(neighs) == 0:
            role = 'unknown'
            state = 0.0
            donors = 1
            endpoint_ring_ids.append(None)
        else:
            first = neighs[0]
            sym = symbols[first]
            if sym == 'O':
                coo = _find_carboxylate(first)
                if coo is not None:
                    role = 'carboxylate'
                    state = -1.0
                    donors = 2
                else:
                    p_neighbors = [n for n in graph.get(first, []) if symbols[n] in {'P', 'S'}]
                    if p_neighbors:
                        center = symbols[p_neighbors[0]]
                        role = 'phosphonate' if center == 'P' else 'sulfonate'
                        state = -1.0
                        donors = 2
                    else:
                        role = 'oxo'
                        state = 0.0
                        donors = 1
                endpoint_ring_ids.append(None)
            elif sym == 'N':
                sig = _same_ring_signature(first)
                endpoint_ring_ids.append(sig)
                if sig == (5,):
                    role = 'azole'
                    state = -1.0
                    donors = 1
                elif sig == (6,):
                    role = 'pyridine'
                    state = 0.0
                    donors = 1
                else:
                    role = 'chain_n'
                    state = 0.0
                    donors = 1
            else:
                endpoint_ring_ids.append(None)
                role = f'{sym.lower()}_endpoint'
                state = 0.0
                donors = 1
        x_roles.append(role)
        x_states.append(state)
        x_donors.append(donors)

    # Split shared azole ring charge across two X atoms if both endpoints are same 5-member ring type.
    role_groups: Dict[Tuple[int, ...], List[int]] = defaultdict(list)
    for idx, sig in enumerate(endpoint_ring_ids):
        if sig == (5,) and x_roles[idx] == 'azole':
            role_groups[sig].append(idx)
    if len(x_indices) == 2 and x_roles == ['azole', 'azole'] and endpoint_ring_ids[0] == (5,) and endpoint_ring_ids[1] == (5,):
        # Heuristic for one-azole / pyrazolate-type: if two N donors are topologically close through a 5-ring, split total -1.
        n_atoms = [next((n for n in graph.get(x, []) if symbols[n] == 'N'), None) for x in x_indices]
        if None not in n_atoms:
            n1, n2 = n_atoms
            path = _shortest_path_len(graph, n1, n2, banned=(-1, -1))
            if path is not None and path <= 3:
                x_states = [-0.5, -0.5]

    if 'x_roles' in explicit and len(explicit['x_roles']) == len(x_indices):
        x_roles = list(explicit['x_roles'])
    if 'x_oxidation_states' in explicit and len(explicit['x_oxidation_states']) == len(x_indices):
        x_states = [float(v) for v in explicit['x_oxidation_states']]
    if 'x_donor_counts' in explicit and len(explicit['x_donor_counts']) == len(x_indices):
        x_donors = [int(v) for v in explicit['x_donor_counts']]

    charge = float(explicit.get('charge', sum(x_states)))
    return {
        'x_indices': x_indices,
        'x_roles': x_roles,
        'x_oxidation_states': x_states,
        'x_donor_counts': x_donors,
        'charge': charge,
    }
