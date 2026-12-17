"""
Rules on the order of the cycles inside a supercycle.

They have the meaning of the inter-beam constraints of the timing-lic scheduler
(acc-co/timing/timing-lic, timing-lic-scheduler/bcd_model_cp_sat.py), written for the cycles of the
catalogue. Every rule refers to cycle types by key and applies to every occurrence, whether the
cycle is placed on its own or comes as the injection of a downstream cycle (PS.LHC_filling is
placed by SPS.LHC_filling).

    timing-lic          here
    JUST_AFTER          JustAfter(cycle, after=[...])       cycle starts right after one of `after`
    JUST_BEFORE         JustBefore(cycle, before=[...])     cycle ends right before one of `before`
    NEVER_AFTER         NeverAfter(cycle, other, gap)       cycle never within `gap` BP after `other`
    NEVER_BEFORE        NeverBefore(cycle, other, gap)      cycle never within `gap` BP before `other`
    max_in_a_row        MaxInARow(cycle, n)                 at most n back to back
    min_distance        MinDistance(cycle, bps)             starts at least `bps` BP apart
    -                   PrecededBy(cycles, by)              every block of `cycles` starts after `by`
    -                   FollowedBy(cycles, by)              every block of `cycles` ends before `by`
    -                   AtTheEnd(cycles)                    `cycles` together, at the end of the supercycle

PrecededBy / FollowedBy are what the scenarios need most often, e.g. "a deGauss before the LHC-type
injections in the PS":

>>> PrecededBy(['PS.LHC_filling', 'PS.LHC_pilot', 'PS.HiRadMat'], by='PS.dG')

They are built from JustAfter / JustBefore. They also tell the run-level model how many `by` cycles
each supercycle needs (one per block), so that their BPs are kept free.

The SPS conventions for the magnetic history (hysteresis) of the slow-extraction cycles:

>>> AtTheEnd('SPS.Zero')                                          # all the zeros at the end
>>> NeverAfter('SPS.SHiP', 'SPS.Zero')                            # SHiP follows an SFT-like cycle
>>> JustBefore('SPS.MD_parallel', ['SPS.SFTLONG', 'SPS.SFTPRO'])  # the MD in front of an SFT
>>> MaxInARow('SPS.SFTLONG', 1)                                   # never two NA spills in a row

Each rule writes itself in the CP-SAT model of placement.py through ``add_to(grid)``, where
``grid.starts(key, j)`` lists the boolean variables "a cycle `key` starts at BP index j" (0-based,
wrapped around the period: the supercycle repeats). The run level (sharing.py) only uses
``extra_cycles`` and ``allows``, to keep the compositions that can be placed.

``violations(sc)`` checks a rule on an existing supercycle (e.g. a hand-made one), with the same
meaning: it lists where the rule is broken. AtTheEnd is checked up to a rotation (the block in one
piece), as the supercycle repeats.
"""
from collections import Counter
from dataclasses import dataclass


def _as_tuple(value):
    return (value,) if isinstance(value, str) else tuple(value)


def _check_same_machine(grid, rule, keys):
    machines = {grid.machine(key) for key in keys}
    if len(machines) > 1:
        raise ValueError(f'{rule}: all cycles must be in the same machine, got {sorted(machines)}')


def occurrences(counts: dict, table) -> Counter:
    """Occurrences of every cycle type in a supercycle, injections included, from its top-level counts."""
    result = Counter()
    for key, n in counts.items():
        for piece in table.footprint(key).pieces:
            result[piece.key] += n
    return result


class Sequence:
    """The cycles of one machine of an existing supercycle, to check a rule on it."""

    def __init__(self, sc, machine: str):
        self.period = sc.period_bp
        self.timeline = sc.timeline(machine)              # the placement at each BP (None: free)
        self.placements = sc.placements_on(machine)

    def of(self, keys) -> list:
        return [p for p in self.placements if p.cycle.key in keys]

    def previous(self, placement):
        """Key of the cycle that ends right before ``placement`` starts (None: a free BP)."""
        other = self.timeline[(placement.start_bp - 2) % self.period]
        return other.cycle.key if other is not None and other is not placement else None

    def next(self, placement):
        """Key of the cycle that starts right after ``placement`` ends (None: a free BP)."""
        other = self.timeline[(placement.start_bp - 1 + placement.cycle.length_bp) % self.period]
        return other.cycle.key if other is not None and other is not placement else None

    def gap(self, first, second) -> int:
        """BPs from the end of ``first`` to the start of ``second`` (0: right after)."""
        return (second.start_bp - first.start_bp - first.cycle.length_bp) % self.period


def _sequence(sc, keys) -> Sequence:
    """Sequence of the machine of ``keys`` ('SPS.SHiP' -> SPS)."""
    return Sequence(sc, next(iter(keys)).split('.', 1)[0])


