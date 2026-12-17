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
One Target per deliverable says everything asked of it (see Target):

>>> Target('SHiP', 'protons_per_run', minimum=4e19)                                     # must
>>> Target('nTOF', 'average_flux_p_per_s', minimum=0.8, aim=1.0, weight=10, relative=True)  # kept if possible
>>> Target('NorthArea', 'cycles_per_run', maximize=True)                                # objective

A Problem is usually built from a problem file (specification.py: Specification.build), e.g. one
starting from an existing scenario (Specification.from_scenario).
"""
import copy
import dataclasses
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from supercycles.catalogue import Catalogue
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
@dataclass(frozen=True)
class Target:
    """
    Everything asked of one deliverable (facility, quantity), in one line:

        minimum, maximum : never below / above. Hard: no scenario is generated if they cannot hold
                           (the generator then says which ones are out of reach)
        aim              : at least this if possible: each 1 % short costs weight / 100 (more is free:
                           a maximum caps it)
        maximize         : as much as possible: each 1 % more (of the reference value) is worth weight / 100
        relative         : minimum, aim and maximum are factors of the reference scenario's value

    An aim of weight 10 is thus given up by 1 % only for 10 % more of a maximized quantity of weight 1.

    >>> Target('LHC', 'cycles_per_run', minimum=1.0, maximum=1.01, relative=True)    # as in the reference
    >>> Target('ISOLDE', 'average_current_uA', minimum=0.8, maximize=True, relative=True)
    """
    facility: str
    quantity: str
    minimum: Optional[float] = None
    aim: Optional[float] = None
    maximum: Optional[float] = None
    maximize: bool = False
    weight: float = 1.0
    relative: bool = False

    def __str__(self):
        unit = ' x reference' if self.relative else ''
        parts = [f'{sign} {value:.4g}{unit}' for sign, value in (('>=', self.minimum), ('<=', self.maximum))
                 if value is not None]
        if self.aim is not None:
            parts.append(f'aim >= {self.aim:.4g}{unit} (weight {self.weight:g})')
        if self.maximize:
            parts.append(f'maximize (weight {self.weight:g})')
        return f'{self.facility} {self.quantity}: ' + ', '.join(parts or ['nothing asked'])


def within(value: float, minimum=None, maximum=None, tolerance: float = 1e-6) -> bool:
    """minimum <= value <= maximum (None: no bound), with a relative tolerance (default: the solver's)."""
    return ((minimum is None or value >= minimum * (1 - tolerance)) and
            (maximum is None or value <= maximum * (1 + tolerance)))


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
    targets          : list of Target
    rules            : order rules (rules.py), applied to every supercycle that is placed
    catalogue        : catalogue of the scenario (e.g. with SHiP at 5.2e13)
    reference        : Schedule of the relative targets and of the maximized quantities' scale
    fill             : PS cycles that share the free PS BPs
    fillers          : {machine: 1-BP cycle filling what is left}
    regularity       : {facility: (low, high)}: in every optimized supercycle counted in the averages,
                       the flux of the facility stays within low..high x its run average (users want
                       beam in every supercycle, not all of it in one), e.g. {'nTOF': (0.8, 1.2)}
    max_extra_bps    : candidate lengths go from the shortest possible to this many BPs more
    soft_bounds      : None: the minimum / maximum of the targets are hard. A weight: they may be
                       crossed, each 1 % costing soft_bounds / 100 (to find which ones are out of reach)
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
    soft_bounds: Optional[float] = None

    def reference_value(self, facility: str, quantity: str) -> float:
        """Value of facility.quantity in the reference scenario (0 if it does not deliver to it)."""
        if self.reference is None:
            raise ValueError(f'{facility} {quantity}: no reference scenario to take the value from')
        table = self.reference.facility_table().set_index('facility')
        return float(table.loc[facility, quantity]) if facility in table.index else 0.0

    def asked(self, target: Target) -> tuple:
        """(minimum, aim, maximum) of a target in the units of its quantity (None where not asked)."""
        scale = self.reference_value(target.facility, target.quantity) if target.relative else 1.0
        return tuple(None if value is None else value * scale
                     for value in (target.minimum, target.aim, target.maximum))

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
            if (target.relative or target.maximize) and self.reference is None:
                problems.append(f'{target}: needs the values of a reference scenario, there is none')
            levels = [v for v in (target.minimum, target.aim, target.maximum) if v is not None]
            if levels != sorted(levels):
                problems.append(f'{target}: need minimum <= aim <= maximum')
            if target.aim is not None and target.maximize:
                problems.append(f'{target}: an aim or maximize, not both')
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
