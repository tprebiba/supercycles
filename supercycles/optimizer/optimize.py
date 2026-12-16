"""
optimize(problem): from the targets to a Schedule.

    1. run level   (sharing.py)   MILP in steps: a composition and hours for every supercycle, and
                                  its PS / PSB fill in whole cycles (solve_run_level)
    2. placement   (placement.py) CP-SAT: every supercycle on the BP grid, with the rules
       - a composition that cannot be placed is excluded and step 1 runs again
    3. polishing                  if some shares are free, they are solved again with the placed
                                  supercycles, so that the targets hold exactly
    4. evaluation                 the Schedule of the core computes every number (nothing is taken
                                  from the models)
    5. calibration                if the placement could not put exactly the planned fill and an
                                  AtLeast target ends up short, it is raised and 1-4 run again

If the hard targets cannot all be met, Infeasible is raised with the reasons: the hard targets are
made soft and the best value found for each is reported.

>>> result = optimize(problem, progress=print)
>>> result.targets_table()        # each target: asked, predicted by the MILP, achieved
>>> result.roles_table()          # each supercycle: share, length, SPS sequence, power, PS / PSB fill
>>> result.schedule.save('run4_optimized.yaml')       # opens in the scenario viewer
"""
import time
from collections import Counter
from dataclasses import dataclass, field, replace

import pandas as pd

from supercycles.optimizer.footprint import CycleTable
from supercycles.optimizer.placement import PlacementInfeasible, Request, place
from supercycles.optimizer.problem import AtLeast, AtMost, Problem, Role
from supercycles.optimizer.sharing import NoComposition, NoSolution, Plan, solve_plan, solve_run_level
from supercycles.schedule import Schedule, compare_schedules


class Infeasible(ValueError):
    """The problem has no solution. ``reasons``: readable lines saying what cannot be met."""

    def __init__(self, reasons: list):
        super().__init__('no scenario meets every hard requirement:\n  ' + '\n  '.join(reasons))
        self.reasons = reasons


class Stopped(RuntimeError):
    """optimize() was stopped by should_stop()."""


@dataclass
class Result:
    problem: Problem                 # as asked (targets before calibration)
    schedule: Schedule
    plan: Plan                       # run-level solution of the last round (before placement)
    log: list = field(default_factory=list)
    seconds: float = 0.0

    # ------------------------------------------------------------------ tables
    def targets_table(self) -> pd.DataFrame:
        """Every target: asked value, value predicted by the MILP, value of the final schedule."""
        facilities = self.schedule.facility_table().set_index('facility')
        rows = []
        for target, predicted in zip(self.problem.targets, self.plan.predicted):
            achieved = facilities.loc[target.facility, target.quantity] if target.facility in facilities.index else 0.0
            asked = self.problem.goal(target) if isinstance(target, (AtLeast, AtMost)) else None
            row = {'target': str(target), 'asked': asked, 'predicted': predicted, 'achieved': achieved}
            if self.problem.reference is not None:
                row['reference'] = self.problem.reference_value(target.facility, target.quantity)
            if isinstance(target, AtLeast):
                row['met'] = achieved >= asked * (1 - 1e-6)     # solver tolerance
            elif isinstance(target, AtMost):
                row['met'] = achieved <= asked * (1 + 1e-6)
            rows.append(row)
        return pd.DataFrame(rows)

    def roles_table(self) -> pd.DataFrame:
        """Every supercycle: share, length, SPS sequence, SPS power, PS and PSB cycles."""
        rows = []
        for name, sc in self.schedule.supercycles.items():
            rows.append({'supercycle': name, 'share_%': self.schedule.time_shares[name],
                         'period_bp': sc.period_bp, 'length_s': sc.length_s,
                         'SPS': sequence(sc, 'SPS'), 'SPS_MW': sc.average_power_MW('SPS'),
                         'PS': counts_text(sc, 'PS'), 'PSB': counts_text(sc, 'PSB')})
        return pd.DataFrame(rows)

    def compare(self, other: Schedule) -> dict:
        """compare_schedules(other, optimized): tables with the columns A (other), B (optimized), change."""
        return compare_schedules(other, self.schedule)

    @property
    def gap(self) -> float:
        """How far the run-level plan can be from the best possible one (relative), 0 = proven best."""
        if self.plan.bound is None or self.plan.bound == 0:
            return 0.0
        return max(0.0, (self.plan.bound - self.plan.objective) / abs(self.plan.bound))

    def summary(self) -> str:
        lines = [f'{self.problem.name}: {self.seconds:.0f} s, {sum(self.plan.n_candidates.values())} '
                 f'candidate compositions, at most {100 * self.gap:.2g} % from the best possible plan']
        lines += [f'  {message}' for message in self.log]
        return '\n'.join(lines)


