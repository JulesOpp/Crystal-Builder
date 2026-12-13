---
paths:
  - "tests/**"
  - "pyproject.toml"
  - ".github/workflows/**"
---

# Testing

## Running the suite

**A plain `pytest` starts as many workers as the machine holds.**
`pyproject.toml` asks for `-n auto --dist worksteal`, and what `auto`
means is `conftest.py`'s (`pytest_xdist_auto_num_workers`): the smaller
of what the RAM holds -- 1.5 GB a worker beyond 4 GB left for
everything else -- and one fewer than the fast cores. That is 2 on an
8 GB M2 and 7 on 16 GB with eight performance cores; `XTAL_TEST_WORKERS`
overrides it, and an explicit `-n` never reaches it. xdist's own `auto`
was one per core, and on the 8 GB machine eight workers of up to a
gigabyte each swapped until the run stalled, every small file read
queued behind the swap. Work stealing because `load` hands tests out
in chunks, and one worker sat idle for ten minutes while the other
finished alone. `-n0` for a targeted file, where starting workers costs
more than it saves. CI (`CI` set) keeps one worker a core, as it had:
a runner has nobody to leave a core for.
Prefer a **targeted file** while iterating and the full suite once
before committing; the whole suite is 3000+ tests and running it after
every edit is the single most expensive habit in this repo.

**`-m "not gui"` is the headless half**: `conftest.py` marks every
module that imports `xtalapp` or `PySide6`, which is 1500 of the 3360
tests and every window the suite builds. Building windows is a quarter
of the suite's time -- about 80 ms each, a thousand of them -- so a
change under `xtal/` is checked in half the time the whole suite
takes. Memory is not what that saves: a window is 25 MB, freed at the
end of its test, and a worker's 200-600 MB is the transients of the
tests it runs rather than windows piling up.

**No single test should take anything like a minute**, whatever the
suite as a whole costs. `--durations` is how to check that rather than
assume it. Two tests have been fixed rather than tolerated — the RCSR
expansion (45 s → 9 s, `_Sites` in `analysis/rcsr.py`) and the MFU-4l
cell relaxation (16 s → 6 s, `_scatter` in `ff/uff/terms.py`) — and
both fixes made the application faster by the same factor, which is
the only kind of test-speed fix worth making. A third is the net
reader: `read_cgd`'s overlap check was ase's neighbour list, 3.9 s of
the 4.0 s `naz-x` took, and is now a KD-tree (see
`xtal/mof/pormake/PROVENANCE.md`), which took `test_mof_vendored.py`
from 42 s to 11 s and every MOF build with it. The slowest tests left
are about eleven seconds: the RCSR coordination sweep and descending
MFU-4l through all 237 of its subgroups.

The suite's time is the price of running serially, not of any one
test; getting it back means fixing the deadlock, not trimming tests.
It crept from about three minutes to eight or nine, and is 235-330 s
after the fixes below -- the spread is the machine's memory pressure,
not the code.

**One BLAS thread per test process** (`OPENBLAS_NUM_THREADS=1`, set
in `conftest.py` before numpy loads). OpenBLAS otherwise starts eight
spinning threads in each xdist worker, and two powder fits at once
then ran 7x slower: the workbench's auto tests timed out at 120 s,
one at random per full run. The fits gain nothing from the threads
even alone.

**Upstream PORMAKE and MACE never load into the test process.** The
comparison against the real PORMAKE reads a recording,
`tests/data/pormake_upstream.json`, written by the script beside it;
one slow test re-derives a sample in a subprocess. The two MACE tests
that need mace run it in a fresh interpreter. Keep it that way: see
"Aborted runs" below for what loading them mid-run costs.

## Testing the GUI

Just run `pytest` — locally, on macOS, the widget tests work against
the normal display and that is the fastest path.

**Do not add `QT_QPA_PLATFORM=offscreen` locally.** It does not
suppress dialogs, it only stops them being drawn, so a test that opens
a modal hangs with nothing on screen to say why. Offscreen is for CI
(Linux, no display), where the workflow already sets it.

Two autouse guards in `tests/conftest.py` keep the suite from ever
waiting on a person, and both must stay:

