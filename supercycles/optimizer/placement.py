"""
Placement of the cycles of ONE supercycle on the BP grid, with OR-tools CP-SAT.

This is the counterpart of BcdModelCpSat in the timing-lic scheduler
(timing-lic-scheduler/timing_lic_scheduler/bcd_model_cp_sat.py), written for the catalogue:

    timing-lic                                  here
    BeamRequest(shape, min/max repetition)      Request(key, count | target, max_count)
    shape: [(domain, index), ...]               Footprint of the cycle type (with its injections)
    bcd_panel[j][i] / one beam per BP           cover[machine][bp] == 1 (every BP used exactly once)
    fixed_indexes (templated beams)             Request.fixed_bps
    inter_beam_constraints, max_in_a_row, ...   rules.py (same meaning)
    LEIR must be full                           every machine full: SPS Zero, PS ZERO, PSB ISOLDE fill the gaps
    objective: requested repetitions, spread    objective: distance to the target counts, then spreading
    -                                           SPS power limit (linear in the counts)
    -                                           wrap-around: the supercycle repeats (BP 0 = last BP)

Variables: x[request][i] = 1 if one occurrence of the request starts at BP i+1. An occurrence puts
its whole footprint (the cycle and its injections) on the grid, modulo the period.

The result is a Supercycle built with Supercycle.add(), so the core checks it again (no overlap,
injections at the right offsets) and computes every number from it.

>>> sc = place('Physics', 46, [Request('SPS.SFTLONG', count=1), Request('SPS.SHiP', count=5),
...                            Request('SPS.Zero'), Request('PS.EAST_T8', target=5), ...,
...                            Request('PS.ZERO'), Request('PSB.ISOLDE')])
"""
import math
import os
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

from ortools.sat.python import cp_model

from supercycles.catalogue import Catalogue, load_catalogue
from supercycles.optimizer.footprint import CycleTable
from supercycles.optimizer.rules import AtTheEnd
from supercycles.supercycle import Supercycle

ENERGY_SCALE = 1000          # MJ -> kJ: CP-SAT works with integers
DEVIATION_COST = 1000        # one cycle off its target count: worse than any spreading


class PlacementInfeasible(ValueError):
    """The requested cycles cannot be placed in the supercycle with the given rules."""


@dataclass
class Request:
    """
    Cycles of one type to place (with their injections).

    count      : exact number of occurrences; None = free (between min_count and max_count)
    target     : with count None, the number wanted: each occurrence more or less costs 1 in the objective
    min_count  : with count None, lower bound
    max_count  : with count None, upper bound (None = as many as fit)
    fixed_bps  : start BPs imposed (1..period), e.g. to keep a cycle where it is
    spread     : with count >= 2, spread the occurrences evenly over the supercycle when possible
                 (e.g. the 2 AWAKE cycles of an AWAKE supercycle, about half a supercycle apart)
    """
    key: str
    count: Optional[int] = None
    target: Optional[int] = None
    min_count: int = 0
    max_count: Optional[int] = None
    fixed_bps: tuple = field(default_factory=tuple)
    spread: bool = False

    def bounds(self):
        if self.count is not None:
            return self.count, self.count
        return max(self.min_count, len(self.fixed_bps)), self.max_count


class _Grid:
    """The CP-SAT model and the index of who covers / starts at each BP (used by the rules)."""

    def __init__(self, model, period_bp, table: CycleTable):
        self.model = model
        self.period = period_bp
        self.table = table
        self.cover = defaultdict(lambda: [[] for _ in range(period_bp)])     # machine -> bp -> [x]
        self._starts = defaultdict(lambda: [[] for _ in range(period_bp)])   # key -> bp -> [x]

    def add_occurrence(self, footprint, start_index, x):
        """Register that x = 1 puts ``footprint`` at BP index ``start_index`` (0-based)."""
        for piece in footprint.pieces:
            first = start_index + piece.offset
            self._starts[piece.key][first % self.period].append(x)
            for k in range(piece.length):
                self.cover[piece.machine][(first + k) % self.period].append(x)

    def starts(self, key, j) -> list:
        """Variables meaning "a cycle ``key`` starts at BP index j" (j is wrapped)."""
        if key not in self._starts:
            return []
        return self._starts[key][j % self.period]

    def has(self, key) -> bool:
        return key in self._starts

    def length(self, key) -> int:
        return self.table.length(key)

    def machine(self, key) -> str:
        return self.table.machine(key)


