"""
Problem files: everything asked to the scenario generator, in plain values, saved as YAML.

A Specification says *what is asked*; build() turns it into the Problem the optimizer solves. It is
what the generator window edits, saves and opens, and what scripts can load:

    spec = Specification.load('supercycles/optimizer/problems/run4_pushed.yaml')
    result = optimize(spec.build())

Three scenarios can be named: ``start`` (where the supercycles and their requests come from),
``reference`` (the values of the "x reference" targets, e.g. "never fewer LHC cycles than Run 3";
default: start) and ``compare_with`` (what the result is compared with, e.g. a hand-made sheet;
default: reference).

Contents, from the most binding to the most free:
    machine limits      beam assumptions (beam_changes), SPS power limit, longest supercycle
    requests            one SupercycleRequest per supercycle: share of the run (fixed, or free within
                        bounds), cycles it must contain, longest it may be, or kept as it is
    targets             AtLeast / AtMost (hard: must; soft: wish with a weight), Maximize (objective);
                        values absolute or 'x reference' (of_reference)
    rules               order rules (rules.py), fairness bands (regularity), minimum fill per supercycle
    freedom             cycles the optimizer may add (choices), PS fill cycles, fillers, extra BPs

Scenarios are named as in the scenario viewer: a module of the scenarios package
('run4_ship_ft9p6_pushed_sps_power') or a YAML file (absolute, or relative to the problem file).
"""
import dataclasses
import os
from dataclasses import dataclass, field
from typing import Optional

import yaml

from supercycles.catalogue import load_catalogue
from supercycles.optimizer import rules as rule_types
from supercycles.optimizer.problem import (DEFAULT_FILL, DEFAULT_FILLERS, AtLeast, AtMost, Maximize, Problem, Role,
                                           catalogue_with_limits, required_cycles)
from supercycles.optimizer.rules import derived_cycles
from supercycles.schedule import Schedule
from supercycles.supercycle import Supercycle

PROBLEMS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'problems')

# names used in the files for the targets and the rules
TARGET_KINDS = {'at_least': AtLeast, 'at_most': AtMost, 'maximize': Maximize}
RULE_KINDS = {'preceded_by': rule_types.PrecededBy, 'followed_by': rule_types.FollowedBy,
              'just_after': rule_types.JustAfter, 'just_before': rule_types.JustBefore,
              'never_after': rule_types.NeverAfter, 'never_before': rule_types.NeverBefore,
              'max_in_a_row': rule_types.MaxInARow, 'min_distance': rule_types.MinDistance,
              'at_the_end': rule_types.AtTheEnd}

# Ready-made sets of rules (Rules page: "Add a set of rules"; problem files of problems/)
RULE_SETS = {
    'dG before the LHC-type PS cycles': [
        rule_types.PrecededBy(['PS.LHC_filling', 'PS.LHC_pilot', 'PS.HiRadMat', 'PS.Scrubbing',
                               'PS.SPSMD_dedicated'], by='PS.dG')],
    'SPS hysteresis: zeros at the end, SHiP never right after a zero': [
        rule_types.AtTheEnd('SPS.Zero'),
        rule_types.NeverAfter('SPS.SHiP', 'SPS.Zero')],
    'Parallel MD right in front of an SFT cycle': [
        rule_types.JustBefore('SPS.MD_parallel', ['SPS.SFTLONG', 'SPS.SFTPRO'])],
}


@dataclass
class SupercycleRequest:
    """
    What is asked for one supercycle of the scenario.

    keep           : True: taken as it is from the start scenario (e.g. Downtime, Dedicated MD)
    share          : % of the run (with share_free False: fixed, a request that is not negotiated)
    share_free     : True: the optimizer chooses the share between share_min and share_max
    required       : {cycle key: count} it must contain (top-level cycles, injections follow)
    choices        : {cycle key: (min, max)} it may add; None: the choices of the specification
    max_length_bp  : longest period; None: the catalogue limit. A supercycle that must keep the
                     rate of its LHC / AWAKE / MD cycles is not allowed to get longer.
    in_averages    : counted in the averaged fluxes and currents
    """
    name: str
    share: float = 0.0
    keep: bool = False
    share_free: bool = False
    share_min: float = 0.0
    share_max: float = 100.0
    required: dict = field(default_factory=dict)
    choices: Optional[dict] = None
    max_length_bp: Optional[int] = None
    in_averages: bool = True


