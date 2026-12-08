"""
xtalapp.chemdraft
=================
File > Send to ChemDraft, and the two sends waiting on a ChemDraft
release.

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

#: The three File entries, and what each sends.
ACTIONS = {"send_chemdraft": "cdxml",
           "send_chemdraft_xyz": "xyz",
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


def _stem(document) -> str:
    return (document.path.stem if document.path is not None
            else str(document.structure.meta.get("title")
                     or "structure"))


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
    target = folder / f"{_stem(document)}.{kind}"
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
    window.show_message(f"sent {target.name} to ChemDraft{said}")
    window.refresh_workspace()
    return target


def _write_cdxml(window, document, target) -> str | None:
    viewport = window.current_viewport()
    if viewport is None or not hasattr(viewport, "save_cdxml"):
        window.show_message("there is no view to send")
        return None
    viewport.save_cdxml(target)
    summary = getattr(viewport, "last_summary", None)
    return f": {summary.text}" if summary is not None else ""


def _write_xyz(window, document, target) -> str:
    atoms = sorted(document.selection.atoms) or None
    text, found = chemdraft.xyz_for(
        document.structure, atoms,
        comment=f"{_stem(document)} from Crystal Builder")
    if not found.n_atoms:
        raise ValueError("there are no atoms to send")
    from xtal.io.atomic import write_text
    write_text(target, text)
    said = f"; {found.n_atoms} atoms"
    if atoms is not None:
        said += ", the selection"
    if found.markers:
        said += f", {found.markers} markers left out"
    if found.periodic_pieces:
        said += (f", {found.periodic_pieces} periodic piece"
                 f"{'s' if found.periodic_pieces != 1 else ''} as cut")
    return said


def _write_cif(window, document, target) -> str:
    from xtal.io import exchange
    exchange.write_for_chemdraft(document.structure, target,
                                 view=view_of(window, document))
    left_out = exchange.left_out(document.structure)
    return f"; left out {left_out}" if left_out else ""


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


_WRITERS = {"cdxml": _write_cdxml, "xyz": _write_xyz,
            "cif": _write_cif}
