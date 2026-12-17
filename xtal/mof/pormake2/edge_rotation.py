# -*- coding: utf-8 -*-
from __future__ import annotations

from collections import defaultdict
import itertools
import math

import numpy as np
from scipy.spatial.distance import cdist
from scipy.spatial.transform import Rotation as R
from ase.geometry import find_mic

VDW_TABLE = {
    "Ag": 1.72, "Al": 1.84, "B": 1.92, "Ba": 2.49, "Be": 1.53, "Bi": 2.07, "Br": 1.85, "C": 1.70,
    "Ca": 2.31, "Cd": 1.58, "Cl": 1.75, "Co": 1.70, "Cr": 1.70, "Cs": 3.43, "Cu": 1.40, "F": 1.47,
    "Fe": 1.70, "Ga": 1.87, "Ge": 2.11, "H": 1.20, "I": 1.98, "In": 1.93, "K": 2.75, "Li": 1.82,
    "Mg": 1.73, "Mn": 1.70, "Mo": 1.70, "N": 1.55, "Na": 2.27, "Ni": 1.63, "O": 1.52, "P": 1.80,
    "Pd": 1.63, "Pt": 1.75, "Rh": 1.70, "S": 1.80, "Sc": 1.70, "Se": 1.90, "Si": 2.10, "Sn": 2.17,
    "Ti": 1.70, "V": 1.70, "Zn": 1.39, "Zr": 1.70, "X": 0.0
}


def _vdw_radius(symbol):
    return float(VDW_TABLE.get(symbol.capitalize(), 1.70))


def rotate_edge(edge, angle_deg, inplace=False):
    atoms = edge.atoms if inplace else edge.atoms.copy()
    cps = np.asarray(edge.connection_points, dtype=float)
    if cps.shape[0] < 2:
        return atoms
    axis_start, axis_end = cps[0], cps[1]
    axis_vec = axis_end - axis_start
    norm = np.linalg.norm(axis_vec)
    if norm < 1e-12:
        return atoms
    axis_vec /= norm
    rot = R.from_rotvec(np.deg2rad(angle_deg) * axis_vec)
    pos = atoms.get_positions()
    pos_rot = rot.apply(pos - axis_start)
    atoms.set_positions(pos_rot + axis_start)
    return atoms


def _graph_from_bonds(bonds):
    g = defaultdict(list)
    if bonds is None:
        return g
    for i, j in bonds:
        i = int(i); j = int(j)
        g[i].append(j); g[j].append(i)
    return g


def _simple_cycles_up_to_6(graph, allowed):
    cycles = set()
    allowed = set(allowed)
    for start in allowed:
        stack = [(start, [start])]
        while stack:
            node, path = stack.pop()
            for nb in graph.get(node, []):
                if nb not in allowed:
                    continue
                if nb == start and len(path) >= 3:
                    cyc = tuple(sorted(path))
                    if 5 <= len(cyc) <= 6:
                        cycles.add(cyc)
                    continue
                if nb in path or len(path) >= 6:
                    continue
                stack.append((nb, path + [nb]))
    return [tuple(c) for c in cycles if 5 <= len(c) <= 6]


def _ring_infos(atoms, bonds):
    if bonds is None:
        return []
    syms = atoms.get_chemical_symbols()
    heavy = [i for i, s in enumerate(syms) if s not in {'H', 'X'}]
    g = _graph_from_bonds(bonds)
    rings = []
    for cyc in _simple_cycles_up_to_6(g, heavy):
        pos = atoms.get_positions()[list(cyc)]
        centroid = pos.mean(axis=0)
        centered = pos - centroid
        u, s, vh = np.linalg.svd(centered, full_matrices=False)
        normal = vh[-1]
        normal /= np.linalg.norm(normal)
        plane_dists = np.abs(centered @ normal)
        if plane_dists.max() > 0.35:
            continue
        radius = np.max(np.linalg.norm(centered - np.outer(centered @ normal, normal), axis=1))
        rings.append({'atoms': set(cyc), 'centroid': centroid, 'normal': normal, 'radius': radius})
    return rings