- `XTAL_NO_CONFIRM_CLOSE=1` is set for the whole session, so tearing
  down a window with unsaved edits does not raise the quit prompt.
- `QDialog.exec` and the `QMessageBox` static helpers are patched to
  **raise**. Reaching one is a bug in the test: patch the dialog, or
  the classmethod above it (e.g. `ModuleDialog.ask`), as
  `tests/test_run_progress_ui.py` does for Zeo++ runs.

A context menu waits the same way, and **`QMenu.exec` cannot be
patched** -- PySide resolves it in C++ and an override on the class is
ignored, unlike `QDialog.exec`. So every context menu is raised
through `xtalapp.menus.popup`, and that is what the guard replaces; a
test that means to open one patches it itself. The gap cost three CI
jobs 30 minutes each, cancelled at 98 % with nothing in the log saying
which test it was, which is also why CI now caps at 15 minutes and
dumps stacks at `faulthandler_timeout=180`.

**No window the suite shows is ever drawn.** `qapp_cls` in
`conftest.py` installs an event filter that marks every window
`WA_DontShowOnScreen` and `WA_ShowWithoutActivating` on its Show
event, which Qt sends before it makes the native window -- so it
holds whoever calls `show()`, a test or the application. `isVisible()`
is still true and layouts still run, but `isExposed()` never is: `with
qtbot.waitExposed(...)` would time out (the bare `qtbot.waitExposed(w)`
calls in the suite are no-ops, as they always were). Before it, 42
tests drew docks, dialogs and windows over the developer's work.
It costs about 25 ms a GUI test; `XTAL_SHOW_TEST_WINDOWS=1` turns it
off to watch a test.
Separately, **a window is brought forward through
`xtalapp.windows.present`** and nowhere else (`test_windows.py` sweeps
the source for `activateWindow(`), and the guard replaces it with a
plain show, so nothing is activated either: the refinement
workbench's tests took focus 63 times a run. A window that comes up
on its own, like a run's progress, is `present(..., activate=False)`.

A test that is *about* a prompt opts out with
`monkeypatch.delenv("XTAL_NO_CONFIRM_CLOSE")` and patches
`QMessageBox.question` itself — see
`test_closing_a_modified_document_asks_first`.

**The startup chooser is the one dialog the suite never meets**, and
that is why it is called from `xtalapp/main.py` rather than from
`MainWindow.__init__`. `tests/test_workspace_chooser.py` builds the
widget and calls its methods; it never calls `exec`. Moving the
chooser into the constructor would fail every widget test at once.

**Settings go to a scratch directory, never to the real ones.**
`tests/conftest.py` points the INI backend at a temp directory of the
process's own, at import, before any `AppSettings` exists. On macOS
`QSettings` *is* CFPreferences, so without this every window fixture --
each naming its domain after `tmp_path` -- leaves a permanent plist in
the developer's own ~/Library/Preferences. The suite had left 278 of
them behind before anybody noticed. Do not give a window test a real
preferences domain.

**A test's windows are deleted when it ends** (`pytest_runtest_teardown`
in `conftest.py`). pytest-qt closes each registered widget and calls
`deleteLater`, but `processEvents` does not deliver a deferred delete
outside a running event loop, so no window was ever freed: 74 live
`MainWindow`s, 68 000 widgets, 86 threads and 1.2 GB a third of the way
through. Do not remove it.

**Aborted runs** (`Fatal Python error: Aborted` or `Segmentation
fault` with a stack ending in `dlopen`, and no pytest failure line)
are macOS 13.2's dynamic loader failing under memory pressure — the
crash report's `ktriageinfo` says "pmap_enter retried due to resource
shortage". They happened when a heavy stack (mace's 227 libraries,
upstream PORMAKE's pymatgen and jax) was loaded half way through a
process already holding ~750, on a machine with 10 GB of its 11 GB
swap in use. Reports are in `~/Library/Logs/DiagnosticReports`. The
cure is to load less in the test process, not to retry: run a test that
needs a large optional stack in a subprocess, as `test_mace.py` does.
Check `sysctl vm.swapusage` before trusting a run's timing.

