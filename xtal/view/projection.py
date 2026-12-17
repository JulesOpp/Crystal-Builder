"""
xtal.view.projection
====================
World coordinates to the picture, without a camera object.

:class:`Projection` is the 4x4 a picture is drawn through and the
axes that measure a radius on it, as plain arrays.  Moved out of
``xtalapp/viewport/svg_export.py`` so that an export run headless --
the CDXML file, from the CLI -- projects exactly as the SVG export
does.  A live VTK camera is read into one by
:func:`xtalapp.viewport.vtk_scene.projection_for`, which stays in the
window because only it can read the camera.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Projection:
    """World coordinates to the picture, as plain arrays.

    ``matrix`` is the camera's composite world-to-clip transform, the
    4x4 VTK renders through, so a projection built from the live
    camera puts every atom exactly where the viewport has it --
    perspective, parallel scale and clipping range included.

    ``right`` is the camera's horizontal axis in world space, and is
    what turns a radius in Angstrom into a radius in pixels: an atom
    is measured by projecting a point one radius to the side of it,
    which foreshortens correctly under perspective and needs no
    assumption about the projection being parallel.

    ``direction`` is where the camera looks, and is used only to
    shade the flat faces -- a polyhedron whose faces are all one
    colour reads as a blob rather than as a solid.
    """

    matrix: np.ndarray
    right: np.ndarray
    size: tuple[int, int]
    direction: np.ndarray | None = None

    def to_display(self, points) -> tuple[np.ndarray, np.ndarray]:
        """``(xy, depth)`` for world points, in SVG pixels.

        Depth is normalised device z -- -1 at the near plane, +1 at the
        far one -- which is the order to paint in, largest first.
        """
        pts = np.asarray(points, dtype=float).reshape(-1, 3)
        if not len(pts):
            return np.zeros((0, 2)), np.zeros(0)
        homogeneous = np.column_stack([pts, np.ones(len(pts))])
        clip = homogeneous @ np.asarray(self.matrix, float).T
        w = clip[:, 3:4]
        # A point on the camera plane divides by zero; it is off the
        # picture either way, so it is nudged rather than dropped and
        # the arrays stay the same length as the model's.
        w = np.where(np.abs(w) < 1e-12, 1e-12, w)
        ndc = clip[:, :3] / w
        width, height = self.size
        # SVG's y runs down the page and clip space's runs up it.
        return (np.column_stack([(ndc[:, 0] + 1.0) * 0.5 * width,
                                 (1.0 - ndc[:, 1]) * 0.5 * height]),
                ndc[:, 2])

    def radii_at(self, centres, radii) -> np.ndarray:
        """World radii as display radii, at each centre's own depth."""
        centres = np.asarray(centres, dtype=float).reshape(-1, 3)
        radii = np.asarray(radii, dtype=float).reshape(-1)
        if not len(centres):
            return np.zeros(0)
        offset = centres + np.asarray(self.right, float) * radii[:, None]
        here, _ = self.to_display(centres)
        there, _ = self.to_display(offset)
        return np.linalg.norm(there - here, axis=1)

    def width_at(self, starts, ends, radius) -> np.ndarray:
        """A tube radius as a stroke width, one per segment.

        Measured at each segment's midpoint, so a bond running away
        from the camera gets the width it has where it is drawn rather
        than the width it would have at the near end.
        """
        starts = np.asarray(starts, dtype=float).reshape(-1, 3)
        ends = np.asarray(ends, dtype=float).reshape(-1, 3)
        if not len(starts):
            return np.zeros(0)
        middles = 0.5 * (starts + ends)
        return 2.0 * self.radii_at(
            middles, np.full(len(middles), float(radius)))


#: The camera's vertical view angle in degrees under perspective --
#: VTK's default, so a picture made here frames as the window does.
VIEW_ANGLE = 30.0


