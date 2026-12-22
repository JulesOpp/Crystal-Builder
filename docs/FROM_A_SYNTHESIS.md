# From a synthesis

What a metal salt, linkers, solvents and a temperature are likely to
make, read off the published syntheses nearest to them. Modules ▸
MOF builder ▸ From a synthesis…, `xtal run synthesis.build`
(`synthesis.forecast` is the vote alone). This is the design
record: what it is for, what was considered, what was chosen and why,
and how it is tested. What is still owed is in `docs/TODO.md`.

## What it is for

A chemist planning a synthesis wants to know which framework it will
probably give before going to the oven -- and a person building a
hypothetical one wants to start from a node and a net that real
syntheses of that metal and linker produce, rather than from the
2400 nets in the picker. The answer has to be honest about how much
it knows: a vote among strangers is a guess, and has to read as one.

Success is:

- the syntheses everybody knows come out right (UiO-66 is `fcu`,
  HKUST-1 is `tbo`);
- on syntheses held out of the table, the net that was made is in the
  first five more often than not, and the number is measured and
  quoted, never asserted;
- every answer names the precedents it stood on and says how far the
  query is from the nearest;
- nothing leaves the machine: no network, no third-party service;
- what it names can be built: the best of the voted nets and nodes
  that comes out as asked opens in a tab.

## Approaches considered

**A. Ask a web service** (structsub.com's `/frameworks/forward` does
exactly this). Widest coverage, least work. Rejected: it needs the
network, the terms of use are unknown, and a desktop application's
answer would change under it without a release. Not used anywhere.

