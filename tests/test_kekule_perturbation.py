"""A file with a hydrogen missing, half there or split, with an ion
at half occupancy, or with any other atom split, is still drawn with
no charge it does not give.

Fifteen species (``tests/data/kekule_perturbation.json``: P1
coordinates in a 30 A cube and the charges written for them as they
are) are each read from a CIF in every way a refinement leaves them:
one hydrogen deleted, all those on one O or N, one at half occupancy,
one split over two half sites, every site at half occupancy, each
ion at half occupancy or split over two half sites, and each other
end atom, and each C, N or O between two others, split over two half
sites.  Whatever the cell's chemistry writes is the species' own
charges or no guessed charge at all.  A guess made without the half
hydrogen once handed a hydroxide's -1 to the balance, which made
chromium(II); one made over a half sulfate made copper(I); one over a
nitrile N split in two gave each half a C=N and N-, and made the
iron of [Fe(MeCN)6]Cl2 iron(III); one over a sulfate O split in two,
its halves first in the file, gave each half an S=O and made the
whole oxygens O-.
"""

import json
import math
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from xtal.core import bonding, kekule
from xtal.io import cdxml
from xtal.io.cif_reader import read_cif_string

SPECIES = json.loads((Path(__file__).parent / "data"
                      / "kekule_perturbation.json").read_text())


def _read(rows):
    """``rows`` of ``(element, xyz, occupancy)`` as a P1 CIF, read."""
    lines = ["data_x", "_symmetry_space_group_name_H-M 'P 1'"]
    lines += [f"_cell_length_{a} 30" for a in "abc"]
    lines += [f"_cell_angle_{a} 90" for a in ("alpha", "beta", "gamma")]
    lines += ["loop_", "_atom_site_label", "_atom_site_type_symbol",
              "_atom_site_fract_x", "_atom_site_fract_y",
              "_atom_site_fract_z", "_atom_site_occupancy"]
    lines += [f"{e}{i} {e} " + " ".join(f"{x / 30 % 1:.8f}" for x in xyz)
              + f" {occupancy:g}"
              for i, (e, xyz, occupancy) in enumerate(rows)]
    return read_cif_string("\n".join(lines) + "\n")


def _bonds(structure, mapping):
    """The bonds perceived, by the species' own atoms."""
    return sorted(tuple(sorted((mapping[b.i], mapping[b.j])))
                  for b in bonding.graph(structure).bonds)


