# -*- coding: utf-8 -*-
"""Internal framework assembly engine.

This module contains the low-level structure-construction code inherited from
the original PORMAKE Builder.  It assembles a Framework for a supplied set of
edge angles; public angle search and candidate selection live in
``pormake2.builder.Builder``.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.spatial.transform import Rotation
from ase.data import atomic_numbers, covalent_radii, vdw_radii

from .edge_rotation import rotate_edge
from .framework import Framework
from .local_structure import LocalStructure
from .locator import Locator
from .log import logger
from .scaler import Scaler
from .symmetry import EdgeSymmetryManager
from .utils import METAL_LIKE


@dataclass
class _GlobalAngleCandidate:
    index: int
    angles: Dict[int, float]
    n_penetration: int
    n_clash: int
    min_gap: float
    metal_donor_score: float = 0.0
    metal_donor_hard_violations: int = 0
    energy: Optional[float] = None
    site_sym_dev: float = 0.0   # max fractional deviation from edge site-symmetry


def _target_distance(metal_symbol, donor_symbol, donor_role='unknown'):
    """Target M-donor distance for initial geometry scoring.

    This is not intended as a chemically exact bond length model.  It is
    a robust initial-structure filter for UFF4MOF/LAMMPS relaxation:
    covalent-radius sum plus a small donor-role dependent offset.
    """
    role = str(donor_role or 'unknown')
    offset_by_role = {
        'carboxylate': 0.10,
        'carboxylate_bidentate': 0.10,
        'pyridine': 0.05,
        'pyridine_N_ring6': 0.05,
        'azole': 0.05,
        'azole_N_ring5': 0.05,
        'chain_n': 0.05,
        'chain_N': 0.05,
        'unknown': 0.10,
    }
    try:
        rm = covalent_radii[atomic_numbers[metal_symbol]]
        rd = covalent_radii[atomic_numbers[donor_symbol]]
        if rm > 0 and rd > 0:
            return float(rm + rd + offset_by_role.get(role, 0.10))
    except Exception:
        pass
    return 2.0 if donor_symbol in ('N', 'O') else 2.1


#: Roles whose bond to a lone metal is sized from crystals of pyridines
#: rather than from covalent radii (``xtal.mof.metal_nodes.PYRIDYL_N``).
#: Not upstream's: see PROVENANCE.md.
_PYRIDINE_ROLES = frozenset({'pyridine', 'pyridine_N', 'pyridine_N_ring6',
                             'pyrimidine_N'})


def _reach(metal_symbol, bb, x_local, n_donors=None):
    """How far from a single metal the connection point meeting ``bb``'s
    point ``x_local`` goes, so the M-donor distance is _target_distance.

    The donors are the atoms that will be bonded (``p1_direct``): the
    real atoms on the X.  Several of them (a chelating carboxylate) are
    met at their mean, nearer by their spread, as
    _metal_target_for_endpoint does.  ``None`` when the point stands for
    no atom.  Never under 0.1 A, which the placement after scaling reads
    as no radius at all.
    """
    x_local = int(x_local)
    donors = []
    for a, b in (bb.bonds if bb.bonds is not None else []):
        a, b = int(a), int(b)
        if b == x_local:
            a, b = b, a
        if a == x_local and bb.atoms[b].symbol != 'X' and b not in donors:
            donors.append(b)
    if not donors:
        return None
    pos = bb.atoms.positions[donors]
    anchor = pos.mean(axis=0)
    role = bb.atoms.info.get('x_role_map', {}).get(x_local, 'unknown')
    # The role as the file states it.  A v2 linker says 'azolate' or
    # 'pyridine_N', which the table does not have, so those get the 0.10
    # offset and not the 0.05 of 'azole' and 'pyridine'.  A pyridine on
    # a metal the crystals have one on takes their length instead.  See
    # PROVENANCE.md.
    target = _target_distance(
        metal_symbol, bb.atoms[donors[0]].symbol, role)
    if role in _PYRIDINE_ROLES and bb.atoms[donors[0]].symbol == 'N':
        from xtal.mof.metal_nodes import pyridyl_length
        target = pyridyl_length(metal_symbol, n_donors) or target
    if len(donors) > 1:
        spread = float(np.mean(np.linalg.norm(pos - anchor, axis=1)))
        target = max(0.8 * target,
                     float(np.sqrt(max(target**2 - spread**2, 1e-8))))
    gap = float(np.linalg.norm(bb.atoms.positions[x_local] - anchor))
    return max(target - gap, 0.11)


class FrameworkAssembler:
    def __init__(self, locator=None, scaler=None):
        self.locator = locator if locator else Locator()
        self.scaler = scaler if scaler else Scaler()

    # ── public API ─────────────────────────────────────────────────────────────

    def make_bbs_by_type(self, topology, node_bbs, edge_bbs=None):
        bbs      = [None] * topology.n_slots
        for i in topology.node_indices:
            t      = topology.node_types[i]
            bbs[i] = node_bbs[t].copy()
        edge_bbs = edge_bbs or {}
        for t in topology.unique_edge_types:
            t = tuple(t)
            if t in edge_bbs and edge_bbs[t] is not None:
                for idx in topology.edge_indices:
                    if tuple(topology.edge_types[idx]) == t:
                        bbs[idx] = edge_bbs[t].copy()
        return bbs

    def build_by_type(self, topology, node_bbs, edge_bbs=None, **kwargs):
        return self.build(
            topology,
            self.make_bbs_by_type(topology, node_bbs, edge_bbs),
            **kwargs,
        )

    # ── debug helpers ──────────────────────────────────────────────────────────

    def _combined_atoms(self, located_bbs, indices=None):
        atom_lists = []
        for i, bb in enumerate(located_bbs):
            if bb is None:
                continue
            if indices is not None and i not in indices:
                continue
            atom_lists.append(bb.atoms.copy())
        if not atom_lists:
            return None
        atoms = atom_lists[0]
        for a in atom_lists[1:]:
            atoms += a
        return atoms

    def _debug_dump(self, debug_dir, name, located_bbs, topology, indices=None):
        if debug_dir is None:
            return
        atoms = self._combined_atoms(located_bbs, indices)
        if atoms is None:
            return
        atoms.set_cell(topology.atoms.cell)
        atoms.set_pbc(True)
        p = Path(debug_dir) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            atoms.write(str(p))
        except Exception:
            atoms.write(str(p.with_suffix('.xyz')))

    # ── main build ─────────────────────────────────────────────────────────────

    def build(self, topology, bbs, permutations=None, **kwargs):

        # ── parse kwargs ───────────────────────────────────────────────────────
        metal_coordination_csv = kwargs.get('metal_coordination_csv', None)
        spacegroup_rotation    = kwargs.get('spacegroup_rotation', False)
        clash_check            = kwargs.get('clash_check', False)
        mlip_calculator        = kwargs.get('calculator', None)
        angle_selection        = kwargs.get('angle_selection', 'best')
        edge_angle_range       = kwargs.get('edge_angle_range', (0, 360))
        edge_angle_step        = kwargs.get('edge_angle_step', 30)
        symprec                = kwargs.get('symprec', 1e-3)
        symmetry_edge_group_mode = kwargs.get('symmetry_edge_group_mode', 'cgd')
        symmetry_member_placement = str(kwargs.get('symmetry_member_placement', 'strict_operation')).lower()
        if symmetry_member_placement == 'strict':
            symmetry_member_placement = 'strict_operation'
        if symmetry_member_placement not in {'angle_relation', 'strict_operation', 'spacegroup_refit'}:
            raise ValueError("symmetry_member_placement must be 'angle_relation', 'strict_operation', or 'spacegroup_refit'.")
        debug_dir              = Path(kwargs['debug_dir']) if kwargs.get('debug_dir') else None
        collision_mode         = kwargs.get('collision_mode', 'strict')
        metal_donor_placement  = bool(kwargs.get('metal_donor_placement', True))
        # Crystal Builder's two behavioural changes, off: no reach for a
        # single metal and no re-fit of a badly fitted node.
        as_published           = bool(kwargs.get('as_published', False))
        accuracy               = int(kwargs.get('accuracy', 6))
        # Low-level assembly controls retained for explicit framework-building
        # strategies and reproducible construction behavior.
        explicit_edge_angles   = kwargs.get('edge_angles', None)
        bond_construction      = str(kwargs.get('bond_construction',
                                                kwargs.get('bond_mode', 'carboxylate_expand'))).lower()
        if bond_construction in {'p1', 'p1_direct'}:
            bond_construction = 'p1_direct'
        elif bond_construction in {'my', 'donor_pair', 'carboxylate', 'carboxylate_expand'}:
            bond_construction = 'carboxylate_expand'
        else:
            raise ValueError(
                "bond_construction must be 'p1_direct' or 'carboxylate_expand'. "
                f"Got {bond_construction!r}.")
        # endpoint_permutation: try both X orderings for asymmetric linkers (off by default).
        endpoint_permutation   = bool(kwargs.get('endpoint_permutation', False))
        angle_log              = bool(kwargs.get('angle_log', False))
        max_angle_orbits_for_best = int(kwargs.get('max_angle_orbits_for_best', 3))
        # If True, all angle candidates with metal-donor distance violations
        # or non-donor metal-intrusion violations are rejected.  This is
        # Retained low-level safety option for direct private-assembler use.
        strict_metal_safe_placement = bool(kwargs.get('strict_metal_safe_placement', True))
        # If True, when no fully metal-safe angle exists, use the least-bad
        # candidate instead of raising in explicit best-effort private builds.
        allow_best_effort_metal_safe = bool(kwargs.get('allow_best_effort_metal_safe', False))
        # Numerical tolerance for non-donor metal intrusion.
        # Example: C cutoff 2.60 Å, distance 2.5989 Å should not hard-fail.
        metal_safe_intrusion_tol = float(kwargs.get('metal_safe_intrusion_tol', 0.02))

        # Optional detailed tracing for metal-safe violations.
        #
        # Usage:
        #   export PORMAKE2_METAL_SAFE_TRACE=/path/to/trace.csv
        #   export PORMAKE2_METAL_SAFE_TRACE_LIMIT=200000
        #
        # The trace file is append-only during one build call and records atom-pair
        # causes of donor-distance and non-donor-intrusion hard violations.
        import os as _pormake2_trace_os
        import csv as _pormake2_trace_csv

        _metal_safe_trace_path = _pormake2_trace_os.environ.get(
            'PORMAKE2_METAL_SAFE_TRACE', ''
        )
        _metal_safe_trace_limit = int(
            _pormake2_trace_os.environ.get('PORMAKE2_METAL_SAFE_TRACE_LIMIT', '200000')
        )
        _metal_safe_trace_state = {'call_id': 0, 'rows': 0, 'header_written': False}

        def _write_metal_safe_trace(row):
            if not _metal_safe_trace_path:
                return
            if _metal_safe_trace_state['rows'] >= _metal_safe_trace_limit:
                return

            fields = [
                'call_id',
                'kind',
                'reason',
                'edge_name',
                'node_index',
                'endpoint_i',
                'metal_symbol',
                'metal_local_index',
                'atom_index',
                'atom_symbol',
                'donor_role',
                'distance',
                'lower',
                'upper',
                'cutoff',
                'target',
                'violation_amount',
                'score_contribution',
            ]

            write_header = False
            if not _metal_safe_trace_state['header_written']:
                write_header = not _pormake2_trace_os.path.exists(_metal_safe_trace_path)
                _metal_safe_trace_state['header_written'] = True

            with open(_metal_safe_trace_path, 'a', newline='') as _f:
                _w = _pormake2_trace_csv.DictWriter(_f, fieldnames=fields)
                if write_header:
                    _w.writeheader()
                _w.writerow({k: row.get(k, '') for k in fields})

            _metal_safe_trace_state['rows'] += 1

        # ── initialise ─────────────────────────────────────────────────────────
        permutations = permutations or {}
        locator      = self.locator
        perm_full    = [None] * topology.n_slots
        for i, perm in permutations.items():
            perm_full[i] = np.array(perm)
        permutations = perm_full
        perm_full_given = [perm is not None for perm in perm_full]
        located_bbs  = [None] * topology.n_slots

        # ── helper: single metal node detection (used in Step 1 and beyond) ───
        def _single_metal_local_index(bb):
            metals     = [a.index for a in bb.atoms if a.symbol in METAL_LIKE]
            real_atoms = [a.index for a in bb.atoms if a.symbol != 'X']
            if len(metals) == 1 and len(real_atoms) == 1:
                return metals[0]
            if len(metals) == 1 and getattr(bb, 'name', '').startswith('M'):
                return metals[0]
            return None

        def _place_single_metal_node_on_topology_slot(node_bb, node_index, perm, topo):
            """Return a single-metal node whose X directions follow topology slot geometry.

            For M-labelled single-metal nodes, the X coordinates in M.xyz are
            only connection labels/order hints.  The final coordination
            configuration should come from the topology node slot.
            """
            metal_local = _single_metal_local_index(node_bb)
            if metal_local is None:
                return node_bb
            bb = node_bb.copy()
            target_dirs = np.asarray(topo.local_structure(node_index).positions, dtype=float)
            center = np.asarray(topo.atoms.positions[node_index], dtype=float)
            pos = bb.atoms.positions.copy()
            old_metal = pos[int(metal_local)].copy()
            cpi = np.asarray(bb.connection_point_indices, dtype=int)
            old_radii = np.linalg.norm(pos[cpi] - old_metal, axis=1)
            pos[int(metal_local)] = center
            perm_arr = np.asarray(perm, dtype=int) if perm is not None else np.arange(len(cpi), dtype=int)
            for local_order, x_order in enumerate(perm_arr):
                if local_order >= len(target_dirs) or int(x_order) >= len(cpi):
                    continue
                d = np.asarray(target_dirs[local_order], dtype=float)
                n = np.linalg.norm(d)
                if n < 1e-12:
                    continue
                radius = float(old_radii[int(x_order)])
                if not np.isfinite(radius) or radius < 0.1:
                    radius = 1.0
                pos[int(cpi[int(x_order)])] = center + radius * d / n
            bb.atoms.set_positions(pos)
            return bb

        # ── Step 1: node locate ────────────────────────────────────────────────
        # Historical single-metal placement before scaling: M-labelled single-metal
        # nodes are passed through the same Locator/Kabsch + permutation machinery
        # as rigid N/cluster nodes.  M-specific topology-direction X placement is
        # still applied after scaling below, matching the historical Builder flow.
        slot_min_rmsd = {}
        for i in topology.node_indices:
            node_bb  = bbs[i]
            target   = topology.local_structure(i)
            bb_name  = getattr(node_bb, 'name', '') or ''
            is_m_node = (str(bb_name).startswith('M')
                         and _single_metal_local_index(node_bb) is not None)

            if permutations[i] is not None:
                located_node, rmsd = locator.locate_with_permutation(
                    target, node_bb, permutations[i])
            elif is_m_node:
                # Historical single-metal behavior: locate M exactly like a rigid
                # node before scaling.  The fitted/permuted M-template connection
                # geometry therefore participates in the scaler target.
                located_node, perm, rmsd = locator.locate(target, node_bb)
                permutations[i] = perm
            else:
                located_node, perm, rmsd = locator.locate(target, node_bb)
                permutations[i] = perm
            if perm_full_given[i] or as_published:
                located_bbs[i] = located_node
                continue

            # PORMAKE 0.2.3's re-fit, which PORMAKE2 dropped: a node over
            # 1 % above its slot's best is located again with more trial
            # orientations, then mirrored.  See PROVENANCE.md.
            key = (topology.get_node_type(i), node_bb.name)
            if key not in slot_min_rmsd:
                chiral_node_bb = node_bb.make_chiral_building_block()
                slot_min_rmsd[key] = min(
                    locator.calculate_rmsd(
                        target, node_bb, max_n_slices=accuracy),
                    locator.calculate_rmsd(target, chiral_node_bb))
            least = slot_min_rmsd[key]
            if rmsd > 1.01 * least:
                located_node, perm, rmsd = locator.locate(
                    target, node_bb, max_n_slices=accuracy)
            if rmsd > 1.01 * least:
                node_bb = node_bb.make_chiral_building_block()
                located_node, perm, rmsd = locator.locate(
                    target, node_bb, max_n_slices=accuracy)
            logger.info(
                "Pre-location at node slot %d, (node type: %s, node bb: %s), "
                "RMSD: %.2E", i, *key, rmsd)
            permutations[i] = perm
            located_bbs[i] = located_node
        self._debug_dump(debug_dir, 'step1_nodes_oriented.xyz',
                         located_bbs, topology, topology.node_indices)

        # ── Step 2: edge permutation + scale ───────────────────────────────────
        for e in topology.edge_indices:
            if bbs[e]:
                located_bbs[e] = bbs[e]
                n1, n2 = topology.neighbor_list[e]
                p = ([0, 1]
                     if topology.node_types[n1.index] <= topology.node_types[n2.index]
                     else [1, 0])
                permutations[e] = np.array(p)

        # ── Step 2a: a single metal reaches its donors ─────────────────────────
        # The files put a donor's X at 0.9 A and the metal's at 0.9 A, so as
        # published every M-donor bond is 1.8 A and the cell is sized from it.
        # The metal's X takes up what is left of _target_distance instead.
        if not as_published:
            for e in topology.edge_indices:
                ends = []
                for n in topology.neighbor_list[e]:
                    bb = located_bbs[n.index]
                    for o, m in enumerate(topology.neighbor_list[n.index]):
                        if np.linalg.norm(m.distance_vector + n.distance_vector) < 0.01:
                            break
                    ends.append((n.index, int(
                        bb.connection_point_indices[permutations[n.index]][o])))
                if bbs[e]:
                    meets = [(bbs[e], int(x)) for x in
                             bbs[e].connection_point_indices[permutations[e]]]
                else:
                    meets = [(located_bbs[i], x) for i, x in reversed(ends)]
                for (i, x), (other, other_x) in zip(ends, meets):
                    metal = _single_metal_local_index(located_bbs[i])
                    if metal is None:
                        continue
                    radius = _reach(
                        located_bbs[i].atoms[metal].symbol, other, other_x,
                        len(located_bbs[i].connection_point_indices))
                    if radius is None:
                        continue
                    pos = located_bbs[i].atoms.positions.copy()
                    d = pos[x] - pos[metal]
                    pos[x] = pos[metal] + radius * d / np.linalg.norm(d)
                    located_bbs[i].atoms.set_positions(pos)

        original_topology = topology
        topology, scaling_result = self.scaler.scale(
            topology, located_bbs, permutations, return_result=True)
        self._debug_dump(debug_dir, 'step2_scaled_nodes.xyz',
                         located_bbs, topology, topology.node_indices)

        rmsd_values = []
        for i in topology.node_indices:
            target = topology.local_structure(i)
            bb_name = getattr(located_bbs[i], 'name', '') or ''
            is_m_node = (str(bb_name).startswith('M')
                         and _single_metal_local_index(located_bbs[i]) is not None)
            if is_m_node:
                located_bbs[i] = _place_single_metal_node_on_topology_slot(
                    located_bbs[i], i, permutations[i], topology)
                # Its points are put on the net's own directions.
                rmsd_values.append(0.0)
            else:
                located_bbs[i], rmsd = locator.locate_with_permutation(
                    target, located_bbs[i], permutations[i])
                located_bbs[i].set_centroid(topology.atoms.positions[i])
                rmsd_values.append(rmsd)
        self._debug_dump(debug_dir, 'step3_nodes_placed.xyz',
                         located_bbs, topology, topology.node_indices)

        c    = topology.atoms.cell
        invc = np.linalg.inv(c)

        # ══════════════════════════════════════════════════════════════════════
        # inner helpers
        # ══════════════════════════════════════════════════════════════════════

        def find_matched_atom_indices(e):
            """X-atom local indices in node1/node2 that face edge e."""
            n1, n2   = topology.neighbor_list[e]
            bb1, bb2 = located_bbs[n1.index], located_bbs[n2.index]
            a1 = a2  = 0
            for o, n in enumerate(topology.neighbor_list[n1.index]):
                if np.linalg.norm(n.distance_vector + n1.distance_vector) < 0.1:
                    a1 = bb1.connection_point_indices[permutations[n1.index]][o]
                    break
            for o, n in enumerate(topology.neighbor_list[n2.index]):
                if np.linalg.norm(n.distance_vector + n2.distance_vector) < 0.1:
                    a2 = bb2.connection_point_indices[permutations[n2.index]][o]
                    break
            return a1, a2

        def edge_target(e_idx, with_shifts=False):
            n1, n2    = topology.neighbor_list[e_idx]
            a1, a2    = find_matched_atom_indices(e_idx)
            r1_actual = located_bbs[n1.index].atoms.positions[a1]
            r2_actual = located_bbs[n2.index].atoms.positions[a2]
            d         = n2.distance_vector - n1.distance_vector
            ri        = topology.atoms.positions[n1.index]
            rj        = topology.atoms.positions[n2.index]
            image     = (d - (rj - ri)) @ invc
            d_vec     = r2_actual - r1_actual + image @ c
            r1_target = r1_actual
            r2_target = r1_actual + d_vec
            if with_shifts:
                return r1_target, r2_target, a1, a2, np.zeros(3), r2_target - r2_actual
            return r1_target, r2_target, a1, a2

        # ── donor / metal-target helpers ───────────────────────────────────────

        def _edge_x_donor_locals(edge_bb, x_local):
            neighs = []
            bonds  = edge_bb.bonds if edge_bb.bonds is not None else []
            for a, b in bonds:
                a, b = int(a), int(b)
                if a == int(x_local) and edge_bb.atoms[b].symbol != 'X':
                    neighs.append(b)
                elif b == int(x_local) and edge_bb.atoms[a].symbol != 'X':
                    neighs.append(a)
            role_map = edge_bb.atoms.info.get('x_role_map', {})
            if role_map.get(int(x_local)) == 'carboxylate':
                for n in list(neighs):
                    if edge_bb.atoms[n].symbol != 'O':
                        continue
                    for aa, bb_ in bonds:
                        aa, bb_ = int(aa), int(bb_)
                        c_idx   = None
                        if aa == n and edge_bb.atoms[bb_].symbol == 'C':
                            c_idx = bb_
                        elif bb_ == n and edge_bb.atoms[aa].symbol == 'C':
                            c_idx = aa
                        if c_idx is None:
                            continue
                        for u, v in bonds:
                            u, v  = int(u), int(v)
                            other = None
                            if u == c_idx and edge_bb.atoms[v].symbol == 'O':
                                other = v
                            elif v == c_idx and edge_bb.atoms[u].symbol == 'O':
                                other = u
                            if other is not None and other not in neighs:
                                neighs.append(other)
            out, seen = [], set()
            for n in neighs:
                if n not in seen:
                    seen.add(n); out.append(n)
            return out

        def _donor_anchor_and_symbol(edge_bb, x_local):
            donors = _edge_x_donor_locals(edge_bb, x_local)
            if not donors:
                return edge_bb.atoms[int(x_local)].position.copy(), 'X'
            pos  = np.mean(edge_bb.atoms.positions[donors], axis=0)
            syms = [edge_bb.atoms[i].symbol for i in donors]
            ref  = 'O' if 'O' in syms else ('N' if 'N' in syms else syms[0])
            return pos, ref

        def _distance_tolerances(donor_role='unknown'):
            role = str(donor_role or 'unknown')
            if role in ('carboxylate', 'carboxylate_bidentate'):
                return 0.40, 0.70
            if role in ('pyridine', 'pyridine_N_ring6'):
                return 0.35, 0.50
            if role in ('azole', 'azole_N_ring5'):
                return 0.35, 0.55
            if role in ('chain_n', 'chain_N'):
                return 0.35, 0.60
            return 0.35, 0.70

        def _metal_target_for_endpoint(node_slot, edge_bb, x_local,
                                        node_x_pos, shift=None):
            node_bb      = located_bbs[node_slot]
            metal_local  = _single_metal_local_index(node_bb)
            if metal_local is None:
                return None
            shift        = np.zeros(3) if shift is None else np.asarray(shift, float)
            metal_pos    = node_bb.atoms.positions[metal_local] + shift
            _, donor_sym = _donor_anchor_and_symbol(edge_bb, x_local)
            donors       = _edge_x_donor_locals(edge_bb, x_local)
            direction    = np.asarray(node_x_pos, float) - metal_pos
            norm         = np.linalg.norm(direction)
            if norm < 1e-12:
                return None
            direction   /= norm
            target_md    = _target_distance(node_bb.atoms[metal_local].symbol, donor_sym, edge_bb.atoms.info.get('x_role_map', {}).get(int(x_local), 'unknown'))
            anchor_dist  = target_md
            if len(donors) > 1:
                dp     = edge_bb.atoms.positions[donors]
                anchor = np.mean(dp, axis=0)
                spread = float(np.mean(np.linalg.norm(dp - anchor, axis=1)))
                if spread < target_md:
                    anchor_dist = max(
                        0.8 * target_md,
                        float(np.sqrt(max(target_md**2 - spread**2, 1e-8))))
            return metal_pos + direction * anchor_dist

        def _metal_pair_abs_bounds(metal_symbol, donor_symbol):
            """Absolute M-donor safety bounds used during initial build.

            These are conservative bounds for avoiding pathological starting
            structures that confuse CCDC/MOSAEC bond perception.  They are not
            intended to be a final chemistry model.
            """
            m = str(metal_symbol)
            d = str(donor_symbol)

            # Current important family: W/Mo/Cr with N/O donor.
            if (m, d) in {
                    ('W', 'N'), ('W', 'O'),
                    ('Mo', 'N'), ('Mo', 'O'),
                    ('Cr', 'N'), ('Cr', 'O')}:
                return 1.85, 2.60

            # Common transition metal donor safety bounds.
            if d in {'N', 'O'}:
                return 1.75, 2.70
            if d in {'S', 'P'}:
                return 2.00, 3.00

            return 1.65, 2.90

        def _nondonor_intrusion_cutoff(metal_symbol, atom_symbol):
            """Minimum allowed M--non-donor distance.

            If a non-donor atom comes closer than this, CCDC can perceive
            unintended M-C, M-H, or M-pi contacts.  Such angle candidates are
            treated as hard violations.
            """
            sym = str(atom_symbol)

            if sym == 'C':
                return 2.60
            if sym == 'H':
                return 2.20
            if sym in {'N', 'O'}:
                return 2.30
            if sym in {'S', 'P'}:
                return 2.45
            return 2.35

        def _metal_nondonor_intrusion_score_and_hard_violations(
                placed, edge_bb, edge_perm, n1, n2, shifts):
            """Return penalty for non-donor atoms entering metal sphere.

            Allowed near metal:
              - X placeholder atom
              - intended donor atoms represented by the endpoint X
                including carboxylate-expanded donors from _edge_x_donor_locals

            Penalized near metal:
              - linker C/H atoms
              - non-intended N/O/S/P atoms
              - any other non-donor linker atom

            This directly targets cases where CCDC assign_bonds() sees
            unintended M-C or M-pi neighbours.
            """
            score = 0.0
            hard_violations = 0

            for ep_i, node in enumerate((n1, n2)):
                node_bb = located_bbs[node.index]
                metal_local = _single_metal_local_index(node_bb)
                if metal_local is None:
                    continue

                metal_sym = node_bb.atoms[metal_local].symbol
                metal_pos = node_bb.atoms.positions[metal_local] + shifts[ep_i]

                try:
                    x_local = int(edge_bb.connection_point_indices[edge_perm[ep_i]])
                except Exception:
                    continue

                donors = set(int(i) for i in _edge_x_donor_locals(edge_bb, x_local))
                allowed = set(donors)
                allowed.add(int(x_local))

                for i, atom in enumerate(placed.atoms):
                    sym = atom.symbol

                    if sym == 'X':
                        continue
                    if int(i) in allowed:
                        continue

                    d = float(np.linalg.norm(placed.atoms.positions[i] - metal_pos))
                    cutoff = _nondonor_intrusion_cutoff(metal_sym, sym)

                    if d < cutoff - metal_safe_intrusion_tol:
                        hard_violations += 1
                        _sc = 500.0 * (cutoff - d) ** 2
                        score += _sc
                        _write_metal_safe_trace({
                            'call_id': _metal_safe_trace_state.get('call_id', ''),
                            'kind': 'nondonor_intrusion',
                            'reason': 'too_close_to_metal',
                            'edge_name': getattr(edge_bb, 'name', ''),
                            'node_index': getattr(node, 'index', ''),
                            'endpoint_i': ep_i,
                            'metal_symbol': metal_sym,
                            'metal_local_index': metal_local,
                            'atom_index': i,
                            'atom_symbol': sym,
                            'distance': d,
                            'cutoff': cutoff,
                            'violation_amount': cutoff - d,
                            'score_contribution': _sc,
                        })

            return float(score), int(hard_violations)

        def _metal_donor_score_and_hard_violations(
                placed, edge_bb, edge_perm, n1, n2, shifts):
            """Return total metal-safety score and hard violation count.

            Components:
              1. Intended donor-metal distance score.
              2. Absolute lower/upper M-donor safety bounds.
              3. Non-donor intrusion penalty around metal.

            The return signature is intentionally unchanged:
              (soft_score, hard_violation_count)
            """
            _metal_safe_trace_state['call_id'] += 1
            _trace_call_id = _metal_safe_trace_state['call_id']
            score = 0.0
            hard_violations = 0
            role_map = edge_bb.atoms.info.get('x_role_map', {})

            for ep_i, node in enumerate((n1, n2)):
                node_bb = located_bbs[node.index]
                metal_local = _single_metal_local_index(node_bb)
                if metal_local is None:
                    continue

                metal_sym = node_bb.atoms[metal_local].symbol
                metal_pos = node_bb.atoms.positions[metal_local] + shifts[ep_i]

                try:
                    x_local = int(edge_bb.connection_point_indices[edge_perm[ep_i]])
                except Exception:
                    continue

                donors = _edge_x_donor_locals(edge_bb, x_local)
                if not donors:
                    continue

                donor_role = role_map.get(int(x_local), 'unknown')

                for i in donors:
                    donor_sym = edge_bb.atoms[i].symbol
                    target = _target_distance(metal_sym, donor_sym, donor_role)
                    lower_tol, upper_tol = _distance_tolerances(donor_role)

                    lower = target - lower_tol
                    upper = target + upper_tol

                    # Add absolute safety bounds to prevent pathological contacts.
                    abs_lower, abs_upper = _metal_pair_abs_bounds(metal_sym, donor_sym)
                    lower = max(lower, abs_lower)
                    upper = min(upper, abs_upper)

                    d = float(np.linalg.norm(placed.atoms.positions[i] - metal_pos))

                    if d < lower:
                        _sc = 150.0 * (lower - d) ** 2
                        score += _sc
                        hard_violations += 1
                        _write_metal_safe_trace({
                            'call_id': _trace_call_id,
                            'kind': 'donor_distance',
                            'reason': 'too_short',
                            'edge_name': getattr(edge_bb, 'name', ''),
                            'node_index': getattr(node, 'index', ''),
                            'endpoint_i': ep_i,
                            'metal_symbol': metal_sym,
                            'metal_local_index': metal_local,
                            'atom_index': i,
                            'atom_symbol': donor_sym,
                            'donor_role': donor_role,
                            'distance': d,
                            'lower': lower,
                            'upper': upper,
                            'target': target,
                            'violation_amount': lower - d,
                            'score_contribution': _sc,
                        })
                    elif d > upper:
                        _sc = 50.0 * (d - upper) ** 2
                        score += _sc
                        hard_violations += 1
                        _write_metal_safe_trace({
                            'call_id': _trace_call_id,
                            'kind': 'donor_distance',
                            'reason': 'too_long',
                            'edge_name': getattr(edge_bb, 'name', ''),
                            'node_index': getattr(node, 'index', ''),
                            'endpoint_i': ep_i,
                            'metal_symbol': metal_sym,
                            'metal_local_index': metal_local,
                            'atom_index': i,
                            'atom_symbol': donor_sym,
                            'donor_role': donor_role,
                            'distance': d,
                            'lower': lower,
                            'upper': upper,
                            'target': target,
                            'violation_amount': d - upper,
                            'score_contribution': _sc,
                        })
                    else:
                        score += (d - target) ** 2

            # Add non-donor intrusion component.
            intrusion_score, intrusion_hard = (
                _metal_nondonor_intrusion_score_and_hard_violations(
                    placed, edge_bb, edge_perm, n1, n2, shifts)
            )
            score += intrusion_score
            hard_violations += intrusion_hard

            return float(score), int(hard_violations)

        def _metal_donor_score(placed, edge_bb, edge_perm, n1, n2, shifts):
            return _metal_donor_score_and_hard_violations(
                placed, edge_bb, edge_perm, n1, n2, shifts)[0]

        # ── geometry helpers ───────────────────────────────────────────────────

        def _rotation_matrix_from_vectors(v_from, v_to):
            v_from = np.asarray(v_from, float)
            v_to   = np.asarray(v_to,   float)
            nf = np.linalg.norm(v_from); nt = np.linalg.norm(v_to)
            if nf < 1e-12 or nt < 1e-12:
                return np.eye(3)
            v_from /= nf; v_to /= nt
            cross = np.cross(v_from, v_to)
            dot   = float(np.clip(np.dot(v_from, v_to), -1.0, 1.0))
            if np.linalg.norm(cross) < 1e-12:
                if dot > 0:
                    return np.eye(3)
                axis = np.array([1., 0., 0.])
                if abs(v_from[0]) > 0.9:
                    axis = np.array([0., 1., 0.])
                axis = axis - np.dot(axis, v_from) * v_from
                axis /= np.linalg.norm(axis)
                return Rotation.from_rotvec(np.pi * axis).as_matrix()
            rotvec = np.arccos(dot) * cross / np.linalg.norm(cross)
            return Rotation.from_rotvec(rotvec).as_matrix()

        def _apply_two_anchor_transform(edge_bb, src_anchors, tgt_anchors):
            p0, p1 = [np.asarray(x, float) for x in src_anchors]
            q0, q1 = [np.asarray(x, float) for x in tgt_anchors]
            pm = 0.5 * (p0 + p1); qm = 0.5 * (q0 + q1)
            R  = _rotation_matrix_from_vectors(p1 - p0, q1 - q0)
            placed = edge_bb.copy()
            placed.atoms.set_positions((placed.atoms.positions - pm) @ R.T + qm)
            return placed

        def _rotate_about_axis(bb, point, axis, angle_deg):
            if abs(angle_deg) < 1e-10:
                return bb
            axis = np.asarray(axis, float)
            n    = np.linalg.norm(axis)
            if n < 1e-12:
                return bb
            R  = Rotation.from_rotvec(np.deg2rad(angle_deg) * axis / n).as_matrix()
            p0 = np.asarray(point, float)
            bb.atoms.set_positions((bb.atoms.positions - p0) @ R.T + p0)
            return bb

        # ── edge placement ─────────────────────────────────────────────────────

        def place_edge_basic(e_idx, ang):
            """Place edge via X-X fitting + optional axial rotation."""
            bb_e = bbs[e_idx]
            r1, r2, _a1, _a2, shift1, shift2 = edge_target(e_idx, with_shifts=True)
            n1, n2 = topology.neighbor_list[e_idx]

            if metal_donor_placement:
                base_perm       = np.asarray(permutations[e_idx], dtype=int)
                candidate_perms = [base_perm]
                if endpoint_permutation and len(base_perm) == 2:
                    rev = base_perm[::-1].copy()
                    if not np.array_equal(rev, base_perm):
                        candidate_perms.append(rev)
                best = None
                for edge_perm in candidate_perms:
                    x1 = int(bb_e.connection_point_indices[edge_perm[0]])
                    x2 = int(bb_e.connection_point_indices[edge_perm[1]])
                    s1, _ = _donor_anchor_and_symbol(bb_e, x1)
                    s2, _ = _donor_anchor_and_symbol(bb_e, x2)
                    t1 = _metal_target_for_endpoint(n1.index, bb_e, x1, r1, shift1)
                    t2 = _metal_target_for_endpoint(n2.index, bb_e, x2, r2, shift2)
                    if t1 is None and t2 is None:
                        continue
                    if t1 is None: t1 = r1; s1 = bb_e.atoms.positions[x1]
                    if t2 is None: t2 = r2; s2 = bb_e.atoms.positions[x2]
                    placed = _apply_two_anchor_transform(bb_e, (s1, s2), (t1, t2))
                    placed = _rotate_about_axis(
                        placed,
                        0.5 * (np.asarray(t1) + np.asarray(t2)),
                        np.asarray(t2) - np.asarray(t1), ang)
                    score = _metal_donor_score(
                        placed, bb_e, edge_perm, n1, n2, (shift1, shift2))
                    if best is None or score < best[0]:
                        best = (score, edge_perm.copy(), placed)
                if best is not None:
                    permutations[e_idx] = best[1]
                    return best[2]

            # fallback: pure X-X fitting
            target = LocalStructure(np.array([r1, r2]), [0, 1])
            placed, _ = locator.locate_with_permutation(
                target, bb_e, permutations[e_idx])
            if abs(ang) > 1e-8:
                placed.atoms = rotate_edge(placed, ang, inplace=False)
            placed.set_centroid(0.5 * (r1 + r2))
            return placed

        def _apply_sym_operation_to_bb(rep_bb, op):
            """Apply the full fractional space-group operation to all atoms.

            For row-vector fractional coordinates f, spglib operations are used
            as f' = f @ R.T + t.  This is the strict member-generation step:
            no Kabsch/local refit is performed here.  A final integer lattice
            translation is allowed only to put the symmetry image in the same
            periodic image as the member edge slot used by the assembler.
            """
            frac = rep_bb.atoms.positions @ invc
            frac2 = frac @ np.asarray(op.rotation, float).T + np.asarray(op.translation, float)
            placed = rep_bb.copy()
            placed.atoms.set_positions(frac2 @ c)
            return placed

        def _translate_sym_image_to_member_slot(placed, member_e):
            """Move a symmetry image by an integer lattice vector only.

            This keeps the image symmetry-equivalent while avoiding large direct
            distances in metal-donor scoring and final bond-image assignment.
            """
            r1, r2, *_ = edge_target(member_e)
            p_n1 = np.asarray(r1, float)
            p_n2 = np.asarray(r2, float)
            target_mid = 0.5 * (p_n1 + p_n2)
            try:
                cpi = np.asarray(placed.connection_point_indices, dtype=int)
                if len(cpi) >= 2:
                    cur_mid = 0.5 * (placed.atoms.positions[int(cpi[0])] + placed.atoms.positions[int(cpi[1])])
                else:
                    cur_mid = np.mean(placed.atoms.positions, axis=0)
            except Exception:
                cur_mid = np.mean(placed.atoms.positions, axis=0)
            shift_int = np.rint((target_mid - cur_mid) @ invc).astype(int)
            placed.atoms.set_positions(placed.atoms.positions + shift_int @ c)
            return placed, p_n1, p_n2

        def _place_with_specific_op(rep_bb, member_e, op):
            """Apply a single given symmetry op and translate to member slot."""
            placed = _apply_sym_operation_to_bb(rep_bb, op)
            placed, p_n1, p_n2 = _translate_sym_image_to_member_slot(placed, member_e)
            return placed, p_n1, p_n2

        def _op_node_match_error(placed, member_e, p_n1, p_n2):
            """How well do the placed edge's connection points coincide with the
            actual node-X targets of the member slot?  Lower is better.

            This is the criterion that distinguishes, e.g., a C-centering
            translation (keeps orientation) from an inversion (flips it): only
            the operation consistent with the surrounding nodes gives small
            error, and that is the one preserving the global spacegroup."""
            try:
                cpi = placed.connection_point_indices
                x0  = placed.atoms.positions[int(cpi[0])]
                x1  = placed.atoms.positions[int(cpi[1])]
            except Exception:
                return 1e9

            def _mic(pa, pb):
                df = (np.asarray(pa) - np.asarray(pb)) @ invc
                df = (df + 0.5) % 1.0 - 0.5
                return float(np.linalg.norm(df @ c))

            # endpoint assignment is free (edge undirected): take the better
            fwd = _mic(x0, p_n1) + _mic(x1, p_n2)
            rev = _mic(x0, p_n2) + _mic(x1, p_n1)
            return min(fwd, rev)

        def sym_place_from_rep(rep_e, member_e, rep_bb, refit=False):
            """Place member edge from representative by space-group operation.

            Multiple space-group operations may map the representative edge slot
            onto the member edge slot (an edge is an undirected pair of points).
            For a *directional* building block these operations are NOT
            equivalent — a pure translation preserves orientation while an
            inversion/mirror flips it.  Picking the wrong one silently destroys
            part of the crystal spacegroup (e.g. C-centering in Cmce → Pmna).

            We therefore enumerate all valid operations and choose the one whose
            placed connection points best coincide with the member slot's actual
            node-X targets.  That operation is, by construction, the one
            consistent with the surrounding nodes and hence the one that
            preserves the global symmetry.
            """
            ops = edge_sym.all_symmetry_ops_global(rep_e, member_e)
            if not ops:
                logger.warning(
                    'No symmetry op edge %s → %s; using direct placement.',
                    rep_e, member_e)
                return place_edge_basic(member_e, applied_edge_angles.get(rep_e, 0.0))

            best = None
            for op in ops:
                placed_try, q_n1, q_n2 = _place_with_specific_op(rep_bb, member_e, op)
                err = _op_node_match_error(placed_try, member_e, q_n1, q_n2)
                if best is None or err < best[0]:
                    best = (err, op, placed_try, q_n1, q_n2)

            _, op, placed, p_n1, p_n2 = best
            if len(ops) > 1 and angle_log:
                logger.info('[op-select] edge %s→%s: chose op among %d '
                            '(node-match err=%.4f)',
                            rep_e, member_e, len(ops), best[0])

            # permutation propagation / optional Kabsch refit
            try:
                rep_perm = np.asarray(permutations[rep_e], dtype=int)
                cpi_e = placed.connection_point_indices
                x0_pos = placed.atoms.positions[int(cpi_e[0])]
                x1_pos = placed.atoms.positions[int(cpi_e[1])]
                def _mic_norm(pa, pb):
                    df = (np.asarray(pa) - np.asarray(pb)) @ invc
                    df = (df + 0.5) % 1.0 - 0.5
                    return float(np.linalg.norm(df @ c))
                dist_fwd = _mic_norm(x0_pos, p_n1) + _mic_norm(x1_pos, p_n2)
                dist_rev = _mic_norm(x0_pos, p_n2) + _mic_norm(x1_pos, p_n1)
                permutations[member_e] = (rep_perm.copy() if dist_fwd <= dist_rev
                                          else rep_perm[::-1].copy())
            except Exception:
                pass

            if not refit:
                return placed

            # edge_target already gives the correct node-X positions (r1→n1,
            # r2→n2). Refit is a legacy/rigid-cluster compatibility option; it
            # should not be called strict spacegroup placement.
            try:
                cpi_e = placed.connection_point_indices   # [X0_idx, X1_idx]
                x0_pos = placed.atoms.positions[int(cpi_e[0])]
                x1_pos = placed.atoms.positions[int(cpi_e[1])]

                dist_fwd = (np.linalg.norm(x0_pos - p_n1)
                            + np.linalg.norm(x1_pos - p_n2))
                dist_rev = (np.linalg.norm(x0_pos - p_n2)
                            + np.linalg.norm(x1_pos - p_n1))

                rep_perm = np.asarray(permutations[rep_e], dtype=int)
                if dist_fwd <= dist_rev:
                    tgt_src  = np.array([x0_pos, x1_pos])
                    tgt_dst  = np.array([p_n1,   p_n2])
                    fin_perm = rep_perm.copy()
                else:
                    tgt_src  = np.array([x1_pos, x0_pos])
                    tgt_dst  = np.array([p_n1,   p_n2])
                    fin_perm = rep_perm[::-1].copy()

                src_c = tgt_src.mean(axis=0)
                dst_c = tgt_dst.mean(axis=0)
                A     = (tgt_src - src_c).T @ (tgt_dst - dst_c)
                U, _, Vt = np.linalg.svd(A)
                if np.linalg.det(Vt.T @ U.T) < 0:
                    Vt[-1] *= -1
                R_kabsch = Vt.T @ U.T
                pos = placed.atoms.positions.copy()
                pos = (pos - src_c) @ R_kabsch.T + src_c
                placed.atoms.set_positions(pos)
                placed.set_centroid(centroid_tgt)
                permutations[member_e] = fin_perm
            except Exception:
                pass

            return placed

        # ── ring / clash helpers ───────────────────────────────────────────────

        def _bb_ring_cycles(bb, max_size=6):
            bonds = bb.bonds if bb.bonds is not None else []
            heavy = {i for i, a in enumerate(bb.atoms) if a.symbol not in ('H', 'X')}
            adj   = {i: set() for i in heavy}
            for a, b in bonds:
                a, b = int(a), int(b)
                if a in heavy and b in heavy:
                    adj[a].add(b); adj[b].add(a)
            cycles = set()
            for start in sorted(heavy):
                stack = [(start, [start])]
                while stack:
                    cur, path = stack.pop()
                    if len(path) > max_size:
                        continue
                    for nb in adj.get(cur, ()):
                        if nb == start and len(path) >= 5:
                            cyc = path[:]
                            m   = min(cyc); k = cyc.index(m)
                            r1_ = tuple(cyc[k:] + cyc[:k])
                            rev = list(reversed(cyc)); k2 = rev.index(m)
                            r2_ = tuple(rev[k2:] + rev[:k2])
                            cycles.add(min(r1_, r2_))
                        elif nb not in path and nb > start:
                            stack.append((nb, path + [nb]))
            return [list(cyc) for cyc in cycles if 5 <= len(cyc) <= 6]

        def _ring_plane(points):
            pts    = np.asarray(points, float)
            center = pts.mean(axis=0)
            if len(pts) < 3:
                return center, np.array([0., 0., 1.]), 0.
            _, _, vh = np.linalg.svd(pts - center, full_matrices=False)
            normal   = vh[-1]
            n_norm   = np.linalg.norm(normal)
            normal   = np.array([0., 0., 1.]) if n_norm < 1e-12 else normal / n_norm
            radius   = float(np.mean(np.linalg.norm(pts - center, axis=1)))
            return center, normal, radius

        def _seg_plane_intersect(p0, p1, center, normal):
            p0 = np.asarray(p0, float); p1 = np.asarray(p1, float)
            d0 = float(np.dot(p0 - center, normal))
            d1 = float(np.dot(p1 - center, normal))
            if abs(d0) < 1e-12 and abs(d1) < 1e-12:
                return None
            if d0 * d1 > 0:
                return None
            denom = d0 - d1
            if abs(denom) < 1e-12:
                return None
            t = d0 / denom
            if t <= 1e-6 or t >= 1. - 1e-6:
                return None
            return p0 + t * (p1 - p0)

        def penetration_count(loc_bbs):
            mode        = str(collision_mode).lower()
            plane_tol   = 0.38 if mode == 'strict' else 0.25
            core_factor = 0.72 if mode == 'strict' else 0.58
            records     = []
            for slot, bb in enumerate(loc_bbs):
                if bb is None:
                    continue
                rings = []
                for cyc in _bb_ring_cycles(bb):
                    center, normal, radius = _ring_plane(bb.atoms.positions[cyc])
                    if radius > 0.3:
                        rings.append((cyc, center, normal, radius))
                heavy  = [i for i, a in enumerate(bb.atoms)
                           if a.symbol not in ('H', 'X')]
                hset   = set(heavy)
                hbonds = [(int(a), int(b))
                          for a, b in (bb.bonds if bb.bonds is not None else [])
                          if int(a) in hset and int(b) in hset]
                records.append((slot, bb, rings, heavy, hbonds))
            count = 0
            for _sr, _bb_r, rings, _h_r, _hb_r in records:
                for _cyc, center, normal, radius in rings:
                    core_r = max(0.35, core_factor * radius)
                    for _so, bb_o, _ro, heavy_o, hbonds_o in records:
                        if _so == _sr:
                            continue
                        for ai in heavy_o:
                            pnt = bb_o.atoms.positions[ai]
                            h   = abs(float(np.dot(pnt - center, normal)))
                            rv  = pnt - center - np.dot(pnt - center, normal) * normal
                            if h < plane_tol and float(np.linalg.norm(rv)) < core_r:
                                count += 1
                        for a, b in hbonds_o:
                            inter = _seg_plane_intersect(
                                bb_o.atoms.positions[a],
                                bb_o.atoms.positions[b], center, normal)
                            if inter is None:
                                continue
                            rv = inter - center - np.dot(inter - center, normal) * normal
                            if float(np.linalg.norm(rv)) < core_r:
                                count += 1
            return int(count)

        def _vdw_radius(sym):
            try:
                r = float(vdw_radii[atomic_numbers[sym]])
                if np.isfinite(r) and r > 0:
                    return r
            except Exception:
                pass
            try:
                r = float(covalent_radii[atomic_numbers[sym]])
                if np.isfinite(r) and r > 0:
                    return 1.45 * r
            except Exception:
                pass
            return 1.7

        def _mic_dist(pa, pb):
            df = (np.asarray(pa) - np.asarray(pb)) @ invc
            df = (df + 0.5) % 1.0 - 0.5
            return float(np.linalg.norm(df @ c))

        def _bb_real_neighbors_of_x(bb, x_local):
            out = []
            for a, b in (bb.bonds if bb.bonds is not None else []):
                a, b = int(a), int(b)
                if a == int(x_local) and bb.atoms[b].symbol != 'X':
                    out.append(b)
                elif b == int(x_local) and bb.atoms[a].symbol != 'X':
                    out.append(a)
            ded, seen = [], set()
            for x in out:
                if x not in seen:
                    seen.add(x); ded.append(x)
            return ded

        def _allowed_cross_pairs(slot_a, slot_b, cur_bbs):
            """Return local atom pairs that are intended node-linker donor bonds.

            cur_bbs is the current placement list (may be a temp list during
            angle search — not located_bbs, which has None for unplaced edges).

            Handles the case where both edge endpoints connect to the same node
            slot (e.g. pcu self-loops via periodic boundary), by processing
            endpoint 0 and endpoint 1 independently instead of using if-else.
            """
            allowed = set()
            for e_slot, n_slot, rev in (
                    (slot_a, slot_b, False), (slot_b, slot_a, True)):
                if (e_slot not in topology.edge_indices
                        or n_slot not in topology.node_indices):
                    continue
                n1_, n2_ = topology.neighbor_list[e_slot]
                if n_slot not in (n1_.index, n2_.index):
                    continue
                edge_bb_cur = cur_bbs[e_slot]
                node_bb_cur = cur_bbs[n_slot]
                if edge_bb_cur is None or node_bb_cur is None:
                    continue
                try:
                    nx1, nx2 = find_matched_atom_indices(e_slot)
                    perm_e    = permutations[e_slot]
                    cpi_e     = edge_bb_cur.connection_point_indices
                    # Process endpoint 0 (n1 side) if this node slot matches n1
                    if n_slot == n1_.index:
                        nx = int(nx1)
                        ex = int(cpi_e[perm_e[0]])
                        for ni in _bb_real_neighbors_of_x(node_bb_cur, nx):
                            for ei in _edge_x_donor_locals(edge_bb_cur, ex):
                                if n_slot == slot_a:
                                    allowed.add((ni, ei))
                                else:
                                    allowed.add((ei, ni))
                    # Process endpoint 1 (n2 side) if this node slot matches n2
                    # (separate if — not elif — so n1==n2 case gets both endpoints)
                    if n_slot == n2_.index:
                        nx = int(nx2)
                        ex = int(cpi_e[perm_e[1]])
                        for ni in _bb_real_neighbors_of_x(node_bb_cur, nx):
                            for ei in _edge_x_donor_locals(edge_bb_cur, ex):
                                if n_slot == slot_a:
                                    allowed.add((ni, ei))
                                else:
                                    allowed.add((ei, ni))
                except Exception:
                    continue
            return allowed

        def evaluate_full_structure(temp_edge_bbs):
            temp   = list(located_bbs)
            for e, bb in temp_edge_bbs.items():
                temp[e] = bb
            n_pen  = penetration_count(temp) if clash_check else 0
            scale  = 0.72 if str(collision_mode).lower() == 'strict' else 0.62
            n_clash, min_gap = 0, 1.0e9
            slots  = [i for i, bb in enumerate(temp) if bb is not None]
            for pos_i, si in enumerate(slots):
                bb_i    = temp[si]
                atoms_i = bb_i.atoms
                idx_i   = [a.index for a in atoms_i if a.symbol != 'X']
                for sj in slots[pos_i + 1:]:
                    bb_j    = temp[sj]
                    atoms_j = bb_j.atoms
                    idx_j   = [a.index for a in atoms_j if a.symbol != 'X']
                    # pass temp so edge BBs placed during angle search are visible
                    allowed = _allowed_cross_pairs(si, sj, temp)
                    for ii in idx_i:
                        sym_i = atoms_i[ii].symbol
                        for jj in idx_j:
                            if (ii, jj) in allowed:
                                continue
                            sym_j = atoms_j[jj].symbol
                            ps    = scale * (0.72 if 'H' in (sym_i, sym_j) else 1.0)
                            cutoff = ps * (_vdw_radius(sym_i) + _vdw_radius(sym_j))
                            d      = _mic_dist(atoms_i.positions[ii],
                                               atoms_j.positions[jj])
                            gap    = d - cutoff
                            if gap < min_gap:
                                min_gap = gap
                            if gap < 0:
                                n_clash += 1
            if min_gap == 1.0e9:
                min_gap = 0.0
            return int(n_pen), int(n_clash), float(min_gap)

        # ══════════════════════════════════════════════════════════════════════
        # Step 4: edge angle selection
        # ══════════════════════════════════════════════════════════════════════

        edge_sym = (EdgeSymmetryManager(original_topology, symprec=symprec,
                                        group_mode=symmetry_edge_group_mode)
                    if spacegroup_rotation else None)
        if edge_sym is not None:
            edge_sym.validate_assignments(bbs)

        applied_edge_angles = {}
        orbit_reps    = (edge_sym.get_independent_edges() if edge_sym
                         else list(topology.edge_indices))
        orbit_members = (edge_sym.orbit_members() if edge_sym
                         else [[e] for e in topology.edge_indices])
        rep_to_group  = {g[0]: g for g in orbit_members}

        angle_values = list(np.arange(
            edge_angle_range[0], edge_angle_range[1] + 1e-6,
            edge_angle_step, dtype=float))
        if not angle_values:
            angle_values = [0.0]

        if explicit_edge_angles is not None:
            if isinstance(explicit_edge_angles, dict):
                raw_angles = {int(k): float(v) for k, v in explicit_edge_angles.items()}
            else:
                vals = list(explicit_edge_angles)
                raw_angles = {int(e): float(vals[pos])
                              for pos, e in enumerate(topology.edge_indices)
                              if pos < len(vals)}
            for e in topology.edge_indices:
                applied_edge_angles[int(e)] = float(raw_angles.get(int(e), 0.0))

            # If only representative-edge angles are supplied and an
            # EdgeSymmetryManager exists, propagate missing member angles with
            # the angle relation table.  The final edge placement can still be
            # X-X slot fitting by using symmetry_member_placement='angle_relation'.
            if edge_sym is not None:
                for group in orbit_members:
                    if not group:
                        continue
                    rep = int(group[0])
                    rep_angle = float(applied_edge_angles.get(rep, 0.0))
                    for mem in group[1:]:
                        mem = int(mem)
                        if mem not in raw_angles:
                            applied_edge_angles[mem] = float(edge_sym.map_angle(rep, mem, rep_angle))

        elif not spacegroup_rotation:
            for e in topology.edge_indices:
                applied_edge_angles[e] = 0.0
        else:
            angle_selection = str(angle_selection).lower()
            if angle_selection not in {'best', 'first', 'sequential_best'}:
                raise ValueError(
                    "angle_selection must be 'best', 'first', or 'sequential_best'. "
                    f"Got {angle_selection!r}.")

            active_reps = [rep for rep in orbit_reps if bbs[rep] is not None]

            # ── site-symmetry op cache for each representative edge ──────────
            # An edge BB placed on a special position must be invariant under
            # the site-symmetry operations of its slot, otherwise the full
            # crystal spacegroup collapses even though rep↔member relations are
            # individually correct.  We measure, for a given placement, the
            # maximum fractional self-mapping deviation and use it as a
            # high-priority selection criterion.
            _site_ops_cache = {}
            if edge_sym is not None:
                for rep_e in active_reps:
                    try:
                        _site_ops_cache[int(rep_e)] = edge_sym.site_symmetry_ops(
                            int(rep_e), atol=1e-2)
                    except Exception:
                        _site_ops_cache[int(rep_e)] = []

            def _site_symmetry_deviation(group_bbs, only_reps=None):
                """Max fractional deviation of placed rep edges from their
                site-symmetry operations.  0 means perfectly symmetric.

                When only_reps is given, only those representatives are scored.
                This matters for sequential selection: while fixing one orbit's
                angle, the not-yet-fixed orbits sit at 0 deg and would otherwise
                pollute the score.  Each orbit's site symmetry is independent,
                so scoring just the active orbit is correct."""
                worst = 0.0
                reps_to_score = (only_reps if only_reps is not None else active_reps)
                for rep_e in reps_to_score:
                    ops = _site_ops_cache.get(int(rep_e), [])
                    if not ops:
                        continue
                    placed = group_bbs.get(rep_e)
                    if placed is None:
                        continue
                    frac = placed.atoms.positions @ invc
                    syms = placed.atoms.get_chemical_symbols()
                    for R, t in ops:
                        mapped = frac @ R.T + t
                        for i, s in enumerate(syms):
                            cand = [j for j, ss in enumerate(syms) if ss == s]
                            if not cand:
                                continue
                            d = min(float(np.linalg.norm(
                                (mapped[i] - frac[j] + 0.5) % 1.0 - 0.5))
                                for j in cand)
                            if d > worst:
                                worst = d
                return float(worst)

            def _build_edges_for_angles(angle_by_rep):
                """Representatives via place_edge_basic;
                members via sym_place_from_rep (R-propagated orientation)."""
                group_bbs = {}
                for rep_e in active_reps:
                    ang    = float(angle_by_rep.get(rep_e, 0.0))
                    rep_bb = place_edge_basic(rep_e, ang)
                    group_bbs[rep_e] = rep_bb
                    for mem_e in rep_to_group.get(rep_e, [rep_e])[1:]:
                        if symmetry_member_placement == 'angle_relation':
                            mem_ang = edge_sym.map_angle(rep_e, mem_e, ang)
                            group_bbs[mem_e] = place_edge_basic(mem_e, mem_ang)
                        else:
                            group_bbs[mem_e] = sym_place_from_rep(
                                rep_e, mem_e, rep_bb,
                                refit=(symmetry_member_placement == 'spacegroup_refit'))
                return group_bbs

            def _evaluate_angle_dict(angle_by_rep, combo_index, score_reps=None):
                group_bbs = _build_edges_for_angles(angle_by_rep)
                if clash_check:
                    n_pen, n_clash, min_gap = evaluate_full_structure(group_bbs)
                else:
                    n_pen, n_clash, min_gap = 0, 0, 1e9
                md_score = 0.0
                md_hard = 0
                for _e, _bb in group_bbs.items():
                    if _bb is None or bbs[_e] is None:
                        continue
                    try:
                        _n1, _n2 = topology.neighbor_list[_e]
                        _edge_perm = np.asarray(permutations[_e], dtype=int)
                        _, _, _, _, _shift1, _shift2 = edge_target(
                            _e, with_shifts=True)
                        _score, _hard = _metal_donor_score_and_hard_violations(
                            _bb, bbs[_e], _edge_perm, _n1, _n2,
                            (_shift1, _shift2))
                        md_score += _score
                        md_hard += _hard
                    except Exception:
                        # Do not silently make this a hard failure: some edges
                        # may not involve single-metal nodes.  Such cases are
                        # already handled by clash/penetration and final build.
                        pass
                site_dev = _site_symmetry_deviation(group_bbs, only_reps=score_reps)
                cand = _GlobalAngleCandidate(
                    combo_index, dict(angle_by_rep),
                    int(n_pen), int(n_clash), float(min_gap),
                    float(md_score), int(md_hard),
                    site_sym_dev=float(site_dev))
                if angle_log:
                    ang_txt = ','.join(
                        f'{r}:{a:.0f}' for r, a in sorted(cand.angles.items()))
                    msg = (f'[angle eval] combo={cand.index} '
                           f'angles={{{ang_txt}}} '
                           f'penetration={cand.n_penetration} '
                           f'clash={cand.n_clash} '
                           f'gap={cand.min_gap:.3f} '
                           f'md_hard={cand.metal_donor_hard_violations} '
                           f'md_score={cand.metal_donor_score:.3f} '
                           f'site_sym_dev={cand.site_sym_dev:.4f}')
                    logger.info(msg); print(msg, flush=True)
                if debug_dir is not None:
                    label = ('combo_%05d_' % combo_index
                             + '_'.join(f'{r}-{int(angle_by_rep.get(r,0)):03d}'
                                        for r in active_reps)
                             + '.xyz')
                    tmp = [group_bbs.get(i, located_bbs[i])
                           for i in range(len(located_bbs))]
                    self._debug_dump(debug_dir / 'angles_all', label, tmp, topology)
                return cand

            def _choose_from_candidates(candidates, use_energy=False):
                """Choose angle candidate using the agreed policy.

                Policy:
                1. Do not allow penetration if any penetration-free candidate exists.
                2. Do not allow hard clashes if any clash-free candidate exists.
                3. Do not allow M-donor hard violations if any violation-free
                   candidate exists.
                4. Prefer non-negative vdW min_gap if available.
                5. Among the remaining candidates, use MLIP energy when requested;
                   otherwise use metal-donor score and then min_gap.
                """
                if not candidates:
                    return _GlobalAngleCandidate(0, {}, 999999, 999999, -1e9,
                                                 1e18, 999999)

                feasible = list(candidates)

                zero_pen = [c for c in feasible if c.n_penetration == 0]
                if zero_pen:
                    feasible = zero_pen
                else:
                    min_pen = min(c.n_penetration for c in feasible)
                    feasible = [c for c in feasible if c.n_penetration == min_pen]

                zero_clash = [c for c in feasible if c.n_clash == 0]
                if zero_clash:
                    feasible = zero_clash
                else:
                    min_clash = min(c.n_clash for c in feasible)
                    feasible = [c for c in feasible if c.n_clash == min_clash]

                # ── site-symmetry preservation (spacegroup integrity) ─────────
                # Prefer angle candidates whose representative edges remain
                # invariant under their slot's site-symmetry operations.  This
                # is what keeps the full crystallographic spacegroup intact.
                # Only applied when site-symmetry constraints actually exist
                # (special positions); on general positions all dev≈0.
                _site_thresh = float(kwargs.get('site_symmetry_tol', 0.05))
                site_ok = [c for c in feasible if c.site_sym_dev <= _site_thresh]
                if site_ok:
                    feasible = site_ok
                else:
                    min_dev = min(c.site_sym_dev for c in feasible)
                    # keep candidates within a small margin of the best dev
                    feasible = [c for c in feasible
                                if c.site_sym_dev <= min_dev + 1e-3]

                zero_md = [c for c in feasible
                           if c.metal_donor_hard_violations == 0]
                if zero_md:
                    feasible = zero_md
                else:
                    if strict_metal_safe_placement:
                        min_md_hard = min(c.metal_donor_hard_violations
                                          for c in feasible)
                        best_bad = sorted(
                            feasible,
                            key=lambda c: (
                                c.metal_donor_hard_violations,
                                c.metal_donor_score,
                                -c.min_gap,
                                c.index,
                            ),
                        )[0]
                        if allow_best_effort_metal_safe:
                            msg = (
                                '[best_effort metal-safe] No fully metal-safe '
                                'edge rotation found; using least-bad candidate. '
                                f'best_bad_combo={best_bad.index}, '
                                f'md_hard={best_bad.metal_donor_hard_violations}, '
                                f'md_score={best_bad.metal_donor_score:.3f}, '
                                f'penetration={best_bad.n_penetration}, '
                                f'clash={best_bad.n_clash}, '
                                f'gap={best_bad.min_gap:.3f}'
                            )
                            logger.warning(msg)
                            print(msg, flush=True)
                            return best_bad
                        raise RuntimeError(
                            'No metal-safe edge rotation found: all '
                            'candidate angles have metal-donor or '
                            'non-donor-intrusion hard violations. '
                            f'best_bad_combo={best_bad.index}, '
                            f'md_hard={best_bad.metal_donor_hard_violations}, '
                            f'md_score={best_bad.metal_donor_score:.3f}, '
                            f'penetration={best_bad.n_penetration}, '
                            f'clash={best_bad.n_clash}, '
                            f'gap={best_bad.min_gap:.3f}'
                        )
                    min_md_hard = min(c.metal_donor_hard_violations
                                      for c in feasible)
                    feasible = [c for c in feasible
                                if c.metal_donor_hard_violations == min_md_hard]

                nonnegative_gap = [c for c in feasible if c.min_gap >= 0.0]
                if nonnegative_gap:
                    feasible = nonnegative_gap

                if use_energy and mlip_calculator is not None:
                    best_key, chosen_local = None, feasible[0]
                    for cand in feasible:
                        tmp = [_build_edges_for_angles(cand.angles).get(i, located_bbs[i])
                               for i in range(len(located_bbs))]
                        atoms = self._combined_atoms(tmp)
                        try:
                            atoms.set_cell(topology.atoms.cell)
                            atoms.set_pbc(True)
                            atoms.calc = mlip_calculator
                            energy = float(atoms.get_potential_energy())
                        except Exception:
                            energy = 1e18
                        cand.energy = energy
                        key = (energy, cand.metal_donor_score,
                               -cand.min_gap, cand.index)
                        if best_key is None or key < best_key:
                            best_key = key
                            chosen_local = cand
                    return chosen_local

                return sorted(
                    feasible,
                    key=lambda x: (
                        round(x.site_sym_dev, 4),
                        x.metal_donor_score,
                        -x.min_gap,
                        x.index,
                    ),
                )[0]

            # angle search
            if not active_reps:
                chosen = _GlobalAngleCandidate(0, {}, 0, 0, 1e9)

            elif angle_selection == 'sequential_best':
                chosen_angles = {}
                combo_index   = 0
                for rep_e in active_reps:
                    local_cands = []
                    for ang in angle_values:
                        trial = {**chosen_angles, rep_e: float(ang)}
                        for lr in active_reps:
                            trial.setdefault(lr, 0.0)
                        local_cands.append(_evaluate_angle_dict(
                            trial, combo_index, score_reps=[rep_e]))
                        combo_index += 1
                    lc = _choose_from_candidates(
                        local_cands, use_energy=(mlip_calculator is not None))
                    chosen_angles[rep_e] = float(lc.angles.get(rep_e, 0.0))
                    if angle_log:
                        msg = (f'[angle fixed] rep={rep_e} '
                               f'angle={chosen_angles[rep_e]:.1f} '
                               f'penetration={lc.n_penetration} '
                               f'clash={lc.n_clash} '
                               f'gap={lc.min_gap:.3f}')
                        logger.info(msg); print(msg, flush=True)
                chosen = _evaluate_angle_dict(chosen_angles, combo_index)
                if mlip_calculator is not None:
                    chosen = _choose_from_candidates([chosen], use_energy=True)

            else:  # 'best' or 'first'
                if (angle_selection == 'best'
                        and len(active_reps) > max_angle_orbits_for_best):
                    raise ValueError(
                        f'Too many angle orbits for best: '
                        f'{len(active_reps)} > {max_angle_orbits_for_best}. '
                        "Use 'sequential_best' or 'first'.")
                candidates  = []
                chosen      = None
                combo_index = 0
                for vals in (product(angle_values, repeat=len(active_reps))
                             if active_reps else [()]):
                    angle_by_rep = {r: float(a) for r, a in zip(active_reps, vals)}
                    cand = _evaluate_angle_dict(angle_by_rep, combo_index)
                    candidates.append(cand)
                    if (angle_selection == 'first'
                            and cand.n_penetration == 0 and cand.n_clash == 0
                            and cand.metal_donor_hard_violations == 0):
                        chosen = cand; break
                    combo_index += 1
                if chosen is None:
                    chosen = _choose_from_candidates(
                        candidates,
                        use_energy=(angle_selection == 'best'
                                    and mlip_calculator is not None))

            for rep in active_reps:
                applied_edge_angles[rep] = float(chosen.angles.get(rep, 0.0))
            if edge_sym is not None:
                for group in orbit_members:
                    if not group:
                        continue
                    rep = group[0]
                    rep_angle = float(applied_edge_angles.get(rep, chosen.angles.get(rep, 0.0)))
                    for mem in group[1:]:
                        if symmetry_member_placement == 'angle_relation':
                            applied_edge_angles[mem] = edge_sym.map_angle(rep, mem, rep_angle)
                        else:
                            applied_edge_angles[mem] = rep_angle
            for e in topology.edge_indices:
                applied_edge_angles.setdefault(e, 0.0)

            if angle_log:
                ang_txt = ','.join(
                    f'{r}:{a:.0f}' for r, a in sorted(chosen.angles.items()))
                msg = (f'[angle selected] mode={angle_selection} '
                       f'combo={chosen.index} angles={{{ang_txt}}} '
                       f'penetration={chosen.n_penetration} '
                       f'clash={chosen.n_clash} '
                       f'gap={chosen.min_gap:.3f} '
                       f'md_hard={chosen.metal_donor_hard_violations} '
                       f'md_score={chosen.metal_donor_score:.3f} '
                       f'energy={chosen.energy}')
                logger.info(msg); print(msg, flush=True)

        # ── Step 5: final edge placement ──────────────────────────────────────
        # Representatives: place_edge_basic (X-X fit + angle rotation).
        # Members:         sym_place_from_rep (R-propagated orientation,
        #                  centroid from topology, no second X-X refit).
        if spacegroup_rotation and edge_sym is not None:
            placed_reps = {}
            for rep_e in orbit_reps:
                if bbs[rep_e] is None:
                    continue
                rep_bb = place_edge_basic(rep_e, applied_edge_angles.get(rep_e, 0.0))
                located_bbs[rep_e] = rep_bb
                placed_reps[rep_e] = rep_bb
            for group in orbit_members:
                if not group:
                    continue
                rep_e  = group[0]
                rep_bb = placed_reps.get(rep_e)
                if rep_bb is None:
                    continue
                for mem_e in group[1:]:
                    if bbs[mem_e] is None:
                        continue
                    if symmetry_member_placement == 'angle_relation':
                        located_bbs[mem_e] = place_edge_basic(
                            mem_e, applied_edge_angles.get(mem_e, 0.0))
                    else:
                        located_bbs[mem_e] = sym_place_from_rep(
                            rep_e, mem_e, rep_bb,
                            refit=(symmetry_member_placement == 'spacegroup_refit'))
        else:
            for e in topology.edge_indices:
                if bbs[e] is None:
                    continue
                located_bbs[e] = place_edge_basic(e, applied_edge_angles.get(e, 0.0))

        self._debug_dump(debug_dir, 'step4_edges_placed.xyz', located_bbs, topology)

        # ── Step 6: assembly ──────────────────────────────────────────────────
        index_offsets = [0] * topology.n_slots
        for i, bb in enumerate(located_bbs[:-1]):
            index_offsets[i + 1] = index_offsets[i] + (bb.n_atoms if bb else 0)

        atom_lists = [v.atoms for v in located_bbs if v]
        if not atom_lists:
            raise RuntimeError('No building blocks were placed.')
        framework_atoms = sum(atom_lists[1:], atom_lists[0]).copy()
        framework_atoms.set_pbc(True)
        framework_atoms.set_cell(topology.atoms.cell)

        new_indices = {}
        count = 0
        for a in framework_atoms:
            if a.symbol != 'X':
                new_indices[a.index] = count
                count += 1

        def is_X(idx):
            return framework_atoms[idx].symbol == 'X'

        atom_owner = {}
        for offset, bb in zip(index_offsets, located_bbs):
            if bb is None:
                continue
            for local_idx in range(bb.n_atoms):
                atom_owner[offset + local_idx] = (bb, offset)

        def local_neighbors(bb, local_idx):
            out = []
            for a, b in (bb.bonds if bb.bonds is not None else []):
                if a == local_idx:   out.append(b)
                elif b == local_idx: out.append(a)
            return out

        def real_neighbors(global_idx):
            bb, offset = atom_owner[global_idx]
            local      = global_idx - offset
            neighs     = [offset + n for n in local_neighbors(bb, local)
                          if bb.atoms[n].symbol != 'X']
            if bond_construction == 'p1_direct':
                # Preserve every real-atom bond attached to this X connection
                # point.  Do not collapse a multi-donor X to a single atom.
                return neighs
            role_map   = bb.atoms.info.get('x_role_map', {})
            if role_map.get(local) == 'carboxylate':
                for n in list(local_neighbors(bb, local)):
                    if bb.atoms[n].symbol != 'O':
                        continue
                    for c_l in local_neighbors(bb, n):
                        if bb.atoms[c_l].symbol != 'C':
                            continue
                        for other_o in local_neighbors(bb, c_l):
                            if bb.atoms[other_o].symbol == 'O' and other_o != n:
                                g = offset + other_o
                                if g not in neighs:
                                    neighs.append(g)
            ded, seen = [], set()
            for n in neighs:
                if n not in seen:
                    seen.add(n); ded.append(n)
            return ded

        final_bonds      = []
        final_bond_types = []
        seen_bonds       = set()

        def add_final(i, j, bt='S'):
            if i == j or is_X(i) or is_X(j):
                return
            bi = new_indices[i]; bj = new_indices[j]
            bond = tuple(sorted((bi, bj)))
            if bond in seen_bonds:
                return
            seen_bonds.add(bond)
            final_bonds.append(bond)
            final_bond_types.append(bt)

        for offset, bb in zip(index_offsets, located_bbs):
            if bb is None or bb.bonds is None:
                continue
            for (i, j), bt in zip(bb.bonds, bb.bond_types):
                gi, gj = int(i + offset), int(j + offset)
                if not is_X(gi) and not is_X(gj):
                    add_final(gi, gj, bt)

        def pair_real_atoms(left, right):
            if not left or not right:
                return []
            if bond_construction == 'p1_direct':
                # Contract the X--X connection without discarding any bond:
                # every real neighbor on one X is connected to every real
                # neighbor on the opposite X.  This is essential for edge
                # endpoints such as bidentate carboxylates (X--O1, X--O2).
                return [(li, rj) for li in left for rj in right]
            if len(left) > 1 and len(right) > 1:
                pairs, unused = [], set(right)
                for li in left:
                    if not unused:
                        break
                    best = min(unused,
                               key=lambda rj: np.linalg.norm(
                                   framework_atoms[li].position
                                   - framework_atoms[rj].position))
                    pairs.append((li, best)); unused.remove(best)
                return pairs
            return [(li, rj) for li in left for rj in right]

        for e in topology.edge_indices:
            n1, n2  = topology.neighbor_list[e]
            a1, a2  = find_matched_atom_indices(e)
            node_x1 = a1 + index_offsets[n1.index]
            node_x2 = a2 + index_offsets[n2.index]
            if located_bbs[e] is None:
                for li, rj in pair_real_atoms(
                        real_neighbors(node_x1), real_neighbors(node_x2)):
                    add_final(li, rj, 'S')
            else:
                ex1, ex2 = (
                    located_bbs[e].connection_point_indices[permutations[e]]
                    + index_offsets[e])
                for li, rj in pair_real_atoms(
                        real_neighbors(node_x1), real_neighbors(ex1)):
                    add_final(li, rj, 'S')
                for li, rj in pair_real_atoms(
                        real_neighbors(node_x2), real_neighbors(ex2)):
                    add_final(li, rj, 'S')

        del framework_atoms[[a.symbol == 'X' for a in framework_atoms]]
        info = {
            'topology':            topology,
            'located_bbs':         located_bbs,
            'applied_edge_angles': applied_edge_angles,
            # What PORMAKE 0.2.3 records, for what reads a build.
            'permutations':        permutations,
            'relax_obj':           scaling_result.fun,
            'max_rmsd':            np.max(rmsd_values),
            'mean_rmsd':           np.mean(rmsd_values),
        }
        framework = Framework(
            framework_atoms, np.array(final_bonds),
            final_bond_types, info=info, wrap=True)
        if debug_dir is not None:
            framework.write_cif(Path(debug_dir) / 'step5_final_framework.cif')
        return framework
