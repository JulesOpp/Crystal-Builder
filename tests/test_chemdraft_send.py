"""Finding ChemDraft, its version, the gate and the launch --
:mod:`xtal.chemdraft`, with no app and no Qt."""

import plistlib
import sys
from pathlib import Path

import pytest

from xtal import chemdraft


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
    assert "not found" in chemdraft.gate("cif", None)
    assert chemdraft.gate("cdxml", found) == ""
    assert chemdraft.gate("cif", found) == \
        "ChemDraft does not read .cif yet"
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


@pytest.mark.parametrize("system", ["darwin", "win32"])
def test_an_ordinary_install_is_looked_for_where_it_goes(system,
                                                         monkeypatch):
    """ChemDraft's own installer puts it in ``%LOCALAPPDATA%\\ChemDraft``,
    and NSIS's default is ``Programs`` below it: both are looked in,
    ChemDraft's first."""
    monkeypatch.setenv("LOCALAPPDATA", "C:/Users/a/AppData/Local")
    monkeypatch.setattr(chemdraft, "registered_place", lambda: None)
    places = [str(p).replace("\\", "/")
              for p in chemdraft.known_places(system)]
    if system == "darwin":
        assert places[0] == "/Applications/ChemDraft.app"
    else:
        assert places[:2] == [
            "C:/Users/a/AppData/Local/ChemDraft/ChemDraft.exe",
            "C:/Users/a/AppData/Local/Programs/ChemDraft/ChemDraft.exe"]


def test_a_chemdraft_its_installer_registered_is_looked_for_first(
        monkeypatch, tmp_path):
    """The installer is to write App Paths, so a ChemDraft installed
    anywhere is found without Preferences naming it."""
    registered = tmp_path / "Elsewhere" / "ChemDraft.exe"
    monkeypatch.setattr(chemdraft, "registered_place", lambda: registered)
    assert chemdraft.known_places("win32")[0] == registered


def test_nothing_is_registered_off_windows():
    if sys.platform.startswith("win"):
        pytest.skip("Windows has a registry to read")
    assert chemdraft.registered_place() is None


@pytest.mark.parametrize("error", [OSError, AttributeError, ValueError])
def test_a_windows_version_resource_that_cannot_be_read_is_no_version(
        monkeypatch, error):
    """Asked on every refresh of the menus' greying: an executable
    with no readable version resource greys the entries, never raises
    out of a menu."""
    from xtal import chemdraft

    def broken(_path):
        raise error("no version resource")

    monkeypatch.setattr(chemdraft, "_read_exe_version", broken)
    assert chemdraft._exe_version(Path("ChemDraft.exe")) == ""