def _variants(name):
    """``(kind, rows, mapping)``: the species as read, and every way of
    leaving its hydrogens and ions out; ``mapping`` gives each row's
    atom in the species."""
    data = SPECIES[name]
    elements = data["atoms"].split()
    xyz = np.array(data["xyz"], float)
    rows = [(e, x, 1.0) for e, x in zip(elements, xyz, strict=True)]
    n = len(rows)
    near = [[] for _ in range(n)]
    for i, j in _bonds(_read(rows), list(range(n))):
        near[i].append(j)
        near[j].append(i)
    label = list(elements)
    for _ in range(4):
        label = [label[a] + "(" + ",".join(sorted(label[b]
                                                  for b in near[a])) + ")"
                 for a in range(n)]
    hydrogens = [h for h in range(n) if elements[h] == "H"
                 and label[h] not in {label[g] for g in range(h)}]

    def without(gone):
        keep = [a for a in range(n) if a not in gone]
        return [rows[a] for a in keep], keep

    yield "as read", rows, list(range(n))
    for h in hydrogens:
        yield f"H{h} deleted", *without({h})
        yield f"H{h} at half occupancy", [
            r if a != h else (r[0], r[1], 0.5)
            for a, r in enumerate(rows)], list(range(n))
        x = near[h][0]
        others = [y for y in near[x] if y != h]
        axis = (xyz[x] - xyz[others].mean(axis=0) if others
                else np.cross(xyz[h] - xyz[x], (0.3, 0.5, 0.8)))
        axis /= np.linalg.norm(axis)
        arm = xyz[h] - xyz[x]

        def split(t, h=h, x=x, arm=arm, axis=axis):
            ends = [xyz[x] + arm * math.cos(u) + np.cross(axis, arm)
                    * math.sin(u) + axis * (axis @ arm) * (1 - math.cos(u))
                    for u in (t, -t)]
            return [r if a != h else (r[0], ends[0], 0.5)
                    for a, r in enumerate(rows)] + [("H", ends[1], 0.5)]
        # Two half hydrogens close enough to be bonded to each other
        # are not a disorder anyone refines.
        yield f"H{h} split over two half sites", next(
            split(t) for t in (0.6, 0.45, 0.8, 0.35, 1.0)
            if (h, h) not in _bonds(_read(split(t)), list(range(n)) + [h])
        ), list(range(n)) + [h]
    def turn(arm, axis, t):
        return (arm * math.cos(t) + np.cross(axis, arm) * math.sin(t)
                + axis * (axis @ arm) * (1 - math.cos(t)))

    parent = Counter(_bonds(_read(rows), list(range(n))))
    for h in range(n):
        held = [x for x in near[h] if not kekule.is_metal(elements[x])]
        if (elements[h] == "H" or kekule.is_metal(elements[h])
                or label[h] in {label[g] for g in range(h)} or not held
                or len(held) > 1 and elements[h] not in ("C", "N", "O")):
            continue
        if len(held) == 1:
            arm = xyz[h] - xyz[held[0]]
            axis = np.cross(arm, (0.3, 0.5, 0.8))
            axis /= np.linalg.norm(axis)
            ends = [[xyz[held[0]] + turn(arm, axis, math.radians(s * t))
                     for s in (1, -1)] for t in (6, 10, 15, 4)]
        else:
            arms = xyz[held] - xyz[h]
            normal = (np.cross(arms[0], arms[1]) if len(held) == 2
                      else np.linalg.svd(arms - arms.mean(axis=0))[2][-1])
            if np.linalg.norm(normal) < 1e-3:
                normal = np.cross(arms[0], (0.3, 0.5, 0.8))
            normal /= np.linalg.norm(normal)
            ends = [[xyz[h] + s * d * normal for s in (1, -1)]
                    for d in (0.2, 0.15, 0.3, 0.1)]
        # The two halves bonded to each other, or one of them missing a
        # bond, is not the disorder meant.
        want = parent + Counter(b for b in parent if h in b)
        split = next(
            split for pair in ends
            for split in [[r if a != h else (r[0], pair[0], 0.5)
                           for a, r in enumerate(rows)]
                          + [(elements[h], pair[1], 0.5)]]
            if Counter(_bonds(_read(split), list(range(n)) + [h])) == want)
        kind = f"heavy {elements[h]}{h} split over two half sites"
        yield kind + ", last", split, list(range(n)) + [h]
        # The same file with the two halves before every other site:
        # which sulfate O took the doubles once followed the order.
        front = [h, n] + [a for a in range(n) if a != h]
        yield kind + ", first", [split[a] for a in front], [
            h, h] + front[2:]
    for a in range(n):
        held = {b for b in near[a] if elements[b] == "H"}
        if elements[a] in ("O", "N") and len(held) > 1:
            yield f"every H on {elements[a]}{a} deleted", *without(held)
    yield "every site at half occupancy", [
        (e, x, 0.5) for e, x, _o in rows], list(range(n))
    parts, seen = [], set()
    for a in range(n):
        if a not in seen:
            part, stack = set(), [a]
            while stack:
                b = stack.pop()
                if b not in part:
                    part.add(b)
                    stack += near[b]
            seen |= part
            parts.append(sorted(part))
    for part in parts if len(parts) > 1 else ():
        half = [r if a not in part else (r[0], r[1], 0.5)
                for a, r in enumerate(rows)]
        yield f"ion {part[0]} at half occupancy", half, list(range(n))
        def gap(d, part=part):
            apart = xyz[part][:, None] + d - xyz[None]
            return np.linalg.norm(apart - 30 * np.round(apart / 30),
                                  axis=2).min()
        shift = next(d for d in np.vstack([size * np.vstack([np.eye(3),
                                                             -np.eye(3)])
                                           for size in (6, 9, 12, 15)])
                     if gap(d) > 2.6)
        yield f"ion {part[0]} split over two half sites", half + [
            (elements[a], xyz[a] + shift, 0.5) for a in part], \
            list(range(n)) + part


