"""The vendored PORMAKE2 against PORMAKE, against arithmetic, and
against its trim.

:mod:`xtal.mof.pormake2` is PORMAKE2 2.2.0 with ``jax`` and
``pymatgen`` replaced by the code that replaced them in PORMAKE, and
its three unchanged modules re-exported from :mod:`xtal.mof.pormake`.
``xtal/mof/pormake2/PROVENANCE.md`` records every difference, and why
the two trees sit side by side: PORMAKE2 does not build what PORMAKE
0.2.3 builds where a fit is ambiguous, so every existing build stays
on PORMAKE.
"""

import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest

from xtal.mof import database_root, installed

needs_builder = pytest.mark.skipif(
    not installed() or database_root() is None,
    reason="the MOF builder needs ase and the vendored database")


def _fresh(program: str) -> str:
    """What a fresh interpreter prints: this session may have imported
    anything already, and ``sys.modules`` would say so."""
    out = subprocess.run([sys.executable, "-c", textwrap.dedent(program)],
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def _build(pm, net, node, edge):
    root = database_root()
    topology = pm.Topology(str(root / "topologies" / f"{net}.cgd"))
    nodes = {t: pm.BuildingBlock(str(root / "bbs" / f"{node}.xyz"))
             for t in topology.unique_node_types}
    edges = ({tuple(t): pm.BuildingBlock(str(root / "bbs" / f"{edge}.xyz"))
              for t in topology.unique_edge_types} if edge else None)
    if pm.__name__.endswith("pormake2"):
        return pm.Builder().build_by_type(
            topology, nodes, edges, rotation_mode="no_rotation",
            verbose=False)
    return pm.Builder().build_by_type(topology=topology, node_bbs=nodes,
                                      edge_bbs=edges)


# --------------------------------------------------------- the trim

@needs_builder
@pytest.mark.slow
def test_a_pormake2_build_loads_none_of_the_packages_it_was_trimmed_of():
    """PORMAKE2 asks for jax and pymatgen, as PORMAKE did, and the
    bundle carries neither.  A whole framework is built, so the check
    covers the expansion and the cell relaxation and not only the
    import lines."""
    printed = _fresh("""
        import sys, warnings
        warnings.simplefilter("ignore")
        import xtal.mof.pormake2 as pm
        from xtal.mof import database_root
        root = database_root()
        t = pm.Topology(str(root / "topologies" / "pcu.cgd"))
        b = pm.BuildingBlock(str(root / "bbs" / "N59.xyz"))
        pm.Builder().build_by_type(t, {0: b}, rotation_mode="no_rotation",
                                   verbose=False)
        print(" ".join(sorted(n for n in ("jax", "jaxlib", "pymatgen",
                                          "networkx", "mace")
                              if n in sys.modules)) or "none")
    """)
    assert printed.splitlines()[-1] == "none", printed


@needs_builder
@pytest.mark.slow
def test_an_ordinary_build_never_loads_pormake2():
    """Every existing build is PORMAKE's, byte for byte.  PORMAKE2
    places MOF-5's linkers 1.1 A elsewhere and gives tbo another cell,
    so a build that reached it by accident would change under people
    without anything saying so."""
    printed = _fresh("""
        import sys, tempfile
        from xtal.mof import Catalog
        from xtal.mof.build import BuildRequest, build
        build(BuildRequest.parse("pcu", "N16", "E14"), tempfile.mkdtemp(),
              Catalog.default())
        print("xtal.mof.pormake2" in sys.modules)
    """)
    assert printed.splitlines()[-1] == "False", printed


def test_pormake2_and_pormake_share_one_topology_class():
    """The net the catalogue expands is either builder's.  Two copies
    of ``Topology`` would be two expansions to keep in step, and the
    second one is pymatgen's."""
    import xtal.mof.pormake.local_structure as l1
    import xtal.mof.pormake.topology as t1
    import xtal.mof.pormake2 as pm2
    import xtal.mof.pormake2.local_structure as l2
    from xtal.mof.pormake.utils import read_cgd
    from xtal.mof.pormake2.utils import read_cgd as read_cgd2

    assert pm2.Topology is t1.Topology
    assert l2.LocalStructure is l1.LocalStructure
    assert read_cgd2 is read_cgd


# -------------------------------------------------- against PORMAKE

@needs_builder
@pytest.mark.parametrize("net,node,edge", [
    ("pcu", "N59", "E32"),
    ("pcu", "N59", ""),
    ("sny", "N59", ""),
])
def test_where_the_fit_is_unique_pormake2_builds_what_pormake_builds(
        net, node, edge):
    """The code PORMAKE2 inherited, and our trims of it, still place
    every atom where PORMAKE does.  These are the builds with no
    mirror re-fit, so any difference is a fault in the copy rather
    than PORMAKE2's own change (PROVENANCE.md).

    A linker's atoms are left out: its turn about its own axis is the
    SVD's, and the two agreed on it on Apple's Accelerate and on no
    other machine of CI's."""
    import warnings

    import xtal.mof.pormake as pm1
    import xtal.mof.pormake2 as pm2

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        theirs = _build(pm1, net, node, edge)
        ours = _build(pm2, net, node, edge)

    assert ours.atoms.get_chemical_symbols() == \
        theirs.atoms.get_chemical_symbols()
    np.testing.assert_allclose(ours.atoms.cell.cellpar(),
                               theirs.atoms.cell.cellpar(), atol=1e-6)
    settled = sum(len(block.atoms) - block.n_connection_points
                  for slot, block in enumerate(ours.info["located_bbs"])
                  if block is not None
                  and slot in ours.info["topology"].node_indices)
    assert settled
    np.testing.assert_allclose(ours.atoms.positions[:settled],
                               theirs.atoms.positions[:settled],
                               atol=1e-6)
    assert len(ours.bonds) == len(theirs.bonds)


# ---------------------------------------------------- arithmetic

@needs_builder
@pytest.mark.slow
@pytest.mark.parametrize("net,node", [("pcu", "N59"), ("dia", "N12")])
def test_pormake2s_scaler_gradient_agrees_with_finite_differences(
        net, node, monkeypatch):
    """The hand gradient copied in for jax, under PORMAKE2's
    normalised directions.  A merely plausible gradient optimises to
    another cell and every build still "works"."""
    import scipy.optimize

    import xtal.mof.pormake2 as pm2
    from xtal.mof.pormake2 import scaler as scaler_module

    seen = {}
    real = scipy.optimize.minimize

    def spy(**kwargs):
        seen.setdefault("fun", kwargs["fun"])
        seen.setdefault("x0", kwargs["x0"])
        return real(**kwargs)

    monkeypatch.setattr(scaler_module.sp.optimize, "minimize", spy)
    _build(pm2, net, node, "")

    assert "fun" in seen, "the optimiser was never reached"
    fun, x0 = seen["fun"], seen["x0"]
    rng = np.random.default_rng(0)
    for x in (x0, x0 + 0.01 * rng.standard_normal(x0.size)):
        _value, gradient = fun(x)
        approx = scipy.optimize.approx_fprime(
            x, lambda y: fun(y)[0], 1e-7)
        error = (np.linalg.norm(gradient - approx)
                 / (np.linalg.norm(approx) + 1e-30))
        assert error < 1e-5


# ------------------------------------------------- what it reads

@needs_builder
def test_pormake2_reads_the_roles_a_block_writes_after_its_bonds(
        tmp_path):
    """The ``# x_roles = ...`` lines PORMAKE2's own blocks carry, which
    PORMAKE's reader takes for a bond and fails on.  The roles are what
    the ends rule and the charge check are made of."""
    import xtal.mof.pormake2 as pm2

    path = tmp_path / "pyrazine.xyz"
    path.write_text(textwrap.dedent("""\
        12
        pyrazine
        N 0.0000 1.3940 0.0
        C 1.1350 0.6970 0.0
        C 1.1350 -0.6970 0.0
        N 0.0000 -1.3940 0.0
        C -1.1350 -0.6970 0.0
        C -1.1350 0.6970 0.0
        H 2.0800 1.2400 0.0
        H 2.0800 -1.2400 0.0
        H -2.0800 -1.2400 0.0
        H -2.0800 1.2400 0.0
        X 0.0000 2.2940 0.0
        X 0.0000 -2.2940 0.0
        0 1 A
        1 2 A
        2 3 A
        3 4 A
        4 5 A
        5 0 A
        1 6 S
        2 7 S
        4 8 S
        5 9 S
        0 10 S
        3 11 S
        # x_indices = 10,11
        # x_roles = pyridine_N,pyridine_N
        # x_oxidation_states = 0,0
        # x_donor_counts = 1,1
        # charge = 0
        """))
    block = pm2.BuildingBlock(str(path))

    assert block.n_connection_points == 2
    assert len(block.bonds) == 12
    assert block.atoms.info["x_roles"] == ["pyridine_N", "pyridine_N"]
    assert block.atoms.info["oxidation_state"] == 0.0


def test_the_vendored_pormake2_carries_its_licence_and_provenance():
    """MIT obliges the notice to travel; the provenance is the only
    record of what was changed, and a copy without it is a fork
    nobody can diff."""
    import xtal.mof.pormake2 as pm2

    root = Path(pm2.__file__).resolve().parent
    licence = (root / "LICENSE").read_text()
    assert "MIT License" in licence
    assert "Copyright (c) 2026 PORMAKE2 contributors" in licence

    provenance = (root / "PROVENANCE.md").read_text()
    for subject in ("6e1ca05f", "jax", "pymatgen", "0.2.3", "tbo"):
        assert subject in provenance
