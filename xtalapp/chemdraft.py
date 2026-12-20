"""
xtalapp.chemdraft
=================
File > Send to ChemDraft, and Send .cif to ChemDraft, which waits on
a ChemDraft release.

Presentation only: where ChemDraft is, its version, the gates and the
launch are :mod:`xtal.chemdraft`.  What is here is the greying -- an
entry ChemDraft cannot take yet is **greyed with the reason as its
tooltip and status line, never hidden** -- and writing each file into
``<entry>/chemdraft/``, beside the structure it came from, so
ChemDraft's *Send back* has a real folder to point at.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from xtal import chemdraft

#: The two File entries, and what each sends.
ACTIONS = {"send_chemdraft": "cdxml",
           "send_chemdraft_cif": "cif"}


def locate(window) -> chemdraft.ChemDraft | None:
    """The ChemDraft Preferences names, or an ordinary install's."""
    return chemdraft.find_chemdraft(
        window.settings.path_setting(chemdraft.SETTING))


def refresh_actions(window) -> None:
    """Enable each send ChemDraft can take, and say why of the rest.

    Asked when the tab changes and whenever File opens, so installing
    ChemDraft or naming it in Preferences lights the entries up with
    no restart.  A file stat and a plist read: cheap enough for both.
    """
    found = locate(window)
    has_document = window.current_document() is not None
    tips = window.__dict__.setdefault("_chemdraft_tips", {})
    for key, kind in ACTIONS.items():
        action = window.actions_.get(key)
        if action is None:
            continue
        tips.setdefault(key, action.toolTip())
        reason = chemdraft.gate(kind, found)
        action.setEnabled(has_document and not reason)
        tip = reason or tips[key]
        action.setToolTip(tip)
        action.setStatusTip(tip)


def folder_for(document) -> Path | None:
    """``<entry>/chemdraft/``, or beside the file for a document with
    no entry; ``None`` for one with neither."""
    if document.entry is not None:
        return document.entry.path / "chemdraft"
    if document.path is not None:
        return Path(document.path).parent / "chemdraft"
    return None


def report(window, said: str) -> None:
    """What an export to ChemDraw or ChemDraft wrote and left out, in
    the notice bar.

    The status line is gone in seconds, and what it said -- a cell
    that does not balance, hydrogens the file left out, a disorder
    drawn all at once -- is what ChemDraft then flags on the drawing,
    and was taken for ChemDraft's mistake.
    """
    notice = getattr(window, "notice", None)
    if notice is None:
        window.show_message(said)
        return
    window.show_message(said.split(":", 1)[0].split(";", 1)[0])
    notice.show_notice(said)


def _stem(document) -> str:
    return (document.path.stem if document.path is not None
            else str(document.structure.meta.get("title")
                     or "structure"))


def fresh_name(folder: Path, stem: str, suffix: str) -> Path:
    """``<stem>.<suffix>`` in ``folder``, or the first of ``<stem>-2``,
    ``<stem>-3``... not there yet.

    Every send is a new file: the last one may have been opened in
    ChemDraft, edited and saved, and writing over it would lose that
    work without a word.
    """
    target = folder / f"{stem}.{suffix}"
    n = 1
    while target.exists():
        n += 1
        target = folder / f"{stem}-{n}.{suffix}"
    return target


def send(window, kind: str) -> Path | None:
    """Write ``kind`` for the document in front and open it with
    ChemDraft.  Returns what was written, for a test to read."""
    document = window.current_document()
    if document is None:
        return None
    found = locate(window)
    reason = chemdraft.gate(kind, found)
    if reason:
        window.show_message(reason)
        return None
    folder = folder_for(document)
    if folder is None:
        window.show_message("save the structure first: ChemDraft is "
                            "sent a file beside it")
        return None
    target = fresh_name(folder, _stem(document), kind)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        said = _WRITERS[kind](window, document, target)
    except (ValueError, OSError) as exc:
        QMessageBox.warning(window, "Could not send to ChemDraft",
                            str(exc))
        return None
    if said is None:
        return None
    try:
        chemdraft.launch(found, target)
    except OSError as exc:
        QMessageBox.warning(window, "Could not open ChemDraft",
                            str(exc))
        return None
    report(window, f"sent {target.name} to ChemDraft{said}")
    window.refresh_workspace()
    return target


def _write_cdxml(window, document, target) -> str | None:
    viewport = window.current_viewport()
    if viewport is None or not hasattr(viewport, "save_cdxml"):
        window.show_message("there is no view to send")
        return None
    # No wedges, whatever the dialog last chose: ChemDraft reads a
    # wedge as stereochemistry, and here it only says which end of a
    # bond is nearer.
    from dataclasses import replace
    options = replace(drawing_options(window, document), wedges=False)
    viewport.save_cdxml(target, options=options)
    summary = getattr(viewport, "last_summary", None)
    return f": {summary.text}" if summary is not None else ""


def _write_cif(window, document, target) -> str:
    from xtal.io import exchange
    exchange.write_for_chemdraft(document.structure, target,
                                 view=view_of(window, document))
    left_out = exchange.left_out(document.structure)
    return f"; left out {left_out}" if left_out else ""


def drawing_options(window, document, chosen=None):
    """How a CDXML of ``document`` is drawn: ``chosen``, or the last
    choice made in Export to ChemDraw's dialog, in the colours of the
    document's own view.

    The colours are ``ViewSettings.color_for``'s, so an element
    coloured by hand is written in its colour; they are added here and
    never kept with the choice.
    """
    from dataclasses import replace
    if chosen is None:
        chosen = window.settings.chemdraw_options
    elements = {site.element for site in document.structure.sites}
    colors = {e: tuple(int(v) for v in document.view.color_for(e))
              for e in elements}
    return replace(chosen, element_colors=colors)


def view_of(window, document):
    """The window's camera as the file's ``exchange.View``, or ``None``
    for a viewport with no camera -- the stub most widget tests use."""
    from xtal.io import exchange
    viewport = window.current_viewport()
    if viewport is None or not hasattr(viewport, "camera_state"):
        return None
    direction, up, parallel = viewport.camera_state()
    return exchange.view_of(document.structure.lattice, direction, up,
                            parallel)


_WRITERS = {"cdxml": _write_cdxml, "cif": _write_cif}
