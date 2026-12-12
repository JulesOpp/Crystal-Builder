"""Shared utilities for PORMAKE2 random MOF generation.

Active generation modes:

- ``metal``: canonical single-metal nodes + v2 organic edges.
- ``metal_nonmetal``: canonical single-metal and non-metal nodes + v2 edges,
  with at least one single-metal node.
- ``v1``: original cluster-node/edge database for comparison workflows.

Single-metal oxidation-state compatibility uses the bundled positive integer
oxidation states occurring with >=1% probability in the source statistics.
Donor-count limits are applied only for metals present in the bundled donor
coordination table.
"""
from __future__ import annotations

import json
from pathlib import Path
import warnings
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from ... import pormake2 as pm
from ..checker import OxidationChecker

# Database paths
PKG_ROOT = Path(__file__).resolve().parent.parent      # pormake2/
DB_ROOT = PKG_ROOT / "database"
# The nets and the v1 blocks are PORMAKE's, vendored once beside this tree.
PORMAKE_ROOT = PKG_ROOT.parent / "pormake" / "database"
DB_TOPO = PORMAKE_ROOT / "topologies"
V2 = DB_ROOT / "bbs"
V1 = PORMAKE_ROOT / "bbs"

# One folder here, its blocks renamed: see ``V2Database``.
NODE_METAL_DIR = V2
NODE_NONMETAL_DIR = V2
EDGE_METAL_DIR = V2
ALIASES_JSON = DB_ROOT / "aliases.json"
DATA_ROOT = DB_ROOT / "data"
METAL_COORDINATION_CSV = DATA_ROOT / "metal_donor_coordination_limits.csv"
OXIDATION_STATES_JSON = DATA_ROOT / "oxidation_states" / "allowed_oxidation_states.json"

NODE_CLUSTER_DIR = V1
EDGE_CLUSTER_DIR = V1

OUT_ROOT = Path(__file__).resolve().parent
TOPOLOGY_STATUS_DIR = OUT_ROOT / "topology_status"
VALID_TOPOLOGIES_FILE = TOPOLOGY_STATUS_DIR / "valid_topologies.txt"
EDGE_ORBITS_FILE = TOPOLOGY_STATUS_DIR / "edge_orbits.json"


# Generation modes
@dataclass(frozen=True)
class GenerationMode:
    name: str
    node_dirs: Tuple[Path, ...]          # Candidate node directories.
    edge_dirs: Tuple[Path, ...]          # Candidate edge directories.
    require_metal_node: bool             # Require at least one M node.
    use_v1_db: bool = False


MODES: Dict[str, GenerationMode] = {
    "metal": GenerationMode(
        name="metal",
        node_dirs=(NODE_METAL_DIR,),
        edge_dirs=(EDGE_METAL_DIR,),
        require_metal_node=True,
    ),
    "metal_nonmetal": GenerationMode(
        name="metal_nonmetal",
        node_dirs=(NODE_METAL_DIR, NODE_NONMETAL_DIR),
        edge_dirs=(EDGE_METAL_DIR,),
        require_metal_node=True,
    ),
    "v1": GenerationMode(
        name="v1",
        node_dirs=(NODE_CLUSTER_DIR,),
        edge_dirs=(EDGE_CLUSTER_DIR,),
        require_metal_node=False,
        use_v1_db=True,
    ),
}


def get_mode(mode: str) -> GenerationMode:
    key = str(mode or "metal").lower()
    if key not in MODES:
        raise ValueError(f"Unknown mode {mode!r}. Valid: {sorted(MODES)}")
    return MODES[key]


def _resolve_dirs(defaults: Sequence[Path], overrides: Optional[Sequence[Path]] = None) -> Tuple[Path, ...]:
    dirs = tuple(Path(p) for p in (overrides if overrides else defaults))
    missing = [p for p in dirs if not p.exists()]
    if missing:
        raise FileNotFoundError(f"Directories do not exist: {missing}")
    return dirs


def v2_index() -> Dict[str, Path]:
    """PORMAKE2's name of each v2 block -> its file here (``E40`` ->
    ``P2E40.xyz``).  Single metals keep their names and have no alias."""
    aliases = json.loads(ALIASES_JSON.read_text(encoding="utf-8"))["v2"]
    index = {p.stem: p for p in V2.glob("M*.xyz")}
    index.update((name, V2 / f"{ours}.xyz") for name, ours in aliases.items())
    return dict(sorted(index.items()))


class V2Database(pm.Database):
    """The v2 blocks under upstream's own names, which is what the sampler
    draws from and writes; a block read through it carries *our* name."""

    def _build_bb_index(self):
        return v2_index()


