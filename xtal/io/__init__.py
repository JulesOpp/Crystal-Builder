"""
xtal.io
=======
File formats.  Importing this package registers everything that ships
in-tree; third-party formats register themselves through the
``crystal_builder.plugins`` entry point (see ``xtal.plugins``).

    from xtal.io import FORMATS
    structure = FORMATS.read("quartz.cif")
    FORMATS.write(structure, "quartz_out.cif")

One reader here is deliberately *not* in that registry.  Every format
in it reads and writes a structure, and ``.xy`` is a diffraction
pattern -- see :mod:`xtal.io.xy` for why registering it would put a
file in the Open dialog that nothing downstream could accept.
"""

from xtal.io import exchange, lammps, pdb, pmg, poscar, shelx
from xtal.io.cif_reader import read_cif, read_cif_all, read_cif_string
from xtal.io.cif_writer import cif_string, write_cif
from xtal.io.cssr import (
    cssr_string,
    read_cssr,
    read_cssr_string,
    write_cssr,
)
from xtal.io.export import for_export, what_is_dropped
from xtal.io.gen import gen_string, read_gen, read_gen_string, write_gen
from xtal.io.project import (
    is_project,
    read_project,
    read_project_structure,
    write_project,
)
from xtal.io.registry import FORMATS, Format, FormatRegistry
from xtal.io.trajectory import (
    Frame,
    Trajectory,
    TrajectoryWriter,
    frame_of,
    read_trajectory,
    write_trajectory,
)
from xtal.io.xy import read_xy, write_xy, xy_string
from xtal.io.xyz import (
    read_xyz,
    read_xyz_all,
    read_xyz_string,
    write_xyz,
    xyz_string,
)

FORMATS.register(Format(
    name="cif",
    description="Crystallographic Information File",
    extensions=(".cif", ".mcif"),
    read=read_cif,
    read_all=read_cif_all,
    write=write_cif,
    keeps=frozenset({"symmetry", "occupancy", "adp", "charges"}),
))

FORMATS.register(Format(
    name="chemdraft",
    description="CIF for ChemDraft",
    extensions=(".cif",),
    # Registered after "cif", so every .cif still opens as one: this
    # is a CIF, read back by read_cif, and only written by name.
    write=exchange.write_for_chemdraft,
    keeps=frozenset({"symmetry", "occupancy", "bonds", "charges"}),
    # The cell section is the graph itself, and the symmetric part
    # keeps the suppressions -- see xtal.io.exchange.
    settles_bonds=True,
))

FORMATS.register(Format(
    name="xtalproj",
    description="Crystal Builder project",
    extensions=(".xtalproj",),
    read=read_project_structure,
    write=write_project,
    # A project keeps everything, which is the whole reason it exists.
    keeps=frozenset({"symmetry", "occupancy", "adp", "charges",
                     "bonds", "view"}),
))

FORMATS.register(Format(
    name="shelx",
    description="SHELX instruction file",
    extensions=(".res", ".ins"),
    read=shelx.read_shelx,
    # Read only: what makes one worth writing is the refinement's
    # instructions, and a structure has none of them to give.
    keeps=frozenset({"symmetry", "occupancy", "adp"}),
))

FORMATS.register(Format(
    name="poscar",
    description="VASP POSCAR/CONTCAR",
    extensions=(".poscar", ".vasp"),
    filenames=poscar.FILENAMES,
    read=poscar.read_poscar,
    write=poscar.write_poscar,
    # No symmetry in the file at all: a POSCAR is P1 by construction.
    keeps=frozenset(),
))

FORMATS.register(Format(
    name="pmg-json",
    description="pymatgen Structure (JSON)",
    extensions=(".json",),
    read=pmg.read_pmg_json,
    write=pmg.write_pmg_json,
    # A pymatgen Structure is a list of sites in a cell: it has
    # nowhere to record a space group, and does carry occupancy.
    keeps=frozenset({"occupancy"}),
))

FORMATS.register(Format(
    name="cssr",
    description="CSSR",
    extensions=(".cssr",),
    read=read_cssr,
    # Written in P1 and with the symmetry dropped, because that is
    # what every reader of this format assumes it is being given --
    # see xtal.io.cssr.
    write=write_cssr,
    keeps=frozenset({"charges"}),
))

FORMATS.register(Format(
    name="gen",
    description="DFTB+ geometry",
    extensions=(".gen",),
    read=read_gen,
    write=write_gen,
    keeps=frozenset(),
))

FORMATS.register(Format(
    name="xyz",
    description="Extended XYZ",
    extensions=(".xyz", ".extxyz"),
    read=read_xyz,
    # A relaxation is a hundred frames in one file, and reading only
    # the first of them silently answers a different question.
    read_all=read_xyz_all,
    write=write_xyz,
    keeps=frozenset(),
))

FORMATS.register(Format(
    name="lammps-data",
    description="LAMMPS data file",
    extensions=(".data", ".lmp"),
    read=lammps.read_lammps_data,
    write=lammps.write_lammps_data,
    # Written from the bond graph on screen -- see xtal.io.lammps.
    keeps=frozenset({"bonds", "charges"}),
    settles_bonds=True,
))

FORMATS.register(Format(
    name="pdb",
    description="Protein Data Bank (periodic, for viewers)",
    extensions=(".pdb",),
    write=pdb.write_periodic_pdb,
    # The bonds inside the cell, from the graph on screen -- see
    # xtal.io.pdb.
    keeps=frozenset({"bonds"}),
    settles_bonds=True,
))

__all__ = ["FORMATS", "Format", "FormatRegistry", "read_cif",
           "read_cif_all", "read_cif_string", "write_cif", "cif_string",
           "read_cssr", "read_cssr_string", "write_cssr", "cssr_string",
           "read_gen", "read_gen_string", "write_gen", "gen_string",
           "read_xyz", "read_xyz_all", "read_xyz_string", "write_xyz",
           "xyz_string", "read_project", "write_project", "is_project",
           "Frame", "Trajectory", "TrajectoryWriter", "frame_of",
           "read_trajectory", "write_trajectory", "read_xy",
           "write_xy", "xy_string", "for_export",
           "what_is_dropped"]
