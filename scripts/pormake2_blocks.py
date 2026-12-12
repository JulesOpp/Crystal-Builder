"""Copy PORMAKE2's v2 building blocks and screening data in.

    python scripts/pormake2_blocks.py CHECKOUT            # rewrite them
    python scripts/pormake2_blocks.py CHECKOUT --check    # exit 1 if stale

CHECKOUT is a clone of https://github.com/Timeout-99/PORMAKE2 at the
commit ``xtal/mof/pormake2/PROVENANCE.md`` names.  Every file is
copied **byte for byte**; only the v2 nodes' and linkers' *file names*
change, because PORMAKE2 reuses PORMAKE's names (``N1``-``N777``,
``E1``-``E227``) for different blocks, and the catalogue is keyed by
name with a later folder winning -- copied as named, they would
silently replace PORMAKE's E40 in every saved build.  So ``N<n>`` is
``P2N<n>`` and ``E<n>`` is ``P2E<n>``; the single-metal ``M<n>``
collide with nothing and keep their names, which PORMAKE2's assembler
also reads (it treats a one-metal block named ``M...`` as a metal
node).  A block's name is its file's stem in both readers, so no file
needs editing for its new name.

``aliases.json`` maps PORMAKE2's own names back to ours, so a build
named in the paper's terms -- "kag + M42 + E40" -- can still be typed.
PORMAKE's v1 blocks are not copied: they are PORMAKE's 867, shipped
already.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "xtal" / "mof" / "pormake2" / "database"

#: PORMAKE2's folder -> the prefix its blocks take here.
FOLDERS = {"Node_metal": "", "Node_nonmetal": "P2", "Edge_metal": "P2"}

#: The screening data ``checker.py`` reads, at the paths it reads them.
DATA = ("data/oxidation_states/allowed_oxidation_states.json",
        "data/metal_donor_coordination_limits.csv",
        "data/README.md")


def plan(checkout: Path) -> dict[Path, Path]:
    """Every file to copy: where it is in the checkout -> where it goes."""
    source = checkout / "pormake2" / "database"
    if not (source / "bbs" / "v2").is_dir():
        raise SystemExit(f"{checkout} is not a PORMAKE2 checkout")
    files = {}
    for folder, prefix in FOLDERS.items():
        for path in sorted((source / "bbs" / "v2" / folder).glob("*.xyz")):
            files[path] = TARGET / "bbs" / f"{prefix}{path.name}"
    for name in DATA:
        files[source / name] = TARGET / name
    return files


def aliases(files: dict[Path, Path]) -> dict:
    """PORMAKE2's v2 name -> ours, for the blocks that were renamed."""
    return {"v2": {src.stem: dst.stem for src, dst in sorted(files.items())
                   if src.suffix == ".xyz" and src.stem != dst.stem}}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--check", action="store_true",
                        help="exit 1 if the shipped copy differs")
    args = parser.parse_args(argv)

    files = plan(args.checkout)
    names = [dst.name for dst in files.values() if dst.suffix == ".xyz"]
    if len(names) != len(set(names)):
        raise SystemExit("two blocks would take one name")
    table = json.dumps(aliases(files), indent=1, sort_keys=True) + "\n"
    alias_path = TARGET / "aliases.json"

    if args.check:
        stale = [str(dst.relative_to(ROOT)) for src, dst in files.items()
                 if not dst.is_file() or not filecmp.cmp(src, dst,
                                                         shallow=False)]
        shipped = {p.name for p in (TARGET / "bbs").glob("*.xyz")}
        stale += sorted(shipped - set(names))
        if (not alias_path.is_file()
                or alias_path.read_text(encoding="utf-8") != table):
            stale.append(str(alias_path.relative_to(ROOT)))
        for line in stale:
            print(line)
        return 1 if stale else 0

    if (TARGET / "bbs").is_dir():
        shutil.rmtree(TARGET / "bbs")
    for src, dst in files.items():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    alias_path.write_text(table, encoding="utf-8")
    print(f"{len(names)} blocks and {len(DATA)} data files into "
          f"{TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