class CollisionChecker:
    def __init__(self, mode='loose', min_scale=0.95):
        self.mode = mode
        self.min_scale = float(min_scale)
        self.plane_tol = 0.35 if mode == 'loose' else 0.25
        self.radial_scale = 0.75 if mode == 'loose' else 0.65

    def _normalize_items(self, items):
        out = []
        for item in items:
            if len(item) == 2:
                atoms, tag = item
                bonds = atoms.info.get('bonds') if hasattr(atoms, 'info') else None
            else:
                atoms, tag, bonds = item
            out.append((atoms, tag, bonds))
        return out

    def _penetration_count(self, items, cell=None, pbc=None):
        norm_items = self._normalize_items(items)
        ring_cache = [(atoms, tag, _ring_infos(atoms, bonds)) for atoms, tag, bonds in norm_items]
        periodic = (
            cell is not None
            and pbc is not None
            and np.any(np.asarray(pbc, dtype=bool))
        )
        count = 0
        for i, (atoms_i, tag_i, rings) in enumerate(ring_cache):
            if not rings:
                continue
            pos_j_cache = []
            for j, (atoms_j, tag_j, _) in enumerate(ring_cache):
                if i == j:
                    continue
                pos_j_cache.append((j, atoms_j.get_positions(), atoms_j.get_chemical_symbols()))
            for ring in rings:
                centroid = ring['centroid']
                normal = ring['normal']
                radius = ring['radius']
                for _, pos_j, syms_j in pos_j_cache:
                    for pos, sym in zip(pos_j, syms_j):
                        if sym == 'H':
                            continue
                        v = np.asarray(pos, dtype=float) - centroid
                        if periodic:
                            v, _ = find_mic(
                                v.reshape(1, 3),
                                cell=np.asarray(cell, dtype=float),
                                pbc=np.asarray(pbc, dtype=bool),
                            )
                            v = np.asarray(v[0], dtype=float)
                        plane_dist = abs(np.dot(v, normal))
                        if plane_dist > self.plane_tol:
                            continue
                        radial = np.linalg.norm(v - np.dot(v, normal) * normal)
                        if radial < radius * self.radial_scale:
                            count += 1
        return count

    def evaluate(self, atoms_list, cell=None, pbc=None):
        atoms_list = self._normalize_items(atoms_list)
        all_positions = []
        all_radii = []
        group_indices = []
        for idx, (atoms, tag, bonds) in enumerate(atoms_list):
            pos = atoms.get_positions()
            syms = atoms.get_chemical_symbols()
            radii = [_vdw_radius(s) for s in syms]
            all_positions.append(pos)
            all_radii.append(radii)
            group_indices.append(np.full(len(atoms), idx))
        if not all_positions:
            return 0, 1e9
        all_positions = np.vstack(all_positions)
        all_radii = np.concatenate(all_radii)
        group_indices = np.concatenate(group_indices)
        if cell is not None and pbc is not None and np.any(np.asarray(pbc, dtype=bool)):
            delta = all_positions[:, None, :] - all_positions[None, :, :]
            flat = delta.reshape(-1, 3)
            _, lengths = find_mic(flat, cell=np.asarray(cell, dtype=float), pbc=np.asarray(pbc, dtype=bool))
            dists = np.asarray(lengths, dtype=float).reshape(len(all_positions), len(all_positions))
        else:
            dists = cdist(all_positions, all_positions)
        mask = group_indices[:, None] == group_indices[None, :]
        dists[mask] = np.inf
        r_sum = all_radii[:, None] + all_radii[None, :]
        scale = self.min_scale if self.mode == 'loose' else 1.0
        thresholds = r_sum * scale
        gaps = dists - thresholds
        valid_mask = ~np.isinf(gaps)
        if not np.any(valid_mask):
            return 0, 1e9
        valid_gaps = gaps[valid_mask]
        n_clash = int(np.sum(valid_gaps < 0) // 2)
        min_gap = float(np.min(valid_gaps))
        penetration = self._penetration_count(atoms_list, cell=cell, pbc=pbc)
        return n_clash + penetration, min_gap
