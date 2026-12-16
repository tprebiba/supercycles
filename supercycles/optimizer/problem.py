"""
What the optimizer is asked: the supercycles of the scenario (roles), the targets and the rules.

A *role* is one supercycle of the scenario ('Physics', 'LHC filling', ...):
    - its share of the run: fixed (a request, e.g. LHC filling 12 %) or free (decided by the optimizer);
    - the cycles it must contain (``required``, e.g. one SPS.LHC_filling, one PS.MD);
    - the cycles the optimizer may add (``choices``, e.g. 0-3 SPS.SFTLONG, 0-12 SPS.SHiP);
    - or ``fixed``: a Supercycle taken as it is (e.g. Downtime, Dedicated MD).
The optimizer also chooses the length, the SPS filler cycles (Zero), how the free PS BPs are shared
between the PS users (``fill``) and gives the rest to the fillers (PS ZERO, PSB ISOLDE).

Targets are on the run deliverables, with the quantities of Schedule.facility_table():
    'cycles_per_run', 'cycles_per_day', 'protons_per_run', 'average_flux_p_per_s', 'average_current_uA'

>>> AtLeast('SHiP', 'protons_per_run', 4e19)                          # hard: must be met
>>> AtLeast('nTOF', 'average_flux_p_per_s', 2.06e12, hard=False, weight=10)   # soft: shortfall costs
>>> Maximize('NorthArea', 'cycles_per_run', weight=1)                  # objective (relative to the reference)

Starting from an existing scenario:
>>> problem = Problem.from_schedule(Schedule.from_scenario(scenarios.run3),
...                                 choices={'SPS.SFTLONG': (0, 3), 'SPS.SHiP': (0, 12)},
...                                 drop=['SPS.SFTPRO', 'SPS.deGauss'], targets=[...], rules=[...])
"""
import copy
import dataclasses
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from supercycles.catalogue import Catalogue
from supercycles.optimizer.rules import derived_cycles
from supercycles.schedule import Schedule
from supercycles.supercycle import Supercycle

QUANTITIES = ('cycles_per_run', 'cycles_per_day', 'protons_per_run', 'average_flux_p_per_s',
              'average_current_uA')

# Default fill of the machines below the SPS: the PS users share the free PS BPs; ZERO and ISOLDE
# take what is left (a PS ZERO leaves its PSB BP to ISOLDE).
DEFAULT_FILL = ('PS.EAST_T8', 'PS.EAST_T9', 'PS.EAST_TN', 'PS.TOF')
DEFAULT_FILLERS = {'SPS': 'SPS.Zero', 'PS': 'PS.ZERO', 'PSB': 'PSB.ISOLDE'}


def catalogue_with_limits(catalogue: Catalogue, power_limits_MW: Optional[dict] = None,
                          max_supercycle_length_s: Optional[float] = None) -> Catalogue:
    """
    Copy of the catalogue with other machine limits, e.g. {'SPS': 43.0} (MW, supercycle average).
    The original is not modified. Scenario files keep only beam changes, not these limits.
    """
    changed = copy.copy(catalogue)
    changed.machines = dict(catalogue.machines)
    for machine, limit in (power_limits_MW or {}).items():
        changed.machines[machine] = dataclasses.replace(catalogue.machines[machine], average_power_limit_MW=limit)
    if max_supercycle_length_s is not None:
        changed.max_supercycle_length_s = float(max_supercycle_length_s)
    return changed


# ---------------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------------
def _value_text(value: float, of_reference: bool) -> str:
    return f'{value:g} x reference' if of_reference else f'{value:.4g}'


@dataclass(frozen=True)
class AtLeast:
    """
    facility.quantity >= value. hard=False: allowed to miss, each 1 % short costs weight / 100.
    of_reference=True: value is a factor of the reference scenario's value, e.g.
    AtLeast('LHC', 'cycles_per_run', 1.0, of_reference=True): never fewer LHC cycles than the reference.
    """
    facility: str
    quantity: str
    value: float
    hard: bool = True
    weight: float = 1.0
    of_reference: bool = False

    def __str__(self):
        return (f'{self.facility} {self.quantity} >= {_value_text(self.value, self.of_reference)}'
                + ('' if self.hard else ' (soft)'))


