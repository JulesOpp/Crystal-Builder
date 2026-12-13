"""``--selftest``'s band-path check: seekpath reads rutile in the
build it is run in, or the build says why."""

import pytest

pytest.importorskip("PySide6")


def test_the_selftest_finds_rutiles_path():
    """What a bundle job runs, run from the checkout: seekpath's
    tables are text files and it asks for spglib's metadata, and a
    build without either would fail only when somebody asked for a
    path."""
    from xtalapp import selftest

    said = []
    selftest.check_kpath(said.append)
    assert said == ["rutile: tP1, P42/mnm, GXMGZRAZ,XR,MA"]


def test_a_build_that_lost_seekpaths_tables_fails_the_selftest(
        monkeypatch):
    """The path falls back rather than raises, so the check has to
    look at which one it got."""
    import seekpath

    from xtalapp import selftest

    def lost(*_args, **_options):
        raise FileNotFoundError("band_path_data/tP1/path.txt")

    monkeypatch.setattr(seekpath, "get_path", lost)
    with pytest.raises(AssertionError, match="band_path_data"):
        selftest.check_kpath([].append)
