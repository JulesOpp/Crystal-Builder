"""The agent's picture: drawn in a subprocess, so a missing GL is a
diagnostic and not a dead interpreter.

Marked ``gui`` by hand: nothing here imports Qt, but it needs VTK, the
same extra the window needs.
"""

import importlib
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import needs_offscreen_gl
from xtal.agent.render import render
from xtal.view.projection import direction_for

# The module and not the function the package exports under its name.
render_module = importlib.import_module("xtal.agent.render")

pytestmark = pytest.mark.gui

pytest.importorskip("vtkmodules")


@needs_offscreen_gl
@pytest.mark.slow
def test_render_writes_a_png_without_importing_pyside(tmp_path, rutile):
    """If the render path ever pulls in Qt, a headless agent box without
    the window's libraries can no longer draw anything."""
    from xtal.io.project import write_project

    project = write_project(rutile, tmp_path / "r.xtalproj")
    out = tmp_path / "r.png"
    probe = (
        "import sys\n"
        "from xtalapp.viewport.snapshot import draw\n"
        f"draw({str(project)!r}, {str(out)!r}, dict(view='c', "
        "size=[200, 150], style='ball_stick', highlight=[0], "
        "show_cell=True))\n"
        "assert 'PySide6' not in sys.modules, 'Qt was imported'\n")
    finished = subprocess.run([sys.executable, "-c", probe],
                              capture_output=True, text=True,
                              timeout=180)
    assert finished.returncode == 0, finished.stderr
    assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


@needs_offscreen_gl
@pytest.mark.slow
def test_a_session_render_looks_down_the_axis_it_was_given(tmp_path,
                                                           rutile):
    from xtal.agent.session import Session

    answer = Session(rutile).render(tmp_path / "a.png", view="a",
                                    size=(160, 120))
    assert answer.ok, answer
    assert Path(answer.data["path"]).exists()
    assert answer.data["view"] == "a"


def test_a_renderer_that_dies_is_a_diagnostic_not_a_crash(
        tmp_path, rutile, monkeypatch):
    """The failure on a machine with no GL is a segfault in C++; the
    session must survive it and say so by code."""
    def dies(*args, **kwargs):
        return subprocess.CompletedProcess(args, -11, "",
                                           "Segmentation fault")

    monkeypatch.setattr(render_module.subprocess, "run", dies)
    answer = render(rutile, tmp_path / "x.png")
    assert not answer.ok
    assert answer.diagnostics[0].code == "RENDER_UNAVAILABLE"


def test_a_view_that_is_not_one_is_refused_before_anything_runs(
        tmp_path, rutile):
    with pytest.raises(ValueError):
        render(rutile, tmp_path / "x.png", view="sideways")
    with pytest.raises(ValueError):
        render(rutile, tmp_path / "x.jpg")


@pytest.mark.parametrize("view", [[0, 0, 0], [1, float("nan"), 0],
                                  [1, 0]])
def test_a_camera_along_no_direction_is_refused_not_drawn_in_nan(
        tmp_path, rutile, view):
    """``--view 0,0,0`` wrote a CDXML whose every coordinate was
    ``nan``, and said it had."""
    target = tmp_path / "x.cdxml"
    with pytest.raises(ValueError):
        render(rutile, target, view=view)
    assert not target.exists()


def test_a_frozen_launcher_says_to_connect_the_window_rather_than_render(
        tmp_path, rutile, monkeypatch):
    """A packaged ``xtal`` has no ``-m`` to run the snapshot module
    with; the window draws instead, so the answer names how to reach
    it rather than a renderer that died."""
    def never(*args, **kwargs):
        raise AssertionError("a frozen build started a renderer")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(render_module.subprocess, "run", never)
    answer = render(rutile, tmp_path / "x.png")
    assert not answer.ok
    assert answer.diagnostics[0].code == "RENDER_UNAVAILABLE"
    assert answer.message == ("connect the window to render "
                              "(Help ▸ Connect an AI assistant)")


def test_a_render_takes_a_plane_as_its_view(tmp_path, rutile,
                                            monkeypatch):
    """``{"hkl": [h, k, l]}`` reaches the subprocess as a plane, with
    its indices as integers -- a float there would be a direction."""
    seen = []

    def runs(command, **kwargs):
        seen.append(command[-1])
        return subprocess.CompletedProcess(command, -11, "", "")

    monkeypatch.setattr(render_module.subprocess, "run", runs)
    answer = render(rutile, tmp_path / "x.png", view={"hkl": [1, 1.0, 0]})
    assert answer.data["view"] == {"hkl": [1, 1, 0]}
    assert "{'hkl': [1, 1, 0]}" in seen[0]


