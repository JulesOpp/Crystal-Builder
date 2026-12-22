# TODO

Everything still owed, in one place: the work that is scheduled, in
the order it is to be done, and then everything that came up while
using the application and has not been scheduled.
[docs/PLAN.md](PLAN.md) holds the architecture and the phases that
built it.  An entry is **deleted when it ships, not ticked**; a
scheduled phase that ships is deleted with it.  What shipped is in
`git log -- docs/TODO.md docs/ROADMAP.md` (the roadmap was folded in
here on 2026-09-28).

Sizes are orders of magnitude, not estimates: **S** is a day or less,
**M** a few days, **L** a week or more.  Every phase ends with
something runnable and a green suite, the rule
[docs/PLAN.md](PLAN.md) § 16 works to.

---

# Scheduled

## Owed since 1.0, still open after 1.1

- **CI on Ubuntu 26.04.** `ubuntu-latest` became 26.04 on 2026-10-19,
  and the test matrix and the manual job were pinned to `ubuntu-24.04`
  that day: under 26.04's Mesa three of `test_vtk_render.py`'s pixel
  checks saw nothing drawn (oxygen red, an occupancy pie, ring faces)
  and the run passed the 12-minute cap, and the manual's cached TeX
  packages, a 24.04 install, left no `mktexlsr`. Moving means looking
  at those three tests on 26.04's software GL and rebuilding the TeX
  cache (bump its `version`); 24.04 runners are supported into 2028.

Raised by the 2026-10-03 review of `main`, left out of 1.0 and
not in 1.1:

- **Signing**: a Developer ID for macOS (notarised) and a code-signing
  certificate for Windows.  `docs/PACKAGING.md` has the plan.
- **A CIF's own operations**: when the operations loop matches no
  tabulated setting, build the group from the operations instead of
  warning that they were not used (Phase 4 says so today).
- **Autosave and whole-structure operations on a worker**: both run on
  the GUI thread, so the window pauses on a large cell.  The size
  limits keep it short; they do not remove it.
- **Bonds as lines above about 50 k drawn atoms**: tubes cost about
  5.8 KB an atom of CPU memory in the scene.
- **A windowed trajectory reader**: a long extended-XYZ is read whole.
- **Diff-based undo**: a whole-structure step still holds a copy of
  the crystal; Phase 5 releases its caches and trims by atoms, but a
  diff is what would make deep history cheap.

## After v1.0: what the 2026-10-04 review found

The review of UI, functionality, performance and the manual on
`features/v1-review` fixed what it found that was small (the ring
search's budget, the menus, the Style and Force Field panels, the
Move panel, the Sites/Inspector/drag speed-ups, CIF partial charges,
LAMMPS import, PDB export, the missing manual pages, the figures,
the tutorials).  What it raised and left, roughly by value to a
porous-materials user:

- **RASPA input** (M): `simulation.input`, the pseudo-atoms and the
  mixing rules from UFF, the cell count from the cutoff -- a module
  that writes and never runs, as `orca.input` does.  The CIF already
  carries EQeq charges in `_atom_site_charge`.
- **A defect builder** (M): remove whole linkers or clusters and cap
  what is left with OH/H2O by the `prepare` rules -- UiO-66's missing
  linkers are the case everybody asks for.
- **Fetch a structure** (M): COD and CoRE MOF by id or formula, into
  the workspace through `place_in_workspace`.
- **CP2K, Quantum ESPRESSO and VASP inputs** (M each): the ORCA
  writer is the pattern.
- **Open metal sites** (S-M): a Colour by entry and a selection from
  the coordination the graph already gives.
- **MD on the ASE engines** (L): NVT/NPT with MACE, ORB and
  MatterSim.  (Their modes and phonons are Force Field ▸ Frequencies
  and thermochemistry, through phonopy.)
- **A movie of a trajectory** (S-M): the player exists; frames to
  MP4/GIF.
- **Batch mode for the CLI** (S-M): `convert`, `inspect` and `run`
  over a folder, one JSON line a structure.
- **Help on the refinement workbench** (S): the seven dialogs have a
  Help button opening their page; the workbench, a window, does not.
- **Tips and help strings** (S): 33 commands with no `tip=` and 30
  settings with no `Param.help` -- `reference.py` lists them; the
  wording is the owner's.
- **The polymer and carbon dialogs' heights** (S): at a screen-capped
  height the polymer builder's groups crowd its readout, and the
  carbon builder's groups leave rows of empty space.
- **voids.classify still holds all 13 directions' links** (S): int32
  took MFU-4l at 0.25 A from 1090 to 708 MB; streaming the directions
  is the rest.
- **A drawn benzene linker is left 16 degrees twisted on pcu** (S-M,
  undiagnosed): `*c1ccc(*)cc1` written by the block writer and built
  on pcu/N16 at 2x2x2 reports *Joint twist left* 16.000 where the
  shipped E14 gives 0.000 (tutorial `draw-and-build.md` states both
  numbers).  Whether the drawn block presents no face, or one the
  rule cannot reach, is the first question.
- **Citations the new pages lack**: ZTC and schwarzite literature and
  the remesh's are not in `references.bib`; the carbon, polymer and
  refinement pages' science wants the owner's reading.

## The Pawley step after the PawleyLab comparison

On 2026-11-10 the workbench's Pawley step and PawleyLab 0.2.0 were
given the same Si and ZSM-5 tasks and screenshotted at every step
(`JulesWork/pawleylab/gui-compare/REPORT.md`, private).  The engine
side was fixed the same day on `features/pawley-guards`: a bounded
cell, runaway cells refused, Le Bail first and the stalled warning.
PawleyLab is **not** to be included; these are its GUI ideas, built
our way.  What we already do better and keep: cell boxes driven by
the space group, esds written `20.087(4)`, start and refined values
side by side, input errors in the status line with no modal, and run
folders filed automatically.

What the screenshots showed, and what was measured:

| Seen | Why it matters |
|---|---|
| A typed cell is first drawn *after* the fit | Pawley alone finds a cell only from ~0.1 % off; nothing shows the start is wrong before minutes are spent |
| During a run the plot keeps the previous step's curve | On ZSM-5 a −10 000-count residual from Peaks looked like the Pawley fit failing, for 13 minutes |
| Only a clock while running | rietx's events give `stage_start` (`index`, `n_stages`, `stage`) and `stage_end` (`rwp`, `status`); measured on rutile, 6 stages and 44 `eval`s; an `eval` has a χ² `cost`, never an Rwp |
| 163 "overlap too strongly to split" notes and the Le Bail pre-pass Rwp reach `run.log` only | The Result box looks clean when it is not |
| No export button, and nothing says where `pxrd-pawley-003/` is | PawleyLab's one-button export is the one thing every user of it finds |
| The Pawley step's Parameters hint is clipped above Fit Pawley | Every screenshot, 05 to 08 |
| Index on ZSM-5 ran 21 min with the budget off, and **Stop took ~6 min** | The budget is off by design (`_add_budget_switch`: Stop is the other way to end a search); Stop that slow is the fault |

Decisions:

1. **The preview is view state.**  Ticks and a table drawn from the
   typed cell; nothing goes on the undo stack or into the Document.
2. **Headless where it can be.**  The lines of a cell and the offset of
   the found peaks from them are `xtal/powder/` functions with their
   own tests; the workbench only draws them.
3. **The Index budget stays off by default.**  The comparison asked to
   turn it on; the slow Stop is what made that look necessary, and it
   is fixed instead (Phase 1).  Revisit if Stop cannot be made prompt.
4. **Export copies; it does not write a second kind of file.**  The run
   folder's `fit.xy` and `reflections.csv` are already the answer; the
   button copies them and adds a PNG of the plot, through
   `xtal/io/atomic.py`.