**A full run used to wedge roughly one time in four, and it was a
real application bug rather than a test one. Fixed 2026-09-21.**
`xtalapp/workers.py` wired `finished` to `deleteLater` on both the
worker and its thread, which put the destruction of two Python
wrappers at two moments nobody chose. A Python wrapper cannot be
destroyed without the GIL, and `~QObject` severing its connections
holds Qt's connection lock while calling back into Python for
`disconnectNotify` -- Qt documents that hazard on `disconnectNotify`
itself. A thread holding the GIL and asking Qt to connect anything
then waits on that lock forever, which is why every dump landed in
`MainWindow.__init__` at a different line, and the same race could
hang the shipped application when a module run finished.

Nothing is deleted by Qt now: both objects are owned from Python, on
the GUI thread, by a `_Run` held in a module-level set, and dropped
one clean event-loop turn after the thread has stopped. The set is
module level and **not** an attribute of the caller on purpose --
holding them in `module_runner.module_worker` or `FFPanel.worker` is
what `test_modules_ui` waits on going `None`, and is why the earlier
attempt at this broke it. `MainWindow.closeEvent` stops the Force
Field worker as well as the module one and then waits; a docked
widget gets no close event when its window closes, which is why
`FFPanel.closeEvent` was never covered.

Measured across five configurations, 150 jobs a run, three runs each:
the old arrangement aborted every run of three of them (the two with
an unparented thread, and a second run overlapping the first);
this one was clean in all fifteen.
`review/probes/` in the `features/deep-review` branch has the harness
(`stress_workers.py`, `matrix.sh`) if it is ever worth re-checking.

**If you run `-n auto` and it hangs**, kill the orphaned xdist
workers before believing anything you measure next. They survive
`pkill -f pytest`, they wedge every later run, and a loop that
`kill -9`s the controller on a timeout manufactures a fresh one every
time -- which is how a hang rate of "one in six" grew to "one in two"
over an afternoon of measuring it:

```bash
pkill -f pytest; pkill -9 -f "stdin.readline"
```

To find a hang rather than guess at it, ask Python where it stopped:

```bash
python -m pytest -q -o faulthandler_timeout=40
```

Every thread's stack is dumped for any test that overruns, which is
what named the one above.

`MainWindow` takes a `viewport_factory`, so widget tests inject a stub
`QWidget` in place of the VTK viewport and never open a real GL
context. Copy the `window` fixture from `tests/test_open_once.py`.

`tests/conftest.py` provides four real structures as fixtures —
`rutile`, `quartz`, `halite`, `dry_ice` — chosen so that tetragonal,
non-orthogonal, centred, and molecular cases are all covered. Use them
instead of inventing a structure. Bigger real files are in
`resources/test/` and `resources/samples/` (`MFU4l.cif` is the usual
stress case).

## Environment variables

| Variable | Effect |
|---|---|
| `QT_QPA_PLATFORM=offscreen` | Run Qt with no display. CI only — see above. |
| `QT_API=pyside6` | Must be set before VTK imports its Qt bridge |
| `XTAL_NO_CONFIRM_CLOSE=1` | Close windows without the unsaved-changes prompt. **Set this whenever launching the app for a screenshot or a smoke run** — otherwise a modal nobody answers hangs the run. The test suite sets it for itself. |
| `XTAL_SHOW_TEST_WINDOWS=1` | Let the suite draw its windows on screen, to watch a test while debugging it. Off, every window a test shows is kept off the screen (see Testing the GUI). |
| `XTAL_STUB_MODULE=1` | Register a fake calculation module, for module-machinery tests |
| `XTAL_WORKSPACE_ROOT` | Where the default workspace is made — the row the chooser offers on a first run, and what `restore_workspace` makes when a window is built without one. A test that let this answer with the real `~/Crystal Builder` would fill the developer's home folder, so `conftest.py` points it at a temp directory per test. |
| `XTAL_APP_DATA` | Where the window writes, and `xtal mcp` reads, the AI assistant's discovery file `mcp.json` (port, token, pid) -- the application-data folder otherwise. `conftest.py` points it at a temp directory, so a test's `xtal mcp` never proxies to the developer's own window. |
| `DFTB_PREFIX` | Where the DFTB+ Slater-Koster parameters live |
