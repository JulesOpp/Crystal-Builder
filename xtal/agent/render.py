"""
xtal.agent.render
=================
A picture of a structure, for an agent to look at.

Numbers come first -- :func:`xtal.agent.inspect.inspect` is what a
judgement rests on -- but some things are seen before they are
counted: a linker folded back on itself, a cluster on the wrong side
of a cell face, a layer that is not flat.  This draws the structure
exactly as the viewport would (the same scene model, the same VTK
scene), with no window and no Qt.

**A PNG always renders in a subprocess**, and the drawing half lives in
:mod:`xtalapp.viewport.snapshot`, because the core imports no GUI
code, not even lazily.  A machine with no OpenGL does
not raise: VTK reaches an access violation in C++ and the interpreter
dies (``tests/conftest.py::offscreen_gl_works`` says the same about
the suite).  An agent's session is worth more than a picture, so the
render gets a process of its own and a crash comes back as
``RENDER_UNAVAILABLE``.  The structure crosses as a project file, so
the bonds drawn are the bonds the session has -- nothing is perceived
on the way.

**A ``.cdxml`` needs no GL** and is written here: the same scene
model through :func:`xtal.view.projection.projection_along`, the
camera the PNG is taken with, handed to :mod:`xtal.io.cdxml` -- so
ChemDraw gets the picture an agent looked at, as chemistry.
"""

from __future__ import annotations

import math
import subprocess
import sys
import tempfile
from importlib.util import find_spec
from pathlib import Path

from xtal.agent.answers import VerbResult
from xtal.agent.diagnostics import Diagnostic

#: Directions a picture can be taken along, besides a ``[u, v, w]``
#: and a plane ``{"hkl": [h, k, l]}``.
VIEWS = ("diagonal", "a", "b", "c")


def as_view(view):
    """``view`` checked and in the one spelling both renderers read.

    A name from :data:`VIEWS`, a plane ``{"hkl": [h, k, l]}`` -- its
    normal, which outside an orthogonal cell is not the direction
    [hkl] -- with integer indices, or a lattice direction ``[u, v,
    w]`` as floats.  Refused here, before a subprocess or the window's
    camera is touched: a misspelt key must not come out as some other
    picture.
    """
    if isinstance(view, str):
        if view in VIEWS:
            return view
    elif isinstance(view, dict):
        hkl = view.get("hkl") if set(view) == {"hkl"} else None
        if (isinstance(hkl, (list, tuple)) and len(hkl) == 3
                and all(float(h).is_integer() for h in hkl)):
            if not any(hkl):
                raise ValueError("(0 0 0) is not a plane")
            return {"hkl": [int(h) for h in hkl]}
    else:
        uvw = [float(x) for x in view]
        if len(uvw) != 3 or not all(math.isfinite(x) for x in uvw):
            raise ValueError(f"a lattice direction is three numbers, "
                             f"not {view!r}")
        if not any(uvw):
            # A camera along nothing: every coordinate on the page
            # was nan, and the file was written all the same.
            raise ValueError("[0 0 0] is not a direction")
        return uvw
    raise ValueError(f"view is one of {', '.join(VIEWS)}, a lattice "
                     f"direction [u, v, w] or a plane "
                     f"{{'hkl': [h, k, l]}} of integers, not {view!r}")

#: Longest a render may take before it is abandoned.  Software GL
#: draws MFU-4l's 648 atoms in about five seconds.
TIMEOUT = 180

#: Why the ``xtal`` a packaged build carries does not render headless.
FROZEN = "connect the window to render (Help ▸ Connect an AI assistant)"


#: What :func:`render` writes, by suffix.
SUFFIXES = (".png", ".cdxml")


#: How a ``.cdxml`` is drawn -- Export to ChemDraw's dialog, as
#: keywords -- with the values that write the file as it always was.
DRAWING = {"draw_style": None, "depth_cue": False,
           "color_by_element": False, "wedges": None, "cell": True,
           "explicit_hydrogens": False, "oxidation_states": False}