def place(name: str, period_bp: int, requests: list, rules=(), catalogue: Optional[Catalogue] = None,
          table: Optional[CycleTable] = None, time_limit_s: float = 10.0, workers: Optional[int] = None,
          anchor: Optional[str] = None, spread: bool = True) -> Supercycle:
    """
    Place the requested cycles on a supercycle of ``period_bp`` BPs and return it.

    requests : list of Request. Every BP of every machine must end up used exactly once, so give a
               free 1-BP filler for each machine (SPS.Zero, PS.ZERO, PSB.ISOLDE).
    rules    : rules of rules.py
    anchor   : key of a cycle with a fixed count put at BP 1 (the supercycle repeats, so this only
               removes equivalent rotations); default: the first such request of the top machine.
               Not used when an AtTheEnd rule already fixes the rotation.
    spread   : avoid putting the cycles that have a target back to back when possible

    Raises PlacementInfeasible with the reasons found when there is no solution.
    """
    catalogue = catalogue if catalogue is not None else load_catalogue()
    table = table if table is not None else CycleTable(catalogue)
    machines = list(catalogue.machines)
    keys = [request.key for request in requests]
    if len(set(keys)) != len(keys):
        raise ValueError(f'one request per cycle type, got {keys}')

    problems = _quick_checks(period_bp, requests, catalogue, table)
    if problems:
        raise PlacementInfeasible(f'{name}: ' + '; '.join(problems))

    model = cp_model.CpModel()
    grid = _Grid(model, period_bp, table)

    # --- one boolean per (request, start BP)
    x = {}
    for request in requests:
        footprint = table.footprint(request.key)
        x[request.key] = [model.NewBoolVar(f'{request.key}@{i + 1}') for i in range(period_bp)]
        for i in range(period_bp):
            grid.add_occurrence(footprint, i, x[request.key][i])
        for bp in request.fixed_bps:
            model.Add(x[request.key][(bp - 1) % period_bp] == 1)

    # --- every BP of every machine used exactly once
    for machine in machines:
        for j in range(period_bp):
            model.Add(sum(grid.cover[machine][j]) == 1)

    # --- counts
    count = {key: sum(x[key]) for key in keys}
    for request in requests:
        low, high = request.bounds()
        if low:
            model.Add(count[request.key] >= low)
        if high is not None:
            model.Add(count[request.key] <= high)

    # --- power limits (supercycle-averaged power, linear in the counts)
    for machine in machines:
        limit = catalogue.machines[machine].average_power_limit_MW
        if limit is None:
            continue
        budget = math.floor(limit * period_bp * catalogue.basic_period_s * ENERGY_SCALE)
        model.Add(sum(round(table.energy_MJ(key, machine) * ENERGY_SCALE) * count[key] for key in keys) <= budget)

    # --- order rules
    for rule in rules:
        rule.add_to(grid)

    # --- symmetry: the supercycle repeats, so its rotations are the same supercycle. One fixed-count
    #     cycle of the top machine starts at BP 1, unless a rule already fixes the rotation (the
    #     block of an AtTheEnd rule ends at the last BP)
    at_the_end = {key for rule in rules if isinstance(rule, AtTheEnd) for key in rule.cycles}
    rotation_fixed = any(request.key in at_the_end and request.count != 0 for request in requests)
    anchor = anchor or _default_anchor(requests, table, machines[-1])
    if anchor is not None and not rotation_fixed and not any(r.fixed_bps for r in requests):
        model.Add(x[anchor][0] == 1)

    # --- objective, in order of importance:
    #     1. as close as possible to the target counts (each cycle more or less costs DEVIATION_COST)
    #     2. requested cycles that come several times spread evenly (timing-lic's uniform spreading):
    #        two of them closer than period / count cost the BPs missing
    #     3. the cycles with a target not back to back: each pair costs 1
    deviations, spreads, lumps = [], [], []
    for request in requests:
        if request.count is None and request.target is not None:
            deviation = model.NewIntVar(0, period_bp, f'dev_{request.key}')
            model.AddAbsEquality(deviation, count[request.key] - request.target)
            deviations.append(deviation)
            if spread:
                length = table.length(request.key)
                for j in range(period_bp):
                    this, following = grid.starts(request.key, j), grid.starts(request.key, j + length)
                    if this and following:
                        lump = model.NewBoolVar(f'lump_{request.key}@{j + 1}')
                        model.Add(sum(this) + sum(following) - 1 <= lump)
                        lumps.append(lump)
        if request.spread and (request.count or 0) >= 2:
            ideal = math.ceil(period_bp / request.count)            # BPs between two occurrences
            for i in range(period_bp):
                for d in range(table.length(request.key), ideal):
                    close = model.NewBoolVar(f'close_{request.key}@{i + 1}+{d}')
                    model.Add(x[request.key][i] + x[request.key][(i + d) % period_bp] - 1 <= close)
                    spreads.append((ideal - d) * close)
    if deviations or spreads or lumps:
        model.Minimize(DEVIATION_COST * sum(deviations) + sum(spreads) + sum(lumps))

    # --- solve
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    solver.parameters.num_workers = workers or max(1, min(8, os.cpu_count() or 1))
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        reason = 'no solution exists' if status == cp_model.INFEASIBLE else f'no solution found in {time_limit_s} s'
        raise PlacementInfeasible(f'{name} ({period_bp} BP): {reason} with these counts and rules')

    # --- build the supercycle with the core (top machine first, so that injections come with their cycle)
    starts = []
    for request in requests:
        machine_rank = machines[::-1].index(table.machine(request.key))
        for i in range(period_bp):
            if solver.Value(x[request.key][i]):
                starts.append((machine_rank, i + 1, request.key))
    sc = Supercycle(name, period_bp, catalogue)
    for _, bp, key in sorted(starts):
        machine, cycle_id = key.split('.', 1)
        sc.add(machine, cycle_id, bp)
    return sc


def _default_anchor(requests, table, top_machine):
    for request in requests:
        if table.machine(request.key) == top_machine and (request.count or 0) >= 1:
            return request.key
    return None


def _quick_checks(period_bp, requests, catalogue, table) -> list:
    """Obvious reasons why there is no solution, as readable messages (like timing-lic's checks)."""
    problems = []
    for request in requests:
        if table.length(request.key) > period_bp:
            problems.append(f'{request.key} ({table.length(request.key)} BP) longer than the supercycle')
    for machine in catalogue.machines:
        needed = sum(request.bounds()[0] * table.bps(request.key, machine) for request in requests)
        if needed > period_bp:
            problems.append(f'{machine}: the minimum counts need {needed} BP, the supercycle has {period_bp}')
        limit = catalogue.machines[machine].average_power_limit_MW
        if limit is not None:
            energy = sum(request.bounds()[0] * table.energy_MJ(request.key, machine) for request in requests)
            power = energy / (period_bp * catalogue.basic_period_s)
            if power > limit + 1e-9:
                problems.append(f'{machine}: the minimum counts give {power:.2f} MW, limit {limit:.2f} MW')
    return problems
