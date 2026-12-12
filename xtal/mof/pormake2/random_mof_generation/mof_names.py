"""Generate and maintain random PORMAKE2 MOF-name lists.

The sampler draws topology, node, and edge combinations subject to the active
mode constraints, atom-count limit, oxidation-state compatibility, donor-count
limits, and node matching rules. Single-metal M nodes are matched by
coordination number only; rigid N/cluster nodes retain RMSD matching.

Names use the format ``topology+node1+...+edge1+...``. ``none`` denotes an
edge slot without a linker where that option is allowed. Existing output files
can be extended without duplicating previously sampled names, and
``--merge-from`` can consolidate earlier name lists while preserving first
occurrence order.
"""
from __future__ import annotations

import json
import os
import random
import warnings
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from ..node_selection import NodeSelector
from ._common import (
    count_edge_angle_orbits,
    edge_candidates,
    estimate_atom_count,
    format_name,
    get_mode,
    make_checker,
    make_databases,
    node_candidates,
    recorded_edge_orbits,
    valid_topology_names,
)


def _is_metal_node(name: str) -> bool:
    return str(name).startswith("M")


def _is_nonmetal_node(name: str) -> bool:
    return str(name).startswith("N")


def _is_metal_edge(name: str) -> bool:
    return str(name).startswith("E")


def _dedupe_preserve_order(names: Iterable[str]) -> Tuple[List[str], int]:
    """Remove blank and duplicate names while preserving first occurrence."""
    unique: List[str] = []
    seen = set()
    removed = 0

    for raw in names:
        name = str(raw).strip()
        if not name:
            continue
        if name in seen:
            removed += 1
            continue
        seen.add(name)
        unique.append(name)

    return unique, removed