| Phase | Deliverable | Size |
|---|---|---|
| 1 | What is wrong on screen: stale curve, clipped hint, the run's notes, Index Stop | S |
| 2 | The typed cell drawn before fitting, and how far the peaks are from it | M |
| 3 | Stage and Rwp while a fit runs | S |
| 4 | Show the run folder, and Export… | S |
| 5 | A click names the nearest reflection; Use refined as start | S |

### Index Stop is rietx's, and is owed upstream

Measured 2026-11-11 on the ZSM-5 XRDML (115 peaks, budget off, a
scratch script): Stop at 90 s, in the trigonal search, ended the run
in 5.5 s; Stop at 900 s, in triclinic trial and error, took **99 s**.
Our token is set the instant Stop is pressed (`bridge.cancel_token`);
the 99 s are three rietx loops that do not read it --
`trial_error._search_system` checks it once per base set and then
scores every assignment of that set (~35 s, in `engines.assign_lines`),
`engines.dedup_candidates` (~35 s, `reduce.equal_reduced`), and the
consensus FOM panel (~20 s, `fom.lattice_reflections`).  The
comparison's six minutes were not reproduced; the same loops over a
longer candidate list would explain them, unmeasured.  Nothing to fix
here; to raise with rietx, with these numbers,
and Decision 3 (the budget off by default) to revisit if it stays.
`test_a_stopped_index_search_stops_within_seconds` waits on that.

