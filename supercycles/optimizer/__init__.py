"""
supercycles.optimizer: from what is asked to a scenario.

    specification.py  problem files (YAML): what is asked, in plain values; build() -> Problem
    problems/         example problem files (presets())
    problem.py        the solver input: roles (supercycles), targets AtLeast / AtMost / Maximize, rules
    sharing.py        run level (MILP, scipy / HiGHS): composition, hours and PS / PSB fill of every
                      supercycle, SPS power limit; solved in steps (solve_run_level)
    placement.py      one supercycle on the BP grid (CP-SAT, OR-tools), as the timing-lic scheduler does
    rules.py          order rules with the meaning of timing-lic (JUST_AFTER, NEVER_BEFORE, ...)
    footprint.py      a cycle type with its injections: BPs, protons, energy per occurrence
    optimize.py       optimize(problem) -> Result; Infeasible says which hard targets cannot be met
    gui/              the scenario generator:  python -m supercycles.optimizer.gui

The core (Supercycle, Schedule) computes every final number. Needs OR-tools:  pip install ortools
(or: pip install -e ".[optimizer]").

>>> from supercycles.optimizer import optimize
>>> from supercycles.optimizer.specification import Specification, presets
>>> spec = Specification.load(presets()['run4_pushed'])      # or Specification.from_scenario('run3', ...)
>>> result = optimize(spec.build(), progress=print)
>>> result.targets_table(); result.roles_table()
>>> result.schedule.save('generated.yaml')                   # python -m supercycles.gui generated.yaml
"""
from supercycles.optimizer.footprint import CycleTable, Footprint, Piece
from supercycles.optimizer.optimize import Infeasible, Result, Stopped, explain_infeasible, optimize, sequence
from supercycles.optimizer.placement import PlacementInfeasible, Request, place
from supercycles.optimizer.problem import AtLeast, AtMost, Maximize, Problem, Role, catalogue_with_limits
from supercycles.optimizer.rules import (AtTheEnd, FollowedBy, JustAfter, JustBefore, MaxInARow, MinDistance,
                                         NeverAfter, NeverBefore, PrecededBy)
from supercycles.optimizer.sharing import Candidate, NoSolution, Plan, candidates, solve_plan, solve_run_level