def _read_name_file(path: Path) -> Tuple[List[str], int]:
    """Read a name file and deduplicate it while preserving order."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Name file not found: {path}")
    if not path.is_file():
        raise ValueError(f"Not a regular file: {path}")

    lines = path.read_text(encoding="utf-8").splitlines()
    return _dedupe_preserve_order(lines)


def _merge_existing_names(
    out_file: Path,
    merge_from: Optional[Sequence[Path]] = None,
    overwrite: bool = False,
) -> Tuple[List[str], Dict[str, int]]:
    """Merge the existing output and optional input files into one ordered list.

    With ``overwrite=True`` the existing output file is ignored, while files
    supplied through ``merge_from`` are still read.
    """
    out_file = Path(out_file)
    merged: List[str] = []
    seen = set()

    stats = {
        "source_files": 0,
        "input_nonempty": 0,
        "duplicates_removed": 0,
    }

    sources: List[Path] = []
    if not overwrite and out_file.exists():
        sources.append(out_file)

    if merge_from:
        for src in merge_from:
            src = Path(src)
            # Avoid reading the output file twice if it also appears in merge_from.
            if any(src.resolve() == existing.resolve() for existing in sources if existing.exists()):
                continue
            sources.append(src)

    for src in sources:
        names, duplicates_inside = _read_name_file(src)
        stats["source_files"] += 1
        stats["input_nonempty"] += len(names) + duplicates_inside
        stats["duplicates_removed"] += duplicates_inside

        for name in names:
            if name in seen:
                stats["duplicates_removed"] += 1
                continue
            seen.add(name)
            merged.append(name)

    return merged, stats


def _atomic_write_names(path: Path, names: Sequence[str]) -> None:
    """Write atomically through a temporary file followed by ``os.replace``."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    tmp = path.with_name(path.name + ".tmp")
    text = "\n".join(names) + ("\n" if names else "")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def sample_one(
    topo_db,
    bb_db,
    selector,
    checker,
    cfg,
    topo_names: List[str],
    node_pool: Dict[str, List[str]],
    edge_pool: Dict[str, List[str]],
    rng: random.Random,
    max_atoms: int,
    max_angle_orbits: Optional[int],
    allow_none_edges: bool,
    symprec: float = 1e-3,
    max_tries: int = 300,
    check=None,
    edge_orbits: Optional[Dict[str, int]] = None,
) -> Optional[str]:
    """Sample one valid MOF name, returning ``None`` if no trial succeeds."""
    all_node_names = [n for lst in node_pool.values() for n in lst]
    all_edge_names = [e for lst in edge_pool.values() for e in lst]
    if not topo_names or not all_node_names or not all_edge_names:
        return None

    for _ in range(max_tries):
        if check is not None:
            check()
        topo_name = rng.choice(topo_names)
        if max_angle_orbits is not None and \
                (edge_orbits or {}).get(topo_name, 0) > max_angle_orbits:
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                topo = topo_db.get_topology(topo_name)
        except Exception:
            continue

        if max_angle_orbits is not None:
            if count_edge_angle_orbits(topo, symprec=symprec) > max_angle_orbits:
                continue

        unts = list(topo.unique_node_types)
        uets = [tuple(et) for et in topo.unique_edge_types]

        # Select nodes according to slot compatibility and mode constraints.
        node_sel: Dict[int, str] = {}
        node_obj: Dict[int, object] = {}
        ok = True

        for t in unts:
            rep = int(next(i for i in topo.node_indices if topo.node_types[i] == t))
            if set(node_pool) == {"metal"}:
                node_kind = "metal"
            elif set(node_pool) == {"cluster"}:
                node_kind = "cluster"
            elif set(node_pool) == {"nonmetal"}:
                node_kind = "nonmetal"
            else:
                node_kind = "all"
            chosen = selector.choose_for_slot(
                topo, rep, rng=rng, rmsd_mode="strict", kind=node_kind
            )
            if chosen is None:
                ok = False
                break
            node_sel[t] = chosen
            node_obj[t] = bb_db.get_bb(chosen)

        if not ok:
            continue

        # Enforce modes that require at least one single-metal node.
        if cfg.require_metal_node and not any(
            _is_metal_node(n) for n in node_sel.values()
        ):
            continue

        # Select edges under oxidation, donor-count, and atom-count constraints.
        # ``none`` is allowed only for an M-N edge slot when enabled.
        edge_sel: Dict[tuple, str] = {}
        edge_obj: Dict[tuple, object] = {}

        for et in uets:
            ta, tb = int(et[0]), int(et[1])
            na, nb = node_sel.get(ta, ""), node_sel.get(tb, "")

            slot_is_metal_nonmetal = (
                (_is_metal_node(na) and _is_nonmetal_node(nb))
                or (_is_nonmetal_node(na) and _is_metal_node(nb))
            )
            allow_none_here = allow_none_edges and slot_is_metal_nonmetal

            cands = list(all_edge_names) + (["none"] if allow_none_here else [])
            rng.shuffle(cands)
            chosen_e = None

            for cand in cands:
                bb = None if cand == "none" else bb_db.get_bb(cand)
                trial = {**edge_obj, et: bb}

                if estimate_atom_count(topo, node_obj, trial) > max_atoms:
                    continue
                if checker.check(topo, node_obj, trial)[0]:
                    chosen_e = cand
                    edge_obj[et] = bb
                    break

            if chosen_e is None:
                ok = False
                break

            edge_sel[et] = chosen_e

        if not ok:
            continue


        # Final validation of the completed combination.
        if estimate_atom_count(topo, node_obj, edge_obj) > max_atoms:
            continue
        if not checker.check(topo, node_obj, edge_obj)[0]:
            continue

        return format_name(
            topo_name,
            [node_sel[t] for t in unts],
            [edge_sel[et] for et in uets],
        )

    return None




def _write_sampling_metadata(path: Path, payload: dict) -> None:
    """Write a sidecar describing the random-name sampling operation."""
    metadata_path = path.with_name(path.name + ".metadata.json")
    metadata_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

