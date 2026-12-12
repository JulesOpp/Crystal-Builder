"""PORMAKE's ``neighbor_list``, which PORMAKE2 left unchanged.

Its code is PORMAKE 0.2.3's statement for statement (PROVENANCE.md),
so it is taken from the vendored PORMAKE, trims included, rather than
copied twice: one ``Topology`` class serves both builders, and the net
``xtal.mof.catalog.Topology.expanded`` makes is either's.
"""

from xtal.mof.pormake.neighbor_list import Neighbor, NeighborList  # noqa: F401