class Rule:
    """
    What every rule tells the two models. Besides its CP-SAT constraints (``add_to``), a rule can
    help the run level, which only knows the counts of the cycles of each supercycle:

    extra_cycles : cycles the rule adds (e.g. the dG of PrecededBy)
    allows       : False when no order of these counts can respect the rule
    may_follow   : False when the rule forbids one cycle right after another (used by AtTheEnd)

    and ``violations(sc)`` checks it on an existing supercycle: where it is broken (empty: respected).
    """

    def keys(self) -> set:
        raise NotImplementedError

    def add_to(self, grid) -> None:
        raise NotImplementedError

    def violations(self, sc) -> list:
        raise NotImplementedError

    def extra_cycles(self, counts, table) -> dict:
        return {}

    def allows(self, occurrences: Counter, table, rules) -> bool:
        return True

    def may_follow(self, cycle: str, previous: str) -> bool:
        return True


# ---------------------------------------------------------------------------
# Rules with the meaning of timing-lic
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class JustAfter(Rule):
    """Every ``cycle`` starts right after the end of a cycle in ``after`` (same machine)."""
    cycle: str
    after: tuple

    def __post_init__(self):
        object.__setattr__(self, 'after', _as_tuple(self.after))

    def keys(self) -> set:
        return {self.cycle, *self.after}

    def add_to(self, grid) -> None:
        _check_same_machine(grid, self, self.keys())
        for j in range(grid.period):
            this = grid.starts(self.cycle, j)
            if not this:
                continue
            previous = [x for key in self.after for x in grid.starts(key, j - grid.length(key))]
            grid.model.Add(sum(this) <= sum(previous))

    def allows(self, occurrences, table, rules) -> bool:
        """Each ``cycle`` needs its own ``after`` cycle in front of it."""
        if self.cycle in self.after:
            return True
        return occurrences[self.cycle] <= sum(occurrences[key] for key in self.after)

    def may_follow(self, cycle, previous) -> bool:
        return cycle != self.cycle or previous in self.after

    def violations(self, sc) -> list:
        seq = _sequence(sc, self.keys())
        return [f'{p.cycle.id} at BP {p.start_bp}' for p in seq.of({self.cycle}) if seq.previous(p) not in self.after]

    def __str__(self):
        return f'{self.cycle} just after {" or ".join(self.after)}'


@dataclass(frozen=True)
class JustBefore(Rule):
    """Every ``cycle`` ends right before the start of a cycle in ``before`` (same machine)."""
    cycle: str
    before: tuple

    def __post_init__(self):
        object.__setattr__(self, 'before', _as_tuple(self.before))

    def keys(self) -> set:
        return {self.cycle, *self.before}

    def add_to(self, grid) -> None:
        _check_same_machine(grid, self, self.keys())
        for j in range(grid.period):
            this = grid.starts(self.cycle, j)
            if not this:
                continue
            following = [x for key in self.before for x in grid.starts(key, j + grid.length(self.cycle))]
            grid.model.Add(sum(this) <= sum(following))

    def allows(self, occurrences, table, rules) -> bool:
        """Each ``cycle`` needs its own ``before`` cycle behind it."""
        if self.cycle in self.before:
            return True
        return occurrences[self.cycle] <= sum(occurrences[key] for key in self.before)

    def may_follow(self, cycle, previous) -> bool:
        return previous != self.cycle or cycle in self.before

    def violations(self, sc) -> list:
        seq = _sequence(sc, self.keys())
        return [f'{p.cycle.id} at BP {p.start_bp}' for p in seq.of({self.cycle}) if seq.next(p) not in self.before]

    def __str__(self):
        return f'{self.cycle} just before {" or ".join(self.before)}'


@dataclass(frozen=True)
class NeverAfter(Rule):
    """``cycle`` never starts within ``gap`` BPs after the end of ``other`` (gap=0: not right after)."""
    cycle: str
    other: str
    gap: int = 0

    def keys(self) -> set:
        return {self.cycle, self.other}

    def add_to(self, grid) -> None:
        _check_same_machine(grid, self, self.keys())
        for j in range(grid.period):
            this = grid.starts(self.cycle, j)
            for d in range(self.gap + 1):
                other = grid.starts(self.other, j - grid.length(self.other) - d)
                if this and other:
                    grid.model.Add(sum(this) + sum(other) <= 1)

    def may_follow(self, cycle, previous) -> bool:
        return not (cycle == self.cycle and previous == self.other)

    def violations(self, sc) -> list:
        seq = _sequence(sc, self.keys())
        return [f'{p.cycle.id} at BP {p.start_bp}' for p in seq.of({self.cycle})
                if any(seq.gap(other, p) <= self.gap for other in seq.of({self.other}))]

    def __str__(self):
        where = 'right after' if self.gap == 0 else f'within {self.gap} BP after'
        return f'{self.cycle} never {where} {self.other}'


