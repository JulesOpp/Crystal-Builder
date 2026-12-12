"""PORMAKE2's v2 building blocks, copied in and read by the catalogue.

``scripts/pormake2_blocks.py`` copies the 1092 blocks byte for byte,
renaming PORMAKE2's ``N<n>``/``E<n>`` to ``P2N<n>``/``P2E<n>`` because
PORMAKE already uses those names for other blocks.  The catalogue
reads them after PORMAKE's, gives every block PORMAKE2's reading of
its connection points (``roles``, ``stated_charge``), and says what
its ends join to (``ends``), which is what the joint rule in
:func:`xtal.mof.build._resolve` reads.
"""

import os
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest

from xtal.mof.catalog import (
    Catalog,
    database_root,
    library_root,
    pormake2_blocks,
)

ROOT = Path(__file__).resolve().parent.parent

needs_library = pytest.mark.skipif(
    pormake2_blocks() is None or database_root() is None,
    reason="the vendored PORMAKE2 blocks are missing")

#: A clone of PORMAKE2 at the commit PROVENANCE.md names, when there is
#: one to compare against.
CHECKOUT = os.environ.get("PORMAKE2_CHECKOUT", "")


@pytest.fixture(scope="module")
def catalog():
    return Catalog.default()


@needs_library
def test_every_v2_block_is_in_the_catalogue_and_none_failed_to_read(
        catalog):
    """1092 files the catalogue skips in silence would be a library
    that shrank with nothing saying so: a read failure is only
    listed in ``failures``."""
    v2 = sorted(p.stem for p in pormake2_blocks().glob("*.xyz"))
    names = {b.name for b in catalog.building_blocks()}

    assert len(v2) == 1092
    assert set(v2) <= names
    assert not [f for f in catalog.failures if f.split(":")[0][:-4] in v2]


@needs_library
def test_no_v2_block_shadows_a_pormake_block_or_one_of_ours():
    """PORMAKE2 calls its imidazolate E27 and PORMAKE has an E27 of its
    own: copied as named, the later folder would silently replace
    PORMAKE's in every saved build request."""
    v2 = {p.stem for p in pormake2_blocks().glob("*.xyz")}
    before = {p.stem for p in (database_root() / "bbs").glob("*.xyz")}
    if library_root() is not None:
        before |= {p.stem for p in library_root().glob("*.xyz")}

    assert not v2 & before
    assert all(n.startswith(("P2N", "P2E", "M")) for n in v2)


@needs_library
def test_a_v2_linker_keeps_the_roles_and_charge_its_file_states(catalog):
    """The imidazolate's ``# x_roles``/``# charge`` lines, read by
    PORMAKE2's own function: what the charge check will add up."""
    block = catalog.building_block("P2E27")

    assert block.roles == ("azolate", "azolate")
    assert block.stated_charge == -1.0
    assert block.ends == "donor"


@needs_library
def test_every_block_from_before_reads_as_carbon_ended(catalog):
    """Carbon-ended is how every block has always been built; one that
    read otherwise would be refused at its first joint, including
    PORMAKE's pyridyl linkers on paddlewheels."""
    v2 = pormake2_blocks().resolve()
    before = [b for b in catalog.building_blocks()
              if b.path.parent.resolve() != v2]

    assert len(before) >= 879
    assert {b.ends for b in before} == {"carbon"}
    assert {b.stated_charge for b in before} == {None}


@needs_library
def test_pormake2s_single_metal_nodes_read_as_metal_ended(catalog):
    v2 = pormake2_blocks().resolve()
    metal = [b for b in catalog.building_blocks() if b.ends == "metal"]

    assert len(metal) == 88
    assert all(b.path.parent.resolve() == v2 for b in metal)
    assert catalog.building_block("M2").body_symbols == ("Zn",)


@needs_library
def test_the_papers_names_resolve_through_the_aliases(catalog):
    """"kag + M42 + E40" is how the paper names a build; plain E40 is
    still PORMAKE's."""
    assert catalog.building_block("v2:E40").name == "P2E40"
    assert catalog.building_block("v2:N12").name == "P2N12"
    assert catalog.building_block("v2:M42").name == "M42"
    assert catalog.building_block("E40").path.parent.resolve() == (
        database_root() / "bbs").resolve()


@needs_library
def test_reading_roles_never_loads_the_builder():
    """The picker reads every block's roles; importing
    :mod:`xtal.mof.pormake2` to get them would load ase and its
    builder for a list."""
    out = subprocess.run([sys.executable, "-c", textwrap.dedent("""
        import sys
        from xtal.mof.catalog import Catalog
        c = Catalog.default()
        assert c.building_block("P2E27").roles
        print(sorted(n for n in ("xtal.mof.pormake2", "ase")
                     if n in sys.modules))
    """)], capture_output=True, text=True, check=True)
    assert out.stdout.strip().splitlines()[-1] == "[]", out.stdout


@needs_library
def test_the_screening_tables_are_where_pormake2s_checker_reads_them():
    from xtal.mof.pormake2.checker import OxidationChecker

    checker = OxidationChecker()

    assert 2.0 in checker.prob_states["Zn"]["allowed_integer"]
    assert checker.metal_coordination


@needs_library
def test_suggest_linkers_offers_no_donor_ended_block(catalog):
    """A suggestion is measured between the clusters of a carbon-ended
    build; a donor-ended linker offered there is refused the moment it
    is chosen."""
    from xtal.mof import linkers

    offered = {c.name for c in linkers.candidates(catalog)}

    assert not {n for n in offered if n.startswith("P2")}


def test_the_mit_notice_ships_beside_the_blocks():
    root = ROOT / "xtal" / "mof" / "pormake2"
    assert "Copyright (c) 2026 PORMAKE2 contributors" in (
        root / "LICENSE").read_text()
    assert "pormake2_blocks.py" in (root / "PROVENANCE.md").read_text()


@pytest.mark.skipif(not CHECKOUT, reason="set PORMAKE2_CHECKOUT to a "
                    "clone of PORMAKE2 to compare against")
def test_the_script_reproduces_the_shipped_library():
    """Every file byte for byte but its name, and nothing extra: a
    "conversion" that moved one coordinate would pass every other
    test here."""
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "pormake2_blocks.py"),
         CHECKOUT, "--check"], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout


# ------------------------------------------------- the joint rule

@needs_library
def test_a_donor_linker_on_a_cluster_node_is_refused_by_name(catalog):
    from xtal.mof.build import BuildRequest, MofError, build

    with pytest.raises(MofError, match="P2E27.*N16.*carbon with carbon"):
        build(BuildRequest.parse("pcu", "N16", "P2E27"),
              tempfile.mkdtemp(), catalog)


@needs_library
def test_a_carbon_linker_on_a_metal_node_is_refused_by_name(catalog):
    from xtal.mof.build import BuildRequest, MofError, build

    with pytest.raises(MofError, match="E14.*M2.*single metal"):
        build(BuildRequest.parse("sod", "M2", "E14"), tempfile.mkdtemp(),
              catalog)


@needs_library
def test_a_build_with_pormake2s_blocks_is_refused_until_it_can_be_built(
        catalog):
    """PORMAKE's reader fails on the ``# x_roles`` lines with a
    ValueError from deep inside it; until PORMAKE2 builds these, the
    answer is a sentence."""
    from xtal.mof.build import BuildRequest, MofError, build

    with pytest.raises(MofError, match="not available yet"):
        build(BuildRequest.parse("sod", "M2", "P2E27"), tempfile.mkdtemp(),
              catalog)