def drawing_chosen(path, **drawing) -> dict:
    """The drawing options asked for that are not :data:`DRAWING`'s
    defaults, checked against ``path``.

    A PNG is the view as drawn and has no such options: asked of one
    they are refused, since a picture quietly drawn otherwise than
    asked is one an assistant would describe wrongly.  A ``depth_cue``
    is ``True`` (the view's own start, end and strength) or those
    three numbers, each between 0 and 1.
    """
    from xtal.io.cdxml import STYLES

    unknown = sorted(set(drawing) - set(DRAWING))
    if unknown:
        raise TypeError(f"render() got an unexpected keyword argument "
                        f"{unknown[0]!r}")
    chosen = {name: value for name, value in drawing.items()
              if value is not None and value != DRAWING[name]}
    if not chosen:
        return {}
    if Path(path).suffix.lower() != ".cdxml":
        one = len(chosen) == 1
        raise ValueError(
            f"{', '.join(sorted(chosen))} "
            f"{'is an option' if one else 'are options'} of a .cdxml "
            f"for ChemDraw; {Path(path).name} is drawn as the view is, "
            f"so leave {'it' if one else 'them'} out or write a .cdxml")
    style = chosen.get("draw_style")
    if style is not None and style not in STYLES:
        raise ValueError(f"draw_style is one of {', '.join(STYLES)}, "
                         f"not {style!r}")
    cue = chosen.get("depth_cue")
    if cue is not None and cue is not True:
        try:
            cue = [float(v) for v in cue]
        except (TypeError, ValueError):
            cue = None
        if (cue is None or len(cue) != 3
                or not all(0.0 <= v <= 1.0 for v in cue)):
            raise ValueError("depth_cue is true, or its start, end and "
                             "strength, three numbers from 0 to 1")
        chosen["depth_cue"] = cue
    for name in ("color_by_element", "wedges", "cell",
                 "explicit_hydrogens", "oxidation_states"):
        if name in chosen:
            chosen[name] = bool(chosen[name])
    return chosen


def drawing_options(chosen: dict, settings, structure):
    """:func:`drawing_chosen`'s options as ``cdxml.DrawOptions``, in
    the colours ``settings`` (a ``ViewSettings``) gives ``structure``'s
    elements -- ``None`` when
    nothing was chosen, which is the file as it always was."""
    if not chosen:
        return None
    from xtal.io import cdxml
    from xtal.view.scene import cue_ends

    cue = chosen.get("depth_cue")
    if cue is True:
        cue = (settings.depth_cue_start, settings.depth_cue_end,
               settings.depth_cue_strength)
    if cue is not None:
        start, end = cue_ends(cue[0], cue[1])
        cue = (start, end, float(cue[2]))
    # The view's colours, as the window's export writes them, so an
    # element coloured by hand is written in its colour.
    colors = {e: tuple(int(v) for v in settings.color_for(e))
              for e in {site.element for site in structure.sites}}
    return cdxml.DrawOptions(
        style=cdxml.STYLES[chosen.get("draw_style", "acs")],
        depth_cue=cue,
        color_by_element=chosen.get("color_by_element", False),
        element_colors=colors,
        wedges=chosen.get("wedges"),
        cell=chosen.get("cell", True),
        fold_hydrogens=not chosen.get("explicit_hydrogens", False),
        oxidation_states=chosen.get("oxidation_states", False))


def settings_for(view, args):
    """The project's view, with the style and cell box the render was
    asked for over it where one was (``None`` is the view's own).  A
    fresh ViewSettings here drew every picture in the defaults,
    whatever an assistant had set."""
    from xtal.view.settings import ViewSettings

    settings = ViewSettings.from_dict(view or {})
    for name in ("style", "show_cell"):
        if args.get(name) is not None:
            setattr(settings, name, args[name])
    return settings


