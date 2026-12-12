# PORMAKE2 runtime screening data

`oxidation_states/allowed_oxidation_states.json` contains positive integer
oxidation states retained from MOSAEC occurrence statistics at a 1% probability
threshold. PORMAKE2 uses these values as a compatibility screen during random
single-metal MOF name generation; it does not run MOSAEC itself.

`metal_donor_coordination_limits.csv` contains the historical maximum donor-atom
coordination limits used by the random-generation checker. These values describe
donor-atom load, not topology connection number. Metals absent from this table
skip only this donor-limit check; their oxidation-state compatibility check still
applies.