def test_a_plane_that_is_not_one_is_refused_before_anything_runs(
        tmp_path, rutile, monkeypatch):
    """(0 0 0) has no normal, a fractional index is no plane, and a
    misspelt key is not quietly a diagonal view."""
    def never(*args, **kwargs):
        raise AssertionError("a renderer was started")

    monkeypatch.setattr(render_module.subprocess, "run", never)
    for view in ({"hkl": [0, 0, 0]}, {"hkl": [1, 0.5, 0]},
                 {"hkl": [1, 0]}, {"uvw": [1, 0, 0]}):
        with pytest.raises(ValueError):
            render(rutile, tmp_path / "x.png", view=view)


def test_the_snapshot_looks_onto_a_plane_as_it_looks_down_an_axis(
        halite, quartz):
    """Same end of the line as its own view "a": (100) of a cubic cell
    is that view, and in quartz it is a*, not a."""
    def unit(v):
        return v / np.linalg.norm(v)

    plane = direction_for(halite.lattice, {"hkl": [1, 0, 0]})
    axis = direction_for(halite.lattice, "a")
    assert unit(plane) == pytest.approx(unit(axis))
    a_star = quartz.lattice.reciprocal().matrix[0]
    assert unit(direction_for(quartz.lattice, {"hkl": [1, 0, 0]})) \
        == pytest.approx(-unit(a_star))


def test_a_cdxml_render_projects_along_the_direction_the_png_is_taken(
        dry_ice, tmp_path):
    """The CDXML an agent asks for is the view its PNG would show: the
    same scene, seen along :func:`direction_for` -- a fixed axis here
    would hand ChemDraw some other side of the molecule than the one
    the agent looked at."""
    from xtal.agent.render import settings_for
    from xtal.io import cdxml
    from xtal.view.builder import build_scene
    from xtal.view.projection import projection_along

    out = tmp_path / "co2.cdxml"
    answer = render(dry_ice, out, view="a", size=(400, 300))
    assert answer.ok, answer
    assert "atoms" in answer.data["summary"]

    settings = settings_for(None, {})
    model = build_scene(dry_ice, settings,
                        view_direction=direction_for(dry_ice.lattice,
                                                     "a"))
    along_a = projection_along(model, dry_ice.lattice, "a", (400, 300))
    assert out.read_text() == cdxml.cdxml_string(model, along_a, dry_ice)
    along_c = projection_along(model, dry_ice.lattice, "c", (400, 300))
    assert out.read_text() != cdxml.cdxml_string(model, along_c, dry_ice)


def test_render_refuses_a_suffix_it_does_not_write(rutile, tmp_path):
    with pytest.raises(ValueError, match="cdxml"):
        render(rutile, tmp_path / "x.svg")


def test_an_agents_cdxml_render_is_drawn_as_it_asks(dry_ice, tmp_path):
    """The agent's ``render`` takes the dialog's options as keywords
    and writes them: the file is the writer's with those options, and
    the answer says how it was drawn."""
    from xtal.agent import Session
    from xtal.agent.render import settings_for
    from xtal.io import cdxml
    from xtal.view.builder import build_scene
    from xtal.view.projection import projection_along

    session = Session(dry_ice)
    out = tmp_path / "co2.cdxml"
    answer = session.render(out, view="a", size=(400, 300),
                            draw_style="skeletal",
                            depth_cue=[0.1, 0.8, 0.6],
                            explicit_hydrogens=True, cell=False,
                            oxidation_states=True)
    assert answer.ok, answer
    assert answer.data["drawing"]["style"] == "skeletal"
    assert answer.data["drawing"]["depth_cue"] == pytest.approx(
        [0.1, 0.8, 0.6])
    assert answer.data["drawing"]["fold_hydrogens"] is False
    assert answer.data["drawing"]["oxidation_states"] is True

    settings = settings_for(None, {})
    model = build_scene(dry_ice, settings,
                        view_direction=direction_for(dry_ice.lattice,
                                                     "a"))
    along_a = projection_along(model, dry_ice.lattice, "a", (400, 300))
    options = cdxml.DrawOptions(style=cdxml.SKELETAL,
                                depth_cue=(0.1, 0.8, 0.6), cell=False,
                                fold_hydrogens=False,
                                oxidation_states=True)
    assert out.read_text() == cdxml.cdxml_string(model, along_a, dry_ice,
                                                 options=options)


def test_an_agents_drawing_options_are_refused_for_a_png_and_checked(
        rutile, tmp_path):
    with pytest.raises(ValueError, match="cdxml"):
        render(rutile, tmp_path / "x.png", draw_style="skeletal")
    with pytest.raises(ValueError, match="draw_style"):
        render(rutile, tmp_path / "x.cdxml", draw_style="bold")
    with pytest.raises(ValueError, match="depth_cue"):
        render(rutile, tmp_path / "x.cdxml", depth_cue=[0.1, 2.0, 0.5])
    assert not (tmp_path / "x.cdxml").exists()
