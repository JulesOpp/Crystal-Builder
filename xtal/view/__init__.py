"""How a structure is drawn: a record and its choices, no Qt or VTK.

:mod:`~xtal.view.settings` is the record (``ViewSettings``) and what each
setting may be; :mod:`~xtal.view.styles` the named styles it chooses
among; :mod:`~xtal.view.colormaps` the scales *Colour by* draws with.
Moved from ``xtalapp/viewport/`` on 2026-10-23 so the agent's headless
``view`` and ``set_view`` can read and check it without importing the
window, which Principle 1 forbids (``tests/test_core_is_headless.py``).
The scene model and its builder (:mod:`~xtal.view.scene`,
:mod:`~xtal.view.builder`), the Skeletal style's drawing
(:mod:`~xtal.view.sketch`) and :mod:`~xtal.view.projection` followed on
2026-12-07, so a picture can be exported with no window at all.
The old module names are kept as aliases of these.
"""
