from collections.abc import Iterable
from pathlib import Path

from .building_block import BuildingBlock
from .topology import Topology


def _as_paths(value, default):
    if value is None:
        return [Path(default)]
    if isinstance(value, (str, Path)):
        return [Path(value)]
    if isinstance(value, Iterable):
        paths = [Path(item) for item in value]
        if not paths:
            raise ValueError("At least one building-block directory is required.")
        return paths
    raise TypeError(f"Unsupported directory specification: {value!r}")


class Database:
    """Access topology and building-block files.

    ``bb_dir`` may be one directory or an iterable of directories. Multiple
    directories are useful for custom random-generation libraries; building
    block IDs must remain unique across the supplied roots.
    """

    def __init__(self, topo_dir=None, bb_dir=None):
        db_path = Path(__file__).parent / "database"
        self.topo_dir = Path(topo_dir) if topo_dir is not None else db_path / "topologies"
        self.bb_dirs = _as_paths(bb_dir, db_path / "bbs" / "v2")
        self.bb_dir = self.bb_dirs[0]

        if not self.topo_dir.exists():
            raise FileNotFoundError(f"{self.topo_dir} does not exist.")
        missing = [path for path in self.bb_dirs if not path.exists()]
        if missing:
            raise FileNotFoundError(f"Building-block directories do not exist: {missing}")

        self._topology_cache = {}
        self._bb_index = None

    def _get_topology_list(self):
        return sorted(p.stem for p in self.topo_dir.glob("*.cgd"))

    @property
    def topology_list(self):
        return self._get_topology_list()

    @property
    def topo_list(self):
        return self._get_topology_list()

    def _build_bb_index(self):
        index = {}
        for root in self.bb_dirs:
            for path in sorted(root.rglob("*.xyz")):
                previous = index.get(path.stem)
                if previous is not None:
                    raise ValueError(
                        f"Duplicate building-block ID {path.stem!r}: "
                        f"{previous} and {path}."
                    )
                index[path.stem] = path
        return index

    @property
    def bb_index(self):
        if self._bb_index is None:
            self._bb_index = self._build_bb_index()
        return self._bb_index

    def _get_bb_list(self):
        return sorted(self.bb_index.keys())

    @property
    def building_block_list(self):
        return self._get_bb_list()

    @property
    def bb_list(self):
        return self._get_bb_list()

    def get_topology(self, name):
        name = Path(str(name)).stem
        if name in self._topology_cache:
            return self._topology_cache[name]
        cgd_path = self.topo_dir / f"{name}.cgd"
        if not cgd_path.exists():
            raise KeyError(f"Unknown topology {name!r} in {self.topo_dir}")
        try:
            topo = Topology(cgd_path)
        except Exception as exc:
            raise RuntimeError(f"Topology loading failed for {name!r}: {exc}") from exc
        self._topology_cache[name] = topo
        return topo

    def get_topo(self, name):
        return self.get_topology(name)

    def get_building_block(self, name):
        stem = Path(str(name)).stem
        path = self.bb_index.get(stem)
        if path is None:
            roots = ", ".join(str(p) for p in self.bb_dirs)
            raise KeyError(f"Unknown building block {stem!r} in: {roots}")
        try:
            return BuildingBlock(path)
        except Exception as exc:
            raise RuntimeError(f"BuildingBlock loading failed for {stem!r}: {exc}") from exc

    def get_bb(self, name):
        return self.get_building_block(name)