@dataclass(frozen=True)
class NeverBefore(Rule):
    """``cycle`` never ends within ``gap`` BPs before the start of ``other`` (gap=0: not right before)."""
    cycle: str
    other: str
    gap: int = 0

    def keys(self) -> set:
        return {self.cycle, self.other}

    def add_to(self, grid) -> None:
        _check_same_machine(grid, self, self.keys())
        for j in range(grid.period):
            this = grid.starts(self.cycle, j)
            for d in range(self.gap + 1):
                other = grid.starts(self.other, j + grid.length(self.cycle) + d)
                if this and other:
                    grid.model.Add(sum(this) + sum(other) <= 1)

    def may_follow(self, cycle, previous) -> bool:
        return not (previous == self.cycle and cycle == self.other)

    def violations(self, sc) -> list:
        seq = _sequence(sc, self.keys())
        return [f'{p.cycle.id} at BP {p.start_bp}' for p in seq.of({self.cycle})
                if any(seq.gap(p, other) <= self.gap for other in seq.of({self.other}))]

    def __str__(self):
        where = 'right before' if self.gap == 0 else f'within {self.gap} BP before'
        return f'{self.cycle} never {where} {self.other}'


@dataclass(frozen=True)
class MaxInARow(Rule):
    """At most ``n`` cycles ``cycle`` back to back (the count per supercycle is the max of the choices)."""
    cycle: str
    n: int

    def keys(self) -> set:
        return {self.cycle}

    def add_to(self, grid) -> None:
        length = grid.length(self.cycle)
        for j in range(grid.period):
            if not grid.starts(self.cycle, j):
                continue
            window = [x for q in range(self.n + 1) for x in grid.starts(self.cycle, j + q * length)]
            grid.model.Add(sum(window) <= self.n)

    def allows(self, occurrences, table, rules) -> bool:
        """Every row of at most n needs another cycle of the machine after it."""
        machine = table.machine(self.cycle)
        others = sum(n for key, n in occurrences.items() if key != self.cycle and table.machine(key) == machine)
        return occurrences[self.cycle] <= self.n * others

    def may_follow(self, cycle, previous) -> bool:
        return not (cycle == previous == self.cycle and self.n < 2)

    def violations(self, sc) -> list:
        seq = _sequence(sc, self.keys())
        found = []
        for p in seq.of({self.cycle}):
            if seq.previous(p) == self.cycle:
                continue                                   # not the first of a row
            row, current = 1, p
            while seq.next(current) == self.cycle and row <= self.n:
                current = seq.timeline[(current.start_bp - 1 + current.cycle.length_bp) % seq.period]
                row += 1
            if row > self.n:
                found.append(f'more than {self.n} in a row from BP {p.start_bp}')
        return found

    def __str__(self):
        return f'at most {self.n} {self.cycle} in a row'


@dataclass(frozen=True)
class MinDistance(Rule):
    """Two cycles ``cycle`` start at least ``bps`` BPs apart."""
    cycle: str
    bps: int

    def keys(self) -> set:
        return {self.cycle}

    def add_to(self, grid) -> None:
        if self.bps >= grid.period:
            raise ValueError(f'{self}: distance >= supercycle period ({grid.period} BP)')
        for j in range(grid.period):
            this = grid.starts(self.cycle, j)
            for d in range(1, self.bps):
                other = grid.starts(self.cycle, j + d)
                if this and other:
                    grid.model.Add(sum(this) + sum(other) <= 1)

    def violations(self, sc) -> list:
        seq = _sequence(sc, self.keys())
        starts = [p.start_bp for p in seq.of({self.cycle})]
        return [f'BP {a} and {b}' for a in starts for b in starts if 0 < (b - a) % seq.period < self.bps]

    def __str__(self):
        return f'{self.cycle} at least {self.bps} BP apart'


# ---------------------------------------------------------------------------
# Block rules
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PrecededBy(Rule):
    """
    Every block of back-to-back ``cycles`` starts right after a ``by`` cycle (same machine).
    E.g. PrecededBy(['PS.LHC_filling'], by='PS.dG'): the 4 PS injections of SPS.LHC_filling are
    back to back, the first one right after a dG.
    """
    cycles: tuple
    by: str

    def __post_init__(self):
        object.__setattr__(self, 'cycles', _as_tuple(self.cycles))

    def keys(self) -> set:
        return {*self.cycles, self.by}

    def add_to(self, grid) -> None:
        for cycle in self.cycles:
            if grid.has(cycle):
                JustAfter(cycle, self.cycles + (self.by,)).add_to(grid)

    def extra_cycles(self, counts, table) -> dict:
        """
        Number of ``by`` cycles a supercycle needs, from its top-level cycle counts: one per
        top-level cycle containing one of ``cycles`` (the injections of one cycle are taken as
        one block, as for the LHC-type cycles of the catalogue).
        """
        blocks = sum(n for key, n in counts.items() if key != self.by and table.footprint(key).contains(self.cycles))
        return {self.by: blocks} if blocks else {}

    def may_follow(self, cycle, previous) -> bool:
        return cycle not in self.cycles or previous in self.cycles + (self.by,)

    def violations(self, sc) -> list:
        seq = _sequence(sc, self.keys())
        return [f'{p.cycle.id} at BP {p.start_bp}' for p in seq.of(set(self.cycles))
                if seq.previous(p) not in self.cycles + (self.by,)]

    def __str__(self):
        return f'every block of {", ".join(self.cycles)} right after {self.by}'


