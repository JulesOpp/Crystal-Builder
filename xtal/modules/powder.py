"""
xtal.modules.powder
===================
The refinement steps, as registry entries of the PXRD module.

Each step of the refinement workbench -- peak fitting now; indexing,
Pawley, Rietveld and the rest as they arrive -- is an
:class:`~xtal.modules.registry.Action` here.  That buys what every
module gets: ``xtal run pxrd.peaks -p xy=...`` works on a machine with
no display, every run leaves a folder with its log, and the window
runs a step on the same worker, with the same Stop, as it runs Zeo++.
The science is :mod:`xtal.powder`; nothing here computes.

**The steps are not in the Modules menu** (``listed=False``).  A
step's input is the step before it -- indexing reads the peaks just
fitted and unticked -- and a generic form in a menu cannot hand it
that.  The workbench, *Refine against a measured pattern...*, is the
way in, and is the one entry listed.

**Every step greys out naming the extra** when rietx is missing, by
``find_spec`` and never an import.
"""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import numpy as np

from xtal import powder
from xtal.ff.registry import (
    engine_choices,
)
from xtal.modules.job import JobResult
from xtal.modules.registry import Action, Param
from xtal.modules.report import REPORT_NAME, Curve, Report, Row, Table
from xtal.modules.report import save as save_report
from xtal.powder.data import RADIATIONS, PowderData, PowderError, Radiation
from xtal.powder.pawley import METHODS

__all__ = ["DATA_PARAMS", "ENERGY_PARAMS", "INDEX_PARAMS",
           "PARAMETERS_PARAM", "PARETO_PARAMS", "PAWLEY_PARAMS",
           "PEAK_PARAMS", "REFINE",
           "RIETVELD_PARAMS", "STEPS", "STEP_PARAMS",
           "energy_refines_note", "pawley_note_lines", "radiation_of",
           "refined_notes",
           "run_energy", "run_index", "run_pareto", "run_pawley",
           "run_peaks", "run_rietveld"]


#: What every step needs: the measurement, and what it was measured
#: with.  The workbench shows these once, above the steps; ``xtal
#: run`` takes them on every step.
DATA_PARAMS = (
    Param("xy", "Measured pattern", kind="path", default="",
          help="The pattern to refine against: 2θ and counts, one pair "
               "a line (.xy), or the diffractometer's own file (.rasx, "
               "Bruker .raw, .uxd, .xrdml, ...).  A third column is read "
               "as each point's error when every row has one."),
    Param("radiation", "Radiation", kind="choice", default="cu",
          choices=tuple((key, label) for key, label, _p in RADIATIONS),
          help="What the pattern was measured with.  A laboratory "
               "tube is a Kα1/Kα2 doublet unless a monochromator "
               "removed Kα2; the wavelengths are the standard ones."),
    Param("wavelength", "Wavelength", kind="float", default=0.0,
          minimum=0.0, maximum=5.0, decimals=6, suffix=" Å",
          help="A synchrotron's wavelength, from the beamline's "
               "calibration.  Read only for Synchrotron: the cell is "
               "only as right as this number."),
    Param("monochromator", "Monochromator 2θ", kind="float",
          default=0.0, minimum=0.0, maximum=90.0, decimals=2,
          suffix=" °",
          help="A diffracted-beam monochromator's angle, which changes "
               "the polarisation correction (TOPAS LP_Factor).  0 is "
               "none; 26.6 is graphite (002) with Cu."),
)

PEAK_PARAMS = (
    Param("start", "2θ from", kind="float", default=0.0, minimum=0.0,
          maximum=180.0, decimals=2, suffix=" °",
          help="Where the fit starts (TOPAS start_X).  0 is the start "
               "of the file."),
    Param("finish", "2θ to", kind="float", default=0.0, minimum=0.0,
          maximum=180.0, decimals=2, suffix=" °",
          help="Where it stops (TOPAS finish_X).  0 is the end of the "
               "file.  High-angle lines are weak and overlapped, and "
               "indexing does better without them."),
    Param("shoulders", "Look for shoulders", kind="bool", default=True,
          help="Seed a second line where a peak's curvature says one "
               "is hiding in its flank.  A seed that does not pay for "
               "itself is dropped again."),
    Param("flag_ghosts", "Flag Kβ and tungsten lines", kind="bool",
          default=False,
          help="Mark lines that sit where a strong line's Kβ or a "
               "tungsten-contaminated tube would put one, and keep "
               "them out of indexing.  Off by default: a filtered or "
               "monochromated tube has no such lines, and the flag "
               "then takes real ones out."),
    Param("positions", "Fit only at", kind="text", default="",
          help="2θ positions, separated by commas, to fit exactly -- "
               "TOPAS's hand-written xo_Is list.  Empty finds the "
               "peaks.  A position with nothing at it comes back "
               "flagged, not dropped."),
)


def _iteration_params(tolerance: str, what: str, minimum: int = 0,
                      default: int = 100) -> tuple:
    """Max iterations and Tolerance, as every fitting step asks them."""
    zero = ("  0 fits nothing: the pattern is calculated at the "
            "parameters as they stand, and the R values say how well "
            "they fit -- nothing moves and nothing is committed."
            if minimum == 0 else "")
    return (
        Param("max_iterations", "Max iterations", kind="int",
              default=default, minimum=minimum, maximum=100000,
              help=f"The most iterations {what}." + zero),
        Param("tolerance", "Tolerance", kind="text", default=tolerance,
              help=_TOLERANCE_HELP[tolerance]))


_TOLERANCE_HELP = {
    "1e-5": "When the refinement is done: the relative fall in χ² "
            "below which it stops (scipy's ftol).  Tighter spends "
            "steps on parts per million the lines do not show.",
    "1e-9": "When a fit is done: the relative fall in χ² below which "
            "its last stage stops (rietx's ftol).  The stages before "
            "it only seed the next one, and stop at 1e-6, or at this "
            "if it is looser.",
    "1e-6": "When the joint fit is done: the largest gradient of the "
            "objective, whose two terms are each about 1 where the run "
            "starts.  The relaxation that sets the energy's scale "
            "stops at its own force tolerance.",
}


#: What Refine adds to the peak step.
REFINE_PEAK_PARAMS = (
    Param("background_terms", "Background terms", kind="int",
          default=8, minimum=1, maximum=30,
          help="Coefficients of the Chebyshev background Refine fits "
               "under the lines (TOPAS's bkg line).  More follow a "
               "curved or humped background; too many start fitting "
               "the tails of broad peaks.  Find peaks draws its own "
               "background and does not read this."),
    # scipy's solver, not rietx's: it stops in tens of steps
    *_iteration_params("1e-5", "the peak refinement takes", minimum=1,
                       default=400),
)


def radiation_of(values: dict) -> Radiation:
    """The :class:`Radiation` a step's parameters describe."""
    monochromator = float(values.get("monochromator", 0.0) or 0.0)
    return Radiation(
        kind=str(values.get("radiation", "cu")),
        wavelength=float(values.get("wavelength", 0.0) or 0.0),
        monochromator_two_theta=monochromator or None)


def _data_of(values: dict) -> PowderData:
    path = str(values.get("xy", "") or "").strip()
    if not path:
        raise PowderError("no pattern given -- a .xy file to refine "
                          "against")
    return PowderData.from_file(path)


def _positions(text: str) -> tuple[float, ...]:
    out = []
    for word in str(text or "").replace(";", ",").replace(
            " ", ",").split(","):
        if word.strip():
            try:
                out.append(float(word))
            except ValueError:
                raise PowderError(
                    f"{word!r} is not a 2θ position") from None
    return tuple(out)


# ======================================================================
#  THE PARAMETERS A FIT STARTS FROM
# ======================================================================

#: What ``xtal run`` takes for the set a fit starts from.  Not on any
#: form: the workbench hands its own set over as ``parameters``.
PARAMETERS_PARAM = Param(
    "parameters", "Parameters", kind="path", default="",
    help="A file of parameters to start from, one a line as the "
         "workbench's Copy writes them: name value ± esd Refine, or "
         "NoRefine.  Its flags say what is refined and the Refine "
         "boxes are not read; a row it leaves out starts from rietx's "
         "preset.  Empty starts from the preset, freed as the boxes "
         "say.")


def _tolerance(values: dict, default: float) -> float:
    """The Tolerance box as a number: blank is ``default``."""
    text = str(values.get("tolerance", "") or "").strip()
    if not text:
        return default
    try:
        tolerance = float(text)
    except ValueError:
        raise PowderError(f"the tolerance is a number, like 1e-6, not "
                          f"{text!r}") from None
    if not tolerance > 0.0 or not math.isfinite(tolerance):
        raise PowderError(f"the tolerance is more than 0, and "
                          f"{text} is not")
    return tolerance


def _starting(values: dict, options, radiation: Radiation,
              data: PowderData, structure=None, also=()):
    """``(start, options)``: the set a step starts from -- the one the
    workbench hands over, the file ``parameters`` names, or the preset
    with the boxes as its flags -- and ``options`` with as many
    background terms as a file named."""
    from xtal.powder import bridge
    from xtal.powder.parameters import ParameterSet

    window = data.window(options.start or None, options.finish or None)
    given = values.get("parameters")
    if not isinstance(given, ParameterSet):
        given = _read_parameters(str(given or "").strip(), radiation,
                                 window, structure,
                                 options.background_terms)
        if given is not None:
            options = replace(options,
                              background_terms=given.background_terms)
    return bridge.start_from(given, options, radiation, window,
                             structure, also), options


def _read_parameters(path: str, radiation, data, structure, terms: int):
    """The file at ``path`` over the preset, ``None`` for no path."""
    if not path:
        return None
    from xtal.powder import bridge

    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise PowderError(f"cannot read the parameters: {exc}") from None
    start = bridge.starting_parameters(radiation, data=data,
                                       structure=structure,
                                       background_terms=terms)
    try:
        start.paste(text)
    except PowderError as exc:
        raise PowderError(f"{Path(path).name}, {exc}") from None
    return start


def _is_set(value) -> bool:
    from xtal.powder.parameters import ParameterSet

    return isinstance(value, ParameterSet)


