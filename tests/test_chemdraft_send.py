"""Finding ChemDraft, its version, the gates and the ``.xyz`` sent to
it -- :mod:`xtal.chemdraft`, with no app and no Qt."""

import plistlib

import numpy as np
import pytest

from xtal import chemdraft
from xtal.core import elements as el
from xtal.core.site import Site


def _app(folder, version="1.2.4"):
    """A ChemDraft.app as far as the lookup reads one."""
    bundle = folder / "ChemDraft.app"
    contents = bundle / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "MacOS" / "chemdraft").write_text("")
    with open(contents / "Info.plist", "wb") as handle:
        plistlib.dump({"CFBundleIdentifier": chemdraft.BUNDLE_ID,
                       "CFBundleShortVersionString": version}, handle)
    return bundle


def test_the_version_is_read_from_the_bundles_info_plist(tmp_path):
    """The gates compare this; reading nothing would grey every send
    on a ChemDraft new enough to take it."""
    assert chemdraft.read_version(_app(tmp_path, "1.3.0")) == "1.3.0"


def test_a_build_from_source_is_the_version_of_its_tauri_conf(tmp_path):
    """``target/debug/chemdraft`` has no bundle to say its version."""
    tauri = tmp_path / "src-tauri"
    binary = tauri / "target" / "debug" / "chemdraft"
    binary.parent.mkdir(parents=True)
    binary.write_text("")
    (tauri / "tauri.conf.json").write_text('{"version": "1.2.4"}')
    assert chemdraft.read_version(binary) == "1.2.4"


def test_a_path_inside_the_bundle_finds_the_bundle(tmp_path,
                                                    monkeypatch):
    """A file chooser lands on the binary as often as the .app, and
    ``open -a`` wants the .app."""
    monkeypatch.setattr(chemdraft, "known_places", lambda system=None: [])
    bundle = _app(tmp_path)
    found = chemdraft.find_chemdraft(
        bundle / "Contents" / "MacOS" / "chemdraft")
    assert found == chemdraft.ChemDraft(bundle, "1.2.4")


def test_versions_compare_as_numbers_not_text():
    assert chemdraft.parse_version("1.10.0") > chemdraft.parse_version(
        "1.9.2")
    assert chemdraft.parse_version("v2.0.0-beta") == (2, 0, 0)
    assert chemdraft.parse_version("") == ()


def test_each_gate_names_why_it_is_shut(monkeypatch, tmp_path):
    """Missing, unnamed, older: three sentences a person can act on,
    and the CDXML send waits on no release at all."""
    found = chemdraft.ChemDraft(tmp_path, "1.2.4")
    assert "not found" in chemdraft.gate("xyz", None)
    assert chemdraft.gate("cdxml", found) == ""
    assert chemdraft.gate("xyz", found) == \
        "ChemDraft does not read .xyz yet"
    monkeypatch.setattr(chemdraft, "READS_CIF", "1.5")
    assert chemdraft.gate("cif", found) == \
        "ChemDraft reads .cif from 1.5; this one is 1.2.4"
    assert chemdraft.gate("cif", chemdraft.ChemDraft(tmp_path, "1.5.0")) \
        == ""


def test_a_bundle_is_opened_with_open_a(monkeypatch, tmp_path):
    """So a running ChemDraft takes the file."""
    ran = []
    monkeypatch.setattr(chemdraft.subprocess, "Popen",
                        lambda args, **_: ran.append(args))
    target = tmp_path / "x.cdxml"
    chemdraft.launch(chemdraft.ChemDraft(tmp_path / "ChemDraft.app"),
                     target, system="darwin")
    assert ran == [["open", "-a", str(tmp_path / "ChemDraft.app"),
                    str(target.resolve())]]


def test_the_xyz_holds_whole_molecules_and_no_markers(dry_ice):
    """A CO2 split by a cell face would come into ChemDraft, which
    perceives bonds from distances, as an O and a CO."""
    dry_ice.add_site(Site("X", (0.25, 0.25, 0.25), label="X1"))
    structure = dry_ice
    text, found = chemdraft.xyz_for(structure)
    lines = text.splitlines()
    assert int(lines[0]) == found.n_atoms == len(lines) - 2
    assert found.markers > 0
    symbols = [line.split()[0] for line in lines[2:]]
    assert not any(el.is_dummy(s) for s in symbols)
    cart = np.array([[float(v) for v in line.split()[1:]]
                     for line in lines[2:]])
    carbons = [i for i, s in enumerate(symbols) if s == "C"]
    assert carbons
    for c in carbons:
        near = np.linalg.norm(cart - cart[c], axis=1)
        assert np.sum((near > 0.5) & (near < 1.4)) == 2, \
            "each carbon has both its oxygens in the file"


@pytest.mark.parametrize("system", ["darwin", "win32"])
def test_an_ordinary_install_is_looked_for_where_it_goes(system,
                                                         monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "C:/Users/a/AppData/Local")
    places = [str(p).replace("\\", "/")
              for p in chemdraft.known_places(system)]
    if system == "darwin":
        assert places[0] == "/Applications/ChemDraft.app"
    else:
        assert places[0] == \
            "C:/Users/a/AppData/Local/Programs/ChemDraft/ChemDraft.exe"