@dataclass(frozen=True)
class AtMost:
    """facility.quantity <= value. hard=False: allowed to exceed, each 1 % over costs weight / 100.
    of_reference=True: value is a factor of the reference scenario's value."""
    facility: str
    quantity: str
    value: float
    hard: bool = True
    weight: float = 1.0
    of_reference: bool = False

    def __str__(self):
        return (f'{self.facility} {self.quantity} <= {_value_text(self.value, self.of_reference)}'
                + ('' if self.hard else ' (soft)'))


@dataclass(frozen=True)
class Maximize:
    """
    Maximize facility.quantity: adds weight x quantity / reference to the objective, so that 1 % more
    of every Maximize target is worth the same when the weights are equal. reference: default = the
    value in the reference schedule of the problem.
    """
    facility: str
    quantity: str
    weight: float = 1.0
    reference: Optional[float] = None

    def __str__(self):
        return f'maximize {self.facility} {self.quantity} (weight {self.weight:g})'


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------
@dataclass
class Role:
    """
    One supercycle of the scenario.

    share          : % of the run; None = free, within share_range
    required       : {cycle key: count} always in the supercycle (top-level cycles, injections follow)
    choices        : {cycle key: (min, max)} counts chosen by the optimizer
    length_range   : (min, max) period in BP; max None = longest allowed by the catalogue
    fixed          : a Supercycle used as it is (required / choices ignored)
    in_averages    : counted in the averaged fluxes and currents
    min_fill       : {PS fill cycle: minimum per repetition}, e.g. {'PS.EAST_T9': 1}
    """
    name: str
    share: Optional[float] = None
    share_range: tuple = (0.0, 100.0)
    required: dict = field(default_factory=dict)
    choices: dict = field(default_factory=dict)
    length_range: tuple = (1, None)
    fixed: Optional[Supercycle] = None
    in_averages: bool = True
    min_fill: dict = field(default_factory=dict)

    @property
    def is_fixed(self) -> bool:
        return self.fixed is not None


def required_cycles(sc: Supercycle, decided) -> dict:
    """
    The cycles a supercycle must keep when it is optimized: its top-level cycles (injections follow),
    except those in ``decided`` (chosen by the optimizer, fill, fillers, cycles added by the rules).
    """
    counts = Counter(p.cycle.key for p in sc.placements.values() if p.parent is None and p.cycle.key not in decided)
    return dict(sorted(counts.items()))