Phases 1-5 shipped 2026-11-11 and were checked on ZSM-5 in the window
(a copy of the comparison's driver with Index skipped): the start's
comb and the offset hint before Fit, the Le Bail curve at 3 s, the
stage beside the clock.  The hint warned (worst 0.24°, past the 0.13°
median width) on the very start Le Bail first then fitted, so the worst
peak may be too harsh a test on a pattern with impurity or noise peaks
in use -- a median, or the worst of the strong lines, to try.  The
manual's Pawley entry is written; its figure
(`refinement-workbench.png`) is not of the Pawley step and was not
refreshed.

## The interface stretch

Planned 2026-09-13: one phase per session, in
this order, because each one changes what the next one photographs,
names or links to.  Phases 1 and 2 change what is on screen and what it
is called; phase 3 anchors help to those names, and phase 4 writes and
photographs them.  The full plan, with its measurements, is
`~/.claude/plans/interface-stretch.md`; the sections below are enough to
start a phase from its name.

| Phase | Delivers | Main files | Size |
|---|---|---|---|
| **Phase 2 — Text pass** | Every visible string in the user's own words, missing tips and help first | `.claude/skills/ui-text/uitext.py`, then the app a window at a time | M |
| **Phase 3 — Help is the manual** | A "?" on every panel and dialog opening the manual at its anchor; the manual's skeleton and generated reference | `xtalapp/help_links.py`, `.claude/skills/manual-writing/reference.py`, `packaging/bundle.py` | M |
| **Phase 4 — User manual** | The manual, one chapter (or page group) per session, M0-M11 | `docs/manual/` | L |

Phase 1 (Styles, Preferences and the chooser) shipped on 2026-09-14;
`git log -- docs/ROADMAP.md` has what it delivered.  **Before each
phase**: commit or stash what the last session left uncommitted, so
each phase's diff is only its own.

Every phase runs targeted test files while iterating and the full suite
once, in the background, with `sysctl vm.swapusage` looked at first.

### Phase 2 — Text pass

The user rewrites the text; this phase is the plumbing either side.
**No string is reworded by us.**  Phase 1 has landed, so its new
strings -- the Style groups, the Engines page, the chooser -- are in
the sheet.

The missing tips and help got rows at the top of the sheet
(2026-09-14, c90c6ea), and the sheet, `build/ui-text-2026-09.csv`,
went to the user the same day with the batch order: missing tips and
help; menus and toolbar; Preferences; Style; chooser; each dock;
dialogs; module and engine settings; status and error sentences.
**Waiting on the user's first batch.**  Then:

1. **Apply each batch as it comes back**: `--dry-run`, apply, fix the
   tests that quote old wording in the same commit, grab the windows
   touched and report anything clipped or newly scrolling, commit as
   *Reword the <window>*, re-extract.
2. **Close**: `reference.py` reports 0 commands and 0 settings
   missing; `docs/MENUS.md`
   updated; full suite once.

Registry keys and `Param` names never change: phase 3's anchors are
built from them.

---

### Phase 3 — Help is the manual

The help a "?" opens is the manual's own content, never a second copy.
Decided with the user: the **Sphinx HTML is built into the bundle and
opened in the system browser** at the anchor; a panel's "?" is a
**small flat button at the top right of its contents**, plus F1;
dialogs get `QDialogButtonBox.Help`.

1. **Skeleton.**  Ask before `pip install sphinxcontrib-bibtex furo`
   (Sphinx 8.2.3 and MyST 5.1.0 are present).  `docs/manual/conf.py`,
   `index.md`, stubs for the agreed outline, empty `references.bib`,
   the generated `reference/`; `sphinx-build -W` clean.
2. **One list of topics.**  `xtalapp/help_links.py` `TOPICS` maps
   every dock (`panel-<attr>`), every dialog with a Help button
   (`dlg-<key>`, including Preferences pages) and every module action
   (`mod-...`) to its anchor.  `reference.py` reads it and writes
   `reference/dialogs.md`, so an anchor the app opens is one the
   generator wrote.
3. **Opening it.**  `open_help(parent, anchor)` finds the built manual
   (`_internal/docs/manual/html` in a bundle, `build/manual/html` in a
   checkout), maps the anchor to its page through
   `reference/inventory.json`, and opens `file://...#anchor`.  With no
   built manual it opens `HelpWindow` and scrolls to the same anchor,
   which its generated pages now carry, plus a Panels tab.
4. **Buttons.**  `docks.help_corner(dock, anchor)` is an overlay that
   adds nothing to any minimum; dialogs connect `helpRequested`; a
   registry action `help_on_panel` on F1.  `bundle.py` requires the
   built manual and ships it.
- Tests (`tests/test_help_links.py`): `test_every_dock_has_a_help_topic`,
  `test_every_help_topic_is_an_anchor_the_reference_wrote`,
  `test_help_opens_the_built_manual_at_the_anchor`,
  `test_without_a_built_manual_help_scrolls_the_generated_window_there`,
  `test_the_help_corner_adds_nothing_to_a_panel_s_minimum`,
  `test_f1_opens_help_for_the_panel_with_focus`,
  `test_a_dialog_s_help_button_opens_its_own_topic`;
  `test_the_generated_help_carries_the_manual_s_anchors`
  (`test_help_ui.py`); `test_a_bundle_carries_the_built_manual`
  (`test_packaging.py`).
- Docs: CLAUDE.md gains the invariant *help is the manual*
  (`TOPICS` is the one list, anchors are registry keys); the
  manual-writing, add-action and add-module skills say a new panel or
  dialog needs a topic; `PACKAGING.md` says the manual is built first.

---

### Phase 4 — User manual

Written with the `manual-writing` skill, which holds the outline, the
layout, the screenshot script and the style.  One session each; a
top-level chapter too large for one session is split by page.
Installed first: phase 3's toolchain.  TeX is at `/Library/TeX/texbin`
(check `latexmk` in M0).  `ase`, `rdkit`, `rdeditor`, `mace` and
`matplotlib` import; DFTB+ 24.1 and tblite are on PATH; **xTB is not**,
so ask in M6 whether GFN-FF gets figures.

| Session | Delivers |
|---|---|
| M0 | `tutorial_check.py` proving the MIL-88b build (acs, N134, drawn `*c1ccc(*)cc1`; UFF4MOF, relax cell, Smart; P6₃/mmc; acs, then ssa) and the `shots.py` skeleton.  No prose; a wrong answer stops the session. |
| M1 | Quickstart ▸ Your first crystal build |
| M2 | Quickstart ▸ About, Installation, The GUI |
| M3 | Essentials ▸ File, Edit, Select |
| M4 | Essentials ▸ Structure, Symmetry, Cell |
| M5 | Essentials ▸ Measure, View, Window, mouse modes, shortcuts |
| M6 | Modules ▸ Force field (UFF/UFF4MOF, xTB, MACE) |
| M7 | Modules ▸ Zeo++, PXRD |
| M8 | Modules ▸ MOF builder, Molecule builder, Net builder |
| M9 | Modules ▸ Energy scan (landscapes, held coordinates, reading a heat map), Blender export; Quickstart ▸ Recommendations, Troubleshooting |
| M10 | Front matter, Glossary, Bibliography, Index, PDF |
| M11 | Modules ▸ DFTB+ -- only after the postponed DFTB+ phase (*What is deliberately not scheduled*, at the end) |

Each session regenerates the reference, builds with `-W` clean, and
reports its word count and open `TODO-cite`s.

---

## An AI assistant drives the builder: what is still owed

Built 2026-09-26 on `claude/gallant-hawking-ml241m`, prompted by the
rietx skill: a protocol shipped in the wheel, over one typed API whose
answers carry coded diagnostics.  CLAUDE.md's invariant *An agent edits
through the same commands as a person* is the design.

It shipped: `xtal/agent/` (`Session`, `inspect`, `render`,
`capabilities`), the skill in the wheel, the `xtal` commands and
their `--json`, and on 2026-10-01 the live link to the window
(`feature/ai-assistant-revamp`).  **Still owed**:

- **A manual chapter**, *Working with an AI assistant*, once
  `docs/manual/` exists (interface stretch, phase 4).
- **MCP parity, the rest** (served context and the parity eval
  shipped, and so has E, the guardrails: `docs/AI_ASSISTANT.md`'s
  "Served context and the parity eval" and "Guardrails: the
  assistant's changes, attributed and revertible"). In this order:
  - **C: jobs.** A long run returns a handle (status, progress, cancel,
    result), so no answer is lost to one failed health probe, and a
    cost estimate up front (moved from E): nothing estimates a
    calculation's time today.
    - `WindowSession._gate` should refuse with `WINDOW_BUSY` when
      `document.held` is set without a counted calculation: today
      the verb gets past the gate and `Document.run` raises
      `DocumentHeld`.
    - The *Agent changes* strip could read `window.agent_server` and
      treat `None` as not serving, instead of building the server
      object (`ensure_agent_server`) just to ask whether it runs.
  - **B: seeing.** Queries over atoms, bonds and geometry with filters;
    run folders, logs and result tables; comparing two structures.
    `compare-two` in the eval measures it.
  - **D: composition.** `plan` (a batch of verb calls with checkpoints),
    `scan`/`sweep`, then a sandboxed `run_script`, off unless switched on
    in Preferences. `strain-sweep` measures the turns it saves.
    Over MCP the baseline agent found `scan.run` refuse
    `engine: "uff"` (an empty list of allowed engines) and take an
    optimiser step at `max_steps: 0`: unverified, to look at here.
  - **Eval note.** The grader's `report_must_ask` wants a sentence
    ending in "?": both baseline runs of open-trimers asked as an
    instruction ("Tell me which you want") and failed it.

**Known limits** of the live link, left open by its reviews:

- A frozen build's `xtal capabilities` still says render is available,
  and `render` from it refuses (headless render from the frozen
  launcher was not in that branch).
- The heavy verbs that are not calculations -- `prepare`,
  `fill_pores`, `interpenetrate`, `add_hydrogens`, `substitute` -- run
  on the GUI thread, so on a big cell the window freezes while they
  do.  Only `energy`, `optimize` and `run` compute off it.
- `agent/serve` is one setting for every window, though only one
  window can serve (the discovery file holds one).
- One failed 2-second health probe of the window (every
  `proxy.WATCH` seconds) during a long calculation cancels that call
  through `xtal mcp`; the window keeps computing and the answer is
  lost.  The session is dropped with it, so the calls running beside
  it are answered "connection reset" within `proxy.WATCH` seconds
  too.  Two failures in a row would be safer.
- The agent's current document is shared by every client and
  outlives a disconnect; resetting it on server start would be
  cleaner.
- The window's `render` looks along +a (`look_along_axis`) and the
  headless one along -a, so the same `view="a"` gives mirror images.
- A quit during an agent calculation abandons it: the quit asks
  first, as for any running calculation, and the run then stops with
  the process, its folder unfinished.
- A `build` or `new` that was still running when the server stopped
  can open its tab under the next server.
- Headless `xtal mcp` lingers after its stdin closes until a running
  relaxation ends (the tool's worker thread is not a daemon).
- The second archive's size (the bundle with `xtal` and `mcp`) is
  unmeasured until CI builds it.
- The refinement workbench's running fit is not counted by
  `has_running_calculation()`, so an agent's verbs are not refused
  while it runs.
- `discovery.alive` sends the token to whatever holds the port: on a
  multi-user machine, a stale file whose pid was reused and whose
  port another user took could be handed it and pose as the window.
  Low risk; a challenge (an HMAC of a nonce) instead of the bearer
  probe would close it.
- A tool call that arrives while the window is closing comes back as
  a tool error, not as `WINDOW_BUSY`.
- `bonding.perceive(rules=...)` reads the stored graph, despite its
  docstring saying an explicit `rules` neither reads nor writes it.
  This predates the branch.
- `xtal mcp` answers the instructions, the guide resources and the
  prompts from its own install (the `guide` tool is forwarded). A
  pip-installed `xtal` proxying to a window of another version may
  serve text one version off the window's tools. In the bundle both
  are one build.

---

## The TODO of 2026-09-26 and 2026-09-28

Planned 2026-09-28 on `features/todo-0928`, after the substituted
linkers (A1-A4), which shipped first and are in `git log`.  The full plan, with its measurements, is
`~/.claude/plans/make-a-plan-to-structured-treasure.md`.  Six entries
that were unscheduled, moved here with Julius's answers; *No Close
All* was dropped, because `close_all_tabs` (Ctrl+Shift+W) has existed
since 2026-09-08.

| Phase | Delivers | Main files | Size |
|---|---|---|---|
| **C3 — Save as a building block goes to `blocks/`** | The folder Draw writes to, and no write-back to `mof_bb_dir` | `xtalapp/dialogs/save_block.py`, `xtalapp/edit_actions.py` | S |
| **B4 — Zeo++ from GitHub** | Measured against the reference, then found beside 0.3 or replacing it | `xtal/modules/zeopp.py` | S-M |

### C3 — One folder for blocks

Cutting a node out of a crystal -- the manual's recipe, which since C1
and C2 (2026-09-28) centres a cluster a face cuts through with *Cell ▸
Move origin…* -- ends by saving it as a building block.

*Draw…* in the MOF builder writes to `<workspace>/blocks/`; *Save as a
building block…* defaulted to `settings.mof_bb_dir` and would not save
until a folder was typed.  Decided: it defaults to `blocks/` and no
longer writes `mof_bb_dir` back.

### B4 — Zeo++ from its GitHub source

The Porosity module looks for one program, `network` (`XTAL_ZEOPP`,
Preferences, PATH, then `resources/zeo++-0.3/network`).  Zeo++ 0.3 is
built by hand, and has faults this application works around:
`-gridGAI` aborts on MFU-4l, and `-gridG` writes nothing.

The candidates:
- [lsmo-epfl/zeopp-lsmo](https://github.com/lsmo-epfl/zeopp-lsmo),
  the maintained fork, on conda-forge as `zeopp-lsmo` and still a
  `network` binary.
- [nomad-coe/pyzeo](https://github.com/nomad-coe/pyzeo), bindings with
  wheels.

Measure each in a scratch environment against
`tests/data/zeopp_reference.json` and the two faults, and check that
`porosity.ZEO_RADII` matches what it compiles in.  Then either have
`binary()` find either one, saying which in the greyed entry and
Preferences ▸ Engines, or replace 0.3.  Bindings only if the numbers
favour them clearly.

## PORMAKE2, vendored as code

Planned 2026-12-11 on `features/pormake2`. The full plan, with its
measurements, is `docs/plans/pormake2-vendored.md`, and it replaces
PR #96's `pormake2-single-metal.md`. PORMAKE2 (MIT, commit
`6e1ca05f`) is **copied, not rebuilt**, as PORMAKE was. Phase 0 shipped
the code, trimmed of jax and pymatgen, at `xtal/mof/pormake2/`,
**beside** PORMAKE rather than in its place: it places free linker
turns elsewhere and drops 0.2.3's mirrored re-fit (tbo goes
non-cubic), so every existing build stays on PORMAKE. Phase 1
shipped the v2 library, its roles and the ends rule, and Phase 2 the
single-metal nodes, both kinds (ZIF-8 on `sod`: a = 16.90 A against
16.99), Phase 3 the charge and donor-limit warning (`BUILD_CHARGE`),
Phase 4 linkers turned by symmetry and ranked by energy, Phase 5
the block picker and the agent's guide, Phase 6 random generation
from the command line (`xtal run mof.random`), and Phase 7 the single
metals a synthesis votes for. Decided with Julius:
- both PORMAKE2's `M1`-`M88` (the net decides) and shape-held
  templates, shape held by default;
- the copied block files stay byte for byte, and the metal makes up
  the M-donor distance with PORMAKE2's `_target_distance`, or for a
  pyridine with the crystals' (`metal_nodes.PYRIDYL_N`);
- symmetric rotation by energy is an option, not the default;
- random generation is CLI only.

---

# Not scheduled

Raised while using the application; no phase yet.

## Interface

### Set ChemDraft's CIF version gate (2026-12-08)

File > Export to Draw > Send .cif to ChemDraft is greyed until
`xtal.chemdraft.READS_CIF` names the ChemDraft release that opens
Crystal Builder's CIF.  It is `None` because ChemDraft 1.2.4 opens
only `.chemdraft`, `.cdxml` and `.cdx`.  Set it when Jeremiah names
the release (jgassens/ChemDraft's 5C), and run the send on that build
by hand.

### Double-clicking an entry's CIF beside its project

Open Sample now reopens an entry's `.xtalproj` rather than its CIF
when both are there, because a tab over the CIF saves to that project
and Ctrl+S wrote the pristine structure over the saved work, silently.
Double-clicking the CIF in the Workspace tree is the same shape and is
still open: the tab is over the CIF, `_save_target` is the project
beside it, and `_may_overwrite` asks only when
`settings.confirm_overwrite` is on.  Wanted: a save that would replace
a project the tab was not opened from asks, or goes to a new name.

### A dark mode in Preferences

The viewport's background already follows the system theme (*View ▸
Background ▸ Follow the system*), and every tone nobody chose is worked
out from the palette (`xtalapp.widgets.tone`), so the application is
readable in either theme -- but which theme it is in is the system's
choice alone.  Wanted: a Preferences setting for light, dark or follow
the system, applied to the whole application and restyled live through
`tone.retone`, without overwriting a colour chosen by hand.

### Dragging a panel has not been tried with a real mouse

The dividers were measured through `QMainWindow.resizeDocks`, which is
what a drag ends up calling, and the causes found that way are fixed:
per-panel minimums, the tab bar's width, and every dock being a native
window (`xtalapp.application.keep_siblings_non_native`).  Nothing has
driven an actual pointer, because run-app cannot without taking over
the user's.  If a drag still misbehaves -- especially one that ends
over the 3D view, which is still a native window -- that is the next
place to look.

### Three things the deep review's UI pass found and phase 5 left

From `review/reports/ui-ux.md`, written 2026-09-18 against v0.2.1 and
still true.  None was in the shell track's plan; each is small and
none is urgent.

* **`Edit > Paste` is live with an empty clipboard** -- it reads the
  system clipboard as well as its own, so knowing it is empty means
  parsing it on every refresh; it says *nothing to paste* instead.
  (The Move panel half of this entry shipped on 2026-10-04.)
* **The Trajectory panel's labels overlap at 440 px** -- `Loop` and
  `Speed` paint over each other, and `No trajectory open` over the
  Adopt button.  The dock's minimum is small because the scroll area
  has one of its own; what is missing is a sensible `minimumWidth` on
  the *inner* widget, so it scrolls instead of being squeezed 485 px
  below its hint.
* **Only the Style panel reflows.**  Force Field, Move, Measure and
  Trajectory sprout a horizontal scroll bar at 240 px and hide half
  their controls off the right edge.  `docks.columns.ReflowColumns`
  is the machinery and it works.
* **Screen readers have nothing to read** -- 173 input widgets, zero
  `accessibleName`, no `setBuddy` anywhere, so VoiceOver says "text
  field" for a cell length.  The 142 tooltips are most of the text
  already.  Keyboard-only navigation could not be judged through the
  driver either, the same gap as the panel-drag entry above.

### A drag and a Supercell still rebuild from scratch

Measured on MFU-4l in the real window, 2026-09-21. A single-atom drag
is 65 ms a step (15 fps): 20 ms is VTK's `Render`, which is the floor,
and most of the rest is re-expanding the whole P1 cell (11 ms, in
`p1._distinct`), repainting the Sites table and re-emitting every bond
-- for one site that moved. Supercell 2x2x2 is 1.2 s on the UI
thread, now with a wait cursor. Both want the same thing: an
expansion and a scene that update the atoms that changed rather than
being rebuilt. That is a real change to `p1.expand` and
`viewport/builder.py`, not a tweak, and it has not been designed.

Measured again 2026-09-28 on COD MIL-101 in P1 (16 000 atoms), after
Change element was brought from 4.1-5.1 s to about 1.0 s: Delete of
200 sites 1.1 s, its undo 1.0 s, an occupancy or label edit of one
site 1.4-1.8 s, Set Bond Type on 6528 C-C bonds 2.0 s.  A property
edit is `Change.TOPOLOGY`, so the scene re-derives every bond order
(0.47 s, half of it the ring search) and VTK uploads the whole scene
again (0.35 s) -- for a number that changes neither.

### The Skeletal style's rings and crossings

The style (2026-09-30) draws an aromatic bond as a line and a dashed
one, as every other style does; a Kekule ring with its second lines
inside the ring is what the reference sketch has.  And a bond in
front of another is not yet gapped where it crosses it -- ChemDraw
breaks the one behind.  Both are `xtalapp/viewport/sketch.py`, and
the SVG export draws whatever it cuts.

### Two dialogs scroll sideways under UFF, and a plot rounds its ticks

The scan dialog and *Frequencies and thermochemistry...*, which
borrows its engine forms, grow a horizontal scroll bar with UFF
chosen: the engine's generated form is about 635 px wide.  Seen on
main before the thermochemistry branch.  And `CurvePlot` writes its
axis ticks to three significant figures, so the quasi-harmonic V(T)
of quartz -- 111.0 to 111.6 A^3 -- reads 111, 111, 111.

### What the sketcher does not do yet

The sketcher (`xtalapp/widgets/sketcher/`, 2026-10-04) replaced
rdeditor with the features asked for -- any element, Ctrl+A over atoms
and bonds, a type applied to a selection, typing over the hovered atom
-- and left these out:

- **Stereo bonds.**  No wedge or hash tool, so a drawn stereocentre is
  unspecified and the polymer builder's tacticity reads it as such.
  `Sketch` needs a bond direction, and `chem.sketch_mol` a
  `BondDir`.
- **Lasso and a chain tool.**  Maestro's lasso select and its
  zigzag-chain drag; the marquee and click-to-grow cover the same
  ground more slowly.
- **Sandwich complexes.**  A metal bonded to every carbon of a ring
  (ferrocene) is built with no shape -- ETKDG's own geometry, and a
  note -- since no shape has ten corners: an eta-5 ring wants its
  centroid at one vertex, which is a marker `coordination` does not
  place.
- **Clusters beyond one hub.**  A paddlewheel and a mu-O cluster
  (Zn4O) build on their shapes; two hubs, or a metal-metal bond inside
  a larger cluster, fall to the distance-bounds tier, which can miss
  and then builds off its shapes with a note.

## Symmetry

### Reduce to primitive cell finds no centring on MFU-4l

The Symmetry menu's command detects at 1e-5 A, so on MFU-4l, whose
four decimals are coarser than that, it finds no centring and leaves
648 atoms.  DFTB+'s band dialog has a button that runs the same
command at `p1.SPECIAL_POSITION_TOL` (0.05 A), the tolerance the
folding beside it was counted at, and gets the primitive cell; the
menu's command should pass it too.

### Merge duplicates cannot see a site duplicated by its own group

`symmetry.duplicate_groups` compares a site against *other* sites'
images and never against its own, so a site far enough off a special
position for the group to generate two of it is invisible to Merge
Duplicates at any tolerance.  Raising `p1.SPECIAL_POSITION_TOL` to
0.05 A closed this at the tolerance the dialog opens on -- the
expansion now collapses anything the default merge would have wanted
to -- but a user who drags the tolerance to 0.2 A can still be told
"no duplicates" about images 0.1 A apart.

It is a *reporting* gap rather than a merging one: merging drops whole
sites and a site's own orbit cannot be half-dropped, so the honest fix
is for the preview to say "Zn1 is 0.06 A off its mirror and the group
is making three of it" and point at Standardize, not to offer a merge
that cannot happen.  Find symmetry has reported it since 1.1
(`SymmetryReport.off_position`: each site off the position the group
puts it on, by how far, with *snap* offered); the Merge Duplicates
preview should say the same from the same list.

## Force fields

### DFTB+'s k-point spacing oversamples frameworks

`hsd.DEFAULT_SPACING` is 0.25 A^-1.  Measured with DFTB+ 25.1 and
3ob-3-1 (DFTB3, 300 K), against a denser mesh at the same geometry,
four threads on an M2:

| framework | mesh at 0.25 | time | mesh at 0.35 | time | largest force error at 0.35 |
|---|---|---|---|---|---|
| MOF-74, 54 atoms | 4x4x4 | 5.9 s | 3x3x3 | 2.8 s | 0.0009 kcal/mol/A |
| MOF-5, 106 atoms | 2x2x2 | 3.1 s | Gamma | 0.9 s | 0.003 kcal/mol/A |
| ZIF-8, 138 atoms | 2x2x2 | 3.7 s | 2x2x2 | 3.4 s | 0 |

Energies agree to 1e-4 kcal/mol per atom in every row.  0.35 would
cost nothing measurable and halve to quarter a small framework's
evaluations; anything coarser is not safe -- MOF-74 on Gamma alone is
off by 3.3 kcal/mol/A in a force.  A numerical default, so it is
Julius's to change or not.

### UFF4MOF's O_2_z has no rule behind it

The type is in the table and is reachable only through the per-atom
override.  The obvious reading of it -- the carboxylate oxygen on a
framework metal -- was tried and measured: relaxing MOF-5 with it puts
Zn-O(carboxylate) at 1.834 A against an experimental 1.941, where
leaving those oxygens as `O_3` gives 1.891.  It makes the one number
it is supposed to fix worse, so `xtal/ff/uff/typer.py`'s `_oxygen`
deliberately does not assign it and says so.

What is wanted is the environment the 2014 paper actually fitted it
for.  Its parameters are an sp2 oxygen with `O_3_z`'s shortened radius,
which is a clue and not an answer.

### Neither tblite nor xtb gives a stress this application can use

`xtal/ff/xtb/calculator.py` sets `provides_stress = False` and pays
`numeric_stress`'s twelve evaluations a step, which is the same price
DFTB+ pays and for a better-measured reason: tblite writes a virial,
and dividing it by the cell volume disagrees with a numeric stress by
ten per cent on quartz under GFN1-xTB -- 0.874 against 0.972
kcal/mol/A^3 on the two equal diagonal components, with the numeric
one stable to four decimals from a 1e-3 strain down to 1e-5.

Ten per cent is not noise and not a sign convention.  Finding the
normalisation makes variable-cell relaxation twelve times cheaper for
both external engines.  The measurement above is the whole method:
build the engine over quartz, compare `Result.stress` against
`Calculator.numeric_stress`, and vary the strain to show which of the
two is the unreliable one.  `tests/test_xtb.py` asserts only that no
stress is claimed, which is today's behaviour and not the wanted one.

The DFTB+ panel's own variable-cell relaxation has the same gap:
DFTB+'s printed stress tensor has never been checked against a numeric
one, so the panel pays for a numeric stress.  The native driver
(*Optimise with DFTB+'s driver*) sidesteps it, because LatticeOpt uses
DFTB+'s stress inside DFTB+.

### The GFN methods are one binary each, and it is not by choice

`xtal/ff/xtb/calculator.py`'s `METHODS` routes GFN1 and GFN2 to tblite
and GFN-FF to xtb, and offers no control over it, because measurement
left nothing to choose:

| | tblite 0.3.0 | tblite 0.6.0 | xtb 6.7.1 |
|---|---|---|---|
| GFN2, periodic | works | **SIGSEGV** | refuses: "Multipoles not available with PBC" |
| GFN1, periodic | works | works | **SIGSEGV** |
| GFN-FF, periodic | — | — | works |

Both crashes are the program's and not this application's.  tblite
0.6.0 segfaults on a two-atom silicon cell as readily as on MOF-5's
424, right after printing its repulsion energy; xtb's periodic GFN1
fails to diagonalise the silicon cell and segfaults on MOF-5 *after*
reporting its own SCC converged, with or without `--grad` and with
none of our flags involved.

So GFN2 needs a tblite that works, and this application cannot tell
which one it has been pointed at short of running it.  What would help
is a cheap self-test -- a two-atom cell through the chosen binary,
once, when the path preference changes -- which is the same shape as
the Slater-Koster check DFTB+ does before it launches.

### EQeq's charge centres: three questions from #21

EQeq now centres every metal on its common oxidation state
(`xtal/ff/charges/eqeq.py`), and `equilibrate(centres=...)` overrides
it, but three things were left for a decision:

* The values agree with Open Babel's EQeq table, which is GPL.  They
  are a list of oxidation states rather than code; say whether they
  should be regenerated from another source.
* The override has no place in the Force Field panel yet.  MIL-88B is
  Cr(III) and the table's +2 gives Cr +1.24 where +3 gives +1.59, so
  it matters for shipped samples.
* Whether a CIF's `_atom_site_oxidation_number`, when present, should
  win over the table.

### No dispersion on the machine-learned engines

ORB-v3, MatterSim and MACE run the bare model.  The benchmark their
descriptions cite ran every model with D3(BJ), and on ORB-v3 D3 moves
a relaxed framework's volume by 1-3 % (MOF-74 +0.66 % to -2.02 %,
MOF-5 +2.80 % to +2.17 %) -- not always towards experiment.  Wanted:
a decision on D3 as an option of the ASE engines, and on whether it is
on by default.  `torch-dftd` is what the benchmark used and pulls in
pymatgen; `tad-dftd3` is torch-only.  **MACE-MP-MOF0 already has D3
inside, and uMOF-MH D4; neither must ever get it twice.**

### UFF4MOF-II redefines Pt4+2 and the table does not

The machine-readable UFF4MOF table carries a second `Pt4+2` with
`r1 = 1.125` where Rappe's is 1.364, under the same name -- so it is a
replacement and not an addition, and there is no way to hold both.
`xtal/ff/uff/params.py` keeps Rappe's and skips it, because changing a
row the 1992 paper prints is a different decision from adding ninety-one
new ones, and `tests/test_uff_params.py` asserts the published value.

### IR intensities from the engine's own charges

The IR spectrum (2026-10-12) takes its Born charges from a charge
model -- fixed, EQeq or Gasteiger -- because no engine declares
`"dipole"` in its `provides`.  xTB and DFTB+ both have the charges an
electronic-structure engine gives, and DFTB+ can write Born charges
outright (`born.out` appears beside a SecondDerivatives run), but
neither path has been checked against a measured spectrum, so the
`engine` choice is not offered.  A check on carbon dioxide's
asymmetric stretch is the place to start.

### What the thermochemistry review left (2026-10-12)

Four small things the branch's final review found and did not fix:
- **A zero mode is anything from -50 to 5 cm^-1**, and the summary
  calls them all rigid motions.  A real -40 cm^-1 saddle mode is
  counted there without a word; the expected count (3, 5 or 6) is
  known, and an excess could be flagged.
- **DFTB+'s modes decide molecule or crystal by `is_isolated`** alone,
  with no *System* box as the Force Field run has.
- **The quasi-harmonic cost line uses UFF's seconds an atom-step**
  for the Hessians too, so it is low by an order of magnitude under
  an ML potential -- the scan's own line has the same habit.  Timing
  one single point, as the thermochemistry dialog does, is the cure
  for both.
- **`xtal/ff/vibrations.py` and `infrared.py` import
  `xtal.modules.report`** (lazily) to build the Modes and Spectrum
  blocks: the core reaching up into the module layer.  The block
  builders belong in `xtal/modules/thermo.py`.

## Modules

### From a synthesis: what is still owed

Modules ▸ MOF builder ▸ From a synthesis… votes the nearest published
syntheses on node and net (`xtal run synthesis.forecast`) and, ticked,
builds the top n of what the vote names (`synthesis.build`)
(`xtal/mof/precedent.py`, `xtal/mof/candidates.py`; the design is
`docs/FROM_A_SYNTHESIS.md`). Owed:
- **Donors still refused by name** (`xtal/mof/typed_linker.py`): a
  linker of two kinds (isonicotinic acid, 670 of the precedents'
  structures), which needs a different node at each end; a
  phosphonate, a catecholate, a 1,2,4-triazolate; a pyrazole with
  anything beside its nitrogens, which the catalogue's clusters draw
  as hydrogens.
- **A pyridyl on a cluster**: a pyridyl linker is built on one bare
  metal, so Cu4I4 cubanes and Cu2I2 dimers are skipped, though the
  catalogue draws both (N700, N454, N195) with the rings in the node.
- **The other ligands of a lone metal**: Cu(bipy)2 on `sql` is drawn
  without the two anions over and under its copper, and the run only
  says so.
- **Rod nodes beyond the pyrazolates'**: Zn(BDP) and Co(BDP) are
  tried from a two-ended pyrazolate; MIL-53, MOF-74 and MOF-303 have
  shipped rods too, and nothing says when to try them: MOFid gives no
  rod token to vote on.
- **MIL-125's cell**: Ti8 on `fcu` comes out 12.9 A along the ring
  axis for the crystal's 18.1, 18 % small by volume, because the
  scaler points every linker straight out from the cluster's middle
  and a ring's leave it to one side. Scaling to where the linkers
  really go would fix any large ring.
- **Analogue clusters beyond hafnium's**: Hf stands in Zr's clusters
  as they are (`xtal/mof/analogue.py`). Any other pair (Ce6, Th6 or
  the rare earths' M6 from Zr6, 0.15 A and more longer to oxygen)
  needs the cluster rescaled, and its charge looked at.
- **Only the first linker is built**: a mixed-linker synthesis (BDC
  and DABCO, pillared layers) votes on both and builds with the first.
- **A Build button per tried framework**: each row of the table
  carries a line to copy into `xtal run`; a button that
  opens the MOF builder on it would be better.
- **More precedents**: only 323 of the 7870 have conditions, because
  SynMOF-ME is 840 syntheses. A larger extraction (the CSD's own
  synthesis text, or a text-mined set with a licence that allows
  shipping) slots in as another `precedent.Source`.
- **Hold out a paper, not a refcode**: the table has no DOI for a CSD
  entry, so a paper's series of related structures stays in when one
  of them is tested and the held-out 62 % is generous.
- **Dimensionality**: CoRE MOF's `structure_dimension` is in the SI
  table only (1372 structures); the vote could say 2D or 3D for
  those.
- **A thick layer stacked at 3.4 A**: a layer net is stacked at
  `layers.DEFAULT_SPACING`, graphite's, whatever its node; a Zn
  paddlewheel sheet is 2.9 A thick, so sql on N153 or N256 collides
  and is listed, not opened. Stacking a synthesis build at the
  sheet's thickness plus a contact gap would give it a geometry worth
  opening; the MOF builder's own default is a separate question.
- **How nodes are weighted**: MOFGen's four Zn4O-on-`pcu` syntheses
  (`docs/FROM_A_SYNTHESIS.md`, *From outside the table*) all put the
  single Zn node first and Zn4 third at best, because most Zn
  precedents have one Zn per node and the node vote is by metals
  alone. Weighting a node by how near its precedent's linker is (not
  its whole similarity), or voting node and net together so a `pcu`
  vote carries its six-connected node, are the two obvious tries.
  `test_mofgens_syntheses_find_mof5s_cluster_first` is a strict xfail
  until one works.
- **SCScore beside the SA score**: Coley's SCScore (MIT) is the other
  synthesizability score MOFGen uses, and reads a reaction history the
  SA score does not. Its weights would have to be shipped; Allchemy,
  the third, is commercial.
- **Flag builds that are not porous**: MOFGen drops a framework
  unless its pore-limiting diameter is over 2.5 A, its accessible
  volume fraction over 30 % and its accessible volume larger than its
  non-accessible. `xtal/analysis/voids.py` already splits channels
  from pockets at a probe radius, and a channel at 1.25 A is the PLD
  test, so Zeo++ is not needed. The three checks would be a column of
  the tried frameworks and break ties among clean builds when the top
  n are chosen; a dense or interpenetrated one still shows, with the
  reason. Costs a grid on every clean build, so measure that first.

### Polymers after the packing builder

Raised while planning the polymer builder (2026-10-02), which shipped
on `features/polymer-builder` the same day: Modules ▸ Build amorphous
polymer…, packing only.
- **Equilibrating with LAMMPS**: an external-binary module over
  `xtal/io/lammps.py`, an `Equilibrator` running
  `protocol.TWENTY_ONE_STEP` (`xtal/polymer/protocol.py`, the seam
  that shipped with the builder), which needs a
  force-field coefficient writer the data file deliberately lacks.
- **MD in process**: a Langevin / NPT integrator over
  `ff.api.Calculator`, for small models and quick checks -- the other
  `Equilibrator`.
- **Branching and networks**: hyperbranched polymers, epoxies, CMPs and
  PAFs are made by bonding reactive sites while packing (Polymatic's
  way), not by a walk; the monomer's `[*:3]` is reserved for it.
- **A crystalline-chain builder**: monomer, helix n/m and cell, for the
  polymers the samples do not cover.
- **PET and nylon-6 as samples**: planned with the other polymers and
  left out because neither is in the COD and the coordinates (Daubeny,
  Bunn & Brown 1954; Holmes, Bunn & Smith 1955) were not to hand.
  `scripts/polymer_samples.py` takes them as a table of carbons and
  heteroatoms once they are -- its hydrogens assume saturated carbon,
  so a ring or an amide needs a rule there first.
- **A saved monomer's report says no tacticity**: a block file
  carries no SMILES, so `monomer.from_block_file` leaves `handed` False
  and a polypropylene saved from the viewport is reported as
  polyethylene is -- no tacticity, no meso fraction -- though its
  units are still mirrored as the sequence asks.  The dialog's footer
  says "no stereocentre" too.  The stereocentre wants reading off the
  block's own graph (RDKit from the bonds), not the string.
- **Add hydrogens reads a 114-degree CH2 as sp2**: `typer._carbon`
  calls a two-neighbour carbon C_2 at 114 degrees or more, and Mencik's
  iPP C9 is 114.09, so the planner gives it one hydrogen of two.  A
  saturated backbone is 112-116 degrees; the line between sp3 and sp2
  for an atom *missing* its hydrogens wants measuring against the
  samples before it moves.
- **Entanglement**: a primitive-path analysis (Z1-style) once a model
  can be equilibrated.

### ORCA after the input file

Modules ▸ ORCA ▸ Input file… shipped on `features/orca-input`
(2026-10-04): it writes the `.inp` and `.xyz` and runs nothing.
- **Running ORCA**: a `Program` for the `orca` binary (it must be
  called by its full path for parallel runs), a Run entry beside
  Input file, Stop reaching it.  ORCA 6.1 is at
  `/Applications/orca61`, and every route the dialog writes has run
  to normal termination there (2026-10-04), the two-step TD-DFT
  `%compound` job included.
- **Reading the `.out`**: the final energy, the TD-DFT states as a
  UV-Vis stick spectrum and broadened curve in the Results panel, the
  frequencies; `_trj.xyz` already opens as a run.
- **The agent verb**: `Session.orca_input`, so an assistant writes
  the same file (the shipped skill changes in the same commit).
- **LibXC functionals** (Table 3.12, `! LibXC(KEY)`), if anybody asks
  for one ORCA has no native version of.

### A crash of the application still leaves its program running

Since #22 a run's program ends with Stop, Ctrl+C, SIGTERM and a normal
exit of the interpreter.  A crash or SIGKILL of the application itself
runs nothing in-process, so the program survives it.  Closing that
needs a watcher outside the process -- a lifeline pipe per run, or a
Job Object on Windows -- which is an extra process per run.  Wanted:
whether that is worth it.

### The pore surface is not a contour of anything but distance

The accessible surface ships: `xtal/analysis/grid.py` samples the
distance to the nearest atom surface over the cell and its periodic
images, `xtal/analysis/isosurface.py` marches it, and the
accessible-volume run draws the boundary of the volume it just
reported, channels only (`xtal/analysis/voids.py`).  Two things it
does not do, and neither blocks anything:

* **One colour for every channel.**  `voids.classify` labels each
  component, so the surface could be coloured per channel, and pockets
  drawn in a second tone rather than not at all.
* **Nothing welds the vertices.**  Marching tetrahedra emits six per
  cut cell and shares none between them, so MFU-4l's surface is
  567 000 points for 189 000 triangles.  It renders, and the mesh is
  thrown away on the next run, so this is only worth doing if the
  surface ever needs to be *written* -- an STL for a figure, or the
  project file it is deliberately kept out of.

### Where D_f is, measured on our own grid

The Style panel draws D_i or D_if, each exactly at its Voronoi node.
It cannot draw D_f, because Zeo++ writes no edge radii, and the user
postponed this on 2026-09-29. It could be measured on the distance
grid `xtal/analysis/voids.py` already builds:

- The widest probe that still percolates is D_f.
- The link whose removal stops it percolating is the bottleneck, so
  the sphere goes at that link's middle.
- It is the maximin path over `_links`, with union-find carrying the
  cell offsets as `_split` does.

The drawn diameter would be the grid's value, which is within a grid
step of Zeo++'s. The number beside the sphere has to say that.

### A chelate's joint comes out 0.3 A long, and the cell with it

Measured in Phase 8, 2026-09-21.  Ni3(HITP)2 built on `hcb` has the
crystal's Ni-N to the thousandth (1.836-1.840 A against 1.838) and
the crystal's bite angle, 88.2 degrees -- and the N-C bond across
every cut is **1.606 A against the crystal's 1.294**.  Two such
joints on every path from one triphenylene to the next make *a*
**22.731 A against 21.552, +5.5 %**; MFU-4l's +3.9 % on `pcu` is
the same thing at a C-C cut.

The cause is the invariant, not a bug in applying it.  A connection
point is `CONNECTION_DISTANCE` = 0.75 A from the centroid of the
atoms it stands for, so two ends meet with their centroids **1.5 A
apart** -- right for one atom onto one atom, which is what the
number was measured over.  A chelate's bonds lean inwards: two
nitrogens 2.56 A apart bonded to two carbons 1.42 A apart put the
centroids **1.16 A** apart along the axis, and the 0.34 A difference
is what every joint carries.

Two ways out, neither taken because both change a product decision:

* **Write the point where the crystal has it.**  A block cut from a
  real crystal knows its own bond: the point could sit half the
  measured centroid-to-centroid distance out rather than 0.75 A, and
  *Mark as one connection point* would record it.  That makes the
  distance a property of the block, which the invariant exists to
  stop -- a block written at a bond length builds every linker twice
  too long with nothing reporting it.
* **Leave it and say so.**  The build places blocks and stops;
  relaxation is the user's, in the Force Field panel, and a UFF
  relaxation will pull a 1.6 A C-N back.  The report could name the
  longest joint against a typical bond for the pair, so the number
  that is already measured reads as a warning rather than a figure.

`test_nihitp_builds_with_the_cell_the_crystal_has` pins 22.731 and
1.606, so either change has to move a test and say why.

### acs builds a different consistent orientation on Linux

`orient.tie_set` enumerates 24 of the 48 placements that fit an acs
slot equally (a 720-permutation brute force finds 48 at one RMSD, two
cosets of 24), and rounding picks which.  Linux CI reaches the rule's
true optimum, cost 2.1906 with longest joint **1.931**; an arm64 Mac
stops at 2.602 / **1.884**.  SNODE perturbed by 1e-15 A reproduces
Linux in 13 of 40 seeds.  Two questions, yours:

* Should the tie set hold all 48?  Every platform would then build
  1.931, macOS included.
* Is "consistent never lengthens the longest joint" a property to
  keep?  If so the rule's cost needs the joint length in it; if not,
  the test should assert the cost instead.

`test_consistent_orientations_put_opposite_nodes_on_every_edge` is
xfail on Linux until then; remove the mark when decided.

## Scans

The relaxed scan shipped on 2026-09-15
([docs/PLAN.md](PLAN.md) § 12a).  What it deliberately left out:

### A stopped scan cannot be carried on

`scan.csv` is written a row at a time and already holds everything
needed -- the targets, what was achieved, the branch, and the file each
point left behind -- so a run that was stopped at point 60 of 144 could
be resumed rather than restarted.  It is not, and on an overnight job
that is the difference between losing an evening and losing nothing.
The shape is a `--resume` that reads the CSV, drops the finished
indices from the raster, and seeds the first new point from the last
finished one.

### A sweep still starts at the end of its range, not at the crystal

The two branches of a scan now form a loop -- the way back starts
where the way out finished -- but the loop's *first* point is still
reached from the input structure by one jump, and that jump can be the
whole width of the scan.  Measured on `MIL53.cif`, a volume scan from
50% to 120% of the deposited cell: the forward branch opens at 1511
A^3 having been handed a geometry relaxed at 3023, lands in a poor
basin, and stays 318-435 kcal/mol above the reverse branch for three
points before it recovers.  The lower envelope hides it, which is why
this is not urgent, but the numbers on that branch are still wrong.

The fix is to sweep *outward from the crystal*: begin at the grid
point nearest the structure's own value for that axis, walk to one
end, then return to the start and walk to the other, so no point is
ever seeded by more than one step.  It changes what "forward" and
"reverse" traverse, which is why it is written down rather than done
in passing.

### The scan has never been run on a real framework end to end

Every test is on quartz, zinc acetate or a fixture, because the point
was the machinery.  Ni2Cl2BTDD is the structure it was asked for -- H-3m,
a and c its only free parameters, 1152 atoms, 0.44 s an optimiser step
under UFF -- and a 7x7 grid of it is about two and a half hours.  Run
one overnight with MACE and keep the landscape beside the tests; UFF4MOF
was never fitted to reproduce a breathing double well, and whether it
shows one at all is unknown.

Pre-relaxation has been measured once, small: `MIL53.cif` (104 atoms),
volume at 90% and 80%, MACE-MPA-0 to 0.1 kcal/mol/A, forward only.
MACE alone took 467 s; UFF4MOF first (80 and 73 steps) then MACE took
196 s, and landed 0.02 and 0.08 kcal/mol lower.  Whether that holds on
a 7x7 grid of a 1152-atom framework, where the neighbour it starts from
is already close, is the thing the overnight run should also answer.

The same overnight run is the first real test of *Quasi-harmonic free
energy...* (2026-10-12): MIL-53 under MACE, nine or more volumes
across both wells, against the lp/cp crossing Demuynck *et al.* report
(18.67, 9.74 and -0.67 kJ/mol at 100, 300 and 500 K: the sign
changes just below 500 K).  Every test so far is
quartz, rutile or a synthetic landscape.  Two things only a real run
will show: whether a well too shallow to have five volumes is common
(it is then a parabola), and whether the wells are better split on F
at each temperature than on E(V) once -- an entropy-stabilised well
that E(V) does not have is not split today.

## Powder refinement

### The refinement parameters are not saved with the project

The workbench's parameter set (every value, flag and esd) lives for
the workbench's life and in each run folder's `parameters.txt`;
closing the window loses it, and Paste of that file is the way back.
It belongs in the `.xtalproj` beside the structure it refined.

### A Pawley cell started 1 % off can settle on the wrong cell, unrefused

Measured 2026-11-10 with the guards of `features/pawley-guards`: Si
from +1 % and +2 % and fluorapatite from +2 % end inside the 2.5 %
bound at Rwp 65-70 %, and the Le Bail pass before them is as bad
(69-131 %), so neither the refusal nor `PAWLEY_STALLED` fires.  An
absolute test would: a whole-pattern Rwp several times Rexp after a
converged fit is not a cell.  Separately, rietx's Pawley makes every
intensity a least-squares variable alongside the cell, which is why
it loses a cell from ~0.1 % off; solving the intensities linearly
inside each step (variable projection, as PawleyLab's NNLS does) is
rietx's change to make, and worth raising there with the numbers in
`JulesWork/pawleylab/compare/REPORT.md`.

### Pawley over a long 2θ range is minutes, and no better a cell

Measured 2026-09-26 on a 14 x 17 Å hexagonal cell (Cu Kα, the cell
started 0.3 % off, 13 GB of swap in use): 4-30° is 35 reflections and
1.3 s, 4-45° 97 and 19 s, 4-60° 199 and 144 s -- and the widest put
*a* 0.04 Å further from the truth.  Every reflection is a free
intensity, so the Jacobian and the solve grow faster than the count.
The workbench says so under Pawley and on *2θ to*.  Le Bail is now
the Pawley step's second *Method* (2026-09-26), over the same plan --
fine on rutile, but that plan in Le Bail mode diverged on the wide
range above (a → -59 885 Å) when tried once, so offering it is not
the fix.  Ways to make it fast, none tried: Le Bail with
a plan of its own for the wide range, or refine the cell at low angle
and extend with the cell held.

### Rietveld with energy: the pattern's gradient could be one reverse pass

`bridge.PatternTerm` builds the whole Jacobian with rietx's numpy code
to take one gradient, `2 J^T r`.  On ZIF-8 in P1 (306 free
coordinates) that is 2.75 s an evaluation, against 8 ms for UFF's
energy and 5 ms for the residual alone.  Torch's reverse mode over
rietx's own traced residual (`backend.torch_backend`,
`make_traced_residual`) gives the same gradient to 1e-12 in 0.48 s.
Torch is not in the `refine` extra, and loading it into a process is
what CLAUDE.md's "Aborted runs" warns about, so it would be an option
used when installed and tested in a subprocess.  A framework in its
own space group has tens of variables, not hundreds, and does not
need it.

### Past rietx 1.5: the public objective, and what the upgrade owes

`refine` is pinned below 1.6 because `PatternTerm` reaches rietx's
internals (`compile_model`, `ParameterTable`, `_make_residual`,
`_jacobian_for`).  rietx's author has scheduled the public objective
we asked for (rietx#899, their WP-1948), after WP-1938 makes every
solver column the physical value -- which changes the θ `PatternTerm`
decodes, so 1.6 breaks us before 1948 lands.  Move to the objective
in one step when it ships; `ParameterTable.local_jacobian(θ)` gives
`frac_basis` / `cell_basis` without differencing.  WP-1938's declared
bounds become L-BFGS-B's.  The same upgrade, from their answers on
2026-10-11:
- numba is gone (WP-1940), so `MODULE_COLLECTION_MODE`'s `"pyz+py"`
  for rietx in `packaging/bundle.py` can go; the `rietx-kernels`
  wheel is a hidden import (it is imported inside a function, and
  missed, a fit runs at half speed), and its metadata is collected.
  rietx is to ship a PyInstaller hook (WP-1950).
- `evaluate` (WP-1947, rietx#890) replaces `bridge.evaluation()`'s
  empty stage, and a reflection table before any fit (#891) replaces
  `allowed_reflections`' gemmi lines.
- `held_because` on each parameter row (#896) could give `held_paths`
  rietx's wording; a glob naming one site that frees nothing will
  warn (WP-1951).
- rietx's two-column reader already takes headers, comments and
  commas (#897); they asked for a file ours reads and theirs does
  not, as a test case, before ours is dropped.

### Structure solution from the pattern alone (Superflip)

Charge flipping would take a Pawley cell and intensities to a density
map without a model.  Possible, but the way this application is meant
to reach a structure is by building one -- a net consistent with the
cell and group, the linker and SBU in the MOF builder, then Rietveld,
With energy, or a simulated pattern laid over the measured one -- so
it is not planned unless somebody asks for it.

## Testing

### CI never runs a test that needs mace, orb or mattersim

CI installs none of the machine-learned extras, so every test marked
for them is skipped there -- including the real-model checks #21 made
(sheared quartz, slope against force) and the model-name check that
failed on `mace-mp-mof0` only when the three PRs were merged on a
machine with mace.  Those tests run on this Mac and nowhere else.
Either a CI job with the extras (torch is gigabytes of wheel, and
mace and mattersim cannot share an environment -- see `pyproject.toml`)
or a stated rule that a change under `xtal/ff/` runs its engine's tests
locally before merging.

### A wall-clock test with a thin margin for CI

For Julius:
`tests/test_sketch_render.py::test_a_turn_recuts_thousands_of_labels_in_one_numpy_pass`
asserts a wall-clock median under 0.15 s and failed at 0.168 s on a
contended Intel CI runner (2026-10-01); the margin is thin for CI.

---

# What is deliberately not scheduled

* Nothing here touches the design principles in
  [docs/PLAN.md](PLAN.md) § 1.  Every phase keeps the core Qt-free,
  keeps every mutation a command, and adds capability through
  registries.
* Volumetric data and writing SHELX files are
  [docs/PLAN.md](PLAN.md) § 12 and stay there until they are asked
  for.  Rietveld was asked for, and has shipped, and so has reading
  `.res` / `.ins`.
* The relaxed scan was built on 2026-09-15 and is
  [docs/PLAN.md](PLAN.md) § 12a.  What it left undone is in § Scans
  above, and M9 has a chapter for it.
* **DFTB+ — split, then merge** is postponed, not dropped.  The
  manual's DFTB+ chapter (M11) waits for it, because writing it first
  would photograph panels that phase changes.
* Dragging a panel with a real mouse (§ Interface above) needs a
  person's pointer.  The stretch's phase 3 leaves every dock title bar
  as Qt draws it, so as not to make it worse.
