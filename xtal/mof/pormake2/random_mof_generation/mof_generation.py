#!/usr/bin/env python3
"""Generate CIF files from names produced by :mod:`mof_names`.

The released builder modes are:

- ``no_rotation``
- ``spacegroup_anchor``
- ``spacegroup_orbit``
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from pormake2 import Builder
    from pormake2.random_mof_generation._common import MODES, make_databases
else:
    from pormake2 import Builder
    from ._common import MODES, make_databases

ROTATION_MODES = ("no_rotation", "spacegroup_anchor", "spacegroup_orbit")


def _setup_logger(path: Path) -> logging.Logger:
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"mof_generation:{path}")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    for handler in (
        logging.FileHandler(path, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ):
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    return logger


def _load_name(line: str, topology_db: Any, building_block_db: Any):
    parts = line.strip().split("+")
    if not parts or not parts[0]:
        raise ValueError(f"Invalid MOF name: {line!r}")

    topology = topology_db.get_topology(parts[0])
    node_types = list(topology.unique_node_types)
    edge_types = [tuple(edge_type) for edge_type in topology.unique_edge_types]
    expected = 1 + len(node_types) + len(edge_types)
    if len(parts) != expected:
        raise ValueError(
            f"Malformed MOF name {line!r}: expected {expected} fields, "
            f"received {len(parts)}."
        )

    node_names = parts[1 : 1 + len(node_types)]
    edge_names = parts[1 + len(node_types) :]
    node_map = {
        node_type: building_block_db.get_bb(name)
        for node_type, name in zip(node_types, node_names)
    }
    edge_map = {
        edge_type: (
            None if name.lower() == "none" else building_block_db.get_bb(name)
        )
        for edge_type, name in zip(edge_types, edge_names)
    }
    return topology, node_map, edge_map, line.strip()


def _make_calculator(args: argparse.Namespace):
    if not args.mace_mp:
        return None
    try:
        from mace.calculators import mace_mp
    except ImportError as exc:
        raise RuntimeError(
            "MACE is not installed. Install PORMAKE2 with the 'mlip' extra "
            "or omit --mace-mp."
        ) from exc
    return mace_mp(
        model=args.mace_mp,
        dispersion=False,
        device=args.device,
        default_dtype=args.dtype,
    )


def _write_status(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    fields = [
        "index",
        "name",
        "status",
        "rotation_mode",
        "cif_path",
        "n_candidates",
        "best_energy_eV",
        "best_score",
        "best_angles",
        "error",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fields})


def run_generation(
    *,
    names_file: Path,
    output_dir: Path,
    mode: str,
    rotation_mode: str,
    calculator=None,
    anchor_angles: Sequence[float] = (0.0, 30.0, 60.0, 90.0),
    sweep_angles: Optional[Sequence[float]] = None,
    orbit_angle_range: Tuple[float, float] = (0.0, 360.0),
    orbit_angle_step: float = 30.0,
    max_candidates: int = 5000,
    symprec: float = 1e-3,
    group_mode: str = "cgd",
    start_idx: int = 0,
    end_idx: Optional[int] = None,
    verbose_builder: bool = True,
    topology_dir: Optional[Path] = None,
    node_dirs: Optional[Sequence[Path]] = None,
    edge_dirs: Optional[Sequence[Path]] = None,
) -> Tuple[int, int]:
    if rotation_mode not in ROTATION_MODES:
        raise ValueError(
            f"Unknown rotation_mode={rotation_mode!r}; "
            f"choose one of {ROTATION_MODES}."
        )
    if mode not in MODES:
        raise ValueError(f"Unknown generation mode={mode!r}.")
    if not names_file.is_file():
        raise FileNotFoundError(f"Names file not found: {names_file}")

    topology_db, building_block_db = make_databases(mode, topology_dir=topology_dir, node_dirs=node_dirs, edge_dirs=edge_dirs)
    builder = Builder(symprec=symprec, group_mode=group_mode)

    output_dir.mkdir(parents=True, exist_ok=True)
    metadata_dir = output_dir / "metadata"
    metadata_dir.mkdir(parents=True, exist_ok=True)
    logger = _setup_logger(output_dir / "generation.log")

    names = [
        line.strip()
        for line in names_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    stop = len(names) if end_idx is None else min(end_idx, len(names))
    if start_idx < 0 or stop < start_idx:
        raise ValueError(f"Invalid range: start_idx={start_idx}, end_idx={stop}")

    rows: List[Dict[str, Any]] = []
    success_count = 0
    failure_count = 0

    for index, line in enumerate(names[start_idx:stop], start=start_idx):
        cif_path = output_dir / f"{line}.cif"
        metadata_path = metadata_dir / f"{line}.json"
        row: Dict[str, Any] = {
            "index": index,
            "name": line,
            "rotation_mode": rotation_mode,
            "cif_path": str(cif_path),
        }

        if cif_path.exists() and cif_path.stat().st_size > 0:
            row["status"] = "SKIP_EXISTS"
            rows.append(row)
            success_count += 1
            logger.info("[SKIP %5d] %s", index, line)
            _write_status(output_dir / "generation_status.csv", rows)
            continue

        try:
            topology, node_map, edge_map, full_name = _load_name(
                line, topology_db, building_block_db
            )
            result = builder.build_by_type(
                topology,
                node_map,
                edge_map,
                rotation_mode=rotation_mode,
                calculator=calculator,
                anchor_angles=anchor_angles,
                sweep_angles=sweep_angles,
                orbit_angle_range=orbit_angle_range,
                orbit_angle_step=orbit_angle_step,
                max_candidates=max_candidates,
                return_result=True,
                verbose=verbose_builder,
            )
            result.framework.write_cif(cif_path)
            if not cif_path.exists() or cif_path.stat().st_size == 0:
                raise RuntimeError(f"CIF was not written: {cif_path}")

            best_angles = {
                str(int(key)): float(value)
                for key, value in result.best.angles.items()
            }
            metadata = {
                "index": index,
                "name": full_name,
                "mode": mode,
                "rotation_mode": rotation_mode,
                "symprec": symprec,
                "group_mode": group_mode,
                "anchor_angles": list(anchor_angles),
                "sweep_angles": (
                    None if sweep_angles is None else list(sweep_angles)
                ),
                "orbit_angle_range": list(orbit_angle_range),
                "orbit_angle_step": orbit_angle_step,
                "max_candidates": max_candidates,
                "n_candidates": len(result.candidates),
                "best_energy_eV": result.best.energy,
                "best_score": result.best.score,
                "best_angles": best_angles,
                "calculator": None if calculator is None else type(calculator).__name__,
                "topology_dir": None if topology_dir is None else str(topology_dir),
                "node_dirs": None if node_dirs is None else [str(p) for p in node_dirs],
                "edge_dirs": None if edge_dirs is None else [str(p) for p in edge_dirs],
            }
            metadata_path.write_text(
                json.dumps(metadata, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

            row.update(
                status="OK",
                n_candidates=len(result.candidates),
                best_energy_eV=result.best.energy,
                best_score=result.best.score,
                best_angles=json.dumps(best_angles, sort_keys=True),
            )
            success_count += 1
            logger.info(
                "[OK   %5d] %s candidates=%d energy=%s",
                index,
                full_name,
                len(result.candidates),
                result.best.energy,
            )
        except Exception:
            error = traceback.format_exc()
            row.update(
                status="FAIL",
                error=error.splitlines()[-1] if error.splitlines() else error,
            )
            failure_count += 1
            (metadata_dir / f"{line}.error.log").write_text(
                error, encoding="utf-8"
            )
            logger.error("[FAIL %5d] %s -- %s", index, line, row["error"])

        rows.append(row)
        _write_status(output_dir / "generation_status.csv", rows)

    logger.info(
        "=== Done: OK=%d FAIL=%d ===", success_count, failure_count
    )
    _write_status(output_dir / "generation_status.csv", rows)
    return success_count, failure_count


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate PORMAKE2 CIF files from a MOF names text file.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--mode", choices=sorted(MODES), default="metal")
    parser.add_argument(
        "--rotation-mode", choices=ROTATION_MODES, required=True
    )
    parser.add_argument("--names-file", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--topology-dir", type=Path, default=None, help="Optional topology directory containing .cgd files")
    parser.add_argument("--node-dir", dest="node_dirs", type=Path, action="append", default=None, help="Node directory; repeat to combine multiple directories")
    parser.add_argument("--edge-dir", dest="edge_dirs", type=Path, action="append", default=None, help="Edge directory; repeat to combine multiple directories")

    parser.add_argument("--anchor-angles", default="0,30,60,90")
    parser.add_argument("--sweep-start", type=float, default=0.0)
    parser.add_argument("--sweep-stop", type=float, default=180.0)
    parser.add_argument("--sweep-step", type=float, default=5.0)
    parser.add_argument("--orbit-angle-start", type=float, default=0.0)
    parser.add_argument("--orbit-angle-stop", type=float, default=360.0)
    parser.add_argument("--orbit-angle-step", type=float, default=30.0)
    parser.add_argument("--max-candidates", type=int, default=5000)
    parser.add_argument("--symprec", type=float, default=1e-3)
    parser.add_argument(
        "--group-mode", choices=("cgd", "symmetry"), default="cgd"
    )

    parser.add_argument("--mace-mp", nargs="?", const="medium", default=None)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--dtype", default="float64")
    parser.add_argument("--start-idx", type=int, default=0)
    parser.add_argument("--end-idx", type=int, default=None)
    parser.add_argument("--quiet-builder", action="store_true")
    args = parser.parse_args()

    anchor_angles = tuple(
        float(value)
        for value in args.anchor_angles.split(",")
        if value.strip()
    )
    sweep_angles = tuple(
        float(value)
        for value in np.arange(
            args.sweep_start,
            args.sweep_stop,
            args.sweep_step,
            dtype=float,
        )
    )

    run_generation(
        names_file=args.names_file,
        output_dir=args.output_dir,
        mode=args.mode,
        rotation_mode=args.rotation_mode,
        calculator=_make_calculator(args),
        anchor_angles=anchor_angles,
        sweep_angles=sweep_angles,
        orbit_angle_range=(
            args.orbit_angle_start,
            args.orbit_angle_stop,
        ),
        orbit_angle_step=args.orbit_angle_step,
        max_candidates=args.max_candidates,
        symprec=args.symprec,
        group_mode=args.group_mode,
        start_idx=args.start_idx,
        end_idx=args.end_idx,
        verbose_builder=not args.quiet_builder,
        topology_dir=args.topology_dir,
        node_dirs=args.node_dirs,
        edge_dirs=args.edge_dirs,
    )


if __name__ == "__main__":
    main()
