"""
Run-level model: which composition each supercycle gets and how many hours it is played, so that the
run meets the targets. A mixed-integer linear program (MILP) solved with HiGHS (scipy.optimize.milp).

Why it is linear
----------------
* For a given composition (counts of every cycle type and a length), what a supercycle delivers per
  repetition is fixed. Run deliverables are sums of (repetitions x deliverables per repetition), and
  repetitions = hours x 3600 / length: linear in the hours.
* The SPS power limit is linear in the counts for a given length (average power = sum n P t / T):
  candidate compositions that break it are simply not generated.
* The PS fill (how many EAST / TOF / ZERO per repetition) shares the free BPs:
  sum_c BPs(c) n[c] = free BPs, for the PS and for the PSB. Every PS user takes one PSB BP, so it
  competes with ISOLDE (the PSB filler).
    - role with a fixed share: its hours are known, so whole cycles per repetition n[k,c] (integers,
      one set per candidate k) keep everything linear and exact;
    - role with a free share: hours x n would not be linear, so the fill is a mix m[c] (cycles over
      the run), turned into whole cycles by the placement and corrected by the polishing step.

Variables
---------
    z[r,k]    binary   role r uses candidate composition k (exactly one per role)
    h[r,k]    >= 0     hours of role r played with candidate k   (h <= hours of the role x z)
    n[r,k,c]  integer  fill cycles of type c per repetition of candidate k  (roles with a fixed share)
    m[r,c]    >= 0     fill cycles of type c over the run                    (roles with a free share)
    d[t]      >= 0     relative shortfall below the aim of target t

Objective: maximize  sum weight x quantity / reference  (targets with maximize)
                   - sum weight x d                     (targets with an aim)
Minimum and maximum of the targets are constraints (with problem.soft_bounds: a slack that costs).
"""
import math
from collections import Counter
from dataclasses import dataclass, field
from itertools import product
from typing import Optional

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

from supercycles.optimizer.footprint import CycleTable
from supercycles.optimizer.problem import Problem, Role
from supercycles.optimizer.rules import occurrences
from supercycles.supercycle import ELEMENTARY_CHARGE, Supercycle


# Relative gap at which a MILP solve stops: 1e-4 of the objective is ~20 NA spills per run. Smaller
# values make each solve much longer (the last 0.01 % takes most of the branching) for nothing visible.
MIP_GAP = 1e-4
# The stepwise run level (solve_run_level) also solves the full problem when it ends further than
# this from its bound (rare: tight targets with whole cycles)
FULL_SOLVE_GAP = 1e-3


class NoSolution(ValueError):
    """The run-level MILP has no solution (minimums / maximums, requests and limits cannot all hold)."""


class NoComposition(NoSolution):
    """A supercycle has no possible composition (choices, length and power limits, rules); says why."""


# ---------------------------------------------------------------------------
# Candidate compositions
# ---------------------------------------------------------------------------
@dataclass
class Candidate:
    """One possible composition of a role: counts of the top-level cycles and length."""
    role: str
    period_bp: int
    length_s: float
    counts: dict                  # top-level cycle key -> count (fill cycles excluded)
    free_bps: dict                # machine -> BPs left for the fill (machines below the top one)
    cycles: dict                  # facility -> beams per repetition (fill excluded)
    protons: dict                 # facility -> protons per repetition (fill excluded)
    power_MW: float               # average power of the top machine (SPS)
    supercycle: Optional[Supercycle] = None    # the supercycle itself, for fixed roles

    @property
    def repetitions_per_hour(self) -> float:
        return 3600.0 / self.length_s

    @property
    def key(self) -> tuple:
        """Identifies the composition (used to exclude one that cannot be placed)."""
        return self.role, self.period_bp, tuple(sorted(self.counts.items()))

    def label(self, top_machine: str = 'SPS') -> str:
        """Short text of the top-machine counts, e.g. '1 SFTLONG + 5 SHiP + 3 Zero (46 BP)'."""
        parts = [f'{n} {key.split(".", 1)[1]}' for key, n in self.counts.items() if key.startswith(top_machine + '.')]
        return ' + '.join(parts) + f' ({self.period_bp} BP)'


