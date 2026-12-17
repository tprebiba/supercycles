#%%
"""
07 - Optimizer: from what is asked to a scenario.

What is asked is a *problem file* (supercycles/optimizer/presettings/*.yaml, or one saved from the
scenario generator: python -m supercycles.optimizer.gui). It holds the machine limits, the requests
of every supercycle, the targets (one line per user), the rules and what the optimizer may change.
The presettings:

    default          Run 3 to Run 4: SHiP gets 4e19 and the other users change as little as possible
                     (compared with the hand-made sheet, scenarios/run4_ship_ft9p6_pushed_sps_power.py)
    ship_5p4e13      default with 5.4e13 per SHiP cycle
    no_awake         default without AWAKE
    best_case        no AWAKE, SHiP 5.4e13, ISOLDE 5e13 up to 2.5 uA
    run4_hand_made   the requests of the hand-made sheet (shares, contents, lengths), re-optimized

Needs OR-tools:  pip install ortools      (5-120 s per problem)
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))   # for scenarios/

import pandas as pd
from supercycles.optimizer import Infeasible, PrecededBy, Target, optimize
from supercycles.optimizer.gui.summary import checklist            # no Qt needed
from supercycles.optimizer.specification import Specification, load_scenario, presets

pd.set_option('display.width', 250)
pd.set_option('display.max_columns', 20)
pd.set_option('display.max_colwidth', 90)
pd.set_option('display.float_format', '{:.4g}'.format)
run3, by_hand = load_scenario('run3'), load_scenario('run4_ship_ft9p6_pushed_sps_power')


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
            'LHC cycles': f.loc['LHC', 'cycles_per_run'],
            'max SPS MW': max(sc.average_power_MW('SPS') for sc in schedule.supercycles.values()),
        }
    return pd.DataFrame(rows)


#%%
# 1. The default problem, solved
spec = Specification.load(presets()['default'])
print(spec.description)
result = optimize(spec.build(), progress=print)
print(result.summary())
print(result.targets_table())                 # every target: asked, predicted by the MILP, achieved
print(result.roles_table())                   # every supercycle: share, length, SPS sequence, power, PS / PSB
print(key_numbers(run3, by_hand, result.schedule))

# line by line, generated and by hand: the hand-made sheet gives the LHC 15 % more cycles than Run 3
for group in checklist(spec, result.problem, result, by_hand):
    if group.key == 'targets':
        for item in group.items:
            print(f'{item.text:40s} {item.asked:34s} {item.achieved:24s} by hand: {item.compared}')

#%%
# 2. The other presettings, side by side
results = {name: optimize(Specification.load(presets()[name]).build())
           for name in ('ship_5p4e13', 'no_awake', 'best_case', 'run4_hand_made')}
print(key_numbers(by_hand, result.schedule, *(r.schedule for r in results.values())))

#%%
# 3. A problem written in code, starting from a scenario (here Run 3 with its requests), and a
#    target out of reach: Infeasible says which one
spec = Specification.from_scenario(
    'run3', name='Run 3 with 6e19 for SHiP', drop=['SPS.SFTPRO', 'SPS.deGauss'], keep_length=True,
    choices={'SPS.SFTLONG': (0, 3), 'SPS.SHiP': (0, 12)},
    targets=[Target('SHiP', 'protons_per_run', minimum=6e19),
             Target('LHC', 'cycles_per_run', minimum=1.0, relative=True),     # never fewer LHC cycles
             Target('NorthArea', 'cycles_per_run', maximize=True)],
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
