---
paths:
  - "xtalapp/*.py"
  - "xtalapp/docks/**"
  - "xtalapp/widgets/*.py"
  - "xtal/commands/**"
---

# The window: mainwindow, panels and undo

## Layout

| Package | What it is |
|---|---|
| `xtalapp/mainwindow.py` | The shell: menus, docks, tabs, and three mixins it inherits -- `shell_state.ShellRefresh` (refreshing and enabling), `symmetry_actions.SymmetryActions`, `edit_actions.EditActions`. See "Working in mainwindow" below. |
| `xtalapp/document.py` | `Document` — a structure plus its undo stack. The GUI asks the Document to change things; it does not edit structures directly. |

## Invariants

- Structure edits go through `Document.apply(...)` with a `Change`
  flag, so they land as one undo step and refresh only the panels that
  care. Do not mutate a structure behind the Document's back.
- **The undo history keeps what an undo needs and no more.** A step
  that stops being the top `release()`s the memo of the crystal it
  holds (the stored `perceived` graph is not memo, so nothing is
  perceived again), and the oldest whole-structure steps are let go
  once they hold `limits.UNDO_ATOMS` sites -- never the last
  `limits.UNDO_KEEP` -- with the status bar saying so.
- **A colour a person did not choose is worked out from the palette.**
  Hint text, a warning and a warning box are the three tones in
  `xtalapp.widgets.tone`; nothing styles one by hand, and
  `tone.retone` restyles them when the theme changes (a test sweeps
  the source for the old literals). The viewport follows too --
  *View ▸ Background ▸ Follow the system*, which is what a structure
  with no view of its own starts as -- while **a colour chosen by
  hand is never overwritten**, by a theme change or anything else.
- **A panel never holds its column open.** A dock area is as wide as
  the largest minimum of any dock shown in it, tabbed behind or not,
  so no dock may need more than `xtalapp.docks.MAXIMUM_MINIMUM`
  (200 px) either way: set no `setMinimumWidth` on dock contents, and
  put a tall or wide form inside `xtalapp.docks.scrolling`. Dock tab
  bars scroll rather than widen (`layout._ScrollingDockTabs`), and
  panels are not native windows (`keep_siblings_non_native`, called
  wherever a `QApplication` is made). `test_window_layout.py` holds
  all three. A panel of groups reflows rather than scrolling sideways:
  `xtalapp.docks.columns.ReflowColumns` puts them in two columns once
  no form row would wrap, and in one below that (the Style panel).
- A long operation over a whole selection is applied **in one batch**,
  not atom-by-atom with a redraw between — that is what made Select
  All → Set Bond Type stall on MFU-4l.

## Working in `mainwindow.py`

It is ~1100 lines, and ~900 more are in three mixins `MainWindow`
inherits, split out by a pure move in 2026-09: `xtalapp/shell_state.py`
(`ShellRefresh` -- the refresh paths and every enabling decision),
`xtalapp/symmetry_actions.py` (the Symmetry and Cell commands) and
`xtalapp/edit_actions.py` (editing, selection, bonds, measurements).
A mixin's methods read the window through ``self`` like any other; put
a new command beside its siblings, wherever they are, and outline with
`code-map` rather than reading a file whole. A test that patches a
module-level name (``rdkit_installed``, a dialog class) patches it in
the module whose method looks it up. Prefer a targeted `Edit` over
rewriting the file.

Refreshing is deliberately split three ways and the distinction
matters for responsiveness: `_update_ui` rebinds panels when the
current document changes; `_on_structure_changed` refreshes what they
show; `_on_view_changed` touches only the shell's own widgets.
Rebuilding a site table because a spinbox moved is how a large
structure loses interactivity.