def flagged_boxes(parameters, radiation: Radiation,
                  preferred_axis=None) -> set[str]:
    """The bridge's words for what ``parameters`` flags and rietx will
    move: never a capillary's specimen displacement, and texture only
    along an axis.  What a note says is refined, from the one place a
    run reads it."""
    from xtal.powder import parameters as ps

    out = {ps.box_of(row.path) for row in parameters
           if row.refine and not row.held} - {""}
    if radiation.is_synchrotron:
        out.discard("displacement")
    if preferred_axis is None:
        out.discard("preferred_orientation")
    return out


def _write_parameters(job, name: str, parameters):
    """``parameters`` in its text form in the run's folder -- where the
    run started, and where it ended -- or ``None`` with no folder."""
    if job.folder is None or parameters is None:
        return None
    path = job.file(name)
    path.write_text(parameters.to_text(), encoding="utf-8")
    return path


# ======================================================================
#  PEAKS
# ======================================================================

PEAK_COLUMNS = ("No.", "2θ (°)", "esd", "d (Å)", "Area", "FWHM (°)",
                "Use", "Flags")


def run_peaks(job) -> JobResult:
    """Fit every line, and leave ``peaks.csv`` and ``fit.xy``."""
    try:
        data, radiation, fit = _fit_peaks(job.params)
    except PowderError as exc:
        return JobResult.failure(str(exc))
    job.say(f"{len(fit.peaks)} lines, {fit.n_used} usable for "
            f"indexing, {radiation.label}")
    for note in fit.notes:
        job.note(note)
    artifacts = _write_peaks(job, fit) if job.folder is not None else []
    return JobResult(
        message=(f"{len(fit.peaks)} peaks fitted in {data.name}, "
                 f"{fit.n_used} usable for indexing"),
        artifacts=tuple(artifacts), report=peaks_report(fit, data.name),
        answer=fit)


def run_refine_peaks(job) -> JobResult:
    """Refine the lines in use together; leave ``peaks.csv`` and
    ``fit.xy``.

    The lines are the ones the job was handed -- the workbench's,
    with its unticks and the lines added by hand -- or, run on its
    own, found here first (or fitted at ``positions``).
    """
    from xtal.powder.data import PowderStopped
    from xtal.powder.peaks import MAX_STEPS, TOLERANCE, refine_peaks

    values = job.params
    try:
        if job.given is not None:
            fit, radiation = job.given, job.given.radiation
            data = _data_of(values)
        else:
            job.say("finding the peaks first")
            data, radiation, fit = _fit_peaks(values)
        job.say(f"refining {fit.n_used} lines together")
        refined = refine_peaks(
            data, radiation, fit,
            int(values.get("background_terms", 8)), cancel=job.cancel,
            max_iterations=int(values.get("max_iterations", MAX_STEPS)),
            tolerance=_tolerance(values, TOLERANCE))
    except PowderStopped:
        return JobResult.stopped("peak refinement stopped")
    except PowderError as exc:
        return JobResult.failure(str(exc))
    for note in refined.notes:
        job.note(note)
    artifacts = _write_peaks(job, refined) \
        if job.folder is not None else []
    return JobResult(
        message=(f"{len(refined.peaks)} peaks refined in {data.name}, "
                 f"Rwp {100 * refined.rwp:.2f} %"),
        artifacts=tuple(artifacts),
        report=peaks_report(refined, data.name), answer=refined)


def _fit_peaks(values: dict):
    """``(data, radiation, fit)`` from the peak step's parameters."""
    from xtal.powder.peaks import PeakOptions, fit_peaks

    data = _data_of(values)
    radiation = radiation_of(values)
    start = float(values.get("start", 0.0) or 0.0)
    finish = float(values.get("finish", 0.0) or 0.0)
    fit = fit_peaks(data, radiation, PeakOptions(
        start=start or None, finish=finish or None,
        shoulders=bool(values.get("shoulders", True)),
        flag_ghosts=bool(values.get("flag_ghosts", False)),
        positions=_positions(values.get("positions", ""))))
    return data, radiation, fit


def peaks_report(fit, name: str = "") -> Report:
    rows = tuple(
        Row.of(k, f"{p.two_theta:.4f}", f"{p.two_theta_esd:.4f}",
               f"{p.d:.5f}", f"{p.area:.1f}", f"{p.fwhm:.4f}",
               "yes" if p.use else "no", ", ".join(p.flags))
        for k, p in enumerate(fit.peaks, start=1))
    return Report(
        title=f"Peaks, {name}" if name else "Peaks",
        blocks=(fit_curve(fit, "Peak fit"),
                Table(title=f"Peaks ({len(rows)})", columns=PEAK_COLUMNS,
                      rows=rows,
                      note="Positions are the Kα1 line's.  Area is the "
                           "Kα1 line's integrated area.  A line out of "
                           "use is left out of indexing.")),
        note="  ".join(fit.notes))


def fit_curve(fit, title: str, ticks: str = "peaks") -> Curve:
    """Observed, calculated and their difference, on counts."""
    return Curve(
        title=title, x=fit.two_theta, y=fit.y_obs,
        x_label="2-theta (degrees)", y_label="counts",
        series=(("calculated", fit.y_calc),
                ("background", fit.y_background),
                ("difference", fit.y_obs - fit.y_calc)),
        tick_sets=((ticks, np.asarray(fit.ticks)),),
        normalised=False)


def _write_peaks(job, fit) -> list:
    peaks_path = job.file("peaks.csv")
    lines = ["two_theta,two_theta_esd,d,area,area_esd,fwhm,use,flags"]
    lines += [f"{p.two_theta:.5f},{p.two_theta_esd:.5f},{p.d:.6f},"
              f"{p.area:.4f},{p.area_esd:.4f},{p.fwhm:.5f},"
              f"{int(p.use)},{' '.join(p.flags)}" for p in fit.peaks]
    peaks_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    fit_path = _write_fit(job.file("fit.xy"), fit, "peak fit")
    job.note(f"wrote {peaks_path.name} and {fit_path.name}")
    return [peaks_path, fit_path]


def _write_fit(path, fit, what: str):
    """Five columns: 2θ, observed, calculated, background, difference.

    The file a figure is made from later, in whatever the group plots
    with -- the curves the workbench drew, not a picture of them.
    """
    table = np.column_stack([fit.two_theta, fit.y_obs, fit.y_calc,
                             fit.y_background, fit.y_obs - fit.y_calc])
    header = (f"{what}, {fit.radiation.label}\n"
              f"2theta  observed  calculated  background  difference")
    np.savetxt(path, table, fmt="%.5f  %.3f  %.3f  %.3f  %.3f",
               header=header, encoding="utf-8")
    return path


# ======================================================================
#  INDEXING
# ======================================================================

INDEX_PARAMS = (
    Param("bravais", "Bravais lattices", kind="text", default="all",
          help="Which lattices to search, TOPAS's Bravais_*_sgs: aP mP "
               "mC oP oC oI oF tP tI hP hR cP cI cF, separated by "
               "commas, or all.  hP is hexagonal and trigonal P "
               "together.  Leaving out the low symmetries saves most "
               "of the time."),
    Param("space_groups", "Space groups", kind="text", default="",
          help="Only these groups, by symbol or number, separated by "
               "commas (C2221, Ccc2).  The search is kept to their "
               "lattices and only the extinction classes holding one "
               "are listed.  Empty is every group."),
    Param("zero_error", "Zero error allowance", kind="float",
          default=0.3, minimum=0.0, maximum=1.0, step=0.1, decimals=3,
          suffix=" °",
          help="How far a systematic 2θ shift may move the lines, "
               "TOPAS's index_zero_error, from 0 to 1°.  0 lets rietx "
               "measure it from line pairs, or assume 0.05°.  A wide "
               "allowance finds a cell through a badly aligned "
               "sample and lets wrong cells match too: on a clean "
               "rutile pattern the right cell ranks first up to 0.3° "
               "and a wrong one does from 0.5°."),
    Param("max_volume", "Largest volume", kind="float", default=0.0,
          minimum=0.0, maximum=1e6, decimals=0, suffix=" Å³",
          help="The largest cell to report.  0 takes the bound from "
               "the number of lines and their positions."),
    Param("longest_axis", "Longest axis", kind="float", default=50.0,
          minimum=5.0, maximum=100.0, decimals=1, suffix=" Å",
          help="The longest cell axis searched (strictly, d(100)).  "
               "50 Å holds most frameworks' cells.  The search grows "
               "fast with it: a cell known to be small is found in "
               "seconds with this lowered, and 50 Å over the low "
               "symmetries can use the whole time budget."),
    Param("budget", "Time budget", kind="float", default=0.0,
          minimum=0.0, maximum=3600.0, decimals=0, suffix=" s",
          help="The most the search and its validation may take.  "
               "What was reached when it runs out is reported, with "
               "the systems it did not finish named.  0 is no limit: "
               "the search runs until it is done or stopped."),
    Param("rank_groups", "Rank space groups for the top", kind="int",
          default=3, minimum=0, maximum=20, suffix=" cells",
          help="Fit each extinction class of this many of the best "
               "cells, to say which space groups the absences allow.  "
               "About a second a cell for a small one; 0 skips it."),
)

INDEX_COLUMNS = ("Rank", "System", "Lattice", "a", "b", "c", "α", "β",
                 "γ", "V (Å³)", "GoF", "Unindexed", "GoF/(Unind.+1)",
                 "Confidence", "Le Bail Rwp", "Space groups")

#: How the cell table can be ordered: ``(key, label)``.  TOPAS sorts
#: its .ndx by GOF or by GOF over the unindexed lines; rietx's own
#: rank weighs its whole figure-of-merit panel and the engines'
#: agreement.
INDEX_SORTS = (("rank", "rietx's rank"), ("gof", "GoF"),
               ("gof_unindexed", "GoF / (unindexed + 1)"))


#: rietx's figure-of-merit keys as the literature writes them.
FOM_NAMES = {"m20": "M20", "f_n": "F_N", "m_sym": "M_sym",
             "m_rev": "M_rev"}


def index_options(values: dict):
    """The :class:`~xtal.powder.index.IndexOptions` the form says."""
    from xtal.powder.index import IndexOptions, parse_bravais

    return IndexOptions(
        bravais=parse_bravais(values.get("bravais", "all")),
        space_groups=str(values.get("space_groups", "") or ""),
        zero_error=float(values.get("zero_error", 0.3) or 0.0),
        max_volume=float(values.get("max_volume", 0.0) or 0.0),
        longest_axis=float(values.get("longest_axis", 50.0) or 50.0),
        budget=float(values.get("budget", 0.0) or 0.0),
        rank_groups=int(values.get("rank_groups", 3)))


