"""Generate CIF files from names produced by :mod:`mof_names`.

Each name is read into its topology and blocks here and handed to ``build``,
which makes the framework and writes its CIF.
"""
from __future__ import annotations

import csv
import json
import os
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ._common import MODES, make_databases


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


def _write_status(
    path: Path, rows: Sequence[Dict[str, Any]], columns: Sequence[str] = ()
) -> None:
    fields = [
        "index",
        "name",
        "status",
        "cif_path",
        *columns,
        "error",
    ]
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fields})
    os.replace(tmp, path)


def run_generation(
    *,
    names_file: Path,
    output_dir: Path,
    mode: str,
    build: Callable[..., Dict[str, Any]],
    columns: Sequence[str] = (),
    settings: Optional[Dict[str, Any]] = None,
    start_idx: int = 0,
    end_idx: Optional[int] = None,
    topology_dir: Optional[Path] = None,
    node_dirs: Optional[Sequence[Path]] = None,
    edge_dirs: Optional[Sequence[Path]] = None,
    say=print,
    check=None,
    on_row=None,
) -> Tuple[int, int]:
    if mode not in MODES:
        raise ValueError(f"Unknown generation mode={mode!r}.")
    if not names_file.is_file():
        raise FileNotFoundError(f"Names file not found: {names_file}")

    topology_db, building_block_db = make_databases(mode, topology_dir=topology_dir, node_dirs=node_dirs, edge_dirs=edge_dirs)

    output_dir.mkdir(parents=True, exist_ok=True)
    metadata_dir = output_dir / "metadata"
    metadata_dir.mkdir(parents=True, exist_ok=True)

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
        if check is not None:
            check()
        metadata_path = metadata_dir / f"{line}.json"
        row: Dict[str, Any] = {
            "index": index,
            "name": line,
        }

        try:
            topology, node_map, edge_map, full_name = _load_name(
                line, topology_db, building_block_db
            )
            built = build(index, full_name, topology, node_map, edge_map)
            metadata = {
                "index": index,
                "name": full_name,
                "mode": mode,
                **(settings or {}),
                **built,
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
                **built,
            )
            success_count += 1
            say(f"[OK   {index:5d}] {full_name}")
        except Exception as exc:
            if check is not None:
                check()    # a build that was stopped has not failed
            error = traceback.format_exc()
            row.update(
                status="FAIL",
                # A refusal is a ValueError and a sentence of its own; anything
                # else is named, so that a fault does not read as one.
                error=(str(exc) if isinstance(exc, ValueError) and str(exc)
                       else f"{type(exc).__name__}: {exc}"),
            )
            failure_count += 1
            (metadata_dir / f"{line}.error.log").write_text(
                error, encoding="utf-8"
            )
            say(f"[FAIL {index:5d}] {line} -- {row['error']}")

        rows.append(row)
        _write_status(output_dir / "generation_status.csv", rows, columns)
        if on_row is not None:
            on_row(row)

    return success_count, failure_count
