---
paths:
  - "xtal/workspace.py"
  - "xtal/io/{atomic,project}.py"
  - "xtalapp/{workspace_shell,documents,document,autosave,main,samples}.py"
  - "xtalapp/dialogs/workspace_chooser.py"
---

# Workspaces, documents and saving

## Invariants

- **The workspace is asked for before anything opens, and everything
  lives in it.** `WorkspaceChooser` runs in `xtalapp/main.py` *before*
  `MainWindow` is built — recent workspaces listed, the last one
  selected, so Return is the answer for somebody with one. It is not
  in the constructor and must not move there: every widget test builds
  a window directly, and `conftest.py` patches `QDialog.exec` to
  raise. `MainWindow(workspace=...)` is how the answer gets in; with
  no answer, `restore_workspace` reopens the last one or makes the
  default, exactly as before. A file launched from Finder that is
  *already inside* a workspace skips the question (`Workspace.find`).
  Open Sample on the chooser answers through `ask` too -- it returns
  `(workspace, sample)` and `main.open_window` opens the sample once
  the window exists, never the constructor.
- **Every document has an entry, whichever of the four doors it came
  through.** A file opened from outside is copied in and **the tab
  follows the copy** (`place_in_workspace` → `Document.adopt`); where
  it came from stays in `structure.meta["source"]`, which is what
  still names the tab when that file is opened again
  (`DocumentSet._paths_naming`). File ▸ New makes `untitled` /
  `untitled-2` immediately, because a structure with nowhere to be is
  one whose first run has nowhere to land. Open Sample copies the
  bundled CIF in and opens the copy — that is what stopped Ctrl+S
  aiming inside a signed app bundle. A build is filed by
  `Workspace.adopt_build`: one entry, **one** CIF written from the
  structure, the run's poorer copy dropped, the run moved underneath.
  It is the core's and not the window's, so `xtal run mof.build
  --workspace` files a build exactly as the window does.
- **Opening what is already open raises its tab and offers a fresh
  copy; two tabs are never over one file.** The notice's *Open a Fresh
  Copy* (`DocumentSet._already_open` → `open_fresh_copy`) files the
  clicked structure file again as a new entry named after its folder
  (`MOF-5-2/MOF-5-2.cif`), so its tab, project and autosave are
  distinct; a clicked project is copied from its entry's CIF, which
  Save never writes. Open Sample reopens an entry's **project** when
  one sits beside the CIF: reopening the CIF there made the next
  Ctrl+S write the pristine sample over the saved work.
- **`add_structure` de-duplicates by content, never by name.** Two
  people's `MFU4l.cif` are two structures and get `MFU4l` and
  `MFU4l-2`. Deciding by name alone silently copied the second over
  the first. `filecmp.cmp(..., shallow=False)`; these are kilobytes.
  `fresh=True` is the one opt-out, and an ordinary add never files a
  second structure into a folder that already holds one.
- **Changing workspace closes every tab**, after the whole-window
  unsaved question asked *once* (`switch_workspace` →
  `may_discard_unsaved(question)` → `close_all_documents(force=True)`).
  A tab is a structure *of* the workspace it was opened in — its runs
  are filed there — so one carried across a switch files its next run
  into the folder the user walked away from, which was the behaviour
  and was a bug. The new workspace is opened **first**: a folder that
  turns out not to be one must not already have cost somebody the tabs
  they had. `set_workspace` is the swap alone, for construction.
- **A workspace remembers its own tabs.** `workspace.json` carries a
  `session` key of paths relative to the root — relative for the same
  reason `Workspace.find` walks upwards. It is advisory: a file that
  has gone is skipped in silence. Written whenever the tabs change,
  not at quit alone, and `WorkspaceShell._holding` is what stops a
  restore, or the closing half of a switch, recording itself. This
  replaced `startup_action` / `startup_sample`, which were a second
  and conflicting answer to "what is open when I start".
- **Save File converts, and never asks where.** `Ctrl+S` writes the
  session over the file the tab is. A document opened as a CIF becomes
  the `.xtalproj` of the same name beside it on its first save and the
  CIF is left exactly where it is — a conversion, because a CIF cannot
  hold a measurement, a plane, or the view it was being looked at in.
  Named after the *file* and not the entry (`_save_target`): two
  structures called MFU4l give entries `MFU4l` and `MFU4l-2` and both
  hold an `MFU4l.cif`, so asking the entry would send the second save
  somewhere the first did not. Overwriting is silent by default;
  `settings.confirm_overwrite` adds a confirmation, and only ever for
  a file that already exists. Only a document with no file at all
  still falls through to Save As, which outside the degraded path no
  longer happens.
- **A save never destroys the last good file.** Every writer goes
  through `xtal/io/atomic.py`: the bytes go to `<name>.partial<ext>`
  in the same folder, are flushed, and only then `os.replace` the
  target, so a raise, a kill or a full disk leaves the previous file
  whole. It is what makes *Save File converts, and never asks where*
  and silent overwriting safe; a new writer that opens its target
  for writing directly undoes it.  The one exception is a running
  trajectory (`io/trajectory.py`), appended frame by frame so a
  stopped run keeps what it reached.
- **An autosave is a side file, never the document.** Every two
  minutes (`settings.autosave_interval`, 0 is off) each tab edited
  since the last tick is written with `Document.write_project` to
  `<workspace>/.autosave/`, mirroring its place in the workspace
  (`Workspace.autosave_path`) -- never where Save writes, so *Save
  File converts* and silent overwriting keep meaning what they say. It
  is deleted when the document is clean again (saved, or undone to the
  file) and when unsaved work is deliberately discarded (a tab closed
  or a quit answered yes), so what is left is exactly the work nobody
  chose to lose. It is **offered back, never applied**: opening a file
  with a newer autosave puts a `NoticeBar` up, and Restore is
  `Document.recover` -- one undo step, the project's own bonds,
  nothing perceived. `xtalapp/autosave.py`.
- **Quitting asks before it stops anything.** `closeEvent` and
  `confirm_quit` ask *a calculation is running -- stop it?* first and
  the unsaved question second, and stop the run only once both are
  yes; a No to either leaves the window, the edits and the run as they
  were. It used to stop the run and then ask, so a No lost an
  overnight scan anyway.
- **The degraded window survives.** Every `workspace is None` branch
  downstream is still reachable and still means what it said: it is
  the folder-could-not-be-made path, not the default. The chooser
  reports such a failure inline and goes on asking, because there is
  no window behind it to report into.
