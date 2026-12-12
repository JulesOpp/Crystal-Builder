# -*- coding: utf-8 -*-
"""PORMAKE2 framework builder with three released edge-orientation modes.

``no_rotation``
    Keep the initial X-X fitted linker orientation.

``spacegroup_anchor``
    For each edge-symmetry orbit, select member-edge angles with an
    anchor/sweep symmetry-image-distance search, then rank orbit combinations
    with an optional atomistic calculator.

``spacegroup_orbit``
    Enumerate representative angles for each edge-symmetry orbit and propagate
    member angles with ``EdgeSymmetryManager.map_angle``. Candidates are ranked
    by calculator energy when a calculator is supplied, or by geometric
    edge-edge steric clearance otherwise.

The public Builder handles edge-angle search and candidate selection.
Low-level coordinate assembly is delegated to the private FrameworkAssembler.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from ._framework_assembler import FrameworkAssembler
from .scaler import Scaler
from .symmetry import EdgeSymmetryManager
from .edge_rotation import CollisionChecker


@dataclass
class BuildCandidate:
    mode: str
    angles: Dict[int, float]
    energy: Optional[float] = None
    score: Optional[float] = None
    detail: Dict[str, object] = field(default_factory=dict)

    @property
    def rotation_mode(self) -> str:
        return self.mode


@dataclass
class BuildResult:
    framework: object
    best: BuildCandidate
    candidates: List[BuildCandidate]


class Builder:
    """Build frameworks with the released PORMAKE2 edge-orientation modes."""

    _MODES = {"no_rotation", "spacegroup_anchor", "spacegroup_orbit"}

    @classmethod
    def _normalize_mode(cls, rotation_mode: str) -> str:
        value = str(rotation_mode).lower()
        if value not in cls._MODES:
            allowed = ", ".join(sorted(cls._MODES))
            raise ValueError(
                f"rotation_mode must be one of {allowed}. Got {value!r}."
            )
        return value

    def __init__(self, *, symprec: float=0.001, group_mode: str='cgd'):
        self.symprec = float(symprec)
        self.group_mode = str(group_mode)
        self._assembler = FrameworkAssembler(scaler=Scaler())

    def build_by_type(
        self,
        topology,
        node_bbs: Mapping,
        edge_bbs: Optional[Mapping] = None,
        *,
        rotation_mode: str,
        calculator=None,
        anchor_angles: Sequence[float] = (0.0, 30.0, 60.0, 90.0),
        sweep_angles: Optional[Sequence[float]] = None,
        orbit_angle_range: Tuple[float, float] = (0.0, 360.0),
        orbit_angle_step: float = 30.0,
        max_candidates: int = 5000,
        return_result: bool = False,
        verbose: bool = True,
        **builder_kwargs,
    ):
        bbs = self._assembler.make_bbs_by_type(topology, node_bbs, edge_bbs)
        return self.build(
            topology,
            bbs,
            rotation_mode=rotation_mode,
            calculator=calculator,
            anchor_angles=anchor_angles,
            sweep_angles=sweep_angles,
            orbit_angle_range=orbit_angle_range,
            orbit_angle_step=orbit_angle_step,
            max_candidates=max_candidates,
            return_result=return_result,
            verbose=verbose,
            **builder_kwargs,
        )

    def build(
        self,
        topology,
        bbs: Sequence,
        *,
        rotation_mode: str,
        calculator=None,
        anchor_angles: Sequence[float] = (0.0, 30.0, 60.0, 90.0),
        sweep_angles: Optional[Sequence[float]] = None,
        orbit_angle_range: Tuple[float, float] = (0.0, 360.0),
        orbit_angle_step: float = 30.0,
        max_candidates: int = 5000,
        return_result: bool = False,
        verbose: bool = True,
        **builder_kwargs,
    ):
        rotation_mode = self._normalize_mode(rotation_mode)
        if sweep_angles is None:
            sweep_angles = tuple(np.arange(0.0, 180.0, 5.0, dtype=float))
        anchor_angles = tuple(float(a) for a in anchor_angles)
        sweep_angles = tuple(float(a) for a in sweep_angles)

        if rotation_mode == "no_rotation":
            candidates = [BuildCandidate(mode=rotation_mode, angles={})]
            fw = self._build_with_angles(topology, bbs, {}, **builder_kwargs)
            best = candidates[0]
            self._attach_trace(
                fw, rotation_mode, best, candidates,
                extra={"angle_algorithm": "none"},
            )
            result = BuildResult(fw, best, candidates)
        elif rotation_mode == "spacegroup_anchor":
            result = self._build_spacegroup_anchor(
                topology, bbs, calculator, anchor_angles, sweep_angles,
                max_candidates=max_candidates, verbose=verbose, **builder_kwargs,
            )
        else:
            result = self._build_spacegroup_orbit(
                topology, bbs, calculator, orbit_angle_range, orbit_angle_step,
                max_candidates=max_candidates, verbose=verbose, **builder_kwargs,
            )
        return result if return_result else result.framework

    def _build_with_angles(self, topology, bbs, angles: Mapping[int, float], **kwargs):
        build_kwargs = dict(spacegroup_rotation=False, metal_donor_placement=False, bond_construction='p1_direct', clash_check=False, strict_metal_safe_placement=False, allow_best_effort_metal_safe=True, edge_angles={int(k): float(v) for k, v in dict(angles).items()})
        build_kwargs.update(kwargs)
        build_kwargs['spacegroup_rotation'] = False
        build_kwargs['metal_donor_placement'] = False
        build_kwargs['bond_construction'] = 'p1_direct'
        build_kwargs['clash_check'] = False
        build_kwargs['strict_metal_safe_placement'] = False
        build_kwargs['edge_angles'] = {int(k): float(v) for k, v in dict(angles).items()}
        return self._assembler.build(topology, [bb.copy() if bb is not None else None for bb in bbs], **build_kwargs)

    def _energy(self, framework, calculator):
        if calculator is None:
            return None
        atoms = framework.atoms.copy()
        atoms.calc = calculator
        return float(atoms.get_potential_energy())

    def _edge_steric_clearance(self, framework, topology):
        """Return edge-edge clash count and minimum vdW gap for one candidate.

        Only linker building blocks are compared with one another. This avoids
        treating the intended node-linker bonds as steric clashes while still
        providing a deterministic geometry-only ranking when no energy
        calculator is supplied. Periodic minimum-image distances are used.
        """
        located = framework.info.get("located_bbs", [])
        items = []
        for edge_index in topology.edge_indices:
            edge_index = int(edge_index)
            bb = located[edge_index] if edge_index < len(located) else None
            if bb is None:
                continue
            items.append((bb.atoms, edge_index, bb.bonds))
        if len(items) < 2:
            return 0, 1.0e9
        checker = CollisionChecker(mode="loose", min_scale=0.95)
        return checker.evaluate(
            items, cell=np.asarray(framework.atoms.cell, dtype=float),
            pbc=np.asarray(framework.atoms.pbc, dtype=bool),
        )

    def _rank_key(self, record: BuildCandidate):
        energy = record.energy if record.energy is not None else 1e+100
        score = record.score if record.score is not None else 1e+100
        return (energy, score)

    def _finalize(self, topology, bbs, mode, candidates, calculator, extra, verbose, **kwargs):
        if not candidates:
            raise RuntimeError(f'No candidates generated for mode={mode!r}.')
        for rec in candidates:
            fw = self._build_with_angles(topology, bbs, rec.angles, **kwargs)
            rec.energy = self._energy(fw, calculator)
            if mode == "spacegroup_orbit" and calculator is None:
                n_clash, min_gap = self._edge_steric_clearance(fw, topology)
                rec.score = float(n_clash) * 1.0e6 - float(min_gap)
                rec.detail.update({
                    "steric_clash_count": int(n_clash),
                    "steric_min_gap_angstrom": float(min_gap),
                })
        best = min(candidates, key=self._rank_key)
        fw = self._build_with_angles(topology, bbs, best.angles, **kwargs)
        if best.energy is None and calculator is not None:
            best.energy = self._energy(fw, calculator)
        self._attach_trace(fw, mode, best, candidates, extra=extra)
        if verbose:
            print(f'[Builder:{mode}] n_candidates={len(candidates)} best_energy={best.energy} best_score={best.score} angles={self._format_angles(best.angles)}', flush=True)
        return BuildResult(fw, best, candidates)

    def _attach_trace(self, framework, mode, best, candidates, extra=None):
        framework.info['builder_trace'] = {'mode': mode, 'common_backbone': {'scaler': 'historical_M_template_guided_scaler', 'node_placement': 'RMSD_fit_for_rigid_N_and_single_M_nodes_before_scaling; topology_directions_after_scaling_for_single_M_nodes', 'edge_anchor': 'x_x_endpoint', 'strict_coordinate_copy': False, 'donor_anchor': False, 'candidate_ranking': 'energy_if_calculator_else_orbit_edge_steric_clearance', 'bond_construction': 'p1_direct', 'cif_export': 'P1'}, 'best': {'angles': {int(k): float(v) for k, v in best.angles.items()}, 'energy': best.energy, 'score': best.score, 'detail': dict(best.detail)}, 'n_candidates': len(candidates)}
        if extra:
            framework.info['builder_trace'].update(extra)

    def _format_angles(self, angles):
        return '{' + ', '.join((f'{int(k)}:{float(v):.1f}' for k, v in sorted(angles.items()))) + '}'

    def _edge_symmetry(self, topology):
        return EdgeSymmetryManager(topology, symprec=self.symprec, group_mode=self.group_mode)

    def _active_edges(self, topology, bbs):
        return [int(e) for e in topology.edge_indices if bbs[int(e)] is not None]

    def _representative_atom_index(self, bb):
        if bb is None:
            return None
        try:
            return int(bb.find_furthest_atom_index())
        except Exception:
            for atom in bb.atoms:
                if atom.symbol not in {'X', 'H'}:
                    return int(atom.index)
            return 0

    def _sg_images_from_edge_atom(self, fw, edge_sym, edge_slot, atom_local_index):
        located = fw.info['located_bbs'][int(edge_slot)]
        cell = np.asarray(fw.atoms.cell, dtype=float)
        invc = np.linalg.inv(cell)
        f0 = np.asarray(located.atoms.positions[int(atom_local_index)], dtype=float) @ invc
        images = []
        for R, t in zip(edge_sym._rotations, edge_sym._translations):
            images.append(np.asarray(R, dtype=float) @ f0 + np.asarray(t, dtype=float))
        return (np.asarray(images, dtype=float), cell)

    def _edge_atom_distance_to_images(self, fw, edge_slot, atom_local_index, images, cell):
        located = fw.info['located_bbs'][int(edge_slot)]
        invc = np.linalg.inv(np.asarray(cell, dtype=float))
        f = np.asarray(located.atoms.positions[int(atom_local_index)], dtype=float) @ invc
        df = f[None, :] - images
        df = df - np.rint(df)
        d = np.linalg.norm(df @ np.asarray(cell, dtype=float), axis=1)
        return float(np.min(d)) if len(d) else 1e+100

    def _build_spacegroup_anchor(self, topology, bbs, calculator, anchor_angles, sweep_angles, *, max_candidates, verbose, **kwargs):
        edge_sym = self._edge_symmetry(topology)
        groups = [[int(e) for e in g if bbs[int(e)] is not None] for g in edge_sym.orbit_members()]
        groups = [g for g in groups if g]
        if not groups:
            return self._finalize(topology, bbs, 'spacegroup_anchor', [BuildCandidate('spacegroup_anchor', {})], calculator, {'angle_algorithm': 'spacegroup_anchor_no_edges'}, verbose, **kwargs)
        orbit_candidate_lists: List[List[BuildCandidate]] = []
        for group_id, group in enumerate(groups):
            rep = int(group[0])
            rep_atom = self._representative_atom_index(bbs[rep])
            rep_atom_by_edge = {e: self._representative_atom_index(bbs[e]) for e in group}
            local_candidates = []
            for anchor in anchor_angles:
                best_dist = {e: 1e+100 for e in group}
                best_ang = {e: 0.0 for e in group}
                best_ang[rep] = float(anchor)
                fw_ref = self._build_with_angles(topology, bbs, {rep: float(anchor)}, **kwargs)
                images, cell = self._sg_images_from_edge_atom(fw_ref, edge_sym, rep, rep_atom)
                best_dist[rep] = 0.0
                for sweep in sweep_angles:
                    trial = {e: 0.0 for e in self._active_edges(topology, bbs)}
                    trial[rep] = float(anchor)
                    for mem in group[1:]:
                        trial[mem] = float(sweep)
                    fw = self._build_with_angles(topology, bbs, trial, **kwargs)
                    for mem in group[1:]:
                        d = self._edge_atom_distance_to_images(fw, mem, rep_atom_by_edge[mem], images, cell)
                        if d < best_dist[mem]:
                            best_dist[mem] = d
                            best_ang[mem] = float(sweep)
                local_candidates.append(BuildCandidate(mode='spacegroup_anchor_orbit', angles={int(k): float(v) for k, v in best_ang.items()}, score=float(max(best_dist.values())), detail={'group_id': int(group_id), 'rep_edge': int(rep), 'anchor_angle': float(anchor)}))
            orbit_candidate_lists.append(local_candidates)
        n_combo = 1
        for lst in orbit_candidate_lists:
            n_combo *= len(lst)
        if n_combo > max_candidates:
            raise ValueError(f'spacegroup_anchor would generate {n_combo} final combinations, exceeding max_candidates={max_candidates}. Increase max_candidates or reduce anchor_angles.')
        candidates = []
        for combo_index, combo in enumerate(product(*orbit_candidate_lists)):
            angles = {}
            score = 0.0
            details = []
            for rec in combo:
                angles.update(rec.angles)
                score = max(score, float(rec.score or 0.0))
                details.append(rec.detail)
            candidates.append(BuildCandidate(mode='spacegroup_anchor', angles=angles, score=score, detail={'combo_index': int(combo_index), 'orbit_records': details}))
        return self._finalize(topology, bbs, 'spacegroup_anchor', candidates, calculator, extra={'angle_algorithm': 'orbitwise_anchor_distance_then_mlip', 'n_edge_orbits': len(groups), 'reference_atom_policy': 'edge_bb.find_furthest_atom_index()'}, verbose=verbose, **kwargs)

    def _build_spacegroup_orbit(self, topology, bbs, calculator, angle_range, angle_step, *, max_candidates, verbose, **kwargs):
        edge_sym = self._edge_symmetry(topology)
        groups = [[int(e) for e in g if bbs[int(e)] is not None] for g in edge_sym.orbit_members()]
        groups = [g for g in groups if g]
        values = tuple((float(x) for x in np.arange(angle_range[0], angle_range[1], angle_step)))
        if not values:
            values = (0.0,)
        n_combo = len(values) ** len(groups)
        if n_combo > max_candidates:
            raise ValueError(f'spacegroup_orbit would generate {n_combo} combinations, exceeding max_candidates={max_candidates}. Use a coarser orbit_angle_step or raise max_candidates.')
        candidates = []
        for combo_index, vals in enumerate(product(values, repeat=len(groups))):
            angles = {}
            for group, rep_angle in zip(groups, vals):
                rep = int(group[0])
                angles[rep] = float(rep_angle)
                for mem in group[1:]:
                    angles[int(mem)] = float(edge_sym.map_angle(rep, int(mem), rep_angle))
            candidates.append(BuildCandidate(mode='spacegroup_orbit', angles=angles, detail={'combo_index': int(combo_index)}))
        return self._finalize(topology, bbs, 'spacegroup_orbit', candidates, calculator, extra={'angle_algorithm': 'orbit_representative_grid_with_sg_angle_propagation', 'selection_with_calculator': 'minimum_energy', 'selection_without_calculator': 'minimum_edge_edge_steric_clash_then_maximum_clearance', 'strict_coordinate_copy': False, 'n_edge_orbits': len(groups), 'angle_values': list(values)}, verbose=verbose, **kwargs)