**B. A nearest-neighbour vote over a bundled open table** -- chosen.
The precedents are two open tables joined by CSD refcode: what formed
(CoRE MOF 2024's MOFid: nodes, linkers, net; CC-BY 4.0) and how it
was made (SynMOF-ME's metal, counter-ion, solvents, temperature; MIT).
A query is scored against every precedent and the nearest vote,
weighted by similarity. Transparent (each vote is a refcode a person
can look up), offline, a few hundred lines, and the source is a seam
another table can fill.

**C. A trained classifier** over the same table. Rejected for now:
only 323 precedents carry conditions, too few to train anything that
would beat the vote, and a model's answer cannot be traced to the
syntheses behind it, which is the thing that makes this answer
usable.

## Design

Three units, each testable alone.

| Unit | Does | Depends on |
|---|---|---|
| `scripts/synthesis_precedents.py` | Joins the two downloads into `xtal/mof/data/precedents.json.gz`, then measures the held-out accuracy and prints it | RDKit, the two files named on the command line |
| `xtal/mof/precedent.py` | Reads a query, scores it against a `Source`, votes | numpy-free; RDKit only to read a typed linker |
| `xtal/mof/candidates.py` | The linker as a block, the candidates, the test builds | the forecast, the catalogue, the MOF builder |
| `xtal/modules/synthesis.py` | The registry entry: one form under the MOF builder, the vote and -- ticked -- the builds; the vote alone unlisted for the CLI | the three above |

**The table.** One record per CSD refcode *family*: `WIZMAV02` to
`WIZMAV13` are re-determinations of one compound and were eleven
votes for one paper's `fcu` before they were folded. The kept
determination is one MOFid could name a net for. MOFid's own words for
"no net" (`UNKNOWN`, `ERROR`, `NA`, `MISMATCH`, `TIMEOUT`) are not
nets. Linkers are stored once each, uncharged and canonical, with
their Morgan bits (radius 2, 2048), so loading costs no RDKit. MOFid
writes a nitrogen its metal deprotonated as a radical, with the double
bonds where they fell: 949 of 2363 linkers, ZIF-8's under two
spellings. `linker_key` puts the proton back, on the same nitrogen for
every tautomer, and leaves 2122; before it, typing 2-methylimidazole
was told nobody had used it and `sod` had 41 % of the vote, now 94 %.
`--rekey` re-reads the shipped table when `linker_key` changes,
without the downloads. 7870
precedents, 323 with conditions, 4336 with a named net, 200 KB.

**The similarity**, 0 to 1, a weighted mean:

| Term | Weight | Score |
|---|---|---|
| metal | 0.40 | 1 the same, 0.5 an analogue (`ANALOGUES`: Zr/Hf/Ce, the lanthanides, ...), else 0 |
| linker | 0.40 | each query linker's best Tanimoto among the precedent's, averaged |
| solvent | 0.10 | Jaccard of the PubChem CIDs |
| temperature | 0.05 | exp(-ΔT / 40 C) |
| counter-ion | 0.05 | Jaccard |

A condition missing on either side scores 0.5. Most precedents have
no conditions; scored 0 they would never vote, scored 1 they would
outvote the syntheses done the same way.

**The vote.** The nearest 50 (`NEIGHBOURS`, measured below) vote with
their similarity as weight on the node, the net and interpenetration.
A precedent with no net does not vote on the net, so a net's share is
out of the weight that named one. Nodes are tallied by their metals
(`Zr6`), not by SMILES, which writes one cluster several ways. Ties
are broken by refcode, so an answer is the same every time.

**The answer** (`Forecast`): the shares, the precedents with their
similarities and conditions, and a `Novelty` -- the closest
similarity, and whether the metal, the linker and the two together
are in the table at all -- whose sentence is the run's first line.
The module's report adds whether the builder has each net.

**Errors are results.** A source with no metal, no linker, more than
three, a linker that is neither a name nor a SMILES, a temperature
that is not a number or is outside -80 to 400 C: each is a failed run
naming what was wrong. A solvent that is not recognised is not an
error; it is left out of the comparison and the answer says so in
the row a person reads (not a tooltip).

**Drawing a linker**: *Draw...* beside Linkers (Jules's ask) opens
the sketcher the MOF builder uses on the first linker -- a name drawn
as the molecule it names -- and puts the drawing back in its place,
the others kept. It is any text parameter declared with `sketch`
(`xtal.params.Param`, `xtalapp/dialogs/draw_smiles.py`), so another
module's form gets it with one word.

## Building what it names

With *Build the likely frameworks* ticked (the default; `synthesis.build`,
`xtal/mof/candidates.py`) the form votes and then builds. It was a
second entry until Jules's review: the two asked the same five
questions, so they are one form under Modules ▸ MOF builder, the box
and *Frameworks to open* (n, default 1) added to it; n and the time
are greyed while the box is unticked (`Param.when`). Approaches weighed:
matching MOFid's node SMILES to a catalogue block atom for atom
(exact, but two writers draw one cluster two ways, which is why the
vote counts nodes by their metals), against matching by metals and
connection count (chosen: the catalogue's carboxylate clusters are
few enough per metal that the first two tried are nearly always one
cluster drawn twice). Three steps:

- **The linker as a block** (`xtal/mof/typed_linker.py`). Where the
  connection points go depends on the donor, because the two blocks of
  a joint must agree which of them owns it:

  | Donor | The linker keeps | The node |
  |---|---|---|
  | carboxylate | what it hung off | the catalogue's clusters (Zr6, Zn4O, Cu2) |
  | pyrazolate, tetrazolate | what the ring hung off | the catalogue's clusters that draw those rings (Ni8, Mn4Cl, Cu4Cl) |
  | fused triazolate (BTDD) | all but the N3C2 ring; one point per two carbons | MFU-4l's Kuratowski node, from our library |
  | imidazolate | all of it, a point on each nitrogen | the metal alone |
  | pyridyl, pyrazine, N-substituted imidazole, DABCO | all of it, a point on each nitrogen | the metal alone |

  A carboxyl's carbon *becomes* the `X` and its two oxygens go,
  because in this catalogue the carboxylate is the node's (N16 is
  Zn4O(CO2)6, E14 the phenylene between). Turning the carbon rather
  than deleting it keeps a double bond's E or Z, which is stored
  against its neighbours -- deleting them made fumarate `*C=C*`, as
  happy to embed cis. Two points make an edge; three or more an
  organic node (BTC in tbo), joined to the metal directly; a linker
  that is all donor (4,4'-bipyrazole) leaves the nodes joined to each
  other. Two carboxylates make a carboxylate linker whatever else is
  on it (UiO-67's bipyridine). Refused with the reason: two kinds of
  donor (isonicotinic acid), one donor alone, and an azole the
  catalogue draws no node for. Embedded arms-out as the isoreticular
  series is, written as `SYN-<hash>.xyz` into the workspace's
  `blocks/`, where the MOF builder reads the blocks a person draws.
- **A lone metal as a node.** The catalogue's shape-held single metal
  (`Zn_T4`, `xtal/mof/metal_nodes.py`) of the coordination shape nearest
  the slot's own angles, built by PORMAKE2, which sets the M-N length
  from covalent radii -- except a pyridine's on a metal PORMAKE's
  crystal-cut nodes have one on, which is their median
  (`metal_nodes.PYRIDYL_N`: Cu-N 2.04 where the radii gave 2.13, Zn-N
  2.15 where they gave 2.03). An imidazolate keeps PORMAKE2's: the
  crystals' 1.99 built ZIF-8 2.6 % short, the radii 1.6 %.
  The linker's file states its ends as a v2 block's does (`# x_roles =
  azolate,azolate`, with the charge), which is what lets it meet a metal
  and not a cluster (`xtal/mof/ends.py`). The slot decides the shape,
  not the element -- Cu is square on `sql` and a tetrahedron on `dia` --
  and a slot over 28 degrees (RMS) from every shape is skipped. The
  metal is the one typed: ZIF-8's precedents vote Zn for ZIF-67's
  synthesis. Only the linkers are drawn on it, and the report says the
  counter-ions and other ligands are not. A metal the linkers' charge
  cannot fit (Ag left at +2 by two imidazolates) is said in its row, as
  a warning; one left at 0 by neutral linkers is not, since that note
  covers it. A bent imidazolate on a straight edge leaves Zn-N at
  1.89-1.94 A for 2.00 and ZIF-8's cell at 16.71 A for 16.99; UFF or
  better closes that.
- **A lone metal voted for a bridging azolate is a cluster.** MOFid
  takes apart what only azolates hold together, so MFU-4l's Zn5Cl4 is
  `Cl[Zn]` and `[Zn]` in the table. For a pyrazolate, tetrazolate or
  triazolate a voted `Zn` offers every plain zinc cluster of that ring.
- **The plan.** Each of the first five voted nets the builder has,
  with each of the first five voted nodes, filled with **plain**
  clusters of the linker's donor -- for a carboxylate metals, oxygens
  and one carbon per connection, no nitrogen -- of exactly the voted
  metals and the slot's connection count, two per slot at most. Only
  nodes holding the typed metal count: a metal seldom met with a linker
  is voted for by other metals' precedents, and TiCl4 with BDC opened a
  zinc framework. Those are said in one row, and when the metal has no
  node on a voted net nothing is built. Hafnium stands in zirconium's
  clusters where it has none of its own (`xtal/mof/analogue.py`):
  Hf6 for `fcu` is `Hf-N419`, N419 with the metal changed and nothing
  moved, since the two are 0.03 A apart to oxygen, so HfCl4 with BDC
  is UiO-66(Hf). Its row and its tab call the node hypothetical.
  Plain only: falling
  back on any cluster with the right metal put a zinc porphyrin on the
  first row of Zn + BDC. Ranked by net share times node share. What
  cannot be tried is said once each: a net the builder lacks, a net
  with no slot for the linker, a node with no cluster.
- **Two things tried that no net vote names**, each with `--` for a
  score and a clause in its row and its tab saying the net is not the
  vote's:
  - *A chain of one metal.* Zn(BDP) is tetrahedral zincs bridged into
    chains, and MOFid writes it as lone zincs on `dmd`, so zinc nitrate
    with H2BDP built nothing. A two-ended pyrazolate whose likeliest
    node is a lone metal is tried first on the shipped rod of that
    metal (`MBDP_Zn`, `MBDP_Co`; `xtal/mof/rodbuild.py`), confirmed by
    the net its points of extension read back as, `snp`. Its rebuild
    line is `mof.rod`'s.
  - *A 12-connected cluster that fits no voted net*, on `fcu`, after
    everything the vote names. MIL-125 is Ti8 on `fcu` and is not in
    the table, so TiCl4 with BDC, its own recipe, built nothing. The
    connections are right and the cell is not (18 % small), so the tab
    says to relax it.
- **The trial.** Built in rank order until *n* have come out as asked
  or 30 s (a parameter) are spent, checked between builds; at least
  one is always built, unless no node can hold the salt's oxidation
  state (below), and the rest are listed untried with the reason. Anything PORMAKE raises fails that row and the next is
  tried. A build counts when the builder reads back the net it asked
  for. The *n* opened are the highest-ranked such builds, **one per
  net and voted node** -- the catalogue draws Zr6(CO2)6 twice (N14,
  N15), and two drawings of UiO-66 are not two frameworks, so the
  second is passed over -- and **never one with atoms overlapping**,
  however few are clean: Jules's Zn, BDC, DMF, top 5 opened sql on a
  Zn paddlewheel with Zn 0.53 A from Zn. Such a build is a row saying
  which atoms collided and how close, with its rebuild line. Each opens in a tab of its own (the first in
  front) with a warning that it is a starting geometry, not the phase
  that forms; `JobResult.more` carries all but the first, and `xtal run
  --workspace` and the agent file them as the window does. Fewer than
  asked for is said, never padded. Every row carries the `xtal run`
  action and parameters that build it again, and the opened rows say
  so. Stopping at *n* is also what made one build cost one build: it
  was the whole 30 s before.

Unticked, the form is the vote alone, never imports the builder, and
still answers in a second; the entry needs RDKit only, and a build
without ase is a failed run saying so rather than a greyed entry.

### The oxidation state

`TiCl4`, `titanium tetrachloride` and `titanium(IV)` state +4 and
`titanium` states nothing, nor does `iron chloride`
(`xtal/mof/oxidation.py`). Where the source states one, a candidate
whose node cannot hold it goes after every one that can, is not built
or opened, and says so in its row: "not tried: the node holds Fe at +2
at most, and FeCl3 is +3". It is listed because metals do change state
in the pot (MIL-101's chromium(III) from CrO3), and the row's
parameters build it. When no node can hold it nothing opens, and the
message says to give the metal alone.

What a node holds is the charge of its linkers, oxides, hydroxides and
halides. The clusters are cut from crystals, often without hydrogens,
so it is a bound: an oxygen with none counts as an oxide, and one
counter-ion is allowed for that is not drawn (the one MIL-101's
Cr3O(CO2)6 carries). A node short of the salt's charge even so must be
short by one on every metal. Neutral linkers are not judged, since
their counter-ions are never drawn.

It is not read the other way, so `TiCl3` is not kept from a
titanium(IV) node. Of the 174 plain clusters of metals with a single
state (Zn, Cd, Zr, In, the lanthanides...), 21 seem to ask for more
than that state, being anions with cations in the pores, and none
holds less.

## How well it does

Measured by the script, each synthesis with conditions and a named
net held out by refcode family in turn (146 of them): the net made
first / in the first five --

| voters | 5 | 10 | 25 | 50 |
|---|---|---|---|---|
| | 31 / 42 % | 25 / 48 % | 25 / 56 % | 25 / 62 % |

Fifty: one point of the first place for six of the list, and the list
is what a person reads. Generous, because a paper's series of related
structures stays in the table when one of them is held out (no DOI to
hold out a paper by). 146 is a small sample.

**From outside the table**: MOFGen (Jaffrelot Inizan et al., *Nat.
Comput. Sci.* 6, 1223, 2026) reports four Zn MOFs with full conditions,
all Zn4O on `pcu`, none with a linker the table has. Jules ran them
against this, with Zn(NO3)2 as the salt:

| Synthesis | `pcu` | Top node | `Zn4` |
|---|---|---|---|
| AI-MOF-1: muconic acid, DEF, 100 C | 2nd (21 %) | Zn 63 % | not in the top six |
| AI-MOF-2: perylene-3,9-dicarboxylic acid, DEF, 120 C | 1st (20 %) | Zn 78 % | 3rd |
| AI-MOF-3: 2,3-dimethylfumaric acid, DEF, 100 C | 6th (10 %) | Zn 92 % | not in the top six |
| AI-MOF-4: the same, DMF, 120 C | 1st (29 %) | Zn 73 % | 3rd |

The net holds up; the node does not. Zn4O never comes first, so the
build tries single-Zn nodes before MOF-5's cluster. The refcode-family
hold-out could not show this: its syntheses are mostly ones whose
linker the table has seen. See *How nodes are weighted* in
`docs/TODO.md`.

**Synthetic accessibility**: *What was read* gives Ertl's SA score of
each linker (RDKit's `Contrib/SA_Score`, offline), 1 easy to 10 hard --
BDC 1.3, muconic acid 2.6. It describes the linker and never enters
the vote: it measures how unusual the molecule's fragments are in
PubChem, not what the molecule forms with a metal.

## Testing

`tests/test_synthesis.py`, headless:

- **Reading**: salts by name and by formula, hydrates, oxidation
  states, the counter-ions that contain each other (perchlorate and
  chloride, hydroxide and oxide); solvents read and unread; commas
  inside names, a locant list's included (N,N-dimethylformamide was
  split at its comma into two unknown solvents until Jules asked
  whether it was DMF); every spelling of DMF; case, spaces and hyphens
  ignored in a solvent's or linker's name, with no two names meeting
  under that; a linker the same as acid or anion.
- **Oxidation states** (`tests/test_oxidation.py`): what a formula or
  a name states and what it leaves open; and, over every plain cluster
  of a metal with one state to be in, that none is said to hold too
  little.
- **Similarity and vote** on a small table written in the test,
  through the `Source` seam, so no RDKit and exact expectations:
  unknown conditions rank between agreeing and not, shares sum to
  one, a precedent with no net votes on the node only, one node
  written two ways is one node, ties broken the same every time.
- **The script** on a few source rows written in the test: the join,
  folding a refcode family, the words that are not nets, counter-ion
  aliases.
- **The shipped table**: its own invariants (indices in range, bits
  in range, nets lower case, one record per family, the attribution
  inside), and its linker bits are what `linker_key` gives today -- a
  new RDKit or a changed fingerprint would otherwise compare a typed
  linker against stale bits and every answer would quietly drift.
- **Known syntheses** come out first (UiO-66, HKUST-1), and a slow
  test re-measures the held-out accuracy against the number `BASIS`
  quotes. MOFGen's four keep `pcu` no lower than it came on
  2026-11-23, and that Zn4O comes first is a strict xfail: a change
  that fixes the node vote fails it until the marker goes.
- **The SA score**: one per linker, BDC easier than muconic acid, and
  "not available", never a number, when RDKit has no `Contrib`.
- **The module and the CLI**: registered, greys out without RDKit,
  returns a report and no structure, each bad query a failed run by
  name, and `xtal run synthesis.forecast` end to end in a subprocess.
- **Building** (`tests/test_synthesis_build.py`, on forecasts written
  by hand): carboxylates to points (BDC, BTC, fumarate trans and
  maleate cis, NH2-BDC), the acid and anion one block; every other
  donor's points, typed BTDD the block our library ships, and each
  refusal with its reason; a lone metal's shape on six nets, the
  ends a typed linker states, the typed metal rather than the precedents', and each
  azolate's own clusters; only plain clusters offered; a ditopic
  linker in the edges, a tritopic one a node beside Cu2 on tbo; best
  first; each skip said once; a candidate's rebuild line parsed back
  to its request; a failed build (PORMAKE's own assertion included)
  one row and the next still tried; the time and Stop leave the rest
  untried; the best is confirmed and clean. With builds faked: one
  asked for stops at the first clean one; the top two are two
  frameworks, the second drawing of a cluster passed over and said;
  a crowded build opens only when too few are clean, and never
  beside a clean drawing of itself; fewer than asked is not padded.
  Unticked never reaches the builder; without ase the run says how to
  vote without it. UiO-66, HKUST-1, ZIF-8,
  ZIF-67, copper pyrazine, Ni8(BDP)6 and MFU-4l from
  their syntheses end to end, the top two from UiO-66's as two
  frameworks, `xtal run --workspace top=2` filing two entries, and
  the window opens the UiO-66 build in a new tab with its BDC block
  kept, two tabs with the best in front when asked for two, and the
  entry under the MOF builder submenu (`tests/test_synthesis_ui.py`).
- **Mutations**: each rule above was broken on purpose once and a
  test failed for it -- the vote's seven, and the build's six
  (non-plain clusters, the deleted carboxyl, a zero budget building
  nothing, worst first, an overlapping best, a narrow `except`), and
  the top n's eight after review (no stop at n, no pass-over, no
  one-per-pair in what is opened, clean not first, `more` dropped, not
  opened in the window, not filed by the CLI, the box ignored).