def make_databases(
    mode: str = "metal",
    *,
    topology_dir: Optional[Path] = None,
    node_dirs: Optional[Sequence[Path]] = None,
    edge_dirs: Optional[Sequence[Path]] = None,
):
    cfg = get_mode(mode)
    topo_root = Path(topology_dir) if topology_dir is not None else DB_TOPO
    nodes = _resolve_dirs(cfg.node_dirs, node_dirs)
    edges = _resolve_dirs(cfg.edge_dirs, edge_dirs)
    bb_roots = list(dict.fromkeys([*nodes, *edges]))
    blocks = V2Database if bb_roots == [V2] else pm.Database
    # Both folders to both: a default names a folder that is not kept here.
    return (pm.Database(topo_dir=topo_root, bb_dir=bb_roots),
            blocks(topo_dir=topo_root, bb_dir=bb_roots))


def make_checker(mode: str = "metal") -> OxidationChecker:
    get_mode(mode)
    return OxidationChecker(
        metal_coordination_csv=METAL_COORDINATION_CSV,
        probability_json_path=OXIDATION_STATES_JSON,
        integer_only=True,
    )


def _names(directory: Path, pattern: str) -> List[str]:
    if not directory.exists():
        return []
    if directory == V2:
        return sorted(n for n in v2_index() if n[0] == pattern[0])
    return sorted(p.stem for p in directory.glob(pattern) if p.is_file())


def node_candidates(
    mode: str, node_dirs: Optional[Sequence[Path]] = None
) -> Dict[str, List[str]]:
    """Return node IDs grouped by their role for the selected mode."""
    cfg = get_mode(mode)
    dirs = _resolve_dirs(cfg.node_dirs, node_dirs)
    out: Dict[str, List[str]] = {}
    if mode in {"metal", "metal_nonmetal"}:
        metals = sorted({name for d in dirs for name in _names(d, "M*.xyz")})
        if metals:
            out["metal"] = metals
    if mode == "metal_nonmetal":
        nonmetals = sorted({name for d in dirs for name in _names(d, "N*.xyz")})
        if nonmetals:
            out["nonmetal"] = nonmetals
    if mode == "v1":
        clusters = sorted({name for d in dirs for name in _names(d, "N*.xyz")})
        if clusters:
            out["cluster"] = clusters
    return out


def edge_candidates(
    mode: str, edge_dirs: Optional[Sequence[Path]] = None
) -> Dict[str, List[str]]:
    """Return edge IDs for built-in or user-supplied edge directories."""
    cfg = get_mode(mode)
    dirs = _resolve_dirs(cfg.edge_dirs, edge_dirs)
    names = sorted({name for d in dirs for name in _names(d, "E*.xyz")})
    role = "cluster" if mode == "v1" else "metal"
    return {role: names} if names else {}


# Atom-count estimate and name formatting
def estimate_atom_count(topo, node_obj, edge_obj) -> int:
    total = 0
    for i in topo.node_indices:
        bb = node_obj.get(topo.node_types[i])
        if bb is not None:
            total += bb.n_atoms - bb.n_connection_points
    for e in topo.edge_indices:
        bb = edge_obj.get(tuple(topo.edge_types[e]))
        if bb is not None:
            total += bb.n_atoms - bb.n_connection_points
    return int(total)


def format_name(topo_name: str, node_names: List[str], edge_names: List[str]) -> str:
    """Return topo+node1+...+edge1+... in PORMAKE name format."""
    return "+".join([topo_name] + list(node_names) + list(edge_names))


# Valid topology discovery
def valid_topology_names(topo_db, refresh: bool = False) -> List[str]:
    if VALID_TOPOLOGIES_FILE.exists() and not refresh:
        vals = [x.strip() for x in VALID_TOPOLOGIES_FILE.read_text(encoding="utf-8").splitlines() if x.strip()]
        if vals and topo_db.topo_dir == DB_TOPO:
            return vals
    candidates = list(topo_db.topology_list)
    valid, invalid = [], []
    for name in candidates:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                topo_db.get_topology(name)
            valid.append(name)
        except Exception as exc:
            invalid.append(f"{name}\t{type(exc).__name__}: {exc}")
    # Runtime discovery is intentionally read-only: installed package data must
    # never be modified. ``invalid`` is kept local for diagnostics/debugging.
    return valid


def recorded_edge_orbits(topo_db) -> Dict[str, int]:
    """``count_edge_angle_orbits`` of every bundled topology, so that one over
    the limit is passed over without being loaded.  Empty for any other
    folder of topologies."""
    if topo_db.topo_dir != DB_TOPO:
        return {}
    return json.loads(EDGE_ORBITS_FILE.read_text(encoding="utf-8"))


def count_edge_angle_orbits(topo, symprec: float = 1e-3) -> int:
    """Return the topology edge-angle orbit count for sampling limits."""
    try:
        from ..symmetry import EdgeSymmetryManager
        esm = EdgeSymmetryManager(topo, symprec=symprec)
        groups = esm.orbit_members()
        return len(groups) if groups else len(topo.edge_indices)
    except Exception:
        return len(topo.edge_indices)