def render(structure, path, view="diagonal", size=(800, 600),
           style: str | None = None, highlight=(),
           show_cell: bool | None = None,
           view_settings: dict | None = None,
           draw_style: str | None = None,
           depth_cue: bool | list[float] = False,
           color_by_element: bool = False, wedges: bool | None = None,
           cell: bool = True,
           explicit_hydrogens: bool = False,
           oxidation_states: bool = False) -> VerbResult:
    """Draw ``structure`` to a PNG, or a ChemDraw ``.cdxml``, at
    ``path``.

    ``view`` is ``"diagonal"`` (the viewport's opening view), ``"a"``,
    ``"b"`` or ``"c"`` (looking down that axis), a lattice direction
    ``[u, v, w]``, or ``{"hkl": [h, k, l]}`` (looking straight onto
    that plane, along its normal).  ``highlight`` names P1 atoms to
    draw selected, which is how to see where the atoms a diagnostic
    names actually are.  ``view_settings`` is how it is drawn --
    style, rings, colour by, display ranges -- as a project's view
    holds them; ``style`` and ``show_cell``, given, win over its own
    for this picture, and ``None`` is the view's (the record's default
    where it has none).  A ``.cdxml`` is written in this process with
    no GL (:func:`render_cdxml`), and its answer says what it left out.

    A ``.cdxml`` is drawn as Export to ChemDraw's dialog would draw it:
    ``draw_style`` ``"acs"`` (the default) or ``"skeletal"``,
    ``depth_cue`` ``True`` or ``[start, end, strength]``,
    ``color_by_element``, ``wedges`` (``None`` is the style's choice),
    ``cell``, ``explicit_hydrogens`` and ``oxidation_states`` -- see
    :func:`drawing_chosen`;
    left at their defaults the file is what it always was.  Asked of a
    PNG they are refused.
    """
    from xtal.io.project import write_project

    path = Path(path)
    if path.suffix.lower() not in SUFFIXES:
        raise ValueError(f"render writes a .png or a .cdxml, not "
                         f"{path.name}")
    drawing = drawing_chosen(
        path, draw_style=draw_style, depth_cue=depth_cue,
        color_by_element=color_by_element, wedges=wedges, cell=cell,
        explicit_hydrogens=explicit_hydrogens,
        oxidation_states=oxidation_states)
    args = {"view": as_view(view),
            "size": [int(size[0]), int(size[1])], "style": style,
            "highlight": [int(a) for a in highlight],
            "show_cell": None if show_cell is None else bool(show_cell)}
    if path.suffix.lower() == ".cdxml":
        return render_cdxml(structure, path, args, view_settings,
                            drawing)
    if getattr(sys, "frozen", False):
        # A packaged `xtal` is a program and not an interpreter: there
        # is no `-m` to run the snapshot module with.  The window has a
        # viewport, and draws for a connected assistant itself.
        return _unavailable(args, FROZEN)
    if find_spec("vtkmodules") is None:
        from xtal.install import command as install_command
        return _unavailable(args, f"rendering needs the gui extra: "
                                  f"{install_command('gui')}")
    with tempfile.TemporaryDirectory() as scratch:
        project = write_project(structure,
                                Path(scratch) / "render.xtalproj",
                                view=view_settings)
        command = [sys.executable, "-m", "xtalapp.viewport.snapshot",
                   str(project), str(path.resolve()), repr(args)]
        try:
            finished = subprocess.run(command, capture_output=True,
                                      text=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            return _unavailable(args, f"the render took longer than "
                                      f"{TIMEOUT} s and was abandoned")
    if finished.returncode != 0 or not path.exists():
        said = (finished.stderr or "").strip().splitlines()
        reason = next((line for line in reversed(said)
                       if "Error" in line), "")
        return _unavailable(
            args, "no OpenGL context could be made here (the renderer "
                  f"exited with status {finished.returncode})"
                  + (f": {reason}" if reason else ""))
    return VerbResult("render", True, f"wrote {path}",
                      data={"path": str(path), **args})


def render_cdxml(structure, path, args, view_settings=None,
                 drawing=None) -> VerbResult:
    """The view as ChemDraw chemistry, from ``render``'s checked
    ``args``: the scene the PNG would draw, seen orthographically along
    the same direction, written by :func:`xtal.io.cdxml.write` as
    ``drawing`` (:func:`drawing_chosen`'s) asks."""
    from xtal.core.selection import Selection
    from xtal.io import cdxml
    from xtal.view.builder import build_scene
    from xtal.view.projection import direction_for, projection_along

    settings = settings_for(view_settings, args)
    # The direction too, which a skeletal drawing wedges its bonds by.
    model = build_scene(
        structure, settings,
        selection=Selection(atoms=set(args["highlight"])),
        view_direction=direction_for(structure.lattice, args["view"]))
    projection = projection_along(model, structure.lattice, args["view"],
                                  args["size"])
    options = drawing_options(drawing, settings, structure)
    summary = cdxml.write(model, projection, structure, path,
                          options=options)
    data = {"path": str(path), **args, "summary": summary.text}
    if options is not None:
        data["drawing"] = cdxml.options_to_dict(options)
    return VerbResult("render", True, f"wrote {path}: {summary.text}",
                      data=data)


def _unavailable(args, reason) -> VerbResult:
    return VerbResult("render", False, reason, data=dict(args),
                      diagnostics=[Diagnostic("RENDER_UNAVAILABLE",
                                              reason)])