@dataclass
class Specification:
    name: str
    start: str                                  # scenario the supercycles come from
    reference: Optional[str] = None             # scenario of the "x reference" values (None: start)
    description: str = ''
    run_length_hours: Optional[float] = None    # None: that of the start scenario
    beam_changes: dict = field(default_factory=dict)       # as Catalogue.beam_changes()
    power_limits_MW: dict = field(default_factory=dict)    # {'SPS': 41.1}; empty: the catalogue's
    max_supercycle_length_s: Optional[float] = None        # None: the catalogue's
    supercycles: list = field(default_factory=list)        # SupercycleRequest
    targets: list = field(default_factory=list)            # AtLeast / AtMost / Maximize
    rules: list = field(default_factory=list)              # rules.py
    regularity: dict = field(default_factory=dict)         # {facility: (low, high)}
    min_fill: dict = field(default_factory=dict)           # {PS fill cycle: minimum per repetition}
    choices: dict = field(default_factory=dict)            # {cycle key: (min, max)}
    compare_with: Optional[str] = None          # scenario the result is compared with (None: reference)
    fill: tuple = DEFAULT_FILL
    fillers: dict = field(default_factory=lambda: dict(DEFAULT_FILLERS))
    max_extra_bps: int = 6
    directory: str = field(default='', repr=False)        # of the problem file (relative scenario paths)

    # ------------------------------------------------------------------ from a scenario
    @classmethod
    def from_scenario(cls, start: str, name: Optional[str] = None, choices: Optional[dict] = None, drop=(),
                      keep=('Downtime', 'Dedicated MD'), keep_length=(), scenario_modules: Optional[dict] = None,
                      directory: str = '', **fields) -> 'Specification':
        """
        A specification with the supercycles of scenario ``start``: same shares (fixed), same
        required cycles (its top-level cycles except those decided by the optimizer and ``drop``),
        same beam assumptions.
        keep         : supercycles taken as they are
        keep_length  : supercycles that may not get longer (True: all but Physics)
        fields       : other fields of the specification (targets, rules, regularity, min_fill, ...)
        """
        schedule = load_scenario(start, scenario_modules, directory)
        spec = cls(name=name or f'{schedule.name} generated', start=start, choices=dict(choices or {}),
                   run_length_hours=schedule.run_length_hours,
                   beam_changes=schedule.catalogue.beam_changes(), directory=directory, **fields)
        if keep_length is True:
            keep_length = [n for n in schedule.supercycles if n != 'Physics']
        decided = spec.decided_cycles() | set(drop)
        for sc_name, sc in schedule.supercycles.items():
            spec.supercycles.append(SupercycleRequest(
                name=sc_name, share=round(schedule.time_shares[sc_name], 6), keep=sc_name in keep,
                required={} if sc_name in keep else required_cycles(sc, decided),
                max_length_bp=sc.period_bp if sc_name in keep_length and sc_name not in keep else None,
                in_averages=sc_name not in schedule.not_in_averages))
        return spec

    def decided_cycles(self) -> set:
        """Cycles placed by the optimizer itself: never 'required' (choices, fill, fillers, rules)."""
        decided = set(self.choices) | set(self.fill) | set(self.fillers.values()) | derived_cycles(self.rules)
        for request in self.supercycles:
            decided |= set(request.choices or {})
        return decided

    @property
    def compared_name(self) -> str:
        """Scenario the result is compared with: compare_with, else the reference, else the start."""
        return self.compare_with or self.reference or self.start

    def request(self, name: str) -> SupercycleRequest:
        for request in self.supercycles:
            if request.name == name:
                return request
        raise KeyError(f'no supercycle {name!r}')

    # ------------------------------------------------------------------ to the solver
    def catalogue(self):
        """Catalogue of the problem: the catalogue files, with the beam changes and the machine limits."""
        catalogue = load_catalogue().with_beams(self.beam_changes)
        return catalogue_with_limits(catalogue, self.power_limits_MW, self.max_supercycle_length_s)

    def build(self, scenario_modules: Optional[dict] = None) -> Problem:
        """The Problem the optimizer solves (raises ValueError / KeyError with what is wrong)."""
        start = load_scenario(self.start, scenario_modules, self.directory)
        reference = load_scenario(self.reference or self.start, scenario_modules, self.directory)
        catalogue = self.catalogue()
        roles = []
        for request in self.supercycles:
            share = None if request.share_free else request.share
            if request.keep:
                if request.name not in start.supercycles:
                    raise KeyError(f'{request.name}: kept as it is, but {self.start} has no such supercycle')
                rebuilt = Supercycle.from_dict(start.supercycles[request.name].to_dict(), catalogue)
                roles.append(Role(request.name, share, share_range=(request.share_min, request.share_max),
                                  fixed=rebuilt, in_averages=request.in_averages))
            else:
                choices = self.choices if request.choices is None else request.choices
                roles.append(Role(request.name, share, share_range=(request.share_min, request.share_max),
                                  required=dict(request.required), choices={k: tuple(v) for k, v in choices.items()},
                                  length_range=(1, request.max_length_bp), in_averages=request.in_averages,
                                  min_fill=dict(self.min_fill)))
        problem = Problem(name=self.name, run_length_hours=self.run_length_hours or start.run_length_hours,
                          roles=roles, targets=list(self.targets), catalogue=catalogue, rules=list(self.rules),
                          reference=reference, fill=tuple(self.fill), fillers=dict(self.fillers),
                          regularity={f: tuple(band) for f, band in self.regularity.items()},
                          max_extra_bps=self.max_extra_bps)
        problem.check()
        return problem

    # ------------------------------------------------------------------ files
    def to_dict(self) -> dict:
        """Plain values, as written in the YAML files (defaults left out of the requests)."""
        default_request = SupercycleRequest(name='')
        requests = []
        for request in self.supercycles:
            row = {'name': request.name}
            for key, value in dataclasses.asdict(request).items():
                if key != 'name' and value != getattr(default_request, key):
                    row[key] = value
            if row.get('choices'):
                row['choices'] = {k: list(v) for k, v in row['choices'].items()}
            requests.append(row)
        return {
            'name': self.name, 'description': self.description, 'start': self.start,
            'reference': self.reference, 'compare_with': self.compare_with,
            'run_length_hours': self.run_length_hours,
            'beam_changes': self.beam_changes, 'power_limits_MW': self.power_limits_MW,
            'max_supercycle_length_s': self.max_supercycle_length_s,
            'supercycles': requests,
            'targets': [target_to_dict(t) for t in self.targets],
            'rules': [rule_to_dict(r) for r in self.rules],
            'regularity': {f: list(band) for f, band in self.regularity.items()},
            'min_fill': dict(self.min_fill),
            'choices': {k: list(v) for k, v in self.choices.items()},
            'fill': list(self.fill), 'fillers': dict(self.fillers), 'max_extra_bps': self.max_extra_bps,
        }

    @classmethod
    def from_dict(cls, data: dict, directory: str = '') -> 'Specification':
        data = dict(data)
        requests = [SupercycleRequest(**row) for row in data.pop('supercycles', [])]
        for request in requests:
            if request.choices is not None:
                request.choices = {k: tuple(v) for k, v in request.choices.items()}
        targets = [target_from_dict(t) for t in data.pop('targets', [])]
        rules = [rule_from_dict(r) for r in data.pop('rules', [])]
        spec = cls(**{key: value for key, value in data.items() if value is not None},
                   supercycles=requests, targets=targets, rules=rules, directory=directory)
        spec.choices = {k: tuple(v) for k, v in spec.choices.items()}
        spec.regularity = {f: tuple(band) for f, band in spec.regularity.items()}
        spec.fill = tuple(spec.fill)
        return spec

    def save(self, path: str) -> None:
        """YAML file: small collections on one line, numbers as 4.0e+19 (read back as numbers)."""
        with open(path, 'w') as f:
            f.write(f'# Problem file of the scenario generator (supercycles.optimizer): {self.name}\n')
            yaml.dump(self.to_dict(), f, Dumper=_ProblemDumper, sort_keys=False, allow_unicode=True,
                      width=110, default_flow_style=None)
        self.directory = os.path.dirname(os.path.abspath(path))

    @classmethod
    def load(cls, path: str) -> 'Specification':
        with open(path) as f:
            data = yaml.safe_load(f)
        return cls.from_dict(data, directory=os.path.dirname(os.path.abspath(path)))