@pytest.mark.parametrize("name", sorted(SPECIES))
def test_a_missing_or_partly_occupied_atom_never_writes_a_wrong_charge(
        name):
    """Each variant's written charges are the species' own, or no
    guessed charge.  A hydrogen split over two half sites, a whole cell
    at half occupancy and an ion split over two half sites keep them --
    unless they rest on a metal state taken from the balance, which is
    never taken over a charge on a partly occupied site.  A hydrogen at
    half occupancy that decides a charge leaves it unknown, or the
    metal's state not taken from the balance, and said; so does any
    other atom split where it could take a pi bond."""
    data = SPECIES[name]
    want = [0] * len(data["atoms"].split())
    for item in data["charges"].split():
        atom, charge = item.split(":")
        want[int(atom)] = int(charge)
    parent = None
    for kind, rows, mapping in _variants(name):
        structure = _read(rows)
        bonds = _bonds(structure, mapping)
        if parent is None:
            parent = set(bonds)
        assert set(bonds) == {b for b in parent
                              if b[0] in mapping and b[1] in mapping}, kind
        cell = cdxml.cell_chemistry(structure)
        got = [q or 0 for q in cell.charges]
        own = got == [want[a] for a in mapping]
        assert own or not any(got), (kind, got)
        kept = ("split" in kind and "heavy" not in kind
                or "every site" in kind
                ) and not (data["balance"] and "H" not in kind)
        assert own or not kept, kind
        if "half occupancy" in kind and kind.startswith("H"):
            assert own or cell.unresolved or cell.withheld, kind
        # Which O of a split sulfate holds the doubles is not read.
        if kind.startswith("heavy O") and any(
                data["atoms"].split()[x] in ("S", "P")
                for pair in parent if int(kind.split()[1][1:]) in pair
                for x in pair):
            assert not any(got) and cell.unresolved, kind
        if kind.startswith("ion") and "half occupancy" in kind:
            assert not any(got) and cell.unbalanced, kind


def test_a_split_sulfate_oxygen_leaves_iron_ii_sulfate_unknown():
    """[Fe(H2O)6]SO4 with a sulfate O split over two half sites, the
    halves last in the file or before every other site, writes no
    charge.  With them first, each half once took an S=O, the three
    whole oxygens became O- and the iron was written iron(III)."""
    SPECIES["[Fe(H2O)6]SO4"] = dict(SPECIES["[Cu(H2O)6]SO4"], atoms=SPECIES[
        "[Cu(H2O)6]SO4"]["atoms"].replace("Cu", "Fe"))
    try:
        variants = list(_variants("[Fe(H2O)6]SO4"))
    finally:
        del SPECIES["[Fe(H2O)6]SO4"]
    elements = [e for e, _x, _o in variants[0][1]]
    on_sulfur = {a for pair in _bonds(_read(variants[0][1]),
                                      range(len(elements)))
                 if "S" in (elements[pair[0]], elements[pair[1]])
                 for a in pair}
    splits = [(kind, rows) for kind, rows, _m in variants
              if kind.startswith("heavy O")
              and int(kind.split()[1][1:]) in on_sulfur]
    assert {kind.rsplit(", ")[-1] for kind, _r in splits} == {"last",
                                                              "first"}
    for kind, rows in splits:
        cell = cdxml.cell_chemistry(_read(rows))
        assert not any(cell.charges) and cell.unresolved, kind