def fixed_candidate(role: Role, table: CycleTable) -> Candidate:
    """The single candidate of a fixed role: its supercycle as it is, no fill."""
    sc = role.fixed
    rows = sc.facility_table().set_index('facility')
    counts = Counter(p.cycle.key for p in sc.placements.values() if p.parent is None)
    machines = list(table.catalogue.machines)
    return Candidate(role=role.name, period_bp=sc.period_bp, length_s=sc.length_s, counts=dict(counts),
                     free_bps={m: 0 for m in machines[:-1]},
                     cycles=rows['cycles_per_supercycle'].to_dict(),
                     protons=rows['protons_per_supercycle'].to_dict(),
                     power_MW=sc.average_power_MW(machines[-1]), supercycle=sc)


def candidates(problem: Problem, role: Role, table: CycleTable, check_rules: bool = True) -> list:
    """
    Every composition of a role allowed by its choices, the power limit, the length limit and the
    rules: for each combination of chosen counts, lengths from the shortest feasible one to
    problem.max_extra_bps BPs more (extra BPs are SPS filler cycles, and leave room to the PS / PSB).
    A composition that no order can make respect the rules (e.g. 2 MD_parallel but 1 SFTLONG with
    "MD_parallel just before SFTLONG") is not generated.
    """
    catalogue = problem.catalogue
    machines = list(catalogue.machines)
    top, lower = machines[-1], machines[:-1]
    bp_s = catalogue.basic_period_s
    filler = problem.fillers[top]
    filler_energy = table.energy_MJ(filler, top)
    limit = catalogue.machines[top].average_power_limit_MW
    max_bp = math.floor(catalogue.max_supercycle_length_s / bp_s + 1e-9)
    shortest, longest = role.length_range
    longest = min(longest or max_bp, max_bp)

    # the rules that the counts can check: not those on the PS fill or the lower fillers (decided later)
    decided_later = set(problem.fill) | {key for machine, key in problem.fillers.items() if machine != top}
    checked_rules = [rule for rule in problem.rules if not rule.keys() & decided_later] if check_rules else []

    keys = list(role.choices)
    ranges = [range(low, high + 1) for low, high in role.choices.values()]
    result = []
    for combination in product(*ranges):
        counts = Counter(role.required)
        for key, n in zip(keys, combination):
            if n:
                counts[key] += n
        for rule in problem.rules:                       # e.g. a PS.dG per block of LHC-type PS cycles
            for key, n in rule.extra_cycles(counts, table).items():
                counts[key] = max(counts[key], n)        # only those missing: required ones count too
        used = {m: sum(n * table.bps(key, m) for key, n in counts.items()) for m in machines}
        energy = sum(n * table.energy_MJ(key, top) for key, n in counts.items())
        min_fill_bps = {m: sum(n * table.bps(key, m) for key, n in role.min_fill.items()) for m in lower}

        # shortest length: everything fits, and the power limit is respected with filler cycles
        period = max(shortest, max(used.values()), 1)
        if limit is not None:
            per_bp_budget = limit * bp_s - filler_energy
            period = max(period, math.ceil((energy - used[top] * filler_energy) / per_bp_budget - 1e-9))

        for period_bp in range(period, min(longest, period + problem.max_extra_bps) + 1):
            n_filler = period_bp - used[top]
            with_filler = dict(counts)
            if n_filler:
                with_filler[filler] = with_filler.get(filler, 0) + n_filler
            free = {m: period_bp - used[m] - n_filler * table.bps(filler, m) for m in lower}
            if any(free[m] < min_fill_bps[m] for m in lower):
                continue
            occurring = occurrences(with_filler, table)
            if not all(rule.allows(occurring, table, problem.rules) for rule in checked_rules):
                continue
            power = (energy + n_filler * filler_energy) / (period_bp * bp_s)
            if limit is not None and power > limit + 1e-9:
                continue
            cycles, protons = Counter(), Counter()
            for key, n in with_filler.items():
                for facility, (n_beams, n_protons) in table.beams(key).items():
                    cycles[facility] += n * n_beams
                    protons[facility] += n * n_protons
            result.append(Candidate(role=role.name, period_bp=period_bp, length_s=period_bp * bp_s,
                                    counts=with_filler, free_bps=free, cycles=dict(cycles),
                                    protons=dict(protons), power_MW=power))
    return result