class _ProblemDumper(yaml.SafeDumper):
    """Writes floats readably: 4.0e+19 rather than 40000000000000000000.0 (with a '.', so that YAML 1.1
    reads them back as numbers)."""


def _represent_float(dumper, value):
    text = f'{value:.6g}'
    if 'e' in text and '.' not in text.split('e')[0]:
        text = text.replace('e', '.0e')
    elif 'e' not in text and '.' not in text and text not in ('inf', '-inf', 'nan'):
        text += '.0'
    return dumper.represent_scalar('tag:yaml.org,2002:float', text)


_ProblemDumper.add_representer(float, _represent_float)


# ---------------------------------------------------------------------------
# Scenarios, targets and rules as plain values
# ---------------------------------------------------------------------------
def package_scenarios() -> dict:
    """The modules of the scenarios package (repository root), or {} if it cannot be imported."""
    try:
        import scenarios
        return dict(scenarios.ALL)
    except ImportError:
        return {}


def load_scenario(name: str, scenario_modules: Optional[dict] = None, directory: str = '') -> Schedule:
    """A scenario by module name (scenarios package) or by YAML path (relative to ``directory``)."""
    if name.endswith(('.yaml', '.yml')):
        return Schedule.load(name if os.path.isabs(name) else os.path.join(directory, name))
    modules = scenario_modules if scenario_modules is not None else package_scenarios()
    if name not in modules:
        raise KeyError(f'unknown scenario {name!r}; known: {sorted(modules)}')
    return Schedule.from_scenario(modules[name])


def presets() -> dict:
    """Problem files shipped with the package: {name: path}."""
    if not os.path.isdir(PROBLEMS_DIR):
        return {}
    return {os.path.splitext(f)[0]: os.path.join(PROBLEMS_DIR, f)
            for f in sorted(os.listdir(PROBLEMS_DIR)) if f.endswith(('.yaml', '.yml'))}


def target_to_dict(target) -> dict:
    kind = next(name for name, cls in TARGET_KINDS.items() if isinstance(target, cls))
    row = {'kind': kind}
    for key, value in dataclasses.asdict(target).items():
        default = type(target).__dataclass_fields__[key].default
        if value != default or key in ('facility', 'quantity', 'value'):
            row[key] = value
    return row


def target_from_dict(row: dict):
    row = dict(row)
    return TARGET_KINDS[row.pop('kind')](**row)


def rule_to_dict(rule) -> dict:
    kind = next(name for name, cls in RULE_KINDS.items() if isinstance(rule, cls))
    row = {'rule': kind}
    for key, value in dataclasses.asdict(rule).items():
        row[key] = list(value) if isinstance(value, tuple) else value
    return row


def rule_from_dict(row: dict):
    row = dict(row)
    return RULE_KINDS[row.pop('rule')](**row)
