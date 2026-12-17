# Supercycles Modeling and Beam Sharing in the CERN Injectors

A Python package for modeling the supercycles of the CERN proton injector complex (PSB, PS and SPS):
how the basic periods are shared between cycles, how a run is shared between supercycles, and what
each facility receives. It comes with a scenario viewer / editor and a scenario generator (optimizer).

<br/><img src='images/run3_physics_new_core.png' width='850'>

**Contact for corrections & suggestions**: [tirsi.prebibaj@cern.ch](mailto:tirsi.prebibaj@cern.ch)


## Installation

```
pip install git+https://github.com/tprebiba/supercycles.git
```

Requirements: Python ≥ 3.8, `numpy`, `scipy`, `pandas`, `matplotlib`, `pyyaml`. The GUIs need one Qt
binding (`pip install PyQt6`; PyQt5 and PySide6 work too), the optimizer needs OR-tools
(`pip install ortools`). Or, from the repository root: `pip install -e ".[gui,optimizer]"`.


## Structure

```
supercycles/
    catalogue.py               Catalogue, CycleType, Beam, Injection, Facility, Machine
    supercycle.py              Supercycle, Placement, Issue, PlacementError
    schedule.py                Schedule: time sharing of a run, deliverables, editing, YAML files, comparison
    plotting.py                plot_supercycle, plot_magnet_current
    gui/                       scenario viewer and editor (Qt)
    optimizer/                 scenario generator (needs ortools):
        specification.py           problem files (YAML)
        problem.py                 Problem, Role, Target
        rules.py                   order rules, as in timing-lic
        sharing.py                 run level (MILP)
        placement.py               one supercycle on the BP grid (CP-SAT)
        optimize.py                optimize(problem) -> Result
        presettings/*.yaml         ready-made problem files
        gui/                       the generator window
    data/catalogue/*.yaml      machines & limits, facilities, cycle types of PSB / PS / SPS
    data/profiles/*.csv        SPS magnet current profiles
scenarios/                     one module per sheet of the reference spreadsheet
examples/                      01_catalogue ... 07_optimizer
```


## Catalogue

All data lives in YAML files, not in the code. Every cycle type has a key `MACHINE.id` (e.g.
`SPS.SFTPRO`), a length in basic periods (1 BP = 1.2 s), its beam and the upstream cycles injecting
into it:

```yaml
- id: SFTPRO
  length_bp: 9
  average_power_MW: 52.83
  profile: SFTPRO1_10point8.csv
  beam: {destination: NorthArea, intensity: 4.2e+13, transmission: 0.92169}
  injections:
    - {cycle: PS.MTE, bp_offset: -1}     # relative to the start of the SFTPRO cycle
    - {cycle: PS.MTE, bp_offset: 0}
```

A cycle can also send `parasitic` beams (every EAST cycle sends one bunch to nTOF). Errors (typos,
unknown destinations, missing profiles) are rejected at loading. A beam can be changed without
touching the files: `load_catalogue().with_beam('SPS.SHiP', intensity=5.2e13)`.


## Supercycle

A fixed period in BP, common to all machines, that wraps around (the injections of the first SPS
cycle sit at the end of the PS and PSB sequences). The only stored state is the list of placements;
everything else is computed from it. Every edit either succeeds completely or changes nothing.

```python
from supercycles import Supercycle

sc = Supercycle('Physics', period_bp=36)
sc.add('SPS', 'SFTPRO', 1)      # + 2x PS.MTE + 2x PSB.MTE, placed recursively
sc.add('SPS', 'deGauss')        # right after the previous SPS cycle
sc.append('SPS', 'AWAKE')       # after the last SPS cycle; also insert, replace, remove, insert_bps, ...
sc.fill('PSB', 'ISOLDE')        # every free PSB BP
sc.validate()                   # [] if fine: length, SPS power, free BPs, injections
sc.facility_table()             # cycles, protons, flux and current per facility
```


## Scenarios and schedules

Each module of `scenarios/` rebuilds one sheet of the reference spreadsheet
(`../reference_docs/beam_sharing_table_example.xlsx`), BP by BP:

