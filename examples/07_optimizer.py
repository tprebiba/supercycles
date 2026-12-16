#%%
"""
07 - Optimizer: from what is asked to a scenario.

What is asked is a *problem file* (supercycles/optimizer/problems/*.yaml, or one saved from the
scenario generator: python -m supercycles.optimizer.gui). It holds the machine limits, the requests
of every supercycle, the targets, the rules and what the optimizer may change. Here:

    run4_pushed              Run 4 with SHiP and SFTLONG, SPS power at its limit, with the requests of
                             the hand-made sheet (scenarios/run4_ship_ft9p6_pushed_sps_power.py)
    run4_pushed_every_user   same, every user at least as by hand
    run4_ship_5p2e13         same as run4_pushed with 5.2e13 protons per SHiP cycle
    run3_to_run4             from Run 3 to Run 4 with generic principles (Run 4 calendar and beams as
                             inputs), compared with the hand-made sheet

Needs OR-tools:  pip install ortools      (10-60 s per problem)
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))   # for scenarios/

import pandas as pd
import scenarios
from supercycles import Schedule
from supercycles.optimizer import Infeasible, AtLeast, Maximize, PrecededBy, optimize
from supercycles.optimizer.gui.summary import checklist            # no Qt needed
from supercycles.optimizer.specification import Specification, load_scenario, presets

pd.set_option('display.width', 250)
pd.set_option('display.max_columns', 20)
pd.set_option('display.max_colwidth', 70)
pd.set_option('display.float_format', '{:.4g}'.format)
by_hand = Schedule.from_scenario(scenarios.run4_ship_ft9p6_pushed_sps_power)


def key_numbers(*schedules):
    """The figures of merit of several scenarios side by side."""
    rows = {}
    for schedule in schedules:
        f = schedule.facility_table().set_index('facility')
        rows[schedule.name] = {
            'SHiP PoT/run': f.loc['SHiP', 'protons_per_run'] if 'SHiP' in f.index else 0,
            'NA spills/run': f.loc['NorthArea', 'cycles_per_run'],
            'ISOLDE uA': f.loc['ISOLDE', 'average_current_uA'],
            'nTOF p/s': f.loc['nTOF', 'average_flux_p_per_s'],
            'EAST T8 p/s': f.loc['EAST_T8', 'average_flux_p_per_s'],
            'EAST T9 p/s': f.loc['EAST_T9', 'average_flux_p_per_s'],
            'EAST TN p/s': f.loc['EAST_TN', 'average_flux_p_per_s'],
            'max SPS MW': max(sc.average_power_MW('SPS') for sc in schedule.supercycles.values()),
        }
    return pd.DataFrame(rows)


#%%
# 1. A problem file, solved
spec = Specification.load(presets()['run4_pushed'])
result = optimize(spec.build(), progress=print)
print(result.summary())
print(result.targets_table())                 # every target: asked, predicted by the MILP, achieved
print(result.roles_table())                   # every supercycle: share, length, SPS sequence, power, PS / PSB
print(key_numbers(by_hand, result.schedule))

#%%
# 2. Every user at least as by hand: the optimizer finds the hand-made SPS compositions again
every_user = optimize(Specification.load(presets()['run4_pushed_every_user']).build())
print(every_user.roles_table()[['supercycle', 'period_bp', 'SPS', 'SPS_MW']])

#%%
# 3. What the hand-made scenario respects without writing it down: without the maximum lengths
#    (60 s, and the LHC / AWAKE / MD rates) and the fairness bands, many more NA spills, by making
#    90 s supercycles and by giving each PS user its beam in a few supercycles only
loose = Specification.load(presets()['run4_pushed'])
loose.name = 'run4 without the implicit rules'
loose.max_supercycle_length_s = None
loose.regularity = {}
loose.targets = [t for t in loose.targets if not getattr(t, 'of_reference', False)]
for request in loose.supercycles:
    request.max_length_bp = None
free = optimize(loose.build())
print(free.roles_table()[['supercycle', 'period_bp', 'SPS', 'PS']])

#%%
# 4. SHiP at 5.2e13: fewer SHiP cycles for the same 4e19, the time goes to the North Area
ship_5p2 = optimize(Specification.load(presets()['run4_ship_5p2e13']).build())
print(key_numbers(by_hand, result.schedule, free.schedule, ship_5p2.schedule))

#%%
# 5. From Run 3 to Run 4 with generic principles (see the description of the problem). The hand-made
#    sheet respects every limit, request, hard target and fairness band of this problem (only the new
#    SPS order conventions not), so the generated scenario is at least as good under these principles.
spec = Specification.load(presets()['run3_to_run4'])
print(spec.description)
from_run3 = optimize(spec.build())
run3 = load_scenario('run3')
print(key_numbers(run3, by_hand, from_run3.schedule))
print(from_run3.roles_table()[['supercycle', 'period_bp', 'SPS', 'SPS_MW']])
for group in checklist(spec, spec.build(), from_run3, by_hand):      # line by line: generated, by hand
    for item in group.items:
        if group.key in ('must', 'wishes', 'objective'):
            print(f'{item.text:50s} {item.asked:42s} {item.achieved:28s} by hand: {item.compared}')

#%%
# 6. A problem written in code, starting from a scenario (here Run 3 with its requests), and a
#    target out of reach: Infeasible says which one
spec = Specification.from_scenario(
    'run3', name='Run 3 with 6e19 for SHiP', drop=['SPS.SFTPRO', 'SPS.deGauss'], keep_length=True,
    choices={'SPS.SFTLONG': (0, 3), 'SPS.SHiP': (0, 12)},
    targets=[AtLeast('SHiP', 'protons_per_run', 6e19),
             AtLeast('LHC', 'cycles_per_run', 1.0, of_reference=True),     # never fewer LHC cycles
             Maximize('NorthArea', 'cycles_per_run')],
    rules=[PrecededBy(['PS.LHC_filling', 'PS.LHC_pilot', 'PS.HiRadMat', 'PS.Scrubbing', 'PS.SPSMD_dedicated'],
                      by='PS.dG')],
    min_fill={'PS.EAST_T8': 1, 'PS.EAST_T9': 1, 'PS.EAST_TN': 1, 'PS.TOF': 1})
try:
    optimize(spec.build())
except Infeasible as error:
    print(error)
spec.save('run3_ship_6e19.yaml')              # opens in the scenario generator

#%%
# The results are ordinary scenarios: save them and open them in the scenario viewer
#   python -m supercycles.gui run4_generated.yaml
result.schedule.save('run4_generated.yaml')
