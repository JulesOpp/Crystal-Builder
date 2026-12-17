"""A projection built from a described camera, with no VTK.

The CLI's CDXML export has no render window to read a camera from, so
:func:`xtal.view.projection.projection_from` builds the matrix itself.
A sign wrong there still writes a plausible file -- the molecule
mirrored, or upside down -- which is what these hold against.
"""

import numpy as np
import pytest

from xtal.view.projection import projection_from

SIZE = (400, 300)
BOUNDS = (-2.0, 2.0, -1.0, 1.0, -3.0, 3.0)


def _orthographic(points, direction, view_up):
    """Where an orthographic camera looking down ``direction`` puts
    ``points``, worked out by hand: along the screen's own axes about
    the middle of the bounds, y down the page, at the scale that fits
    the bounding sphere's diameter to the picture's height."""
    d = np.asarray(direction, float)
    d /= np.linalg.norm(d)
    up = np.asarray(view_up, float)
    up = up - (up @ d) * d
    up /= np.linalg.norm(up)
    right = np.cross(d, up)
    lo, hi = np.reshape(BOUNDS, (3, 2)).T
    radius = 0.5 * np.linalg.norm(hi - lo)
    rel = np.asarray(points, float) - 0.5 * (lo + hi)
    pixels = 0.5 * SIZE[1] / radius
    return np.column_stack([SIZE[0] / 2 + pixels * (rel @ right),
                            SIZE[1] / 2 - pixels * (rel @ up)])


@pytest.mark.parametrize("direction, view_up", [
    ((0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
    ((1.0, -2.0, 0.5), (0.0, 0.0, 1.0)),
    # An up that is not square to the view is squared, as VTK does.
    ((0.0, 1.0, 1.0), (0.0, 0.0, 1.0)),
])
def test_a_parallel_camera_projects_a_point_as_looking_down_it_would(
        direction, view_up):
    """Every point lands where the orthographic camera has it, and a
    point further along the view direction is deeper: a wrong ``right``
    mirrors the picture, a wrong ``up`` turns it upside down."""
    projection = projection_from(direction, view_up, True, SIZE, BOUNDS)
    points = np.random.default_rng(3).uniform(
        [-2, -1, -3], [2, 1, 3], (25, 3))
    xy, depth = projection.to_display(points)
    assert np.allclose(xy, _orthographic(points, direction, view_up),
                       atol=1e-9)
    assert ((depth > -1) & (depth < 1)).all()

    d = np.asarray(direction, float) / np.linalg.norm(direction)
    behind, deeper = projection.to_display(points + 0.5 * d)
    assert np.allclose(behind, xy, atol=1e-9)
    assert (deeper > depth).all()


def test_a_parallel_camera_draws_a_radius_the_same_size_at_any_depth():
    """``radii_at`` reads ``right`` off the projection, so an atom is as
    wide at the back of an orthographic picture as at the front."""
    projection = projection_from((0, 0, -1), (0, 1, 0), True, SIZE,
                                 BOUNDS)
    radii = projection.radii_at([[0, 0, 2.5], [0, 0, -2.5]], [1.0, 1.0])
    assert radii[0] == pytest.approx(radii[1])
    assert radii[0] == pytest.approx(
        0.5 * SIZE[1] / (0.5 * np.linalg.norm([4, 2, 6])))


def test_a_perspective_camera_draws_the_nearer_of_two_atoms_larger():
    projection = projection_from((0, 0, -1), (0, 1, 0), False, SIZE,
                                 BOUNDS)
    xy, depth = projection.to_display([[0, 0, 0]])
    assert np.allclose(xy, [[SIZE[0] / 2, SIZE[1] / 2]])
    near, far = projection.radii_at([[0, 0, 2.5], [0, 0, -2.5]],
                                    [1.0, 1.0])
    assert near > far


def test_an_up_along_the_view_is_refused():
    with pytest.raises(ValueError):
        projection_from((0, 0, 1), (0, 0, 2), True, SIZE, BOUNDS)


@pytest.mark.parametrize("direction", [(0.0, 0.0, 0.0),
                                       (np.nan, 0.0, 1.0),
                                       (np.inf, 0.0, 0.0)])
def test_a_camera_with_no_direction_or_a_nan_one_is_refused(direction):
    """A NaN or infinite component put every point at NaN and wrote a
    page of them; a ``ValueError`` is what the dialogs show."""
    with pytest.raises(ValueError):
        projection_from(direction, (0, 1, 0), True, SIZE, BOUNDS)


def test_a_very_short_direction_is_still_the_direction_it_points():
    """(1e-13, 0, 0) is the a axis, not "no direction": only zero is
    refused."""
    points = np.random.default_rng(5).uniform(-1, 1, (10, 3))
    short = projection_from((1e-13, 0, 0), (0, 0, 1), True, SIZE,
                            BOUNDS).to_display(points)
    unit = projection_from((1, 0, 0), (0, 0, 1), True, SIZE,
                           BOUNDS).to_display(points)
    assert np.allclose(short[0], unit[0]) and np.allclose(short[1],
                                                          unit[1])


def test_an_up_a_hair_off_the_view_still_makes_a_camera():
    """(1, 0, 0) with up (1, 1e-10, 0) is a camera with its up along
    y, and was refused as parallel once the threshold was raised; only
    an up wholly along the view is."""
    points = np.random.default_rng(6).uniform(-1, 1, (10, 3))
    hair = projection_from((1, 0, 0), (1, 1e-10, 0), True, SIZE,
                           BOUNDS).to_display(points)
    plain = projection_from((1, 0, 0), (0, 1, 0), True, SIZE,
                            BOUNDS).to_display(points)
    assert np.allclose(hair[0], plain[0]) and np.allclose(hair[1],
                                                          plain[1])