def sequence(sc, machine: str = 'SPS') -> str:
    """Cycles of a machine in their order, consecutive ones grouped: 'SFTLONG + 3x Zero + 5x SHiP'."""
    groups = []
    for placement in sc.placements_on(machine):
        name = placement.cycle.id
        if groups and groups[-1][0] == name:
            groups[-1][1] += 1
        else:
            groups.append([name, 1])
    return ' + '.join(name if n == 1 else f'{n}x {name}' for name, n in groups)


def counts_text(sc, machine: str) -> str:
    """Top-level cycles of a machine and their counts: 'EAST_T8 5, TOF 5, ZERO 7'."""
    counts = Counter(p.cycle.id for p in sc.placements_on(machine) if p.parent is None)
    return ', '.join(f'{key} {n}' for key, n in sorted(counts.items()))


# ---------------------------------------------------------------------------
# The optimizer
# ---------------------------------------------------------------------------
def placement_requests(problem: Problem, role: Role, role_plan) -> list:
    """
    Requests of the placement for one role: its composition (exact counts) and its fill (targets).
    The requested cycles that come several times (e.g. 2 AWAKE) are spread over the supercycle.
    """
    requests = {key: Request(key, count=n, spread=role.required.get(key, 0) >= 2)
                for key, n in role_plan.candidate.counts.items()}
    top_machine = list(problem.catalogue.machines)[-1]
    for cycle in problem.fill:
        wanted = round(role_plan.fill.get(cycle, 0.0))
        minimum = role.min_fill.get(cycle, 0)
        if cycle in requests:                           # also required by the role: keep those
            minimum += requests[cycle].count
            wanted += requests[cycle].count
        requests[cycle] = Request(cycle, target=max(wanted, minimum), min_count=minimum)
    for machine, filler in problem.fillers.items():
        if filler not in requests:
            # the composition decides the top machine: no filler there means none
            requests[filler] = Request(filler, count=0) if machine == top_machine else Request(filler)
        elif machine != top_machine:                    # required by the role, more may come
            requests[filler] = Request(filler, min_count=requests[filler].count)
    return list(requests.values())


def _solve_and_place(problem, table, time_limit_s, placement_time_limit_s, max_rounds, log, progress, should_stop):
    """Steps 1-3: run-level plan, placement of every supercycle, polishing of the free shares."""
    excluded = set()
    optimized = [role.name for role in problem.roles if not role.is_fixed]
    for _ in range(max_rounds):
        plan = solve_run_level(problem, table, excluded, time_limit_s, progress=progress, should_stop=should_stop)
        placed, failed = {}, []
        for role in problem.roles:
            if role.is_fixed:
                placed[role.name] = role.fixed
                continue
            if should_stop():
                raise Stopped('stopped')
            progress(f'placement: {role.name} ({optimized.index(role.name) + 1}/{len(optimized)})')
            role_plan = plan.roles[role.name]
            try:
                placed[role.name] = place(role.name, role_plan.candidate.period_bp,
                                          placement_requests(problem, role, role_plan), problem.rules,
                                          catalogue=problem.catalogue, table=table,
                                          time_limit_s=placement_time_limit_s)
            except PlacementInfeasible as error:
                failed.append(role_plan.candidate.key)
                log.append(f'{role.name}: {role_plan.candidate.label()} cannot be placed, excluded ({error})')
        if not failed:
            break
        excluded.update(failed)
    else:
        raise RuntimeError(f'no placeable solution after {max_rounds} rounds:\n' + '\n'.join(log))

    # fixed shares exactly as asked (the solver's hours carry its feasibility tolerance, ~1e-6)
    shares = {role.name: role.share if role.share is not None else plan.roles[role.name].hours / problem.run_length_hours * 100
              for role in problem.roles}
    if any(role.share is None for role in problem.roles):
        progress('polishing the free shares')
        frozen = replace(problem, roles=[replace(role, fixed=placed[role.name]) for role in problem.roles])
        polished = solve_plan(frozen, table, time_limit_s=time_limit_s)
        shares = {name: role_plan.hours / problem.run_length_hours * 100 for name, role_plan in polished.roles.items()}
        log.append('free shares solved again with the placed supercycles')
    return plan, placed, shares


