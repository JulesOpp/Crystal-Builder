# Building a framework on a net

`Session.build("mof.build", workspace, ...)` runs the vendored PORMAKE
builder: pick a **net** (an RCSR topology), put a **node** block in each
node slot and a **linker** on each kind of edge, and it places,
orients, bonds and files the result. It needs the `ase` extra
(`capabilities()` says whether it is installed).

```python
s = Session.build("mof.build", "~/Crystal Builder",
                  topology="pcu", nodes="N16", edges="E14",
                  repeat="2x2x2")
print(s.built)          # the build's own tables -- read them
print(s.inspect())
```

`help_for("mof.build")` lists every parameter. The ones that matter:

| Parameter | Meaning |
|---|---|
| `topology` | the RCSR name: `pcu`, `dia`, `tbo`, `soc`, `hcb`, `sph` … 3227 nets ship, 283 of them merged nets only Jiang et al. (2024) name |
| `nodes` | `N16` for a net with one kind of node, `0=N19,1=N59` for several; a single metal is `Zn_T4` or `M2` (below) |
| `edges` | `E14`, or `0-0=E32,0-1=E14`; empty joins nodes directly; `v2:E27` is a name from the PORMAKE2 paper |
| `repeat` | tile the net first: `2x2x2`, or `2` |
| `orientation` | `consistent` (default), `energy` (linkers turned by symmetry and ranked by energy) or `as-found` (PORMAKE's own) |
| `angle_step` | `energy` only: degrees between candidates (default 15) |
| `engine` | `energy` only: what ranks them (default `uff`); `engine_options` is its settings |
| `spacing`, `offset` | layer nets only: sheet spacing in Å (default 3.4) and stacking offset |
| `interpenetration` | copies threaded through each other, where the most room is |
| `partition` | `acs` with a trimer node only: a pyridyl partitioner on every channel (`tpt`, `tpb`, `tripp`, `tppb`, `tppm`, `tpa`, `tpvb`, `tpeb`, `tppa`, `tppt`, one drawn into `blocks/partitioners`, or `auto`) |

## Choosing blocks

A block fits a slot only when it has as many connection points as the
slot has neighbours. The catalogue answers that without guessing:

```python
from xtal.mof.catalog import Catalog, matches_composition
catalog = Catalog.default()
net = catalog.topology("pcu")
print(net.summary(), [slot.label for slot in net.slots()])
print(catalog.building_block("N16").summary())   # 6-connected, C6O13Zn4
six = catalog.fitting(6)                          # every 6-connected block
zinc = [b.name for b in six if matches_composition(b, "4Zn")]
```

`matches_search(block, query)`, from the same module, is the window's
search box: it also finds a block by what binds at its ends (`azolate`,
`carboxylate`, `pyridine`), by the paper's name (`v2:E40`) and, for a
single metal, by its shape (`tetrahedral`).

Known combinations: MOF-5 is `pcu` + `N16` (the Zn4O(CO2)6 cluster) +
`E14` (the benzene of BDC), 2x2x2 for the conventional cell. HKUST-1 is
`tbo`. A layer net (`hcb`, `sql`, `kgm`, `hxl`) builds sheets that are
stacked afterwards, never by the builder.

## Single-metal nodes, and which ends meet

A block's `ends` says what its connection points join to, and **a joint
pairs carbon with carbon, or donor atoms with a single metal, and
nothing else**. Any other pair is a failed build naming both blocks.

| `ends` | Blocks | Meets |
|---|---|---|
| `carbon` | PORMAKE's, ours, the user's: `N16`, `E14` | `carbon` |
| `donor` | PORMAKE2's `P2N<n>` nodes and `P2E<n>` linkers | `metal` |
| `metal` | `Zn_T4`, `Cu_SP4` ..., and `M1`-`M88` | `donor` |

- **Shape held** is `<metal>_<shape>`: `TP3`, `T4`, `SP4`, `TBP5`,
  `SPY5`, `OC6`, `PBP7`, `SAP8`, `CUB8`. The metal keeps its polyhedron.
  Prefer these.
- **`M<n>`: the net decides** the angles. On a net that strains them
  they come out far from the metal's own; the report gives them.
- `v2:E40` is the paper's E40, here `P2E40`. **Plain `E40` is
  PORMAKE's, a different molecule**: write `v2:` for a name read in the
  PORMAKE2 paper. `M42` is the same in both.
- With `edges` empty the two nodes meet each other, so a metal needs a
  `donor` node beside it. On a net with one kind of node a metal always
  needs a linker, and a `donor` node cannot be used.

ZIF-8 is `sod` + `Zn_T4` + `P2E27` (imidazolate), best with
`orientation="energy"`. To ask before building:

```python
from xtal.mof.ends import refusal
net = catalog.topology("sod")
print(refusal("sod", net.slots(),
              {0: catalog.building_block("Zn_T4")},
              {(0, 0): catalog.building_block("v2:E27")}) or "they meet")
```

A single-metal build can answer `BUILD_CHARGE`; see *Judging a build*.

## Partitioning the pores (pacs)

`partition` builds a MIL-88-type `acs` framework with a C3 pyridyl on
each channel axis, bonded to the trimers' open metal sites: the
pore-space-partitioned **pacs** frameworks. Give `topology="acs"`, one
open M3O trimer node and one linker; the build is then on `pacs`, which
reads back as the `nia-d` net.

Compatible nodes: N268 (Co), N536 (Cr), N481 (Fe), N270 (Ga), N92 (In),
N198 (Mn), N589 (Ni), N433 (Sc), N287 (Zn) -- M3O trimers whose metals
each have an open octahedral site. `partition.compatible_nodes(catalog)`
asks the catalogue, workspace blocks included. N9 and N354 carry
terminal waters and N422, N554, N590 have tetrahedral zinc: refused.

The partitioner sets the cell's *a* and the linker its *c*, so not
every pair closes. Ask first, without building:

```python
from xtal.mof import partition
node = partition.node_geometry(catalog.building_block("N589"))
span = partition.linker_span(catalog.building_block("E14"))
for fit in partition.rank(node, "E14", span):
    print(fit.sentence())          # predicted a, c; or why it cannot
need = partition.linker_requirement(node, partition.partitioner("tpt"),
                                    pocket=8.0)   # layers 8 A apart
print(need.sentence())
```

A refused pair is a failed build with the same sentence, never a
strained framework. The report's *Pore-space partition* table puts
the predicted cell beside the built one, and the metal-N lengths as
built. Relax before reading the cell as a material's.

A partitioner of your own is a three-point block in the workspace's
`blocks/partitioners/` folder (never `blocks/`, where PORMAKE would
offer it as a node), each point on a pyridyl nitrogen 0.75 A out
along its lone pair; `partition=<its file name>` builds with it and
`partition.candidates(catalog)` ranks it with the shipped ten. In a
SMILES the point is `*[n+]1ccccc1`; drawn in the window, the
pyridines may be drawn bare and their free nitrogens become the
points.

## Supertetrahedra on a zeolite net (sod-st)

Any 4-connected net decorated with supertetrahedra is a topology by
name: `sod-st` is `sod` with an M3O trimer (6-c) at every edge and a
tritopic face (3-c) on each supertetrahedron; `mtn-st` is MIL-100's
net (`moo`). Node 0 is the trimer and the next the face. A window is
filled by naming it: `sod-st-f6` puts a filler (6-c pyridyl) in every
6-ring, `sod-st-f4-f6` in both kinds, which makes the trimer 9-c.
Name the plain 6-c trimer (`N536`); the build writes its twin with
the open sites the windows take. A net whose vertex is held flat
(`asv`, `ptt`, `ssf`) or whose window is too wide to read is refused
by name. Ask what a window wants before building:

```python
from xtal.mof import decorate, linkers
from xtal.mof.partition import node_geometry
sod = decorate.decoration("sod")
trimer, face = catalog.building_block("N536"), catalog.building_block("N19")
placed = decorate.trial(sod, decorate.plain_blocks(       # one PORMAKE
    sod.topology(), trimer, face))                        # pass, seconds
print(placed.tot(sod))                                    # T-O-T, degrees
for kind in decorate.windows(sod):
    need = decorate.requirement(sod, kind, node_geometry(trimer), placed)
    print(kind.label(), need.sentence(), linkers.suggest(need, catalog))
```

A filler outside its window's range is a failed build with both
numbers, never a strained framework.

## Many at random

`mof.random` draws nets, nodes and linkers with PORMAKE2's sampler and
builds each one. It leaves a run folder of CIFs and opens none, so it
is a command and not a `Session.build`, which would have nothing to
hand back:

```bash
xtal run mof.random -p count=20 -p seed=1 -p mode=metal --workspace ws
```

The same seed names the same frameworks. One that cannot be built is a
row with its reason and is not replaced. Read `generation_status.csv`
(`closest_contact`, `verdict`, `warnings`) and open the CIFs worth
having with `Session.open`. `mode=v1` draws PORMAKE's clusters instead.

## Linker sets on a merged net (sph)

A net with several kinds of edge round one cluster (`sph`: a 12-c
cluster, a hexatopic and a tritopic) needs a *set* whose reaches close
every edge at one scale. The RCSR draws some vertices where no real
block fits (sph's 3-c is a pyramid), so check the set and build on the
net where it fits, named `sph@-0.1250` (the free coordinates moved):

```python
from xtal.mof import merged
sph, zr6 = catalog.topology("sph"), catalog.building_block("N419")
merged.edge_requirements(sph, 2, zr6,                 # node 2 is the
    given={1: merged.block_reach(catalog.building_block("N110"))})
merged.suggest_sets(sph, 2, zr6, catalog)             # catalogue pairs
found = merged.check_set(sph, 2, zr6, {0: hexa, 1: tri})  # or SetError
s = Session.build("mof.build", workspace,
                  topology=merged.spelled("sph", found.sample.u),
                  nodes=f"0={hexa.name},1={tri.name},2=N419")
```

A generated linker (`H-benzene-PP-ar`) is a block once
`linkers.write_block` has written it into the workspace's `blocks/`.
`linkers.suggest(need, catalog, invent=True)` also makes new C/H/N/O
molecules for the requirement (`G-L-P_Pn_P-aryl`, source
`"invented"`), each embedded and measured; the name spells the
molecule, so `linkers.generated(name)` gives it back in any session.

A refused set names the ratio it makes and the range the net allows,
or how much longer every linker must be for the clusters not to
touch.

## Judging a build

The build's report (`s.built`, and `data["tables"]`) is the first thing
to read:

1. **Largest RMSD** near 0 Å: the blocks fit their slots. Several
   tenths of an Å means a strained framework.
2. **Closest contact** above ~1.5 Å: no atoms on top of one another.
   Below 1.0 Å the build also answers `BUILD_OVERLAP`, naming the two
   atoms and their blocks. Overlapping atoms are *not* bonded: a
   build's bonds are its blocks' own and its joints, never perceived
   by distance, so a clean build has exactly the graph perception
   would give and a bad one does not hide its overlaps as bonds.
3. **The net that came out** equals the one asked for. If `Built` is
   not `Asked for`, the framework is not the one requested.
4. **Joints bonded**: the count in the headline. MOF-5 on `pcu` 2x2x2
   has 48.
5. **Joint twist left**: how far the faces across each linker are from
   agreeing, which the orientation rule could not fix. Non-zero is
   reported, not an error: `pcu` 1x1x1 on N16 is 6.0 over 3, because a
   single slot cannot alternate.
6. **`BUILD_CHARGE`**, on single-metal nodes only: the linkers leave
   the metal at a charge, or with more donor atoms, than PORMAKE2's
   tables allow. Report it and keep the framework: the tables are a
   screen from occurrence statistics and count no counter-ions. No
   warning means the metal passed, or that a block states no charge
   and it could not be checked; it is not a statement of neutrality.

Then `inspect()`: formula (MOF-5 is `C24H12O13Zn4` per formula unit),
detected group (a PORMAKE build is written in P1; MOF-5's coordinates
detect Fm-3m), coordination of the metal.

## Rules

- **A connection point is an `X` 0.75 Å from the centroid of the atoms
  it hangs off**, not a bond length. A block of your own written with a
  1.4 Å X builds every linker bond twice too long, and nothing reports
  it.
- **Which way round a symmetric node goes is a tie**, broken by default
  so the faces across every edge agree (`orientation="consistent"`).
  That is what makes MOF-5's clusters alternate. `as-found` is PORMAKE
  byte for byte; use it only to compare with PORMAKE.
- **Try `orientation="energy"` when linkers crowd one another**, as
  ZIF-8's do (`sod`, `Zn_T4`, `P2E27`: closest contact 1.78 Å by
  `consistent`, 2.15 Å by `energy`). Linkers the net's symmetry relates
  turn together, every `angle_step` degrees, and the lowest energy of
  the unrelaxed cell is kept. It is slower, and it is not always
  better: where the report says *Symmetric: no* (`Zn_T4` + `P2E12` on
  `dia`), build `consistent` too and compare. *Linkers ranked by* names
  the engine; "the clearance between linkers" there means no engine
  could rank them, and the row says why. Too many candidates is
  refused as `SIZE_LIMIT`: raise `angle_step`, or repeat the net less.
- **A build is filed as one entry with one CIF.** `s.path` is that CIF;
  `s.save()` writes the project beside it.
- **Relax a build before quoting its geometry.** PORMAKE places rigid
  blocks; bond lengths at the joints are the blocks', not the
  material's. See `calculations.md`.
