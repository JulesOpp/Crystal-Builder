"""Which bundled nets PORMAKE2's random sampler may draw, and how many
kinds of edge each has.

    python scripts/pormake2_topologies.py [--jobs 2]

PORMAKE2's sampler loads every topology it has, to leave out the ones
that fail, unless ``topology_status/valid_topologies.txt`` says which
they are (``_common.valid_topology_names``).  Upstream does not ship
the file, so its first name waits for 2404 nets: ten minutes and more.
This writes it, by asking that same question of the nets in
``xtal/mof/pormake/database/topologies``.

``edge_orbits.json`` beside it is ``_common.count_edge_angle_orbits``
for each.  Four nets in five have more kinds of edge than the sampler's
default limit, and each was loaded, a quarter of a second, to find that
out.

Run it again when either the nets or PORMAKE's reader change.
``tests/test_mof_random.py`` re-derives a sample.
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def read(name: str) -> tuple[str, int | None]:
    """``name`` and its kinds of edge, or ``None`` where it does not
    load."""
    from xtal.mof import pormake2 as pm
    from xtal.mof.build import import_pormake
    from xtal.mof.pormake2.random_mof_generation import _common

    import_pormake()                    # its logger off the console
    warnings.simplefilter("ignore")
    try:
        topology = pm.Topology(_common.DB_TOPO / f"{name}.cgd")
    except Exception:                               # noqa: BLE001
        return name, None
    return name, _common.count_edge_angle_orbits(topology)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()

    from xtal.mof.pormake2.random_mof_generation import _common

    names = sorted(p.stem for p in _common.DB_TOPO.glob("*.cgd"))
    found = {}
    with ProcessPoolExecutor(args.jobs) as pool:
        for name, orbits in pool.map(read, names):
            found[name] = orbits
            print(f"{len(found)} of {len(names)} {name} {orbits}",
                  flush=True)
    good = {n: k for n, k in found.items() if k is not None}
    _common.TOPOLOGY_STATUS_DIR.mkdir(exist_ok=True)
    _common.VALID_TOPOLOGIES_FILE.write_text(
        "\n".join(good) + "\n", encoding="utf-8")
    _common.EDGE_ORBITS_FILE.write_text(
        json.dumps(good, indent=0) + "\n", encoding="utf-8")
    print(f"{len(good)} load, {len(names) - len(good)} do not: "
          f"{', '.join(n for n in names if n not in good)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