def optimize(problem: Problem, time_limit_s: float = 60.0, placement_time_limit_s: float = 10.0,
             max_rounds: int = 5, calibration_rounds: int = 2, progress=None, should_stop=None) -> Result:
    """
    Solve ``problem``; see the module docstring. Returns a Result.
    time_limit_s           : per MILP solve (the run level makes several)
    placement_time_limit_s : per supercycle placed
    progress(text)         : called with a short message at every step (e.g. print, or a GUI status line)
    should_stop()          : checked between the steps; True raises Stopped
    """
    progress = progress or (lambda text: None)
    should_stop = should_stop or (lambda: False)
    start = time.time()
    problem.check()
    table = CycleTable(problem.catalogue)
    log = []
    working = problem               # same problem, with the AtLeast targets raised by the calibration
    result = None

    for calibration in range(calibration_rounds + 1):
        try:
            plan, placed, shares = _solve_and_place(working, table, time_limit_s, placement_time_limit_s,
                                                    max_rounds, log, progress, should_stop)
        except NoComposition as error:      # a supercycle cannot be made at all: nothing to compare
            raise Infeasible([str(error)])
        except NoSolution:
            if result is not None:          # a raised target went too far: keep the previous result
                log.append('calibration stopped: the raised targets have no solution')
                break
            progress('no solution: finding which hard targets cannot be met')
            raise Infeasible(explain_infeasible(problem, table, time_limit_s))
        if should_stop():
            raise Stopped('stopped')
        schedule = Schedule(placed, shares, problem.run_length_hours,
                            not_in_averages=[role.name for role in problem.roles if not role.in_averages],
                            name=problem.name, description=describe(problem),
                            reference=f'optimized from {problem.reference.name}' if problem.reference else 'optimized',
                            catalogue=problem.catalogue)
        result = Result(problem=problem, schedule=schedule, plan=plan, log=log)

        # 5. calibration: raise the AtLeast targets missed because the fill could not be placed exactly
        achieved = schedule.facility_table().set_index('facility')
        raised, changed = [], False
        for asked, current in zip(problem.targets, working.targets):
            if isinstance(asked, AtLeast):
                value = achieved.loc[asked.facility, asked.quantity] if asked.facility in achieved.index else 0.0
                goal = problem.goal(asked)
                if 0 < value < goal * (1 - 1e-4):
                    current = replace(current, value=current.value * goal / value)
                    changed = True
            raised.append(current)
        if not changed or calibration == calibration_rounds:
            break
        log.append(f'calibration {calibration + 1}: AtLeast targets short after the placement, raised')
        working = replace(working, targets=raised)

    result.seconds = time.time() - start
    progress(f'done in {result.seconds:.0f} s')
    return result


def explain_infeasible(problem: Problem, table: CycleTable, time_limit_s: float = 60.0) -> list:
    """
    Why there is no solution, in readable lines. The hard targets are made soft (a large weight)
    and solved again: the value found for each hard target shows which ones are out of reach.
    """
    hard = [t for t in problem.targets if isinstance(t, (AtLeast, AtMost)) and t.hard]
    soft = [replace(t, hard=False, weight=1000.0) if t in hard else t for t in problem.targets]
    try:
        plan = solve_run_level(replace(problem, targets=soft), table, time_limit_s=time_limit_s, passes=1)
    except NoSolution:
        reasons = ['Even with every target allowed to be missed there is no solution: the requests of the '
                   'supercycles, the machine limits or the fairness bands cannot all hold.']
        if problem.regularity:
            try:
                solve_run_level(replace(problem, targets=soft, regularity={}), table,
                                time_limit_s=time_limit_s, passes=1)
                reasons.append('Without the fairness bands there is a solution: widen them.')
            except NoSolution:
                pass
        return reasons
    reasons = []
    for target, value in zip(problem.targets, plan.predicted):
        if target not in hard:
            continue
        goal = problem.goal(target)
        short = (goal - value) if isinstance(target, AtLeast) else (value - goal)
        if short > 1e-6 * abs(goal):
            reasons.append(f'{target}: cannot be met together with the others; best found {value:.4g} '
                           f'(asked {goal:.4g}, {100 * (value - goal) / goal:+.1f} %)')
    return reasons or ['The hard targets can be met separately but not with whole cycles in every '
                       'supercycle: relax one of them a little.']


def describe(problem: Problem) -> str:
    """Text saved with the scenario: the targets and rules it was optimized for."""
    lines = ['Optimized scenario (supercycles.optimizer).', 'Targets:']
    lines += [f'  - {target}' for target in problem.targets]
    if problem.rules:
        lines.append('Rules:')
        lines += [f'  - {rule}' for rule in problem.rules]
    if problem.regularity:
        lines.append('Regularity (flux in each supercycle / run average): ' +
                     ', '.join(f'{f} {low:g}-{high:g}' for f, (low, high) in problem.regularity.items()))
    return '\n'.join(lines)
