"""
Footprint of a cycle type: the cycle itself and every upstream cycle that injects into it, with
their offsets. It is what ``Supercycle.add()`` places, described once so that both models of the
optimizer can use it:

* the run-level model counts BPs, protons and energy per cycle (``CycleTable``);
* the placement model puts the whole footprint on the BP grid (``placement.py``).

Example: SPS.SHiP starting at BP s uses
    SPS  s .. s+5         (the SHiP cycle, 6 BP)
    PS   s-1, s           (2x PS.MTE)
    PSB  s-2, s-1         (2x PSB.MTE, one per PS.MTE)

>>> table = CycleTable(load_catalogue())
>>> table.footprint('SPS.SHiP').bps('PSB')      # 2
>>> table.beams('PS.EAST_T8')                   # {'EAST_T8': (1, 6.4e11), 'nTOF': (1, 3.5e12)}
"""
from dataclasses import dataclass

import numpy as np

from supercycles.catalogue import Catalogue


@dataclass(frozen=True)
class Piece:
    """One cycle of a footprint."""
    key: str          # cycle type, e.g. 'PS.MTE'
    machine: str
    offset: int       # start BP relative to the start of the top-level cycle
    length: int       # BP


@dataclass(frozen=True)
class Footprint:
    """A top-level cycle type and all the cycles injecting into it (recursively)."""
    key: str
    pieces: tuple     # tuple of Piece; the top-level cycle first

    def bps(self, machine: str) -> int:
        """Number of BPs used in ``machine``."""
        return sum(piece.length for piece in self.pieces if piece.machine == machine)

    def cells(self, machine: str) -> list:
        """Offsets of the BPs used in ``machine`` (relative to the start of the top-level cycle)."""
        return [piece.offset + k for piece in self.pieces if piece.machine == machine
                for k in range(piece.length)]

    def contains(self, keys) -> bool:
        """True if one of the cycles of the footprint is in ``keys``."""
        return any(piece.key in keys for piece in self.pieces)


class CycleTable:
    """
    Footprints, deliverables and magnet energies of the cycle types of one catalogue.
    Everything is computed on first use and kept (a catalogue is never modified).
    """

    def __init__(self, catalogue: Catalogue):
        self.catalogue = catalogue
        self._footprints = {}
        self._beams = {}

    # ------------------------------------------------------------------ footprint
    def footprint(self, key: str) -> Footprint:
        if key not in self._footprints:
            pieces = []

            def walk(cycle_key, offset):
                cycle = self.catalogue.cycle(cycle_key)
                pieces.append(Piece(cycle_key, cycle.machine, offset, cycle.length_bp))
                for injection in cycle.injections:
                    walk(injection.cycle, offset + injection.bp_offset)

            walk(key, 0)
            self._footprints[key] = Footprint(key, tuple(pieces))
        return self._footprints[key]

    def machine(self, key: str) -> str:
        return self.catalogue.cycle(key).machine

    def length(self, key: str) -> int:
        return self.catalogue.cycle(key).length_bp

    def bps(self, key: str, machine: str) -> int:
        """BPs of ``machine`` used by one occurrence of ``key`` with its injections."""
        return self.footprint(key).bps(machine)

    # ------------------------------------------------------------------ deliverables
    def beams(self, key: str) -> dict:
        """
        What one occurrence of ``key`` (with its injections) delivers:
            {facility: (number of beams, protons)}
        Protons are NaN when the intensity of a beam is not in the catalogue (e.g. LHC, AWAKE).
        Counted like Supercycle.facility_table(): every beam of every cycle, parasitic ones included.
        """
        if key not in self._beams:
            delivered = {}
            for piece in self.footprint(key).pieces:
                for beam in self.catalogue.cycle(piece.key).beams:
                    cycles, protons = delivered.get(beam.destination, (0, 0.0))
                    protons = np.nan if beam.delivered is None else protons + beam.delivered
                    delivered[beam.destination] = (cycles + 1, protons)
            self._beams[key] = delivered
        return self._beams[key]

    # ------------------------------------------------------------------ magnet energy
    def energy_MJ(self, key: str, machine: str) -> float:
        """Magnet energy [MJ] of one occurrence in ``machine`` (average power x length; unknown = 0)."""
        energy = 0.0
        for piece in self.footprint(key).pieces:
            if piece.machine == machine:
                cycle = self.catalogue.cycle(piece.key)
                energy += (cycle.average_power_MW or 0.0) * self.catalogue.length_s(cycle)
        return energy