def run_index(job) -> JobResult:
    """Search for the cell; leave ``cells.csv``.

    The peaks are the ones the job was handed -- the workbench's, with
    the user's unticks -- or, run on its own, fitted here with the
    peak step's parameters.
    """
    from xtal.powder.index import index

    values = job.params
    try:
        options = index_options(values)
        if job.given is not None:
            fit = job.given
            data = _data_of(values).window(*_range_of(fit))
            radiation = fit.radiation
        else:
            job.say("fitting the peaks first")
            _data, radiation, fit = _fit_peaks(values)
            data = _data.window(*_range_of(fit))
        peak_list = fit.for_indexing()
        job.say(f"indexing {len(peak_list.usable())} lines over "
                f"{', '.join(sorted(options.bravais))}")
        result = index(peak_list, data, radiation, options,
                       cancel=job.cancel, say=job.say)
    except PowderError as exc:
        return JobResult.failure(str(exc))
    for note in result.notes:
        job.note(note)
    artifacts = []
    if job.folder is not None:
        artifacts.append(_write_cells(job.file("cells.csv"), result))
        job.note("wrote cells.csv")
    top = result.rows[0] if result.rows else None
    if top is None:
        message = "no cell indexes these lines in the lattices searched"
    else:
        a, b, c = top.cell[:3]
        message = (f"{len(result.rows)} cells; the first is "
                   f"{top.bravais} {a:.4f} {b:.4f} {c:.4f} Å, "
                   f"{top.confidence} confidence")
    if result.stopped:
        message = "stopped -- " + message
    return JobResult(message=message, artifacts=tuple(artifacts),
                     report=index_report(result, data.name),
                     answer=result, cancelled=result.stopped)


def _range_of(fit) -> tuple[float, float]:
    return float(fit.two_theta[0]), float(fit.two_theta[-1])


def gof_name(result) -> str:
    """Which figure the GoF column is, for its header: one figure for
    every row of a run, because every row was scored on the same
    lines."""
    names = {row.fom[0] for row in result.rows if row.fom}
    return ", ".join(FOM_NAMES[n] for n in sorted(names)) or "--"


def sorted_rows(result, key: str = "rank") -> list:
    """The rows in the order ``key`` (an :data:`INDEX_SORTS` key) asks,
    best first; a row with no figure goes last."""
    rows = list(result.rows)
    if key == "gof":
        return sorted(rows, key=lambda r: -(r.gof or -1.0))
    if key == "gof_unindexed":
        return sorted(rows, key=lambda r: -(r.gof_per_unindexed or -1.0))
    return sorted(rows, key=lambda r: r.rank)


def index_cells(row) -> tuple[str, ...]:
    """A row's cell, as the table writes it."""
    a, b, c, alpha, beta, gamma = row.cell
    fom = f"{row.gof:.2f}" if row.gof is not None else "--"
    per = f"{row.gof_per_unindexed:.2f}" \
        if row.gof_per_unindexed is not None else "--"
    rwp = f"{100 * row.lebail_rwp:.2f} %" \
        if row.lebail_rwp is not None else "not validated"
    return (str(row.rank), row.system, row.bravais, f"{a:.5f}",
            f"{b:.5f}", f"{c:.5f}", f"{alpha:.3f}", f"{beta:.3f}",
            f"{gamma:.3f}", f"{row.volume:.2f}", fom,
            str(row.unindexed), per, row.confidence, rwp,
            row.space_groups if row.classes is not None else "--")


def index_report(result, name: str = "") -> Report:
    rows = tuple(Row.of(*index_cells(row)) for row in result.rows)
    if result.best is not None:
        verdict = (f"rietx names cell {result.best + 1}: every engine "
                   f"found it and nothing refuted it.")
    else:
        verdict = ("rietx names no cell -- the engines, the figures of "
                   "merit or the whole-pattern fit did not agree well "
                   "enough.  The ranking is still the ranking; the "
                   "confidence column says why each is not higher.")
    unfinished = [s for s, done in result.complete.items() if not done]
    if unfinished:
        verdict += ("  Not searched to the end: "
                    + ", ".join(unfinished) + ".")
    return Report(
        title=f"Indexing, {name}" if name else "Indexing",
        blocks=(Table(title=f"Cells ({len(rows)})",
                      columns=INDEX_COLUMNS, rows=rows,
                      note=f"GoF is {gof_name(result)}: how well the "
                           "cell explains the line positions, higher "
                           "better.  Space groups are the most likely "
                           "extinction class's, all of them: a powder "
                           "pattern cannot tell groups in one class "
                           "apart."),),
        note=verdict)