| Module | Sheet |
|---|---|
| `run3` | Run 3 (no SHiP, SFTPRO FT=4.8s) |
| `run4_ship_ft4p8` | Run 4 with SHiP (SFTPRO=4.8s) |
| `run4_ship_ft9p6` | Run 4 with SHiP (SFTPRO FT=9.6s) |
| `run4_ship_ft9p6_pushed_sps_power` | Run 4 with SHiP (SFTPRO FT=9.6s), fewer SPS Zero cycles, SPS power at its limit |
| `run4_ship_5p2e13_ft9p6` | Run 4 with 5.2e13 SHiP (SFTPRO FT=9.6s) |

Downtime is modelled as in the sheet: a 'Downtime' supercycle of 1-BP cycles without beam (SPS /
PS / PSB available 80 / 90 / 95 %). Inconsistencies of the sheet are commented in the modules.

A `Schedule` shares a run between the supercycles, as the spreadsheet does (each supercycle is
played run length x share / length times), and gives what every facility receives. It is also what
is edited, saved and compared:

```python
import scenarios
from supercycles import Schedule, compare_schedules

schedule = Schedule.from_scenario(scenarios.run4_ship_ft9p6)
schedule.facility_table()          # cycles, protons, average flux and current per facility
schedule.supercycle_table()        # share, length, repetitions, hours per supercycle
variant = schedule.copy('variant')
variant.supercycles['Physics'].append('SPS', 'AWAKE')
variant.save('variant.yaml')       # Schedule.load('variant.yaml')
compare_schedules(schedule, variant)['facilities']
```

The modules of `scenarios/` are the hand-made scenarios written as code; a **scenario file** (YAML) is
a saved `Schedule` (run settings, shares, beam changes and every placement). Both open in the viewer
and in the generator, and give the same numbers.


## Scenario viewer and editor

```
python -m supercycles.gui                   # from the repository root
python -m supercycles.gui run4_ship_ft9p6   # a scenario of the package
python -m supercycles.gui my_scenario.yaml  # a scenario file
```

- **The window**: key numbers on top (ISOLDE current, nTOF and East fluxes, SHiP protons, NA spills,
  SPS power); the run and its supercycles on the left; tabs *Supercycle* (grid, checks, SPS magnet
  current), *Facilities*, *Beams*, *Time sharing* and *Compare* (any two open scenarios). The figure
  of merit of each facility is in bold in every table.
- **Locks and files**: scenarios read from disk open locked (Ctrl+E unlocks, Ctrl+D makes an editable
  copy). Files are written only by Save / Save as; the package modules never.
- **Editing**: drag cycles from the palette onto the grid (Shift+drop inserts), drag or ←/→ to move,
  Delete to remove, right-click for the rest; double-click shares, names and beam intensities to
  change them. Undo / redo: Ctrl+Z / Ctrl+Shift+Z.

<br/><img src='images/gui_scenario_viewer.png' width='850'>


## Scenario generator (optimizer)

The generator builds a scenario from what is asked instead of by hand. What is asked is a
**problem file** (YAML), edited in the generator window; the result is an ordinary `Schedule`, saved
and opened in the viewer like any other.

```
python -m supercycles.optimizer.gui                       # the default presetting
python -m supercycles.optimizer.gui best_case             # a presetting by name
python -m supercycles.optimizer.gui my_problem.yaml       # a problem file
```

<br/><img src='images/scenario_generator.png' width='850'>

**What is asked**, one page each:

1. *Limits & beams*: SPS power limit, longest supercycle, beam intensities.
2. *Supercycles*: the share of the run of each supercycle (fixed, or free in a range), the cycles it
   must contain, its longest length, or kept as it is.
3. *Targets*, one line per deliverable: *at least* / *at most* (hard), an *aim* (at least this if
   possible, with a weight) or *maximize*; absolute or × a reference scenario. Each 1 % short of an
   aim costs weight / 100, each 1 % more of a maximized quantity is worth weight / 100.
4. *Rules & fairness*: order rules (dG before the LHC-type PS cycles, SPS zeros at the end, parallel
   MD in front of an SFT cycle, never two SFTLONG in a row, ...), fairness bands (every user gets
   beam in every supercycle).