def generate_names(
    mode: str = "metal",
    count: int = 2000,
    max_atoms: int = 300,
    max_angle_orbits: Optional[int] = 2,
    allow_none_edges: bool = True,
    seed: Optional[int] = None,
    out_file: Path = Path("mof_names.txt"),
    symprec: float = 1e-3,
    merge_from: Optional[Sequence[Path]] = None,
    overwrite: bool = False,
    max_attempts: Optional[int] = None,
    topology_dir: Optional[Path] = None,
    node_dirs: Optional[Sequence[Path]] = None,
    edge_dirs: Optional[Sequence[Path]] = None,
    say=print,
    check=None,
) -> List[str]:
    """Append ``count`` new unique names while preserving existing entries.

    ``count=0`` performs merge/deduplication only. The returned list contains
    the complete final name set.
    """
    if count < 0:
        raise ValueError(f"count must be >= 0, got {count}")

    out_file = Path(out_file)

    existing_names, merge_stats = _merge_existing_names(
        out_file=out_file,
        merge_from=merge_from,
        overwrite=overwrite,
    )

    say(
        f"[master] loaded={len(existing_names)} unique names "
        f"from {merge_stats['source_files']} file(s); "
        f"duplicates_removed={merge_stats['duplicates_removed']}"
    )

    # count=0 performs merge/deduplication only.
    if count == 0:
        _atomic_write_names(out_file, existing_names)
        _write_sampling_metadata(out_file, {
            "operation": "merge_only",
            "mode": mode,
            "requested_new_names": 0,
            "total_names": len(existing_names),
            "seed": seed,
            "max_atoms": max_atoms,
            "max_angle_orbits": max_angle_orbits,
            "allow_none_edges": bool(allow_none_edges),
            "symprec": symprec,
            "topology_dir": None if topology_dir is None else str(topology_dir),
            "node_dirs": None if node_dirs is None else [str(p) for p in node_dirs],
            "edge_dirs": None if edge_dirs is None else [str(p) for p in edge_dirs],
        })
        say(
            f"[{mode}] added=0, total={len(existing_names)} -> {out_file}"
        )
        return existing_names

    cfg = get_mode(mode)
    topo_db, bb_db = make_databases(mode, topology_dir=topology_dir, node_dirs=node_dirs, edge_dirs=edge_dirs)
    checker = make_checker(mode)

    # Build the node/edge pools selected by the mode or custom directories.
    node_pool = node_candidates(mode, node_dirs=node_dirs)
    edge_pool = edge_candidates(mode, edge_dirs=edge_dirs)
    all_node_names = [n for lst in node_pool.values() for n in lst]

    selector = NodeSelector(
        bb_db,
        node_names=all_node_names,
    )

    topo_names = valid_topology_names(topo_db)
    edge_orbits = recorded_edge_orbits(topo_db)
    rng = random.Random(seed)

    seen = set(existing_names)
    new_names: List[str] = []
    attempts = 0

    if max_attempts is None:
        # Allow headroom for duplicate and constraint rejections.
        max_attempts = max(count * 200, 10_000)
    elif max_attempts <= 0:
        raise ValueError(f"max_attempts must be > 0, got {max_attempts}")

    while len(new_names) < count and attempts < max_attempts:
        attempts += 1

        nm = sample_one(
            topo_db,
            bb_db,
            selector,
            checker,
            cfg,
            topo_names,
            node_pool,
            edge_pool,
            rng,
            max_atoms,
            max_angle_orbits,
            allow_none_edges,
            symprec,
            check=check,
            edge_orbits=edge_orbits,
        )

        if nm is None or nm in seen:
            continue

        seen.add(nm)
        new_names.append(nm)

    if len(new_names) < count:
        raise RuntimeError(
            "Could not generate the requested number of new unique MOF names. "
            f"requested={count}, generated={len(new_names)}, "
            f"existing={len(existing_names)}, attempts={attempts}, "
            f"max_attempts={max_attempts}. "
            "Try a different seed, a larger max_atoms, "
            "or a less restrictive max_angle_orbits."
        )

    all_names = existing_names + new_names
    _atomic_write_names(out_file, all_names)
    _write_sampling_metadata(out_file, {
        "operation": "random_sampling",
        "mode": mode,
        "requested_new_names": count,
        "existing_names": len(existing_names),
        "new_names": len(new_names),
        "total_names": len(all_names),
        "sampling_attempts": attempts,
        "max_attempts": max_attempts,
        "seed": seed,
        "seed_reproducible": seed is not None,
        "max_atoms": max_atoms,
        "max_angle_orbits": max_angle_orbits,
        "allow_none_edges": bool(allow_none_edges),
        "symprec": symprec,
        "topology_dir": None if topology_dir is None else str(topology_dir),
        "node_dirs": None if node_dirs is None else [str(p) for p in node_dirs],
        "edge_dirs": None if edge_dirs is None else [str(p) for p in edge_dirs],
    })

    say(
        f"[{mode}] existing={len(existing_names)}, "
        f"added={len(new_names)}, total={len(all_names)}, "
        f"attempts={attempts} -> {out_file}"
    )

    return all_names
