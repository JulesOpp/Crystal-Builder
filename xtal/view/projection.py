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
