from pathlib import Path

import ase
import ase.io
import ase.neighborlist
import numpy as np

try:
    from ase.utils import natural_cutoffs
except Exception as e:
    e
    from ase.neighborlist import natural_cutoffs

from .log import logger
from .metadata import infer_endpoint_metadata, parse_metadata_lines

# Metal species.
METAL_LIKE = [
    "Li",
    "Be",
    "B",
    "Na",
    "Mg",
    "Al",
    "Si",
    "K",
    "Ca",
    "Sc",
    "Ti",
    "V",
    "Cr",
    "Mn",
    "Fe",
    "Co",
    "Ni",
    "Cu",
    "Zn",
    "Ga",
    "Ge",
    "As",
    "Rb",
    "Sr",
    "Y",
    "Zr",
    "Nb",
    "Mo",
    "Tc",
    "Ru",
    "Rh",
    "Pd",
    "Ag",
    "Cd",
    "In",
    "Sn",
    "Sb",
    "Te",
    "Cs",
    "Ba",
    "La",
    "Ce",
    "Pr",
    "Nd",
    "Pm",
    "Sm",
    "Eu",
    "Gd",
    "Tb",
    "Dy",
    "Ho",
    "Er",
    "Tm",
    "Yb",
    "Lu",
    "Hf",
    "Ta",
    "W",
    "Re",
    "Os",
    "Ir",
    "Pt",
    "Au",
    "Hg",
    "Tl",
    "Pb",
    "Bi",
    "Po",
    "Fr",
    "Ra",
    "Ac",
    "Th",
    "Pa",
    "U",
    "Np",
    "Pu",
    "Am",
    "Cm",
    "Bk",
    "Cf",
    "Es",
    "Fm",
    "Md",
    "No",
    "Lr",
]

def bound_values(x, eps=1e-4):
    """Move values numerically indistinguishable from 0 or 1 inside the cell."""
    x = np.where(np.abs(x - 0) < eps, np.full_like(x, 0 + eps), x)
    x = np.where(np.abs(x - 1) < eps, np.full_like(x, 1 - eps), x)

    return x


def covalent_neighbor_list(
    atoms, scale=1.2, neglected_species=[], neglected_indices=[]
):
    cutoffs = natural_cutoffs(atoms)
    cutoffs = [scale * c for c in cutoffs]
    # Remove radii to neglect them.
    species_indices = [
        i for i, a in enumerate(atoms) if a.symbol in neglected_species
    ]

    for i in neglected_indices + species_indices:
        cutoffs[i] = 0.0

    return ase.neighborlist.neighbor_list("ijD", atoms, cutoff=cutoffs)


# ``read_cgd`` is PORMAKE's, unchanged by PORMAKE2, which expanded the
# net with pymatgen.  It is taken from the vendored PORMAKE instead,
# whose expansion needs neither pymatgen nor ase's slow neighbour
# list -- see xtal/mof/pormake/PROVENANCE.md and PROVENANCE.md here.
from xtal.mof.pormake.utils import read_cgd  # noqa: E402,F401


