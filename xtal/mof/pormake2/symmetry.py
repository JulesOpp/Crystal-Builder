# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import spglib


@dataclass(frozen=True)
class EdgeSymmetryOperation:
    """Symmetry operation mapping one topology edge onto another.

    reverse=True means source endpoint 0 maps to target endpoint 1 and source
    endpoint 1 maps to target endpoint 0.
    """
    rotation: np.ndarray
    translation: np.ndarray
    reverse: bool = False


@dataclass(frozen=True)
class EdgeAngleRelation:
    """Axial angle relation between two symmetry-related edge slots.

    If a representative edge has axial rotation angle theta_rep (degrees),
    the symmetry-related member should use

        theta_member = sign * theta_rep + offset_deg  (mod 360)

    in the member edge's own local frame.  sign can be -1 for improper / reversed
    relations.  This relation is about the edge *rotation angle*, not the angle
    between two edge vectors.
    """
    sign: int
    offset_deg: float
    reverse: bool = False

    def map_angle(self, theta_deg: float) -> float:
        return float((self.sign * float(theta_deg) + self.offset_deg) % 360.0)


class EdgeSymmetryManager:
    """Manage symmetry-related edge slots.

    Two grouping modes are supported.

    group_mode='cgd' (default)
        Preserve the original CGD EDGE/EDGE_CENTER generator identity encoded in
        the topology edge atom tag.  This is the closest representation of the
        topology file's asymmetric edge slots after pymatgen expands GROUP.

    group_mode='symmetry'
        Recompute edge orbits from the expanded topology using symmetry
        operations.  Unlike the older implementation, this uses periodic endpoint
        positions, not only endpoint node indices, so pcu-like self-edges keep
        their x/y/z direction information.
    """

    def __init__(
        self,
        topology,
        symprec: float = 1e-3,
        tol: float = 1e-2,
        group_mode: str = "cgd",
    ):
        self.topology = topology
        self.symprec = symprec
        self.tol = tol
        self.group_mode = str(group_mode or "cgd").lower()
        if self.group_mode not in {"cgd", "symmetry"}:
            raise ValueError("group_mode must be 'cgd' or 'symmetry'.")

        self.fracs = topology.atoms.get_scaled_positions(wrap=True)
        self.cell = np.asarray(topology.atoms.cell, dtype=float)
        self.invc = np.linalg.inv(self.cell)
        spg_cell = (
            topology.atoms.cell,
            self.fracs,
            topology.atoms.get_atomic_numbers(),
        )
        dataset = spglib.get_symmetry_dataset(spg_cell, symprec=symprec)
        if dataset is None:
            self._rotations = [np.eye(3, dtype=int)]
            self._translations = [np.zeros(3)]
        else:
            try:
                self._rotations = dataset.rotations
                self._translations = dataset.translations
            except AttributeError:
                self._rotations = dataset["rotations"]
                self._translations = dataset["translations"]

        self._op_cache: Dict[Tuple[int, int], Optional[EdgeSymmetryOperation]] = {}
        self._angle_relation_cache: Dict[Tuple[int, int], EdgeAngleRelation] = {}
        if self.group_mode == "cgd":
            self.edge_groups = self._compute_cgd_generator_groups()
        else:
            self.edge_groups = self._compute_edge_orbits()

        self._edge_to_group: Dict[int, int] = {}
        for g_idx, group in enumerate(self.edge_groups):
            for local_e in group:
                self._edge_to_group[int(self.topology.edge_indices[local_e])] = g_idx

    # ------------------------------------------------------------------
    # endpoint geometry
    # ------------------------------------------------------------------

    def _edge_endpoint_fracs(self, edge_global: int) -> Tuple[np.ndarray, np.ndarray]:
        """Return unwrapped fractional endpoint coordinates for an edge.

        The previous implementation used only endpoint node indices.  For
        periodic self-edges such as pcu, that collapses x/y/z edges to (0,0).
        Here the endpoint positions are reconstructed from the edge-center atom
        and Neighbor.distance_vector, so the periodic image vector is retained.
        """
        edge_global = int(edge_global)
        pe = np.asarray(self.topology.atoms.positions[edge_global], dtype=float)
        n1, n2 = self.topology.neighbor_list[edge_global]
        p1 = pe + np.asarray(n1.distance_vector, dtype=float)
        p2 = pe + np.asarray(n2.distance_vector, dtype=float)
        return p1 @ self.invc, p2 @ self.invc

    def _edge_endpoint_carts(self, edge_global: int) -> Tuple[np.ndarray, np.ndarray]:
        fa, fb = self._edge_endpoint_fracs(edge_global)
        return fa @ self.cell, fb @ self.cell

    def _map_frac_unwrapped(self, Rmat, tvec, frac):
        return np.asarray(Rmat, dtype=float) @ np.asarray(frac, dtype=float) + np.asarray(tvec, dtype=float)

    def _pair_close_same_lattice_shift(self, ma, mb, ta, tb) -> bool:
        """Check two mapped endpoints against target endpoints.

        The two endpoint differences must share one common integer lattice
        translation.  This preserves the edge vector/image information and avoids
        treating pcu x/y/z self-edges as identical under the identity operation.
        """
        da = np.asarray(ma, dtype=float) - np.asarray(ta, dtype=float)
        shift = np.rint(da)
        ea = da - shift
        eb = (np.asarray(mb, dtype=float) - np.asarray(tb, dtype=float)) - shift
        return float(np.linalg.norm(ea)) < self.tol and float(np.linalg.norm(eb)) < self.tol

    # ------------------------------------------------------------------
    # grouping
    # ------------------------------------------------------------------

    def _compute_cgd_generator_groups(self) -> List[List[int]]:
        tags = self.topology.atoms.get_tags()
        groups_by_tag: Dict[int, List[int]] = {}
        for local_i, edge_global in enumerate(self.topology.edge_indices):
            tag = int(tags[int(edge_global)])
            groups_by_tag.setdefault(tag, []).append(local_i)
        # edge generator tags are negative: -1, -2, ... .  Sort by abs(tag) so
        # output follows CGD EDGE/EDGE_CENTER order.
        return [groups_by_tag[k] for k in sorted(groups_by_tag, key=lambda x: abs(int(x)))]

    def _compute_edge_orbits(self) -> List[List[int]]:
        groups: List[List[int]] = []
        n_edges = len(self.topology.edge_indices)
        for local_i in range(n_edges):
            placed = False
            for g in groups:
                rep = g[0]
                if self.find_symmetry_op_local(rep, local_i) is not None:
                    g.append(local_i)
                    placed = True
                    break
            if not placed:
                groups.append([local_i])
        return groups

    def get_independent_edges(self):
        return [int(self.topology.edge_indices[g[0]]) for g in self.edge_groups if g]

    # ------------------------------------------------------------------
    # operations
    # ------------------------------------------------------------------

    def find_symmetry_op_local(self, local_i: int, local_j: int) -> Optional[EdgeSymmetryOperation]:
        key = (int(local_i), int(local_j))
        if key in self._op_cache:
            return self._op_cache[key]

        edge_i = int(self.topology.edge_indices[local_i])
        edge_j = int(self.topology.edge_indices[local_j])
        fia, fib = self._edge_endpoint_fracs(edge_i)
        fja, fjb = self._edge_endpoint_fracs(edge_j)

        for Rmat, tvec in zip(self._rotations, self._translations):
            ma = self._map_frac_unwrapped(Rmat, tvec, fia)
            mb = self._map_frac_unwrapped(Rmat, tvec, fib)
            if self._pair_close_same_lattice_shift(ma, mb, fja, fjb):
                op = EdgeSymmetryOperation(np.asarray(Rmat, dtype=int), np.asarray(tvec, dtype=float), False)
                self._op_cache[key] = op
                return op
            if self._pair_close_same_lattice_shift(ma, mb, fjb, fja):
                op = EdgeSymmetryOperation(np.asarray(Rmat, dtype=int), np.asarray(tvec, dtype=float), True)
                self._op_cache[key] = op
                return op
        self._op_cache[key] = None
        return None

    def find_symmetry_op_global(self, edge_i: int, edge_j: int) -> Optional[EdgeSymmetryOperation]:
        local_i_arr = np.where(self.topology.edge_indices == edge_i)[0]
        local_j_arr = np.where(self.topology.edge_indices == edge_j)[0]
        if len(local_i_arr) == 0 or len(local_j_arr) == 0:
            return None
        return self.find_symmetry_op_local(int(local_i_arr[0]), int(local_j_arr[0]))

    def all_symmetry_ops_global(self, edge_i: int, edge_j: int):
        """Return ALL space-group operations mapping edge_i onto edge_j.

        Unlike find_symmetry_op_global (which returns the first match), an edge
        is an undirected pair of connection points, so several distinct
        operations (e.g. a pure C-centering translation vs. an inversion) can
        all map endpoint-set i onto endpoint-set j.  They place a *directional*
        building block in genuinely different orientations.  Returning all of
        them lets the builder pick the one that best preserves the overall
        crystallographic spacegroup, instead of arbitrarily taking the first.
        """
        fia, fib = self._edge_endpoint_fracs(int(edge_i))
        fja, fjb = self._edge_endpoint_fracs(int(edge_j))
        ops = []
        for Rmat, tvec in zip(self._rotations, self._translations):
            ma = self._map_frac_unwrapped(Rmat, tvec, fia)
            mb = self._map_frac_unwrapped(Rmat, tvec, fib)
            if self._pair_close_same_lattice_shift(ma, mb, fja, fjb):
                ops.append(EdgeSymmetryOperation(
                    np.asarray(Rmat, dtype=int), np.asarray(tvec, dtype=float), False))
            elif self._pair_close_same_lattice_shift(ma, mb, fjb, fja):
                ops.append(EdgeSymmetryOperation(
                    np.asarray(Rmat, dtype=int), np.asarray(tvec, dtype=float), True))
        return ops

    def site_symmetry_ops(self, edge_global: int, atol: float = 1e-2):
        """Return spacegroup operations (R, t) that map the edge onto itself.

        These are the site-symmetry operations of the edge slot (identity
        excluded).  An edge building block placed at this slot must be invariant
        under all of these operations for the full crystal spacegroup to be
        preserved.  Both endpoint orders (no-swap and swap) are accepted, since
        an edge is an undirected pair of connection points.
        """
        fa, fb = self._edge_endpoint_fracs(int(edge_global))
        ops = []
        for Rmat, tvec in zip(self._rotations, self._translations):
            R = np.asarray(Rmat, dtype=float)
            t = np.asarray(tvec, dtype=float)
            is_identity = (np.array_equal(np.asarray(Rmat),
                                          np.eye(3, dtype=np.asarray(Rmat).dtype))
                           and np.allclose(t, 0.0, atol=1e-6))
            if is_identity:
                continue
            ma = R @ fa + t
            mb = R @ fb + t

            def _close(x, y):
                return np.allclose((x - y + 0.5) % 1.0 - 0.5, 0.0, atol=atol)

            if (_close(ma, fa) and _close(mb, fb)) or (_close(ma, fb) and _close(mb, fa)):
                ops.append((R, t))
        return ops

    def _frac_rotation_to_cart_row_matrix(self, R_frac) -> np.ndarray:
        """Return M such that cart_row' = cart_row @ M."""
        return self.invc @ np.asarray(R_frac, dtype=float).T @ self.cell

    # ------------------------------------------------------------------
    # angle relation
    # ------------------------------------------------------------------

    @staticmethod
    def _safe_unit(v, fallback=None):
        v = np.asarray(v, dtype=float)
        n = float(np.linalg.norm(v))
        if n < 1e-12:
            if fallback is None:
                return np.array([1.0, 0.0, 0.0])
            return np.asarray(fallback, dtype=float)
        return v / n

    @classmethod
    def _frame_from_endpoints(cls, p0, p1):
        axis = cls._safe_unit(np.asarray(p1, dtype=float) - np.asarray(p0, dtype=float))
        refs = [np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0])]
        ref = min(refs, key=lambda r: abs(float(np.dot(r, axis))))
        u = ref - float(np.dot(ref, axis)) * axis
        u = cls._safe_unit(u)
        v = np.cross(axis, u)
        v = cls._safe_unit(v)
        return axis, u, v

    @staticmethod
    def _angle_in_frame(vec, u, v) -> float:
        vec = np.asarray(vec, dtype=float)
        x = float(np.dot(vec, u))
        y = float(np.dot(vec, v))
        return float(np.degrees(np.arctan2(y, x)) % 360.0)

    @staticmethod
    def _signed_delta_deg(a, b) -> float:
        return float((float(a) - float(b) + 180.0) % 360.0 - 180.0)

    def get_angle_relation(self, edge_i: int, edge_j: int, epsilon_deg: float = 5.0) -> EdgeAngleRelation:
        key = (int(edge_i), int(edge_j))
        if key in self._angle_relation_cache:
            return self._angle_relation_cache[key]

        if int(edge_i) == int(edge_j):
            rel = EdgeAngleRelation(+1, 0.0, False)
            self._angle_relation_cache[key] = rel
            return rel

        op = self.find_symmetry_op_global(edge_i, edge_j)
        if op is None:
            rel = EdgeAngleRelation(+1, 0.0, False)
            self._angle_relation_cache[key] = rel
            return rel

        pi0, pi1 = self._edge_endpoint_carts(edge_i)
        pj0, pj1 = self._edge_endpoint_carts(edge_j)
        _ai, ui, vi = self._frame_from_endpoints(pi0, pi1)
        _aj, uj, vj = self._frame_from_endpoints(pj0, pj1)
        Rcart = self._frac_rotation_to_cart_row_matrix(op.rotation)

        def mapped_member_angle(theta_deg):
            th = np.deg2rad(float(theta_deg))
            w = np.cos(th) * ui + np.sin(th) * vi
            wm = w @ Rcart
            wm = self._safe_unit(wm)
            return self._angle_in_frame(wm, uj, vj)

        a0 = mapped_member_angle(0.0)
        ae = mapped_member_angle(float(epsilon_deg))
        delta = self._signed_delta_deg(ae, a0)
        sign = +1 if delta >= 0.0 else -1
        # If numerical noise makes the sign ambiguous, use det/reverse only as a fallback.
        if abs(delta) < 0.1:
            det = float(np.linalg.det(Rcart))
            sign = -1 if (det < 0.0 or op.reverse) else +1

        rel = EdgeAngleRelation(int(sign), float(a0 % 360.0), bool(op.reverse))
        self._angle_relation_cache[key] = rel
        return rel

    def map_angle(self, edge_i: int, edge_j: int, theta_deg: float) -> float:
        return self.get_angle_relation(edge_i, edge_j).map_angle(theta_deg)

    # ------------------------------------------------------------------
    # public helpers
    # ------------------------------------------------------------------

    def group_for_edge(self, edge_global: int):
        idx = self._edge_to_group.get(int(edge_global))
        if idx is None:
            return []
        return [int(self.topology.edge_indices[local]) for local in self.edge_groups[idx]]

    def orbit_members(self):
        return [[int(self.topology.edge_indices[local]) for local in g] for g in self.edge_groups]


    def angle_relation_table(self):
        """Return a serializable table of edge-slot axial angle relations.

        Each row stores theta_member = sign * theta_rep + offset_deg (mod 360).
        This is suitable for JSON or other serializable topology-level auditing.
        """
        rows = []
        for group_id, group in enumerate(self.orbit_members()):
            if not group:
                continue
            rep = int(group[0])
            for mem in group:
                mem = int(mem)
                rel = self.get_angle_relation(rep, mem)
                op = self.find_symmetry_op_global(rep, mem)
                rows.append({
                    "group_id": int(group_id),
                    "rep_edge": rep,
                    "member_edge": mem,
                    "sign": int(rel.sign),
                    "offset_deg": float(rel.offset_deg),
                    "reverse": bool(rel.reverse),
                    "rotation": None if op is None else np.asarray(op.rotation, dtype=int),
                    "translation": None if op is None else np.asarray(op.translation, dtype=float),
                    "group_mode": self.group_mode,
                })
        return rows


    def validate_assignments(self, bbs) -> None:
        """Ensure one symmetry edge slot group does not contain multiple linkers."""
        for group in self.orbit_members():
            identities = []
            for e in group:
                bb = bbs[e]
                identities.append("none" if bb is None else getattr(bb, "name", str(bb)))
            if len(set(identities)) > 1:
                detail = ", ".join(f"{e}:{ident}" for e, ident in zip(group, identities))
                raise ValueError(f"Inconsistent linker assignment inside symmetry edge group: {detail}")

    def operation_reverse(self, edge_i: int, edge_j: int) -> bool:
        op = self.find_symmetry_op_global(edge_i, edge_j)
        return bool(op.reverse) if op is not None else False