def projection_from(direction, view_up, parallel: bool, size,
                    bounds) -> Projection:
    """A :class:`Projection` for a camera that is only described.

    The CLI has no render window to ask, so this builds the matrix VTK
    would: a camera looking along ``direction`` with ``view_up`` up,
    aimed at the middle of ``bounds`` -- ``(xmin, xmax, ymin, ymax,
    zmin, zmax)``, VTK's order -- and backed off until the sphere
    round them fits, as ``ResetCamera`` places it.  ``parallel`` is
    an orthographic camera whose half-height is that sphere's radius;
    otherwise the view angle is :data:`VIEW_ANGLE`.  The near and far
    planes are the sphere's, so every point inside ``bounds`` has a
    depth between -1 and +1.  ``size`` is the picture's ``(width,
    height)`` in pixels.

    ``right`` is ``direction x view_up``, as
    :func:`xtalapp.viewport.vtk_scene.projection_for` takes it, and
    ``view_up`` need not be square to ``direction``.
    """
    d = _unit(direction, "the view direction")
    up = _unit(view_up, "view_up")
    up = up - (up @ d) * d
    norm = np.linalg.norm(up)
    if norm < 1e-12:
        raise ValueError("view_up is parallel to the view direction")
    up = up / norm
    right = np.cross(d, up)

    lo = np.asarray(bounds, float).reshape(3, 2)[:, 0]
    hi = np.asarray(bounds, float).reshape(3, 2)[:, 1]
    centre = 0.5 * (lo + hi)
    # One atom has no extent and still has to be drawn somewhere.
    radius = max(0.5 * float(np.linalg.norm(hi - lo)), 1e-3)
    half_angle = np.radians(VIEW_ANGLE) / 2
    distance = radius / np.sin(half_angle)
    eye = centre - d * distance

    view = np.eye(4)
    view[0, :3], view[1, :3], view[2, :3] = right, up, -d
    view[:3, 3] = -view[:3, :3] @ eye

    width, height = int(size[0]), int(size[1])
    aspect = width / max(height, 1)
    # A margin on the sphere's own planes, so a point on its surface
    # is not clipped by rounding.
    near = max(distance - 1.01 * radius, 1e-3 * distance)
    far = distance + 1.01 * radius
    clip = np.zeros((4, 4))
    if parallel:
        clip[0, 0] = 1.0 / (radius * aspect)
        clip[1, 1] = 1.0 / radius
        clip[2, 2] = -2.0 / (far - near)
        clip[2, 3] = -(far + near) / (far - near)
        clip[3, 3] = 1.0
    else:
        focal = 1.0 / np.tan(half_angle)
        clip[0, 0] = focal / aspect
        clip[1, 1] = focal
        clip[2, 2] = -(far + near) / (far - near)
        clip[2, 3] = -2.0 * far * near / (far - near)
        clip[3, 2] = -1.0
    return Projection(matrix=clip @ view, right=right,
                      size=(width, height), direction=d)


def direction_for(lattice, view) -> np.ndarray:
    """The cartesian direction the camera looks along for a named view.

    ``view`` is what :func:`xtal.agent.render.as_view` hands back:
    ``"diagonal"`` (the viewport's opening view), ``"a"``, ``"b"`` or
    ``"c"``, ``{"hkl": [h, k, l]}`` or a lattice direction ``[u, v,
    w]``.  Looking *down* an axis means standing on its far end, so
    the direction is the axis reversed.  The PNG render and the CDXML
    one both read it here, so the two pictures of one request are
    taken from the same side.
    """
    matrix = np.asarray(lattice.matrix, dtype=float)
    if isinstance(view, str):
        if view == "diagonal":
            return np.array([1.0, 1.0, 0.6])
        return -matrix["abc".index(view)]
    if isinstance(view, dict):
        return -np.asarray(lattice.plane_normal(view["hkl"]), float)
    return -np.asarray(lattice.to_cart(np.asarray(view, float)), float)


def _unit(vector, name) -> np.ndarray:
    """``vector`` scaled to length one.  Any finite direction is one,
    however short -- (1e-13, 0, 0) is the a axis -- and an infinite or
    NaN component would put every point at NaN."""
    v = np.asarray(vector, float).reshape(3)
    if not np.all(np.isfinite(v)):
        raise ValueError(f"{name} is three finite numbers, not {v}")
    norm = np.linalg.norm(v / np.abs(v).max()) if v.any() else 0.0
    if not norm > 0:
        raise ValueError(f"{name} is zero")
    return v / np.abs(v).max() / norm


def up_for(direction) -> np.ndarray:
    """The screen's up when nothing says otherwise: z, or y when the
    camera looks nearly along z -- what the viewport's
    ``look_along`` chooses, so a described camera matches it."""
    d = _unit(direction, "the view direction")
    trial = np.array([0.0, 0.0, 1.0])
    if abs(np.dot(trial, d)) > 0.9:
        trial = np.array([0.0, 1.0, 0.0])
    return np.cross(d, np.cross(trial, d))


def projection_along(model, lattice, view, size,
                     parallel: bool = True) -> Projection:
    """The :class:`Projection` a headless render of ``model`` uses:
    looking along ``view`` (see :func:`direction_for`), framed on what
    the model draws.  Orthographic by default, as the PNG render is.
    """
    direction = direction_for(lattice, view)
    lo, hi = model.bounds()
    bounds = np.column_stack([lo, hi]).reshape(-1)
    return projection_from(direction, up_for(direction), parallel, size,
                           bounds)