def no_composition_reason(problem: Problem, role: Role, table: CycleTable) -> str:
    """Why a role has no candidate composition, in one readable sentence."""
    limits = f'at most {role.length_range[1]} BP' if role.length_range[1] else 'the longest supercycle'
    without_rules = candidates(problem, role, table, check_rules=False)
    if not without_rules:
        return (f'{role.name}: no composition fits its required cycles and choices within {limits} and the '
                f'power limit. Allow a longer supercycle, a higher power limit or fewer required cycles.')
    blocking = [str(rule) for rule in problem.rules
                if all(not rule.allows(occurrences(c.counts, table), table, problem.rules) for c in without_rules)]
    which = f'the rule "{blocking[0]}"' if len(blocking) == 1 else 'the order rules'
    return (f'{role.name}: no composition respects {which} within {limits} and the power limit (e.g. a cycle '
            f'that must sit right before or after another one needs as many of those as there are of it). '
            f'Allow a longer supercycle, more of the other cycles in the choices, or remove the rule.')


# ---------------------------------------------------------------------------
# A small helper to write the MILP row by row
# ---------------------------------------------------------------------------
class _LinearModel:
    def __init__(self):
        self.lower, self.upper, self.integer, self.names = [], [], [], []
        self.rows = []                # (coefficients {column: value}, lower, upper)
        self.cost = Counter()         # column -> cost (minimized)

    def var(self, name, lower=0.0, upper=np.inf, integer=False) -> int:
        self.names.append(name)
        self.lower.append(lower)
        self.upper.append(upper)
        self.integer.append(1 if integer else 0)
        return len(self.names) - 1

    def add(self, coefficients: dict, lower=-np.inf, upper=np.inf) -> None:
        coefficients = {column: value for column, value in coefficients.items() if value != 0}
        self.rows.append((coefficients, lower, upper))

    def solve(self, time_limit_s: float):
        data, row_index, column_index = [], [], []
        for i, (coefficients, _, _) in enumerate(self.rows):
            for column, value in coefficients.items():
                row_index.append(i)
                column_index.append(column)
                data.append(value)
        matrix = coo_matrix((data, (row_index, column_index)), shape=(len(self.rows), len(self.names)))
        cost = np.zeros(len(self.names))
        for column, value in self.cost.items():
            cost[column] = value
        return milp(cost, integrality=np.array(self.integer),
                    bounds=Bounds(np.array(self.lower), np.array(self.upper)),
                    constraints=LinearConstraint(matrix.tocsr(), [r[1] for r in self.rows], [r[2] for r in self.rows]),
                    options={'time_limit': time_limit_s, 'mip_rel_gap': MIP_GAP, 'disp': False})


# ---------------------------------------------------------------------------
# The run plan
# ---------------------------------------------------------------------------
@dataclass
class RolePlan:
    """What the MILP decided for one role."""
    candidate: Candidate
    hours: float
    fill: dict = field(default_factory=dict)     # fill cycle -> cycles per repetition (fractional)

    @property
    def repetitions(self) -> float:
        return self.hours * self.candidate.repetitions_per_hour


@dataclass
class Plan:
    status: str
    objective: float
    roles: dict              # role name -> RolePlan
    predicted: list          # value of the quantity of each target predicted by the MILP (same order)
    n_candidates: dict       # role name -> number of candidate compositions
    bound: Optional[float] = None   # objective with a relaxed fill: no plan can do better (solve_run_level)