# ---------------------------------------------------------------------------
# Problem
# ---------------------------------------------------------------------------
@dataclass
class Problem:
    """
    name             : name of the resulting scenario
    run_length_hours : length of the run
    roles            : list of Role (their order is the display order)
    targets          : list of AtLeast / AtMost / Maximize
    rules            : order rules (rules.py), applied to every supercycle that is placed
    catalogue        : catalogue of the scenario (e.g. with SHiP at 5.2e13)
    reference        : Schedule used to normalise the Maximize targets and to compare with
    fill             : PS cycles that share the free PS BPs
    fillers          : {machine: 1-BP cycle filling what is left}
    regularity       : {facility: (low, high)}: in every optimized supercycle counted in the averages,
                       the flux of the facility stays within low..high x its run average (users want
                       beam in every supercycle, not all of it in one), e.g. {'nTOF': (0.8, 1.2)}
    max_extra_bps    : candidate lengths go from the shortest possible to this many BPs more
    """
    name: str
    run_length_hours: float
    roles: list
    targets: list
    catalogue: Catalogue
    rules: list = field(default_factory=list)
    reference: Optional[Schedule] = None
    fill: tuple = DEFAULT_FILL
    fillers: dict = field(default_factory=lambda: dict(DEFAULT_FILLERS))
    regularity: dict = field(default_factory=dict)
    max_extra_bps: int = 6

    def reference_value(self, facility: str, quantity: str) -> float:
        """Value of facility.quantity in the reference scenario (0 if it does not deliver to it)."""
        if self.reference is None:
            raise ValueError(f'{facility} {quantity}: no reference scenario to take the value from')
        table = self.reference.facility_table().set_index('facility')
        return float(table.loc[facility, quantity]) if facility in table.index else 0.0

    def goal(self, target) -> float:
        """The value an AtLeast / AtMost target asks for (a factor of the reference if of_reference)."""
        if target.of_reference:
            return target.value * self.reference_value(target.facility, target.quantity)
        return target.value

    def role(self, name: str) -> Role:
        for role in self.roles:
            if role.name == name:
                return role
        raise KeyError(f'no role {name!r}')

    def check(self) -> None:
        """Raise ValueError if the problem is inconsistent."""
        problems = []
        fixed_share = sum(role.share for role in self.roles if role.share is not None)
        if all(role.share is not None for role in self.roles) and abs(fixed_share - 100) > 0.05:
            problems.append(f'the shares sum to {fixed_share:.2f} %, not 100 %')
        if fixed_share > 100 + 0.05:
            problems.append(f'the fixed shares already sum to {fixed_share:.2f} %')
        for role in self.roles:
            if not role.in_averages and role.share is None:
                problems.append(f'{role.name}: a supercycle left out of the averages needs a fixed share '
                                f'(the averaged fluxes would not be linear otherwise)')
        for target in self.targets:
            if target.quantity not in QUANTITIES:
                problems.append(f'{target}: unknown quantity, use one of {QUANTITIES}')
            if target.facility not in self.catalogue.facilities:
                problems.append(f'{target}: unknown facility')
            if getattr(target, 'of_reference', False) and self.reference is None:
                problems.append(f'{target}: relative to the reference, but there is no reference scenario')
        for facility, (low, high) in self.regularity.items():
            if facility not in self.catalogue.facilities:
                problems.append(f'regularity: unknown facility {facility!r}')
            if not 0 <= low <= 1 <= high:
                problems.append(f'regularity of {facility}: need low <= 1 <= high, got ({low}, {high})')
        keys = set(self.fill) | set(self.fillers.values())
        for role in self.roles:
            keys |= set(role.required) | set(role.choices)
        for key in keys:
            try:
                self.catalogue.cycle(key)
            except KeyError as error:
                problems.append(str(error))
        if problems:
            raise ValueError('problem is inconsistent:\n  ' + '\n  '.join(problems))

    # ------------------------------------------------------------------ from a scenario
    @classmethod
    def from_schedule(cls, schedule: Schedule, choices: dict, targets: list, rules=(), drop=(),
                      fixed=('Downtime', 'Dedicated MD'), keep_length=(), role_choices: Optional[dict] = None,
                      min_fill: Optional[dict] = None, catalogue: Optional[Catalogue] = None,
                      name: Optional[str] = None, **kwargs) -> 'Problem':
        """
        Roles from an existing scenario: same supercycles, same shares, same in/out of the averages.
        The *required* cycles of each supercycle are its top-level cycles, except
            - those the optimizer decides: ``choices``, the fill and filler cycles, the cycles
              added by the rules (e.g. PS.dG);
            - ``drop``: cycles of the old scenario not wanted any more (e.g. SPS.SFTPRO for SFTLONG).
        fixed        : supercycles kept as they are
        keep_length  : supercycles that may not become longer than in ``schedule``: their required
                       cycles (LHC, AWAKE, MD, ...) keep at least the same rate per hour
        role_choices : {role name: choices} replacing ``choices`` for some roles
        min_fill     : {PS fill cycle: minimum per repetition}, for every optimized role
        catalogue    : catalogue of the new scenario (default: that of the schedule); the fixed
                       supercycles are rebuilt with it
        kwargs       : other Problem fields (fill, fillers, regularity, max_extra_bps)
        """
        catalogue = catalogue if catalogue is not None else schedule.catalogue
        fill = kwargs.get('fill', DEFAULT_FILL)
        fillers = kwargs.get('fillers', DEFAULT_FILLERS)
        decided = set(choices) | set(drop) | set(fill) | set(fillers.values()) | derived_cycles(rules)
        for extra in (role_choices or {}).values():
            decided |= set(extra)

        roles = []
        for sc_name, sc in schedule.supercycles.items():
            share = schedule.time_shares[sc_name]
            in_averages = sc_name not in schedule.not_in_averages
            if sc_name in fixed:
                rebuilt = Supercycle.from_dict(sc.to_dict(), catalogue)
                roles.append(Role(sc_name, share, fixed=rebuilt, in_averages=in_averages))
                continue
            required = required_cycles(sc, decided)
            length_range = (1, sc.period_bp if sc_name in keep_length else None)
            roles.append(Role(sc_name, share, required=required,
                              choices=dict((role_choices or {}).get(sc_name, choices)),
                              length_range=length_range, in_averages=in_averages,
                              min_fill=dict(min_fill or {})))
        return cls(name=name or f'{schedule.name} optimized', run_length_hours=schedule.run_length_hours,
                   roles=roles, targets=list(targets), catalogue=catalogue, rules=list(rules),
                   reference=schedule, **kwargs)