5. *Freedom*: the cycles the generator may add (e.g. 0-3 SFTLONG, 0-12 SHiP) and the PS users
   sharing the free PS BPs.

The **checklist** on the right lists all of it in words and, after Generate, what the scenario
achieves next to each line (✓ / ✗ / ! short of an aim). A second column assesses a scenario to
**compare with**, e.g. a hand-made sheet. If something cannot be met, the generator says what and the
best value found.

**Presettings** (*File > Open a presetting*, *File > Save as presetting*):

| Presetting | What |
|---|---|
| `default` | Run 3 to Run 4: SHiP gets 4e19 protons, the other users change as little as possible |
| `ship_5p4e13` | `default` with 5.4e13 per SHiP cycle |
| `no_awake` | `default` without AWAKE |
| `best_case` | No AWAKE, SHiP 5.4e13, ISOLDE 5e13 for up to 2.5 µA, East at most at its Run 3 fluxes (RP) |
| `run4_hand_made` | The requests of the hand-made Run 4 sheet (shares, contents, lengths), re-optimized |

`default` starts from Run 3 with the Run 4 physics (SFTLONG, SHiP, 2-injection LHC pilot, no supercycle
longer than 60 s) and the Run 4 calendar for the shares set by time; the other shares are free. Its
targets, × Run 3:

| Deliverable | At least | Aim (weight) | At most |
|---|---|---|---|
| SHiP protons | 4e19 | | |
| LHC, AWAKE cycles | 1.0 | | 1.01 |
| HiRadMat, MD cycles | 0.8 | 1.0 (1) | 1.0 |
| nTOF, East T8 / T9 / TN flux | 0.8 | 1.0 (10) | |
| ISOLDE current | 0.8 | maximize (1) | |
| NA spills | | maximize (1) | |

**Results** (5-16 s each). In all of them LHC, AWAKE, HiRadMat, MD, nTOF and East stay at Run 3 (1.00-1.01);
only NA and ISOLDE change. The hand-made Run 4 sheet gives 1.887e5 NA spills and 1.474 µA.

| Presetting | NA spills | ISOLDE µA |
|---|---|---|
| `run4_hand_made` | 1.891e5 | 1.477 |
| `default` | 1.981e5 | 1.444 |
| `no_awake` | 2.171e5 | 1.448 |
| `ship_5p4e13` | 2.742e5 | 1.550 |
| `best_case` | 2.758e5 | 2.453 |

**From Python** (`examples/07_optimizer.py`):

```python
from supercycles.optimizer import optimize
from supercycles.optimizer.specification import Specification, presets

spec = Specification.load(presets()['default'])
result = optimize(spec.build(), progress=print)
result.targets_table()                        # asked, predicted, achieved
result.roles_table()                          # share, length, SPS sequence, power of each supercycle
result.schedule.save('run4_generated.yaml')   # python -m supercycles.gui run4_generated.yaml
```

**How it solves**, in three levels:

| Level | Decides | Model |
|---|---|---|
| Run (`sharing.py`) | the composition, the hours and the PS / PSB fill of every supercycle | MILP (scipy / HiGHS) |
| Placement (`placement.py`) | where every cycle goes on the BP grid, with the order rules | CP-SAT (OR-tools), the model of the timing-lic scheduler |
| Evaluation | everything delivered | `Supercycle` / `Schedule` |

The run level is linear (for a given composition, what a supercycle delivers per hour is fixed, and
the SPS power is linear in the counts); the result says how far it can be from the best possible plan.

Not modelled yet: PS power or RMS limits, AD, ion cycles, an NA duty factor (only the longest
supercycle).


## Relevant presentations and notes

- **Studies on the Future Beam Sharing Across the CERN Injector Complex**
  [CERN EDMS 3288709 (ACC-OP-EN-0001)](https://edms.cern.ch/document/3288709/1.0) (2025)

- **SPS Operation and Future Proton Sharing Scenarios for the ECN3 facility**
  [CERN-PBC-NOTE 2023001](https://cds.cern.ch/record/2848908/files/CERN-PBC-Notes-2023-001.pdf) (2023)