def solve_plan(problem: Problem, table: CycleTable, excluded=frozenset(), time_limit_s: float = 120.0,
               integer_fill: bool = True, keep: Optional[dict] = None) -> Plan:
    """
    Build and solve the MILP.
    excluded     : candidate keys that the placement could not realise
    integer_fill : False: the fill of the roles with a fixed share is continuous too (a relaxation:
                   much faster, and an upper bound of the objective)
    keep         : {role name: candidate key}: these roles keep this composition (the others choose)
    """
    catalogue = problem.catalogue
    machines = list(catalogue.machines)
    lower_machines = machines[:-1]
    run_hours = problem.run_length_hours
    fill_cycles = list(problem.fill) + [problem.fillers[m] for m in lower_machines if m in problem.fillers]
    model = _LinearModel()

    # --- candidates and their variables
    z, h, role_candidates = {}, {}, {}
    for role in problem.roles:
        found = [fixed_candidate(role, table)] if role.is_fixed else candidates(problem, role, table)
        found = [c for c in found if c.key not in excluded]
        if keep and role.name in keep:
            found = [c for c in found if c.key == keep[role.name]]
        if not found:
            raise NoComposition(no_composition_reason(problem, role, table))
        role_candidates[role.name] = found
        role_hours = run_hours * (role.share if role.share is not None else role.share_range[1]) / 100
        for k, candidate in enumerate(found):
            z[role.name, k] = model.var(f'z[{role.name},{k}]', 0, 1, integer=True)
            h[role.name, k] = model.var(f'h[{role.name},{k}]', 0, role_hours)
            model.add({h[role.name, k]: 1, z[role.name, k]: -role_hours}, upper=0)   # h <= hours x z
        model.add({z[role.name, k]: 1 for k in range(len(found))}, 1, 1)             # one composition

        # hours of the role
        hours = {h[role.name, k]: 1 for k in range(len(found))}
        if role.share is not None:
            model.add(hours, run_hours * role.share / 100, run_hours * role.share / 100)
        else:
            model.add(hours, run_hours * role.share_range[0] / 100, run_hours * role.share_range[1] / 100)
    if any(role.share is None for role in problem.roles):                               # whole run
        model.add({h[key]: 1 for key in h}, run_hours, run_hours)

    # --- fill of the machines below the top one (PS users, PS ZERO, PSB ISOLDE)
    # fill[role] = list of (variable, cycle, k, cycles over the run per unit of the variable)
    #   fixed share: one integer variable per candidate k and cycle = cycles per repetition. The hours
    #                of the role are known, so cycles over the run = hours x repetitions/h x n (exact).
    #   free share : one continuous variable per cycle = cycles over the run (a mix, rounded later).
    fill = {}
    for role in problem.roles:
        if role.is_fixed:
            continue
        found = role_candidates[role.name]
        fill[role.name] = []
        if role.share is not None:
            role_hours = run_hours * role.share / 100
            for k, candidate in enumerate(found):
                for cycle in fill_cycles:
                    own = table.machine(cycle)
                    most = candidate.free_bps[own] // table.bps(cycle, own)
                    n = model.var(f'n[{role.name},{k},{cycle}]', 0, most, integer=integer_fill)
                    model.add({n: 1, z[role.name, k]: -most}, upper=0)          # 0 unless k is chosen
                    model.add({n: 1, z[role.name, k]: -role.min_fill.get(cycle, 0)}, lower=0)
                    fill[role.name].append((n, cycle, k, role_hours * candidate.repetitions_per_hour))
                for machine in lower_machines:      # BP balance per repetition (0 = 0 if k is not chosen)
                    row = {variable: table.bps(cycle, machine)
                           for variable, cycle, kk, _ in fill[role.name] if kk == k}
                    row[z[role.name, k]] = -candidate.free_bps[machine]
                    model.add(row, 0, 0)
        else:
            for cycle in fill_cycles:
                fill[role.name].append((model.var(f'm[{role.name},{cycle}]'), cycle, None, 1.0))
            for machine in lower_machines:          # BP balance over the run
                row = {m: table.bps(cycle, machine) for m, cycle, _, _ in fill[role.name]}
                for k, candidate in enumerate(found):
                    row[h[role.name, k]] = -candidate.free_bps[machine] * candidate.repetitions_per_hour
                model.add(row, 0, 0)
            for m, cycle, _, _ in fill[role.name]:   # at least min_fill per repetition
                minimum = role.min_fill.get(cycle, 0)
                if minimum:
                    row = {m: 1}
                    for k, candidate in enumerate(found):
                        row[h[role.name, k]] = -minimum * candidate.repetitions_per_hour
                    model.add(row, lower=0)

    # --- deliverables as linear expressions
    averaged_s = 3600 * run_hours * (1 - sum(r.share for r in problem.roles if not r.in_averages) / 100)

    def role_expression(role, facility, value_of):
        """Beams ('cycles') or protons ('protons') delivered to ``facility`` by one role over the run."""
        coefficients = Counter()
        for k, candidate in enumerate(role_candidates[role.name]):
            per_repetition = getattr(candidate, value_of).get(facility, 0.0)
            coefficients[h[role.name, k]] += per_repetition * candidate.repetitions_per_hour
        for variable, cycle, _, cycles_per_unit in fill.get(role.name, []):
            n_beams, n_protons = table.beams(cycle).get(facility, (0, 0.0))
            coefficients[variable] += cycles_per_unit * (n_protons if value_of == 'protons' else n_beams)
        if any(np.isnan(value) for value in coefficients.values()):
            raise ValueError(f'{facility}: needs beam intensities that are not in the catalogue')
        return coefficients

    def expression(facility, quantity):
        """Coefficients of facility.quantity over the run (quantities of Schedule.facility_table)."""
        value_of = 'protons' if quantity in ('protons_per_run', 'average_flux_p_per_s', 'average_current_uA') else 'cycles'
        averaged = quantity in ('average_flux_p_per_s', 'average_current_uA')
        coefficients = Counter()
        for role in problem.roles:
            if averaged and not role.in_averages:          # e.g. Dedicated MD, Downtime
                continue
            coefficients.update(role_expression(role, facility, value_of))
        factor = {'cycles_per_day': 24 / run_hours, 'average_flux_p_per_s': 1 / averaged_s,
                  'average_current_uA': ELEMENTARY_CHARGE * 1e6 / averaged_s}.get(quantity, 1.0)
        return {column: value * factor for column, value in coefficients.items()}

    # --- regularity: every optimized supercycle gives each facility a flux close to the run average
    reference_table = problem.reference.facility_table().set_index('facility') if problem.reference else None
    for facility, (low, high) in problem.regularity.items():
        run_flux = expression(facility, 'average_flux_p_per_s')
        reference_flux = 1.0
        if reference_table is not None and facility in reference_table.index:
            reference_flux = reference_table.loc[facility, 'average_flux_p_per_s'] or 1.0
        for role in problem.roles:
            if role.is_fixed or not role.in_averages:
                continue
            protons = role_expression(role, facility, 'protons')
            if role.share is not None:
                # hours known: flux of the supercycle = protons / its time, against the run average
                role_s = 3600 * run_hours * role.share / 100
                if role_s == 0:
                    continue

                def flux_minus(fraction):
                    """(flux in this supercycle - fraction x run average flux) / reference flux."""
                    row = Counter({column: value / role_s / reference_flux for column, value in protons.items()})
                    row.subtract({column: fraction * value / reference_flux for column, value in run_flux.items()})
                    return dict(row)
            else:
                # free share (hours x run average would not be linear): against the reference flux

                def flux_minus(fraction):
                    """(protons - fraction x reference flux x time of the supercycle) / reference flux."""
                    row = Counter({column: value / reference_flux for column, value in protons.items()})
                    for k in range(len(role_candidates[role.name])):
                        row[h[role.name, k]] -= fraction * 3600
                    return dict(row)

            model.add(flux_minus(low), lower=0)       # flux >= low x average
            model.add(flux_minus(high), upper=0)      # flux <= high x average

    # --- targets: every row is divided by the value asked, so that 1 % counts the same for all
    for t, target in enumerate(problem.targets):
        row = expression(target.facility, target.quantity)
        if target.maximize:
            reference = problem.reference_value(target.facility, target.quantity)
            if not reference:
                raise ValueError(f'{target}: the reference scenario does not deliver it, nothing to scale with')
            for column, value in row.items():
                model.cost[column] -= target.weight * value / reference
        minimum, aim, maximum = problem.asked(target)
        for bound, sign in ((minimum, 1), (maximum, -1)):
            if bound is None:
                continue
            scale = abs(bound) or 1.0
            scaled = {column: value / scale for column, value in row.items()}
            if problem.soft_bounds:                  # allowed to cross it, at a high cost
                slack = model.var(f'slack[{t},{sign}]')
                model.cost[slack] += problem.soft_bounds
                scaled[slack] = sign
            model.add(scaled, lower=bound / scale) if sign > 0 else model.add(scaled, upper=bound / scale)
        if aim is not None:                          # value / aim + shortfall >= 1
            scale = abs(aim) or 1.0
            shortfall = model.var(f'shortfall[{t}]')
            model.cost[shortfall] += target.weight
            scaled = {column: value / scale for column, value in row.items()}
            scaled[shortfall] = 1
            model.add(scaled, lower=aim / scale)

    # --- solve
    result = model.solve(time_limit_s)
    if result.x is None:
        raise NoSolution(f'run-level problem: {result.message}')
    x = result.x

    roles = {}
    for role in problem.roles:
        found = role_candidates[role.name]
        k = max(range(len(found)), key=lambda i: x[z[role.name, i]])
        plan = RolePlan(candidate=found[k], hours=sum(x[h[role.name, i]] for i in range(len(found))))
        if plan.repetitions > 0:
            for variable, cycle, kk, cycles_per_unit in fill.get(role.name, []):
                if kk is None:                       # mix: cycles over the run -> per repetition
                    plan.fill[cycle] = x[variable] / plan.repetitions
                elif kk == k:                        # per repetition (whole cycles unless relaxed)
                    plan.fill[cycle] = round(x[variable]) if integer_fill else x[variable]
        roles[role.name] = plan

    predicted = []
    for target in problem.targets:
        row = expression(target.facility, target.quantity)
        predicted.append(sum(value * x[column] for column, value in row.items()))
    status = {0: 'optimal', 1: 'time limit (best found)'}.get(result.status, result.message)
    return Plan(status=status, objective=-result.fun, roles=roles, predicted=predicted,
                n_candidates={name: len(found) for name, found in role_candidates.items()})