@dataclass(frozen=True)
class FollowedBy(Rule):
    """Every block of back-to-back ``cycles`` ends right before a ``by`` cycle (same machine)."""
    cycles: tuple
    by: str

    def __post_init__(self):
        object.__setattr__(self, 'cycles', _as_tuple(self.cycles))

    def keys(self) -> set:
        return {*self.cycles, self.by}

    def add_to(self, grid) -> None:
        for cycle in self.cycles:
            if grid.has(cycle):
                JustBefore(cycle, self.cycles + (self.by,)).add_to(grid)

    def extra_cycles(self, counts, table) -> dict:
        """Number of ``by`` cycles needed: one per top-level cycle containing one of ``cycles``."""
        blocks = sum(n for key, n in counts.items() if key != self.by and table.footprint(key).contains(self.cycles))
        return {self.by: blocks} if blocks else {}

    def may_follow(self, cycle, previous) -> bool:
        return previous not in self.cycles or cycle in self.cycles + (self.by,)

    def violations(self, sc) -> list:
        seq = _sequence(sc, self.keys())
        return [f'{p.cycle.id} at BP {p.start_bp}' for p in seq.of(set(self.cycles))
                if seq.next(p) not in self.cycles + (self.by,)]

    def __str__(self):
        return f'every block of {", ".join(self.cycles)} right before {self.by}'


@dataclass(frozen=True)
class AtTheEnd(Rule):
    """
    All the ``cycles`` together in one block that ends at the last BP of the supercycle (same
    machine). E.g. AtTheEnd('SPS.Zero'): 'SFTLONG + 5x SHiP + 3x Zero', never
    'SFTLONG + Zero + 3x SHiP + Zero + 2x SHiP + Zero'. As the supercycle repeats, the first
    cycle follows the block.
    """
    cycles: tuple

    def __post_init__(self):
        object.__setattr__(self, 'cycles', _as_tuple(self.cycles))

    def keys(self) -> set:
        return set(self.cycles)

    def add_to(self, grid) -> None:
        present = [key for key in self.cycles if grid.has(key)]
        if not present:
            return
        _check_same_machine(grid, self, present)
        # in_block[j]: number of block cycles using BP index j (0 or 1, every BP is used once)
        in_block = []
        for j in range(grid.period):
            using = [x for key in present for k in range(grid.length(key)) for x in grid.starts(key, j - k)]
            in_block.append(sum(using))
        # 0 ... 0 1 ... 1: once the block starts, it lasts until the last BP
        for j in range(grid.period - 1):
            grid.model.Add(in_block[j] <= in_block[j + 1])

    def allows(self, occurrences, table, rules) -> bool:
        """Some other cycle of the machine may come right after the block, and some right before it."""
        block = [key for key in self.cycles if occurrences[key]]
        if not block:
            return True
        machine = table.machine(block[0])
        others = [key for key, n in occurrences.items() if n and key not in self.cycles and table.machine(key) == machine]
        if not others:
            return True                     # the block is the whole supercycle

        def can_follow(cycle, previous):
            return all(rule.may_follow(cycle, previous) for rule in rules)

        after_block = any(can_follow(key, last) for key in others for last in block)
        before_block = any(can_follow(first, key) for key in others for first in block)
        return after_block and before_block

    def violations(self, sc) -> list:
        """The block must be in one piece (checked up to a rotation: the supercycle repeats)."""
        seq = _sequence(sc, self.keys())
        in_block = [p is not None and p.cycle.key in self.cycles for p in seq.timeline]
        pieces = sum(1 for j in range(seq.period) if in_block[j] and not in_block[j - 1])
        return [f'in {pieces} pieces'] if pieces > 1 else []

    def __str__(self):
        return f'{", ".join(self.cycles)} together at the end of the supercycle'


def derived_cycles(rules) -> set:
    """Cycle types added by the rules themselves (the ``by`` of PrecededBy / FollowedBy)."""
    return {rule.by for rule in rules if isinstance(rule, (PrecededBy, FollowedBy))}