def _write_cells(path, result):
    """TOPAS's ``.ndx``, as a table anything can read."""
    lines = ["rank,system,lattice,a,b,c,alpha,beta,gamma,volume,"
             "gof,unindexed,confidence,lebail_rwp,space_groups"]
    for row in result.rows:
        a, b, c, alpha, beta, gamma = row.cell
        fom = f"{row.fom[0]} {row.fom[1]:.3f}" if row.fom else ""
        rwp = "" if row.lebail_rwp is None else f"{row.lebail_rwp:.5f}"
        groups = row.space_groups.replace(",", ";") \
            if row.classes is not None else ""
        lines.append(
            f"{row.rank},{row.system},{row.bravais},{a:.6f},{b:.6f},"
            f"{c:.6f},{alpha:.4f},{beta:.4f},{gamma:.4f},"
            f"{row.volume:.3f},{fom},{row.unindexed},{row.confidence},"
            f"{rwp},{groups}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ======================================================================
#  PAWLEY
# ======================================================================

PAWLEY_PARAMS = (
    Param("method", "Method", kind="choice", default="pawley",
          choices=(("pawley", "Pawley"), ("lebail", "Le Bail")),
          help="How each reflection's intensity is found.  Pawley makes "
               "every intensity a least-squares variable, with esds; "
               "Le Bail re-partitions the observed pattern between "
               "cycles, cheaper over a long range and with no "
               "intensity esds.  The cell, range and parameters are "
               "the same for both."),
    Param("lebail_first", "Le Bail first", kind="bool", default=True,
          help="Fit by Le Bail before Pawley and start Pawley from its "
               "cell and profile.  Pawley alone finds a cell only from "
               "about 0.1 % off, because its free intensities follow "
               "misplaced lines; Le Bail finds the lines first, in "
               "seconds.  A Pawley fit that then ends clearly worse "
               "than the Le Bail one is said to have stalled.  Only "
               "read by the Pawley method."),
    Param("cell", "Cell", kind="text", default="",
          help="a b c, or a b c α β γ, in Å and degrees -- a row of "
               "the indexing table, or the open structure's."),
    Param("space_group", "Space group", kind="text", default="",
          help="By symbol or number.  A group with fewer absences "
               "than the true one fits as well and says less; one with "
               "more leaves real lines unfitted."),
    Param("cell_range", "Cell may move", kind="float", default=2.5,
          minimum=0.0, maximum=50.0, decimals=2, suffix=" %",
          help="How far each length may move from the starting cell, "
               "and each angle by the same fraction of 90°.  A fit "
               "whose cell reaches that edge is refused: it was still "
               "running away, not settling.  0 leaves the cell "
               "unbounded."),
    Param("start", "2θ from", kind="float", default=0.0, minimum=0.0,
          maximum=180.0, decimals=2, suffix=" °",
          help="Where the fit starts (TOPAS start_X).  0 is the start "
               "of the file."),
    Param("finish", "2θ to", kind="float", default=0.0, minimum=0.0,
          maximum=180.0, decimals=2, suffix=" °",
          help="Where it stops (TOPAS finish_X).  0 is the end of the "
               "file.  Wider is not better for a cell: every "
               "reflection is a free intensity, so a long range is "
               "much slower and adds lines too crowded to pin it."),
    Param("background_terms", "Background terms", kind="int",
          default=8, minimum=1, maximum=30,
          help="Coefficients of the Chebyshev background, TOPAS's bkg "
               "line.  More follow a curved or humped background; too "
               "many start fitting the tails of broad peaks."),
    Param("zero", "Refine zero error", kind="bool", default=False,
          help="A constant shift of every line (TOPAS Zero_Error).  "
               "Strongly correlated with specimen displacement: free "
               "one of the two unless the range is wide."),
    Param("displacement", "Refine specimen displacement", kind="bool",
          default=True,
          help="A shift that falls off as cos θ (TOPAS "
               "Specimen_Displacement).  Strongly correlated with the "
               "zero error and with the cell: free one of the two "
               "unless the range is wide.  Not refined for a "
               "synchrotron capillary."),
    Param("hold", "Hold", kind="text", default="",
          help="Cell numbers held at the value given while the rest "
               "refine: a b c alpha beta gamma, separated by commas, "
               "or cell for all of them.  Empty refines every number "
               "the space group leaves free."),
    Param("size", "Crystallite size broadening", kind="bool",
          default=True,
          help="Lorentzian and Gaussian size terms (TOPAS CS_L, "
               "CS_G): widths that grow as 1/cos θ."),
    Param("strain", "Strain broadening", kind="bool", default=True,
          help="Lorentzian and Gaussian strain terms (TOPAS Strain_L, "
               "Strain_G): widths that grow as tan θ."),
    *_iteration_params("1e-9", "each stage of the fit runs (TOPAS "
                               "iters)"),
)

REFLECTION_COLUMNS = ("h", "k", "l", "d (Å)", "2θ (°)", "m",
                      "Intensity")


def pawley_options(values: dict):
    from xtal.powder.pawley import (
        DEFAULT_ITERATIONS,
        DEFAULT_TOLERANCE,
        PawleyOptions,
        parse_hold,
    )

    start = float(values.get("start", 0.0) or 0.0)
    finish = float(values.get("finish", 0.0) or 0.0)
    return PawleyOptions(
        start=start or None, finish=finish or None,
        background_terms=int(values.get("background_terms", 8)),
        zero=bool(values.get("zero", False)),
        displacement=bool(values.get("displacement", True)),
        hold_cell=parse_hold(values.get("hold", "")),
        size=bool(values.get("size", True)),
        strain=bool(values.get("strain", True)),
        method=str(values.get("method", "pawley") or "pawley"),
        lebail_first=bool(values.get("lebail_first", True)),
        cell_range=float(values.get("cell_range", 2.5) or 0.0) / 100.0,
        max_iterations=int(values.get("max_iterations",
                                      DEFAULT_ITERATIONS)),
        tolerance=_tolerance(values, DEFAULT_TOLERANCE))


def run_pawley(job) -> JobResult:
    """Fit the cell; leave ``fit.xy`` and ``reflections.csv``."""
    from xtal.powder.data import PowderStopped
    from xtal.powder.pawley import pawley

    values = job.params
    method = METHODS.get(str(values.get("method", "pawley")), "Pawley")
    try:
        data = _data_of(values)
        radiation = radiation_of(values)
        cell = str(values.get("cell", "") or "")
        group = str(values.get("space_group", "") or "").strip()
        if not cell.strip() or not group:
            raise PowderError(f"a {method} fit needs a cell and a space "
                              f"group -- choose a row of the indexing "
                              f"table, or type them")
        start, options = _starting(values, pawley_options(values),
                                   radiation, data, job.structure)
        _write_parameters(job, "parameters-start.txt", start)
        job.say(f"{method} fit of {cell} in {group}")
        fit = pawley(data, radiation, cell, group, options,
                     parameters=start, cancel=job.cancel,
                     folder=job.path, say=job.say, on_pass=job.update)
    except PowderStopped:
        return JobResult.stopped(f"{method} fit stopped")
    except PowderError as exc:
        return JobResult.failure(str(exc))
    for note in fit.notes:
        job.note(note)
    artifacts = []
    if job.folder is not None:
        artifacts = [_write_fit(job.file("fit.xy"), fit,
                                f"{fit.method_name} fit"),
                     _write_reflections(job.file("reflections.csv"),
                                        fit),
                     _write_parameters(job, "parameters.txt",
                                       fit.parameters)]
        job.note("wrote fit.xy, reflections.csv and parameters.txt")
    a, b, c = fit.cell[:3]
    message = (f"{fit.method_name} Rwp {100 * fit.rwp:.2f} %, GoF "
               f"{fit.gof:.2f}: "
               f"{a:.5f} {b:.5f} {c:.5f} Å in {fit.space_group}")
    if fit.evaluated:
        message += f" ({EVALUATED_NOTE})"
    elif fit.stalled:
        message += " (stalled: worse than its Le Bail fit)"
    elif not fit.converged:
        message += f" ({fit.status}, not converged)"
    warnings = (("PAWLEY_STALLED", fit.stalled_note),) if fit.stalled \
        else ()
    return JobResult(message=message, artifacts=tuple(artifacts),
                     report=pawley_report(fit, data.name), answer=fit,
                     warnings=warnings)


def pawley_summary(fit) -> str:
    """The fit's figures and cell, as the result box shows them."""
    names = ("a", "b", "c", "α", "β", "γ")
    cell = "   ".join(
        f"{n} {_with_esd(v, e)}" for n, v, e in
        zip(names, fit.cell, fit.cell_esd, strict=True))
    method = "" if getattr(fit, "method", "pawley") == "pawley" \
        else f"{fit.method_name}:  "
    return (f"{method}Rwp {100 * fit.rwp:.2f} %   Rp {100 * fit.rp:.2f} %"
            f"   Rexp {100 * fit.rexp:.2f} %   GoF {fit.gof:.3f}\n"
            f"{cell}\nV {fit.volume:.2f} Å³, {fit.space_group}"
            + _status_line(fit))


#: rietx's code for a group of reflections a Pawley fit cannot split.
OVERLAP_CODE = "PAWLEY_OVERLAP_UNRESOLVED"


def pawley_note_lines(fit) -> list[tuple[str, bool]]:
    """What the run said, as the result box shows it: ``(line, warns)``.

    The stalled note and the Le Bail pass's Rwp first, then rietx's
    diagnostics one line a kind.  ZSM-5 gave 163 "overlap too strongly
    to split" notes, one per group, which reached ``run.log`` only --
    listed in the box they would bury the one that matters, and left
    out the box looked clean when it was not.
    """
    lines: list[tuple[str, bool]] = []
    if getattr(fit, "stalled", False):
        lines.append((fit.stalled_note, True))
    lebail = getattr(fit, "lebail_rwp", None)
    if lebail is not None:
        lines.append((f"Le Bail pass first: Rwp {100 * lebail:.2f} %",
                      False))
    found = list(getattr(fit, "diagnostics", None) or ())
    if not found:
        # a fit made before diagnostics were kept: its notes as they are
        lead = len(lines)
        return lines + [(note, False) for note in
                        dict.fromkeys(fit.notes[lead:])]
    kinds: dict[str, list] = {}
    for code, level, message in found:
        kinds.setdefault(code, []).append((level, message))
    for code, said in kinds.items():
        warns = any(level in ("warning", "error") for level, _m in said)
        if code == OVERLAP_CODE:
            n = len(said)
            lines.append((
                f"{n} reflection group{'s' if n != 1 else ''} "
                f"overlap{'s' if n == 1 else ''} too strongly to split: "
                f"{'its' if n == 1 else 'their'} summed intensit"
                f"{'y is' if n == 1 else 'ies are'} determined, the "
                f"split between the lines is not", warns))
        elif len(said) == 1:
            lines.append((said[0][1], warns))
        else:
            lines.append((f"{said[0][1]} (and {len(said) - 1} more like "
                          f"it)", warns))
    return lines


#: What a result says of a run of zero cycles.
EVALUATED_NOTE = "0 cycles: evaluated at the values shown"


def _status_line(fit) -> str:
    """The result box's last line: the zero cycles it ran, or the
    reason it did not converge, or nothing."""
    if getattr(fit, "evaluated", False):
        return "\n" + EVALUATED_NOTE
    if getattr(fit, "stalled", False):
        return (f"\nstalled: Rwp above the {100 * fit.lebail_rwp:.2f} % "
                f"of its Le Bail fit -- fit this cell by Le Bail")
    return "" if fit.converged else f"\n{fit.status}: not converged"


def _with_esd(value: float, esd: float) -> str:
    """``4.59398(4)``: the esd in the last digit, as a paper writes it."""
    if not esd or not np.isfinite(esd):
        # held by the symmetry: 90, not 90.0000
        return f"{value:g}" if float(value).is_integer() \
            else f"{value:.4f}"
    digits = max(0, min(6, 1 - int(np.floor(np.log10(esd)))))
    scaled = int(round(esd * 10 ** digits))
    if scaled >= 20 and digits > 0:
        digits -= 1
        scaled = int(round(esd * 10 ** digits))
    return f"{value:.{digits}f}({scaled})"


def pawley_report(fit, name: str = "") -> Report:
    rows = tuple(Row.of(*r.hkl, f"{r.d:.5f}", f"{r.two_theta:.4f}",
                        r.multiplicity, f"{r.intensity:.2f}")
                 for r in fit.reflections)
    method = fit.method_name
    return Report(
        title=f"{method}, {name}" if name else method,
        blocks=(fit_curve(fit, f"{method} fit", "reflections"),
                Table(title=f"Reflections ({len(rows)})",
                      columns=REFLECTION_COLUMNS, rows=rows,
                      note=f"Intensities are the {method} fit's, "
                           "multiplicity included, at Kα1.")),
        note=pawley_summary(fit).replace("\n", ".  ")
        + ("  " + "  ".join(fit.notes) if fit.notes else ""))


def _write_reflections(path, fit):
    """TOPAS's ``hkl_Is`` list."""
    lines = ["h,k,l,d,two_theta,multiplicity,intensity"]
    lines += [f"{h},{k},{m},{r.d:.6f},{r.two_theta:.5f},"
              f"{r.multiplicity},{r.intensity:.5f}"
              for r in fit.reflections for h, k, m in [r.hkl]]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ======================================================================
#  WHAT A FIT REFINED
# ======================================================================

#: What each box of a form refined, as ``(rietx path, label, unit)``:
#: the numbers written beside the box once a fit has run.
_SHOWN = {
    "zero": (("instrument.zero_shift", "", "°"),),
    "displacement": (("instrument.geometry.sample_displacement", "",
                      " mm"),),
    "size": (("phases.0.lor_size", "L", "°"),
             ("phases.0.gauss_size", "G", "°²")),
    "strain": (("phases.0.lor_strain", "L", "°"),
               ("phases.0.gauss_strain", "G", "°²")),
    "profile": tuple((f"instrument.profile.{t}", t.upper(), "")
                     for t in "uvwxy"),
    "preferred_axis": (("phases.0.preferred_orientation.r", "r", ""),),
}

#: The per-atom boxes: the label of the atom is the path's middle.
_PER_ATOM = {"biso": "biso", "occupancy": "occ"}


def refined_notes(fit) -> dict[str, str]:
    """``{box: text}``: what a fit refined, to write beside each box
    that freed it -- ``4.594(1)`` beside a cell number, ``L 0.12(1)
    G 0.03(2)`` beside strain broadening.  A box that refined nothing
    has no entry.
    """
    refined = getattr(fit, "refined", None) or {}
    out = {}
    for box, rows in _SHOWN.items():
        words = [f"{label} {_with_esd(*refined[path])}{unit}".strip()
                 for path, label, unit in rows if path in refined]
        if words:
            # three to a line: five profile terms on one ran off the
            # side of the form
            out[box] = "\n".join("   ".join(words[i:i + 3])
                                  for i in range(0, len(words), 3))
    background = [k for k in refined if k.startswith(
        "instrument.background.")]
    if background:
        out["background_terms"] = f"{len(background)} refined"
    for n, name in enumerate(("a", "b", "c", "alpha", "beta", "gamma")):
        path = f"phases.0.cell.{name}"
        if path in refined:
            out[name] = _with_esd(fit.cell[n], fit.cell_esd[n])
    labels = getattr(fit, "atom_labels", ())
    for box, key in _PER_ATOM.items():
        words = []
        for path, (value, esd) in refined.items():
            parts = path.split(".")
            if len(parts) == 5 and parts[2] == "atoms" \
                    and parts[4] == key:
                k = int(parts[3])
                label = labels[k] if k < len(labels) else f"#{k + 1}"
                words.append(f"{label} {_with_esd(value, esd)}")
        if words:
            out[box] = ", ".join(words[:4]) + (
                f" (+{len(words) - 4})" if len(words) > 4 else "")
    moved = getattr(fit, "moved", None)
    if moved is not None and any(".dof." in k for k in refined):
        out["positions"] = f"furthest {moved:.3f} Å"
    return out


# ======================================================================
#  RIETVELD
# ======================================================================

RIETVELD_PARAMS = (
    Param("plan", "Plan", kind="choice", default="",
          choices=(("", "The Refine flags"),
                   ("mccusker_structural", "rietx: McCusker, structural"),
                   ("mccusker_default", "rietx: McCusker, profile"),
                   ("lab_bragg_brentano", "rietx: lab Bragg-Brentano"),
                   ("lab_sample_refine", "rietx: sample on a calibrated "
                                         "instrument")),
          help="What is freed, and in what order.  The Refine flags "
               "-- the workbench's parameter table, a parameters file, "
               "or the boxes -- free in McCusker's order: background "
               "and scale, line positions, cell, widths, then the "
               "atoms.  rietx's own plans ignore the flags, and start "
               "from the values."),
    Param("start", "2θ from", kind="float", default=0.0, minimum=0.0,
          maximum=180.0, decimals=2, suffix=" °",
          help="Where the fit starts (TOPAS start_X).  0 is the start "
               "of the file."),
    Param("finish", "2θ to", kind="float", default=0.0, minimum=0.0,
          maximum=180.0, decimals=2, suffix=" °",
          help="Where it stops (TOPAS finish_X).  0 is the end of the "
               "file."),
    Param("background_terms", "Background terms", kind="int",
          default=8, minimum=1, maximum=30,
          help="Coefficients of the Chebyshev background, TOPAS's bkg "
               "line."),
    Param("background", "Refine the background", kind="bool",
          default=True,
          help="The Chebyshev coefficients.  The scale is always "
               "refined: a Rietveld fit with it held fits nothing."),
    Param("zero", "Refine zero error", kind="bool", default=False,
          help="A constant shift of every line (TOPAS Zero_Error).  "
               "Strongly correlated with specimen displacement."),
    Param("displacement", "Refine specimen displacement", kind="bool",
          default=True,
          help="A shift that falls off as cos θ (TOPAS "
               "Specimen_Displacement).  Not refined for a synchrotron "
               "capillary."),
    Param("cell", "Refine the cell", kind="bool", default=True,
          help="The numbers the space group leaves free, less any held "
               "below."),
    Param("hold", "Hold", kind="text", default="",
          help="Cell numbers held while the rest refine: a b c alpha "
               "beta gamma, separated by commas.  Empty refines every "
               "free one."),
    Param("profile", "Refine the peak shape", kind="bool", default=True,
          help="The instrument's Caglioti U V W and Lorentzian X Y, W "
               "first."),
    Param("size", "Crystallite size broadening", kind="bool",
          default=False,
          help="Lorentzian and Gaussian size terms (TOPAS CS_L, CS_G)."),
    Param("strain", "Strain broadening", kind="bool", default=False,
          help="Lorentzian and Gaussian strain terms (TOPAS Strain_L, "
               "Strain_G)."),
    Param("positions", "Refine atom positions", kind="bool",
          default=True,
          help="Each atom along the directions its site allows: an "
               "atom on a special position stays on it."),
    Param("biso", "Refine displacement parameters", kind="bool",
          default=True,
          help="Biso of each atom (8π²U), or its anisotropic U where "
               "the structure has one."),
    Param("occupancy", "Refine occupancies", kind="bool", default=False,
          help="Off unless the model says a site is partly filled: an "
               "occupancy trades against the displacement parameter "
               "and the scale."),
    Param("preferred_axis", "Preferred orientation", kind="text",
          default="",
          help="The March-Dollase axis as h k l -- 0 0 1 for plates "
               "lying on their c face.  Empty is no texture."),
    *_iteration_params("1e-9", "each stage of the fit runs (TOPAS "
                               "iters), a rietx plan's stages too"),
)


#: The boxes a rietx plan decides for itself: with one chosen they are
#: never read, and a box left live beside it says it is.  The range
#: and the background's order still count, since the plan refines
#: over whatever pattern and background it is handed.
PLAN_DECIDES = ("background", "zero", "displacement", "cell", "hold",
                "profile", "size", "strain", "positions", "biso",
                "occupancy", "preferred_axis")


def rietveld_options(values: dict):
    from xtal.powder.pawley import (
        DEFAULT_ITERATIONS,
        DEFAULT_TOLERANCE,
        parse_hold,
    )
    from xtal.powder.rietveld import RietveldOptions, parse_axis

    start = float(values.get("start", 0.0) or 0.0)
    finish = float(values.get("finish", 0.0) or 0.0)
    return RietveldOptions(
        start=start or None, finish=finish or None,
        background_terms=int(values.get("background_terms", 8)),
        plan=str(values.get("plan", "") or ""),
        background=bool(values.get("background", True)),
        zero=bool(values.get("zero", False)),
        displacement=bool(values.get("displacement", True)),
        cell=bool(values.get("cell", True)),
        hold_cell=parse_hold(values.get("hold", "")),
        profile=bool(values.get("profile", True)),
        size=bool(values.get("size", False)),
        strain=bool(values.get("strain", False)),
        positions=bool(values.get("positions", True)),
        biso=bool(values.get("biso", True)),
        occupancy=bool(values.get("occupancy", False)),
        preferred_axis=parse_axis(values.get("preferred_axis", "")),
        max_iterations=int(values.get("max_iterations",
                                      DEFAULT_ITERATIONS)),
        tolerance=_tolerance(values, DEFAULT_TOLERANCE))


def rietveld_plan_note(values: dict) -> str:
    """What the plan the form names does, stage by stage -- the note
    under the Plan box.  ``""`` without the ``refine`` extra."""
    if not powder.available():
        return ""
    from xtal.powder import bridge

    try:
        options = rietveld_options(values)
    except PowderError:
        # an axis half typed: the note is about the plan, not the axis
        options = rietveld_options({**values, "preferred_axis": ""})
    try:
        radiation = radiation_of(values)
    except PowderError:
        # a synchrotron with its wavelength still to be typed: the note
        # is about the plan, and only asks whether it is a capillary
        radiation = radiation_of({**values, "wavelength": 1.0})
    free = options.free(radiation)
    given = values.get("parameters")
    if _is_set(given):
        free = flagged_boxes(given, radiation, options.preferred_axis)
        free = (free - {"scale"}) | ({"cell"} if options.cell else set())
    return bridge.plan_notes(options.plan, free)


def run_rietveld(job) -> JobResult:
    """Refine the structure; leave ``fit.xy`` and ``refined.cif``.

    Frames go out through ``job.update`` as the fit runs, no more often
    than ``frame_interval`` seconds (the window's preview interval; not
    a parameter of the fit, and negative for none); the refined
    structure is the result's, for the window to commit.
    """
    from xtal.powder.data import PowderStopped
    from xtal.powder.rietveld import rietveld

    values = job.params
    structure = job.structure
    if structure is None or not structure.sites:
        return JobResult.failure("Rietveld needs a structure: open one "
                                 "and refine it from its window")
    try:
        data = _data_of(values)
        radiation = radiation_of(values)
        start, options = _starting(values, rietveld_options(values),
                                   radiation, data, structure)
        _write_parameters(job, "parameters-start.txt", start)
        job.say(f"Rietveld fit of {len(structure.sites)} sites")
        interval = float(values.get("frame_interval", 0.2))
        fit = rietveld(structure, data, radiation, options,
                       parameters=start,
                       on_frame=job.update if interval >= 0 else None,
                       frame_interval=max(interval, 0.0),
                       cancel=job.cancel, folder=job.path)
    except PowderStopped:
        return JobResult.stopped("Rietveld fit stopped")
    except PowderError as exc:
        return JobResult.failure(str(exc))
    for note in fit.notes:
        job.note(note)
    artifacts = []
    if job.folder is not None:
        from xtal.io import write_cif

        artifacts = [_write_fit(job.file("fit.xy"), fit, "Rietveld fit")]
        path = job.file("refined.cif")
        write_cif(fit.structure, path)
        artifacts += [path, _write_parameters(job, "parameters.txt",
                                              fit.parameters)]
        job.note("wrote fit.xy, refined.cif and parameters.txt")
    message = (f"Rietveld Rwp {100 * fit.rwp:.2f} %, GoF {fit.gof:.2f}; "
               f"the furthest atom moved {fit.moved:.3f} Å")
    if fit.evaluated:
        message = (f"Rietveld Rwp {100 * fit.rwp:.2f} %, GoF "
                   f"{fit.gof:.2f} ({EVALUATED_NOTE})")
    elif not fit.converged:
        message += f" ({fit.status}, not converged)"
    return JobResult(message=message, artifacts=tuple(artifacts),
                     report=rietveld_report(fit, data.name), answer=fit)


def rietveld_summary(fit) -> str:
    """The fit's figures, as the result box shows them."""
    names = ("a", "b", "c", "α", "β", "γ")
    cell = "   ".join(
        f"{n} {_with_esd(v, e)}" for n, v, e in
        zip(names, fit.cell, fit.cell_esd, strict=True))
    return (f"Rwp {100 * fit.rwp:.2f} %   Rp {100 * fit.rp:.2f} %   "
            f"Rexp {100 * fit.rexp:.2f} %   GoF {fit.gof:.3f}\n"
            f"{cell}\nthe furthest atom moved {fit.moved:.3f} Å"
            + _status_line(fit))


def rietveld_report(fit, name: str = "") -> Report:
    rows = tuple(Row.of(path, f"{value:.6g}", f"{esd:.2g}" if esd else "")
                 for path, (value, esd) in fit.refined.items())
    return Report(
        title=f"Rietveld, {name}" if name else "Rietveld",
        blocks=(fit_curve(fit, "Rietveld fit", "reflections"),
                Table(title=f"Refined ({len(rows)})",
                      columns=("Parameter", "Value", "esd"), rows=rows)),
        note=rietveld_summary(fit).replace("\n", ".  ")
        + ("  " + "  ".join(fit.notes) if fit.notes else ""))


# ======================================================================
#  AUTOMATIC
# ======================================================================

AUTO_PARAMS = (
    Param("cells", "Pawley the top", kind="int", default=5, minimum=1,
          maximum=20, suffix=" cells",
          help="How many of indexing's leading cells are Pawley fitted."),
    Param("classes", "In each cell's top", kind="int", default=3,
          minimum=1, maximum=10, suffix=" space-group classes",
          help="How many extinction classes of each cell are fitted, "
               "refuted ones left out: a Pawley fit per class, which is "
               "what says whether the absences are real."),
    Param("continue_rietveld", "Continue to Rietveld", kind="bool",
          default=False,
          help="Go on from the ranked table to refine the open "
               "structure, when its cell is a row's to 1 % and 1° and "
               "the pattern refutes none of its space group.  "
               "Unticked, the run stops at the table."),
)


def _prefixed(params, prefix: str, leave=()) -> tuple:
    """A step's parameters under ``prefix``: the automatic run asks the
    Pawley and Rietveld steps' own questions, whose names -- the range,
    the zero -- would otherwise collide with the peak step's."""
    import dataclasses

    return tuple(dataclasses.replace(p, name=prefix + p.name)
                 for p in params if p.name not in leave)


def _unprefixed(values: dict, prefix: str) -> dict:
    return {k[len(prefix):]: v for k, v in values.items()
            if k.startswith(prefix)}


#: Everything ``xtal run pxrd.auto`` takes: the pattern, the peak and
#: index steps' questions as they are, the Pawley and Rietveld steps'
#: under ``pawley_`` and ``rietveld_``, and the run's own.
AUTO_RUN_PARAMS = (
    DATA_PARAMS
    + tuple(p for p in PEAK_PARAMS if p.name != "positions")
    + INDEX_PARAMS + AUTO_PARAMS
    + _prefixed(PAWLEY_PARAMS, "pawley_", ("cell", "space_group",
                                           "hold"))
    + _prefixed(RIETVELD_PARAMS, "rietveld_"))

AUTO_COLUMNS = ("Rank", "Cell", "Lattice", "Space group", "Class", "a",
                "b", "c", "α", "β", "γ", "V (Å³)", "Rwp (%)", "GoF")


def auto_options(values: dict):
    from xtal.powder.auto import AutoOptions
    from xtal.powder.peaks import PeakOptions

    start = float(values.get("start", 0.0) or 0.0)
    finish = float(values.get("finish", 0.0) or 0.0)
    return AutoOptions(
        peaks=PeakOptions(
            start=start or None, finish=finish or None,
            shoulders=bool(values.get("shoulders", True)),
            flag_ghosts=bool(values.get("flag_ghosts", False))),
        index=index_options(values),
        pawley=pawley_options(_unprefixed(values, "pawley_")),
        cells=int(values.get("cells", 5)),
        classes=int(values.get("classes", 3)),
        rietveld=bool(values.get("continue_rietveld", False)),
        rietveld_options=rietveld_options(
            _unprefixed(values, "rietveld_")))


def run_auto(job) -> JobResult:
    """Peaks, index, Pawley the leading cells in their leading classes,
    rank them; leave ``ranked.csv``, and a folder per stage."""
    from xtal.powder.auto import auto

    values = job.params
    structure = job.structure
    try:
        data = _data_of(values)
        radiation = radiation_of(values)
        options = auto_options(values)
        given = values.get("parameters")
        if isinstance(given, str):
            given = _read_parameters(given.strip(), radiation, data,
                                     structure, options.pawley
                                     .background_terms)
        _write_parameters(job, "parameters-start.txt", given)
        interval = float(values.get("frame_interval", 0.2))
        result = auto(data, radiation, options, structure=structure,
                      parameters=given, cancel=job.cancel,
                      say=job.say, folder=job.path,
                      on_frame=job.update if interval >= 0 else None,
                      frame_interval=max(interval, 0.0))
    except PowderError as exc:
        return JobResult.failure(str(exc))
    for note in result.notes:
        job.note(note)
    if result.rietveld_refused:
        job.note(result.rietveld_refused)
    artifacts = []
    if job.folder is not None:
        artifacts.append(_write_ranked(job.file("ranked.csv"), result))
        if result.rietveld is not None:
            from xtal.io import write_cif

            path = job.file("refined.cif")
            write_cif(result.rietveld.structure, path)
            artifacts.append(path)
        job.note("wrote ranked.csv")
    best = result.best
    if best is None:
        message = "no cell was Pawley fitted" if result.cells is None \
            or not result.cells.rows else "every Pawley fit failed"
    else:
        a, b, c = best.fit.cell[:3]
        message = (f"{len(result.rows)} Pawley fits; the best is "
                   f"{best.bravais} {a:.4f} {b:.4f} {c:.4f} Å in "
                   f"{best.fit.space_group}, Rwp "
                   f"{100 * best.rwp:.2f} %")
    if result.rietveld is not None:
        message += (f"; Rietveld Rwp {100 * result.rietveld.rwp:.2f} %, "
                    f"GoF {result.rietveld.gof:.2f}")
    elif result.rietveld_refused:
        message += "; not refined: see the log"
    if result.stopped:
        message = "stopped -- " + message
    return JobResult(message=message, artifacts=tuple(artifacts),
                     report=auto_report(result, data.name),
                     answer=result, cancelled=result.stopped)


def auto_cells(row) -> tuple[str, ...]:
    """A row of the ranked table, as it is written."""
    cell = row.fit.cell if row.fit is not None else row.cell
    a, b, c, alpha, beta, gamma = cell
    rwp = f"{100 * row.rwp:.2f}" if row.fit is not None else "--"
    gof = f"{row.gof:.3f}" if row.fit is not None else row.error
    return (str(row.rank), str(row.cell_rank), row.bravais,
            row.fit.space_group if row.fit is not None
            else row.space_group, row.class_symbol, f"{a:.5f}",
            f"{b:.5f}", f"{c:.5f}", f"{alpha:.3f}", f"{beta:.3f}",
            f"{gamma:.3f}", f"{row.volume:.2f}", rwp, gof)


def auto_report(result, name: str = "") -> Report:
    rows = tuple(Row.of(*auto_cells(row)) for row in result.rows)
    note = ""
    if result.rietveld is not None:
        note = ("Rietveld on the structure, in the cell of row "
                f"{result.rietveld_row.rank}: "
                + rietveld_summary(result.rietveld).replace("\n", ".  "))
    elif result.rietveld_refused:
        note = result.rietveld_refused
    return Report(
        title=f"Automatic, {name}" if name else "Automatic",
        blocks=(Table(title=f"Pawley fits ({len(rows)})",
                      columns=AUTO_COLUMNS, rows=rows,
                      note="Ranked by Rwp; fits within 1 % of each "
                           "other are in indexing's order.  Cell is "
                           "indexing's rank of the cell."),),
        note=note)


def _write_ranked(path, result):
    lines = ["rank,cell_rank,lattice,space_group,class,a,b,c,alpha,"
             "beta,gamma,volume,rwp,gof,folder,error"]
    for row in result.rows:
        texts = auto_cells(row)
        rwp = f"{row.rwp:.5f}" if row.fit is not None else ""
        gof = f"{row.gof:.4f}" if row.fit is not None else ""
        folder = row.folder.name if row.folder is not None else ""
        lines.append(",".join(texts[:12]) + f",{rwp},{gof},{folder},"
                     + row.error.replace(",", ";"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ======================================================================
#  RIETVELD WITH ENERGIES
# ======================================================================

ENERGY_PARAMS = (
    Param("weight", "Energy weight w", kind="float", default=0.1,
          minimum=0.0, maximum=1.0, decimals=3,
          help="How much the energy counts against the pattern: 0 is "
               "the pattern alone, 1 the force field alone.  Each term "
               "is scaled by where it starts and how far it can fall, "
               "so 0.5 is an even split whatever the units."),
    Param("energy_cell", "Let the cell move", kind="bool", default=False,
          help="Refine the cell's free numbers with the atoms, against "
               "both terms -- the energy's pull on them is the engine's "
               "stress.  Off holds the cell where it is."),
    *_iteration_params("1e-6", "of L-BFGS, for the relaxation that "
                               "sets the energy's scale and again for "
                               "the fit", default=500),
    Param("engine", "Engine", kind="choice", default="uff",
          choices=engine_choices,
          help="The energy engine.  In the workbench, choosing one "
               "chooses it in the Force Field panel, where its options "
               "are set."),
)

#: The Rietveld step's boxes that mean nothing here: the atoms and the
#: cell are the energy step's own variables, a plan frees the atoms,
#: and an occupancy is not something a force field has a view on.
_ENERGY_LEAVES = ("plan", "positions", "occupancy", "cell", "hold")

#: Everything ``xtal run pxrd.energy`` takes: the pattern, the step's
#: own questions, and the Rietveld step's boxes under ``rietveld_`` for
#: the fit of the scale, background and peak shape that comes first.
#: The engine's own options arrive as ``engine_options``, as a scan's.
ENERGY_RUN_PARAMS = (DATA_PARAMS + ENERGY_PARAMS
                     + _prefixed(RIETVELD_PARAMS, "rietveld_",
                                 _ENERGY_LEAVES))


def energy_options(values: dict):
    from xtal.powder.energy import FIT_TOLERANCE, EnergyOptions

    boxes = rietveld_options({**_unprefixed(values, "rietveld_"),
                              "positions": False, "cell": False,
                              "occupancy": False, "plan": ""})
    # ``max_steps`` is what the box was called before it was every
    # fitting step's Max iterations
    steps = values.get("max_iterations", values.get("max_steps", 500))
    return EnergyOptions(weight=float(values.get("weight", 0.1)),
                         cell=bool(values.get("energy_cell", False)),
                         max_steps=int(steps),
                         tolerance=_tolerance(values, FIT_TOLERANCE),
                         rietveld=boxes)


def _energy_start(job, values: dict, radiation: Radiation,
                  data: PowderData):
    """``(options, start)`` of a run with energy, the start written
    into the run's folder."""
    options = energy_options(values)
    start, boxes = _starting(values, options.rietveld, radiation, data,
                             job.structure, also=("positions",))
    _write_parameters(job, "parameters-start.txt", start)
    return replace(options, rietveld=boxes), start


#: What each freed group is called in the note that says what a run
#: with energy refines, in the order the fit frees them.
_FREED_WORDS = (("scale", "scale"), ("background", "background"),
                ("zero", "zero error"),
                ("displacement", "specimen displacement"),
                ("profile", "peak shape"),
                ("size", "size broadening"),
                ("strain", "strain broadening"),
                ("biso", "displacement parameters"),
                ("preferred_orientation", "preferred orientation"))


def energy_refines_note(values: dict) -> str:
    """What a run with energy refines, in its two stages -- the note
    under the With energy and Pareto forms.

    What is fitted first is what the parameters flag beyond the atoms,
    or the Rietveld step's boxes when no set is handed over; either
    way it is decided somewhere else, so without this a person
    pressing Refine here could not tell what was being fitted before
    the atoms were asked to move -- or that nothing was.
    """
    from xtal.powder import parameters as ps

    try:
        boxes = energy_options(values).rietveld
    except PowderError:
        boxes = energy_options({**values,
                                "rietveld_preferred_axis": ""}).rietveld
    radiation = radiation_of(values)
    flags = values.get("parameters")
    if not isinstance(flags, ps.ParameterSet):
        flags = ps.defaults({})
        flags.flag_boxes(set(boxes.free(radiation)) | {"positions"})
    flagged = flagged_boxes(flags, radiation, boxes.preferred_axis)
    first = [word for key, word in _FREED_WORDS if key in flagged]
    atoms = [row for row in flags
             if ps.box_of(row.path) == "positions" and not row.held]
    moving = [row for row in atoms if row.refine]
    if not atoms or len(moving) == len(atoms):
        second = "the atom positions"
    elif not moving:
        second = "no atom, since none is flagged"
    else:
        second = (f"the positions of {len(moving)} of the "
                  f"{len(atoms)} atoms flagged")
    second += ", each along the directions its site allows"
    if values.get("energy_cell"):
        second += ", and the cell's free numbers"
    if not first:
        return (f"<b>Nothing is fitted first</b>: the atoms start "
                f"against the scale, background and peak shape as the "
                f"parameters show them.  <b>Then</b>: {second}, against "
                f"the pattern and the energy together.")
    return (f"<b>First</b>, with the atoms and the cell where they are: "
            f"{', '.join(first)}, as the parameters flag them.  "
            f"<b>Then</b>, with those held: {second}, against the "
            f"pattern and the energy together.")


def run_energy(job) -> JobResult:
    """Refine the atoms against the pattern and an energy; leave
    ``fit.xy``, ``refined.cif`` and ``ends.csv``."""
    from xtal.ff.registry import ENGINES as engines
    from xtal.modules.scan import engine_settings
    from xtal.powder.data import PowderStopped
    from xtal.powder.energy import rietveld_with_energy

    values = job.params
    structure = job.structure
    if structure is None or not structure.sites:
        return JobResult.failure("Rietveld with energy needs a "
                                 "structure: open one and refine it "
                                 "from its window")
    engine = str(values.get("engine", "uff") or "uff")
    if engine not in engines:
        return JobResult.failure(f"{engine!r} is not an energy engine")
    settings = engine_settings(job, engine)
    available = engines.get(engine).availability(**settings)
    if not available:
        return JobResult.failure(f"{engines.get(engine).label} cannot "
                                 f"run: {available.reason}")
    label = engines.get(engine).label
    try:
        data = _data_of(values)
        radiation = radiation_of(values)
        options, start = _energy_start(job, values, radiation, data)
        interval = float(values.get("frame_interval", 0.2))
        fit = rietveld_with_energy(
            structure, data, radiation,
            lambda s: engines.build(engine, s, **settings), options,
            parameters=start, engine=label,
            on_frame=job.update if interval >= 0 else None,
            frame_interval=max(interval, 0.0), cancel=job.cancel,
            folder=job.path, say=job.say)
    except PowderStopped:
        return JobResult.stopped("Rietveld with energy stopped")
    except PowderError as exc:
        return JobResult.failure(str(exc))
    except Exception as exc:                        # noqa: BLE001
        # an engine's own refusal -- a missing type, a binary that
        # failed -- is the engine's message, not a crash of the step
        from xtal.ff.api import CalculatorError

        if not isinstance(exc, CalculatorError):
            raise
        return JobResult.failure(f"{label}: {exc}")
    for note in fit.notes:
        job.note(note)
    artifacts = []
    if job.folder is not None:
        from xtal.io import write_cif

        artifacts = [_write_fit(job.file("fit.xy"), fit,
                                "Rietveld with energy")]
        path = job.file("refined.cif")
        write_cif(fit.structure, path)
        artifacts.append(path)
        artifacts.append(_write_ends(job.file("ends.csv"), fit))
        artifacts.append(_write_parameters(job, "parameters.txt",
                                           fit.parameters))
        job.note("wrote fit.xy, refined.cif, ends.csv and "
                 "parameters.txt")
    message = (f"Rietveld with energy, w {fit.weight:g}: Rwp "
               f"{100 * fit.rwp:.2f} %, E {fit.energy:.2f} kcal/mol; "
               f"the furthest atom moved {fit.moved:.3f} Å")
    if fit.evaluated:
        message = (f"Rietveld with energy, w {fit.weight:g}: Rwp "
                   f"{100 * fit.rwp:.2f} %, E {fit.energy:.2f} kcal/mol "
                   f"({EVALUATED_NOTE})")
    elif not fit.converged:
        message += f" ({fit.status}, not converged)"
    return JobResult(message=message, artifacts=tuple(artifacts),
                     report=energy_report(fit, data.name), answer=fit)


ENERGY_COLUMNS = ("", "w", "Rwp (%)", "E (kcal/mol)")


def energy_ends(fit) -> list[tuple[str, ...]]:
    """The rows of the ends table: where the run started, the energy
    alone, and this fit -- the two ends a weight is between, and where
    this one landed."""
    scale = fit.scale

    def row(name, weight, rwp, energy):
        return (name, weight,
                "--" if np.isnan(rwp) else f"{100 * rwp:.2f}",
                "--" if np.isnan(energy) else f"{energy:.3f}")

    return [row("As given", "", scale.rwp, scale.energy),
            row("Energy alone", "1", scale.relaxed_rwp, scale.relaxed),
            row("This fit", f"{fit.weight:g}", fit.rwp, fit.energy)]


def energy_summary(fit) -> str:
    """The fit's figures, as the result box shows them."""
    scale = fit.scale
    engine = fit.engine or "the engine"
    lines = [f"Rwp {100 * fit.rwp:.2f} %   Rp {100 * fit.rp:.2f} %   "
             f"GoF {fit.gof:.3f}",
             f"E {fit.energy:.3f} kcal/mol with {engine}, w "
             f"{fit.weight:g}",
             f"as given: Rwp {100 * scale.rwp:.2f} %, E "
             f"{scale.energy:.3f}"]
    if not np.isnan(scale.relaxed):
        lines.append(f"energy alone: Rwp {100 * scale.relaxed_rwp:.2f} "
                     f"%, E {scale.relaxed:.3f}")
    lines.append(f"the furthest atom moved {fit.moved:.3f} Å")
    return "\n".join(lines) + _status_line(fit)


def energy_report(fit, name: str = "") -> Report:
    rows = tuple(Row.of(path, f"{value:.6g}", f"{esd:.2g}" if esd else "")
                 for path, (value, esd) in fit.refined.items())
    return Report(
        title=f"Rietveld with energy, {name}" if name
        else "Rietveld with energy",
        blocks=(fit_curve(fit, "Rietveld with energy", "reflections"),
                Table(title="The two ends, and this fit",
                      columns=ENERGY_COLUMNS,
                      rows=tuple(Row.of(*r) for r in energy_ends(fit))),
                Table(title=f"Refined ({len(rows)})",
                      columns=("Parameter", "Value", "esd"), rows=rows)),
        note=energy_summary(fit).replace("\n", ".  ")
        + ("  " + "  ".join(fit.notes) if fit.notes else ""))


def _write_ends(path, fit):
    lines = ["point,weight,rwp,energy"]
    for name, weight, rwp, energy in energy_ends(fit):
        lines.append(f"{name},{weight},{rwp},{energy}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ======================================================================
#  PARETO: WHICH WEIGHT
# ======================================================================

PARETO_PARAMS = (
    Param("weights", "Weights", kind="text",
          default="0, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, "
                  "0.9, 1",
          help="The weights to refine at, from 0 (the pattern alone) "
               "to 1 (the energy alone), separated by commas.  Each "
               "starts from the one below it; denser near 0, where a "
               "little energy changes the answer most."),
    Param("energy_cell", "Let the cell move", kind="bool", default=False,
          help="Refine the cell's free numbers with the atoms at every "
               "weight.  Off holds the cell where it is."),
    *_iteration_params("1e-6", "of L-BFGS at each weight.  A point "
                               "that runs out is not converged, and has "
                               "no numbers", minimum=1, default=500),
    Param("engine", "Engine", kind="choice", default="uff",
          choices=engine_choices,
          help="The energy engine.  In the workbench, choosing one "
               "chooses it in the Force Field panel, where its options "
               "are set."),
)

#: Everything ``xtal run pxrd.pareto`` takes -- the With energy step's
#: shape, a list of weights in place of the one.
PARETO_RUN_PARAMS = (DATA_PARAMS + PARETO_PARAMS
                     + _prefixed(RIETVELD_PARAMS, "rietveld_",
                                 _ENERGY_LEAVES))

PARETO_COLUMNS = ("w", "Rwp (%)", "E (kcal/mol)", "Front", "Moved (Å)",
                  "Status")


def pareto_rows(result) -> list[tuple[str, ...]]:
    """The points table: one row a weight, the front and the knee
    marked, an unconverged point with no numbers."""
    on, bend = set(result.front), result.knee
    rows = []
    for k, point in enumerate(result.points):
        fit = point.fit
        mark = "knee" if k == bend else "yes" if k in on else ""
        rows.append((
            f"{point.weight:g}",
            "--" if np.isnan(point.rwp) else f"{100 * point.rwp:.3f}",
            "--" if np.isnan(point.energy) else f"{point.energy:.3f}",
            mark, "" if fit is None else f"{fit.moved:.3f}",
            point.status))
    return rows


def pareto_summary(result) -> str:
    """What the sweep found, as the result box shows it."""
    done = len(result.points)
    lines = [f"{done} weights refined"
             + (", stopped" if result.stopped else "")]
    holes = sum(1 for p in result.points if not p.converged)
    if holes:
        lines.append(f"{holes} did not converge and have no numbers")
    bend = result.knee
    if bend is not None:
        point = result.points[bend]
        lines.append(f"suggested weight {point.weight:g}: Rwp "
                     f"{100 * point.rwp:.2f} %, E {point.energy:.3f} "
                     f"kcal/mol")
    else:
        lines.append("no knee: the front has fewer than three points "
                     "or does not bend")
    return "\n".join(lines)


def pareto_report(result, name: str = "") -> Report:
    """The front as a curve -- Rwp against the energy, every point, the
    front and the knee -- and the table of points.  A point on the
    curve opens its structure."""
    points = result.points
    order = sorted(range(len(points)),
                   key=lambda k: (np.nan_to_num(points[k].energy,
                                                nan=np.inf),
                                  points[k].weight))
    x = np.array([points[k].energy for k in order])
    rwp = np.array([100 * points[k].rwp for k in order])
    on, bend = set(result.front), result.knee
    front_y = np.array([rwp[j] if k in on else np.nan
                        for j, k in enumerate(order)])
    knee_y = np.array([rwp[j] if k == bend else np.nan
                       for j, k in enumerate(order)])
    paths = tuple(points[k].path for k in order)
    blocks = []
    if len(points) > 1:
        blocks.append(Curve(
            title="Rwp against energy", x=x, y=rwp,
            x_label="E (kcal/mol)", y_label="every weight",
            series=(("front", front_y), ("knee", knee_y)),
            normalised=False, paths=(paths, paths, paths),
            note="Each point is one weight; the front is the points no "
                 "other beats on both, and the knee is where it bends "
                 "most.  Click a point to open its structure."))
    blocks.append(Table(title=f"Weights ({len(points)})",
                        columns=PARETO_COLUMNS,
                        rows=tuple(Row.of(*r)
                                   for r in pareto_rows(result))))
    return Report(title=f"Pareto, {name}" if name else "Pareto",
                  blocks=tuple(blocks),
                  note=pareto_summary(result).replace("\n", ".  "))


class _ParetoFiles:
    """A CIF and a ``points.csv`` row per weight, written as it
    finishes -- a sweep is a run to leave overnight, as a scan is."""

    def __init__(self, job):
        self.job, self.artifacts = job, []
        self._csv = None
        if job.folder is not None:
            self._csv = job.file("points.csv").open("w",
                                                    encoding="utf-8")
            self._csv.write("weight,rwp,energy,converged,steps,moved,"
                            "status,file\n")
            self._csv.flush()

    def wrote(self, point) -> None:
        from xtal.io import FORMATS

        fit = point.fit
        name = f"w-{point.weight:.3f}.cif"
        rwp = "" if np.isnan(point.rwp) else f"{point.rwp:.6f}"
        energy = "" if np.isnan(point.energy) else f"{point.energy:.6f}"
        self.job.say(f"w = {point.weight:g}: Rwp "
                     f"{100 * fit.rwp:.2f} %, E {fit.energy:.3f}"
                     + ("" if point.converged else " (not converged)"))
        if self._csv is None:
            return
        path = self.job.file(name)
        # with the bonds the fit was scored over, as a scan's point is
        FORMATS.write(fit.structure, path, perception=True)
        point.path = str(path)
        self.artifacts.append(path)
        self._csv.write(f"{point.weight:g},{rwp},{energy},"
                        f"{point.converged},{fit.steps},{fit.moved:.6f},"
                        f"{fit.status.replace(',', ';')},{name}\n")
        self._csv.flush()

    def close(self, report=None) -> None:
        """Close ``points.csv``, and keep ``report`` beside it."""
        if self._csv is None:
            return
        self._csv.close()
        if report is None:
            self.artifacts.insert(0, self.job.file("points.csv"))
            return
        path = self.job.file(REPORT_NAME)
        save_report(report, path)
        self.artifacts[:0] = [path, self.job.file("points.csv")]
        self.job.note("wrote points.csv, report.json and one CIF per "
                      "weight")


def run_pareto(job) -> JobResult:
    """Refine at every weight; leave a CIF and a ``points.csv`` row per
    weight as each finishes, and the front as ``report.json``."""
    from xtal.ff.registry import ENGINES as engines
    from xtal.modules.scan import engine_settings
    from xtal.powder.data import PowderStopped
    from xtal.powder.pareto import parse_weights, sweep

    values = job.params
    structure = job.structure
    if structure is None or not structure.sites:
        return JobResult.failure("a weight sweep needs a structure: "
                                 "open one and refine it from its "
                                 "window")
    engine = str(values.get("engine", "uff") or "uff")
    if engine not in engines:
        return JobResult.failure(f"{engine!r} is not an energy engine")
    settings = engine_settings(job, engine)
    available = engines.get(engine).availability(**settings)
    if not available:
        return JobResult.failure(f"{engines.get(engine).label} cannot "
                                 f"run: {available.reason}")
    label = engines.get(engine).label
    files = _ParetoFiles(job)
    try:
        weights = parse_weights(str(values.get("weights", "")))
        data = _data_of(values)
        radiation = radiation_of(values)
        options, start = _energy_start(job, values, radiation, data)
        interval = float(values.get("frame_interval", 0.2))
        result = sweep(
            structure, data, radiation,
            lambda s: engines.build(engine, s, **settings), options,
            weights, parameters=start, engine=label,
            on_point=files.wrote,
            on_frame=job.update if interval >= 0 else None,
            frame_interval=max(interval, 0.0), cancel=job.cancel,
            folder=job.path, say=job.say)
    except PowderStopped:
        files.close()
        return JobResult.stopped("the weight sweep stopped before its "
                                 "first point")
    except PowderError as exc:
        files.close()
        return JobResult.failure(str(exc))
    except Exception as exc:                        # noqa: BLE001
        from xtal.ff.api import CalculatorError

        files.close()
        if not isinstance(exc, CalculatorError):
            raise
        return JobResult.failure(f"{label}: {exc}")
    report = pareto_report(result, data.name)
    files.close(report)
    written = _write_parameters(job, "parameters.txt", result.parameters)
    if written is not None:
        files.artifacts.append(written)
    bend = result.knee
    message = f"{len(result.points)} of {len(weights)} weights refined"
    if bend is not None:
        point = result.points[bend]
        message += (f"; the knee is w {point.weight:g}, Rwp "
                    f"{100 * point.rwp:.2f} %, E {point.energy:.2f} "
                    f"kcal/mol")
    if result.stopped:
        message = "stopped -- " + message
    return JobResult(message=message, artifacts=tuple(files.artifacts),
                     report=report, answer=result,
                     cancelled=result.stopped)


# ======================================================================
#  THE ENTRIES
# ======================================================================

#: The one listed entry: the window, opened by the shell's action of
#: this name.  ``shell`` was the Force Field panel's alone, for a live
#: plot, a preview that moves the atoms and one undo step at the end;
#: a Rietveld run is those three things again.
REFINE = Action(
    name="refine", label="Refine against a measured pattern...",
    tip="Open the refinement workbench: fit peaks, index, and refine "
        "against a measured .xy pattern",
    shell="refine_workbench", needs_structure=False,
    check=powder.availability)

STEPS = (
    Action(name="peaks", label="Fit peaks",
           tip="Fit every line in a measured pattern",
           params=DATA_PARAMS + PEAK_PARAMS, run=run_peaks,
           needs_structure=False, listed=False,
           check=powder.availability),
    Action(name="refine_peaks", label="Refine peaks",
           tip="Refine the lines in use together over a Chebyshev "
               "background",
           params=DATA_PARAMS + PEAK_PARAMS + REFINE_PEAK_PARAMS,
           run=run_refine_peaks, needs_structure=False, listed=False,
           check=powder.availability),
    Action(name="index", label="Index",
           tip="Find the unit cells that explain the fitted lines",
           params=DATA_PARAMS + PEAK_PARAMS + INDEX_PARAMS,
           run=run_index, needs_structure=False, listed=False,
           check=powder.availability),
    Action(name="pawley", label="Pawley",
           tip="Fit a cell and space group to the whole pattern",
           params=DATA_PARAMS + PAWLEY_PARAMS + (PARAMETERS_PARAM,),
           run=run_pawley,
           needs_structure=False, listed=False,
           check=powder.availability),
    Action(name="auto", label="Automatic",
           tip="Peaks, indexing and a Pawley fit of every leading cell "
               "and space group, ranked -- and on into Rietveld when "
               "asked",
           params=AUTO_RUN_PARAMS + (PARAMETERS_PARAM,), run=run_auto,
           needs_structure=False, listed=False,
           check=powder.availability),
    Action(name="rietveld", label="Rietveld",
           tip="Refine a structure's atoms against the whole pattern",
           params=DATA_PARAMS + RIETVELD_PARAMS + (PARAMETERS_PARAM,),
           run=run_rietveld,
           listed=False, check=powder.availability),
    Action(name="energy", label="Rietveld with energy",
           tip="Refine a structure's atoms against the pattern and a "
               "force field at once, the weight between them yours",
           params=ENERGY_RUN_PARAMS + (PARAMETERS_PARAM,),
           run=run_energy, listed=False,
           check=powder.availability),
    Action(name="pareto", label="Pareto",
           tip="Refine with energy at a list of weights, and suggest "
               "the one where the fit and the energy trade best",
           params=PARETO_RUN_PARAMS + (PARAMETERS_PARAM,),
           run=run_pareto, listed=False,
           check=powder.availability),
)

#: What each step's own form shows in the workbench: the pattern and
#: radiation are shown once above the steps, and indexing reads the
#: peaks the Peaks step fitted, so neither is asked again.
#: The peak form leaves out "Fit only at": the workbench places lines
#: by hand and refines them instead, and ``xtal run`` keeps it.
#: The range a run with energy fits over, asked on its own page in the
#: workbench rather than only on Rietveld's: ``xtal run`` takes it as
#: ``rietveld_start`` / ``rietveld_finish``, which is what the
#: workbench hands on.
ENERGY_RANGE_PARAMS = tuple(p for p in RIETVELD_PARAMS
                            if p.name in ("start", "finish"))

STEP_PARAMS = {"peaks": tuple(p for p in PEAK_PARAMS
                              if p.name != "positions")
               + REFINE_PEAK_PARAMS,
               "index": INDEX_PARAMS,
               "pawley": PAWLEY_PARAMS,
               "rietveld": RIETVELD_PARAMS,
               "energy": ENERGY_RANGE_PARAMS + ENERGY_PARAMS,
               "pareto": ENERGY_RANGE_PARAMS + PARETO_PARAMS,
               "auto": AUTO_PARAMS}