def solve_run_level(problem: Problem, table: CycleTable, excluded=frozenset(), time_limit_s: float = 60.0,
                    passes: int = 3, progress=lambda text: None, should_stop=lambda: False) -> Plan:
    """
    The run-level MILP in steps that stay fast whatever the solver (the full problem with whole
    cycles for every candidate can take minutes when the targets are tight):

      1. relaxed fill: chooses a composition per role; its objective is an upper bound
      2. whole cycles for these compositions
      3. one role at a time: all its compositions again (whole cycles), the other roles kept;
         repeated while it improves (at most ``passes`` times)
      4. if still further than FULL_SOLVE_GAP from the bound: the full problem, the better one kept

    Returns the best Plan, with ``bound`` (the objective of step 1) to judge how far it can be from
    the best possible plan. should_stop() is checked between the steps: True stops the improvement.
    """
    optimized = [role.name for role in problem.roles if not role.is_fixed]
    progress('run level: choosing the compositions (relaxed fill)')
    relaxed = solve_plan(problem, table, excluded, time_limit_s, integer_fill=False)
    keep = {name: relaxed.roles[name].candidate.key for name in optimized}

    progress('run level: whole cycles for the chosen compositions')
    try:
        best = solve_plan(problem, table, excluded, time_limit_s, keep=keep)
    except NoSolution:
        best = None                          # the chosen compositions miss a minimum / maximum with whole cycles

    for number in range(1, passes + 1):
        improved = False
        for name in optimized:
            if should_stop() and best is not None:
                break
            progress(f'run level: improving {name} (pass {number})')
            others = {other: key for other, key in keep.items() if other != name}
            try:
                plan = solve_plan(problem, table, excluded, time_limit_s, keep=others)
            except NoSolution:
                continue
            if best is None or plan.objective > best.objective + 1e-9:
                best, improved = plan, True
                keep = {role: best.roles[role].candidate.key for role in optimized}
        if not improved:
            break

    # safety net: far from the bound (or nothing found), the whole problem with whole cycles at once
    if best is None or relaxed.objective - best.objective > FULL_SOLVE_GAP * abs(relaxed.objective):
        progress('run level: full problem with whole cycles')
        try:
            full = solve_plan(problem, table, excluded, time_limit_s)
            if best is None or full.objective > best.objective:
                best = full
        except NoSolution:
            if best is None:
                raise
    best.bound = relaxed.objective
    best.n_candidates = relaxed.n_candidates
    return best