def read_building_block_xyz(bb_file):
    name = Path(bb_file).stem

    with open(bb_file, "r") as f:
        lines = [l.strip() for l in f.readlines() if l.strip()]

    if not lines:
        raise ValueError(f"Empty file: {bb_file}")

    try:
        n_atoms = int(lines[0].split()[0])
    except ValueError:
        raise ValueError(f"Invalid XYZ format (header missing): {bb_file}")

    explicit_meta = parse_metadata_lines(lines)

    symbols = []
    positions = []
    charges = []
    connection_point_indices = []

    atom_count = 0
    # Standard XYZ uses line 1 for atom count and line 2 for an optional
    # comment. Detect whether line 2 is an atom record rather than assuming
    # every input contains a comment line.
    import re as _re
    _ELEMENT_RE = _re.compile(r'^[A-Z][a-z]{0,2}$')

    def _is_atom_line(line):
        """Return True for an atom record: symbol x y z [charge]."""
        tokens = line.split()
        if len(tokens) < 4:
            return False
        if not _ELEMENT_RE.match(tokens[0]):
            return False
        try:
            float(tokens[1]); float(tokens[2]); float(tokens[3])
            return True
        except ValueError:
            return False

    if len(lines) > 1 and not _is_atom_line(lines[1]):
        start_line = 2  # Comment line present; atoms start on line 3.
    else:
        start_line = 1  # No comment line; atoms start on line 2.

    for line in lines[start_line:]:
        if atom_count >= n_atoms:
            break
        tokens = line.split()
        if not tokens or tokens[0].startswith("#"):
            continue
        # Ignore non-atom records such as comments or bond records.
        if not _is_atom_line(line):
            continue

        symbol = tokens[0]
        try:
            position = [float(v) for v in tokens[1:4]]
        except (ValueError, IndexError):
            raise ValueError(
                f"Invalid atom line in {bb_file!r}: {line!r}\n"
                f"Expected: <symbol> <x> <y> <z> [charge]"
            )
        atom_charge = 0.0
        if len(tokens) >= 5:
            try:
                atom_charge = float(tokens[4])
            except Exception:
                pass

        symbols.append(symbol)
        positions.append(position)
        charges.append(atom_charge)
        if symbol == "X":
            connection_point_indices.append(atom_count)
        atom_count += 1

    bonds = None
    bond_types = None
    # Bond records, when present, begin after the declared atom records.
    bond_start_line = len(lines)  # Default: no bond section.
    temp_count = 0
    for _li, _line in enumerate(lines[start_line:], start=start_line):
        if not _line or _line.startswith("#"):
            continue
        if _is_atom_line(_line):
            temp_count += 1
            if temp_count >= n_atoms:
                bond_start_line = _li + 1
                break

    if len(lines) > bond_start_line:
        bonds = []
        bond_types = []
        for line in lines[bond_start_line:]:
            if line.startswith("#"):
                continue
            tokens = line.split()
            if len(tokens) < 3:
                continue
            try:
                i = int(tokens[0]); j = int(tokens[1]); t = tokens[2]
                bonds.append((i, j))
                bond_types.append(t)
            except ValueError:
                continue
        bonds = np.array(bonds, dtype=int) if bonds else None
        bond_types = bond_types if bond_types else None

    info = {
        "cpi": connection_point_indices,
        "name": name,
        "bonds": bonds,
        "bond_types": bond_types,
    }
    meta = infer_endpoint_metadata(symbols, np.asarray(positions, dtype=float), bonds, bond_types, explicit=explicit_meta)
    info["x_indices"] = meta["x_indices"]
    info["x_roles"] = meta["x_roles"]
    info["x_oxidation_states"] = meta["x_oxidation_states"]
    info["x_donor_counts"] = meta["x_donor_counts"]
    info["x_role_map"] = dict(zip(meta["x_indices"], meta["x_roles"]))
    info["x_oxidation_state_map"] = dict(zip(meta["x_indices"], meta["x_oxidation_states"]))
    info["x_donor_count_map"] = dict(zip(meta["x_indices"], meta["x_donor_counts"]))
    info["oxidation_state"] = float(meta["charge"])

    atoms = ase.Atoms(symbols=symbols, positions=positions, charges=charges, info=info)
    return atoms


def write_molecule_cif(filename, atoms, bond_pairs, bond_types):

    path = Path(filename).resolve()
    if path.suffix != ".cif":
        path = path.with_suffix(".cif")

    stem = path.stem.replace(" ", "_")
    with path.open("w") as f:
        f.write("data_{}\n".format(stem))

        # Molecular CIFs are written in P1 for broad downstream compatibility.
        f.write("_symmetry_space_group_name_H-M    P1\n")
        f.write("_symmetry_Int_Tables_number       1\n")
        f.write("_symmetry_cell_setting            triclinic\n")

        f.write("loop_\n")
        f.write("_symmetry_equiv_pos_as_xyz\n")
        f.write("'x, y, z'\n")

        # Calculate cell parameters.
        positions = atoms.get_positions()
        com = atoms.get_center_of_mass()

        distances = np.linalg.norm(positions - com, axis=1)
        max_distances = np.max(distances)

        box_length = 2 * max_distances + 4

        f.write("_cell_length_a     {:.3f}\n".format(box_length))
        f.write("_cell_length_b     {:.3f}\n".format(box_length))
        f.write("_cell_length_c     {:.3f}\n".format(box_length))
        f.write("_cell_angle_alpha  90.0\n")
        f.write("_cell_angle_beta   90.0\n")
        f.write("_cell_angle_gamma  90.0\n")

        f.write("loop_\n")
        f.write("_atom_site_label\n")
        f.write("_atom_site_type_symbol\n")
        f.write("_atom_site_fract_x\n")
        f.write("_atom_site_fract_y\n")
        f.write("_atom_site_fract_z\n")
        f.write("_atom_type_partial_charge\n")

        # Get fractional coordinates
        # fractional coordinate of C.O.M is (0.5, 0.5, 0.5).
        symbols = atoms.get_chemical_symbols()
        charges = atoms.get_initial_charges()
        fracts = (positions - com) / box_length + 0.5

        # Write label and pos information.
        for i, (sym, fract, charge) in enumerate(zip(symbols, fracts, charges)):
            label = "{}{}".format(sym, i)
            f.write(
                "{} {} {:.5f} {:.5f} {:.5f} {:.5f}\n".format(
                    label, sym, *fract, charge
                )
            )

        # Write bonds information.
        f.write("loop_\n")
        f.write("_geom_bond_atom_site_label_1\n")
        f.write("_geom_bond_atom_site_label_2\n")
        f.write("_geom_bond_distance\n")
        f.write("_geom_bond_site_symmetry_2\n")
        f.write("_ccdc_geom_bond_type\n")

        for (i, j), t in zip(bond_pairs, bond_types):
            label_i = "{}{}".format(symbols[i], i)
            label_j = "{}{}".format(symbols[j], j)

            distance = np.linalg.norm(positions[i] - positions[j])

            f.write("{} {} {:.3f} . {}\n".format(label_i, label_j, distance, t))
