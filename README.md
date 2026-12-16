# Supercycles Modeling and Beam Sharing in the CERN Injectors

A Python package for modeling the supercycles of the CERN proton injector complex (PSB, PS and SPS):
how the basic periods are shared between cycles, how a run is shared between supercycles, and what
each facility receives. A small GUI displays a scenario and its numbers.

<br/><img src='images/run3_physics_new_core.png' width='850'>

**Contact for corrections & suggestions**: [tirsi.prebibaj@cern.ch](mailto:tirsi.prebibaj@cern.ch)


## Installation

```
pip install git+https://github.com/tprebiba/supercycles.git
```

Requirements: Python ≥ 3.8, `numpy`, `scipy`, `pandas`, `matplotlib`, `pyyaml`. The GUI also needs
one Qt binding (PyQt5, PyQt6 or PySide6): `pip install PyQt6`, or install the package with its
`gui` extra, e.g. `pip install -e ".[gui]"` from the repository root.
The optimizer and the scenario generator need OR-tools: `pip install ortools`, or the `optimizer` extra.


## Structure

```
supercycles/
    catalogue.py               Catalogue, CycleType, Beam, Injection, Facility, Machine
    supercycle.py              Supercycle, Placement, Issue, PlacementError
    schedule.py                Schedule: time sharing of a run, cycles / protons / currents over the run;
                               editing, YAML files (save / load), compare_schedules
    plotting.py                plot_supercycle, plot_magnet_current
    gui/                       scenario viewer and editor (Qt):
        editor.py                  Editor: open scenarios, locks, undo / redo, every edit (no widgets)
        window.py                  ScenarioViewer: main window and its tabs
        grid.py                    supercycle plot with mouse and keyboard editing
        compare.py                 Compare tab
        widgets.py                 tables (key values in bold), key numbers, cycle palette, dialogs
    optimizer/                 from what is asked to a scenario (needs ortools):
        specification.py           problem files (YAML): Specification, SupercycleRequest
        problem.py                 Problem, Role, targets AtLeast / AtMost / Maximize
        rules.py                   order rules (JustAfter, NeverBefore, PrecededBy, AtTheEnd, ...), as in timing-lic
        sharing.py                 run level: compositions, hours and fill of the supercycles (MILP)
        placement.py               one supercycle on the BP grid (CP-SAT)
        footprint.py               a cycle type with its injections: BPs, protons, energy
        optimize.py                optimize(problem) -> Result; Infeasible says what cannot be met
        problems/*.yaml            example problems
        gui/                       scenario generator (Qt): window, pages, results, checklist (summary.py)
    data/catalogue/*.yaml      machines & limits, facilities, cycle types of PSB / PS / SPS
    data/profiles/*.csv        SPS magnet current profiles
scenarios/                     one module per scenario of the reference spreadsheet (see below)
examples/                      01_catalogue, 02_build_supercycle, 03_checks_and_deliverables,
                               04_plotting, 05_scenarios, 06_edit_save_compare, 07_optimizer
```

### Catalogue
All data lives in YAML files, not in the code. Every cycle type has a unique key `MACHINE.id`
(e.g. `SPS.SFTPRO`), a length in basic periods (1 BP = 1.2 s), its beam (destination facility,
intensity, transmission) and an explicit list of the upstream cycles injecting into it:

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

A cycle can also send `parasitic` beams elsewhere: every EAST cycle sends one bunch to nTOF
(`parasitic: [{destination: nTOF, intensity: 8.2e+12}]`). The deliverables count every beam, so the
nTOF flux is that of the dedicated TOF cycles plus the parasitic bunches.

Unknown fields (typos), unknown destinations, missing profile files and injections from the wrong
machine are rejected when the catalogue is loaded.

Each machine also has a 1-BP `Downtime` cycle type (`downtime: true`, no beam), used to block BPs
without beam. A scenario can change a beam without touching the files:
`load_catalogue().with_beam('SPS.SHiP', intensity=5.2e13)` returns a modified copy
(`destination='nTOF'` changes a parasitic beam), and `Schedule.set_beam()` / `reset_beam()` change
a beam in an existing scenario.

### Supercycle
- Fixed period in BP, common to all machines. The supercycle repeats: BP 0 is the last BP of the
  previous repetition (wrap-around), so the injections of the first SPS cycle sit at the end of the
  PS and PSB sequences, as in operation.
- The only stored state is the list of placements (cycle type, start BP, parent). Timelines, counts,
  power and fluxes are computed from it.
- `add()` places the injections recursively and either succeeds completely or changes nothing.
  `remove()` takes the injections along.
- `validate()` returns the problems found: length limit, SPS power limit, free BPs, missing injections.

```python
from supercycles import Supercycle

sc = Supercycle('Physics', period_bp=36)
sc.add('SPS', 'SFTPRO', 1)      # + 2x PS.MTE (BP 36, 1) + 2x PSB.MTE (BP 35, 36)
sc.add('SPS', 'deGauss')        # right after the previous SPS cycle
sc.fill('PSB', 'ISOLDE')        # every free PSB BP
print(sc)                       # text grid
sc.validate()                   # [] if everything is fine
sc.facility_table()             # cycles, protons, flux and current per facility
```

Editing an existing supercycle. The period changes where needed, every cycle keeps its injections at
the same offsets (also those wrapped around the end), and each method either succeeds completely
or raises `PlacementError` and changes nothing:

```python
sc.append('SPS', 'AWAKE')        # after the last SPS cycle: in the free BPs there, else lengthening
sc.insert('SPS', 'AWAKE', 10)    # at BP 10, lengthening the supercycle; later cycles move later
sc.conflicts('SPS', 'AWAKE', 10) # top-level cycles in the way of a placement (with its injections)
sc.replace('PS', 'TOF', 2)       # remove what is in the way, then place
sc.insert_bps(13, 2)             # 2 empty BPs before BP 13;  sc.remove_bps(13, 2) undoes it
sc.to_dict()                     # plain description; Supercycle.from_dict() rebuilds it exactly
```


## Scenarios

Each module of `scenarios/` rebuilds one sheet of the reference spreadsheet
(`../reference_docs/beam_sharing_table_example.xlsx`) with the `Supercycle` API:

| Module | Sheet |
|---|---|
| `run3` | Run 3 (no SHiP, SFTPRO FT=4.8s) |
| `run4_ship_ft4p8` | Run 4 with SHiP (SFTPRO=4.8s) |
| `run4_ship_ft9p6` | Run 4 with SHiP (SFTPRO FT=9.6s) |
| `run4_ship_ft9p6_pushed_sps_power` | Run 3 with SHiP (SFTPRO FT=9.6s): same as above with fewer SPS Zero cycles, SPS power at its limit |
| `run4_ship_5p2e13_ft9p6` | Run 4 with 5.2e13 SHiP (SFTPRO FT=9.6s) |

A module defines `SHEET`, `CATALOGUE` (with any scenario-specific assumption, e.g.
`load_catalogue().with_beam('SPS.SHiP', intensity=5.2e13)`), `RUN_LENGTH_HOURS`,
`SPS_AVAILABILITY`, `TIME_SHARES` (% of the run, written as in the sheet: `38.8 * SPS_AVAILABILITY`,
plus `'Downtime': 100 * (1 - SPS_AVAILABILITY)`), `NOT_IN_AVERAGES`, one function per
supercycle and `supercycles()`. `scenarios.ALL` lists them all.

Downtime is modelled as in the sheet, as a temporary solution: a 'Downtime' supercycle made of
1-BP `Downtime` cycles (no beam). There the SPS is down all the time, the PS half and the PSB a
quarter of the time, which gives an availability of 80 % / 90 % / 95 % for SPS / PS / PSB.

All 55 supercycles reproduce the sheet BP by BP. Places where the sheet is inconsistent (a PS
cycle without its PSB injection, a PSB injection used by no PS cycle, a supercycle length that is
not a whole number of BPs) are commented in the scenario files.


## Schedule, scenario files and comparison

`Schedule` shares a run between the supercycles of a scenario, as the spreadsheet does: each
supercycle is played  run length x share / length  times. It gives the availability of each
machine (from the downtime cycles), and per facility the cycles and protons over the run (all
supercycles) and the average flux and current (without the `NOT_IN_AVERAGES` supercycles, e.g.
Dedicated MD and Downtime). The times played, yearly cycles, POT and averaged currents agree with
the sheets. AD (fixed 110 s period, taking some EAST T8 slots) is not modelled yet.

```python
import scenarios
from supercycles import Schedule

schedule = Schedule.from_scenario(scenarios.run4_ship_ft9p6)
schedule.availability('PS')        # 0.9
schedule.availability_table()      # availability and downtime hours per machine
schedule.supercycle_table()        # share of the run, length, repetitions, hours per supercycle
schedule.cycle_table()             # cycles played per cycle type, per run and per day
schedule.facility_table()          # cycles, protons, average flux and current per facility
schedule.per_supercycle_table()    # cycles of each facility per supercycle
```

A `Schedule` holds everything that defines a scenario, so it is also what is edited, saved and
compared. The share of the run of each supercycle is an input: lengthening a supercycle keeps its
hours and lowers the number of times it is played.

```python
variant = schedule.copy('run3 + AWAKE')
variant.supercycles['Physics'].append('SPS', 'AWAKE')
variant.new_supercycle('AWAKE only', period_bp=24, share=2)    # also add_supercycle, remove_supercycle,
variant.rescale_shares(keep=('Downtime',))                      # rename_supercycle, set_share, ...
variant.save('run3_awake.yaml')                                 # Schedule.load('run3_awake.yaml')
compare_schedules(schedule, variant)['facilities']              # A, B, change, change % per facility
```

A scenario file is YAML with the run settings, the time shares, the beams changed with
`with_beam()` (`catalogue_changes`), and every placement of every supercycle on one line
(`{id: 2, cycle: PS.MTE, start_bp: 36, parent: 1}`). The files can also be written by hand:
placements without `id` are added with `add()` (their injections follow), and
`fill: [PSB.ISOLDE]` fills the free BPs at the end.


## Scenario viewer and editor

The GUI (`supercycles/gui/`) shows scenarios and forwards edits; every number and every change
goes through `Supercycle` and `Schedule`. It needs one Qt binding: `pip install PyQt6` (PyQt5 and
PySide6 work too).

```
python -m supercycles.gui                   # from the repository root
python -m supercycles.gui run4_ship_ft9p6   # a given scenario of the package
python -m supercycles.gui my_scenario.yaml  # a scenario file
```

**The window**
- Top: the scenario (drop-down, `*` = unsaved changes), the lock, a message bar with the result of
  the last action, and the key numbers: ISOLDE average current, nTOF and East T8 / T9 / TN average
  fluxes, SHiP protons per run, North Area spills per run, highest SPS power against its limit.
- Left: the run (length, availability per machine, supercycles left out of the averages) and the
  supercycles with their share of the run. Click one to show it.
- Tabs:
  - *Supercycle*: grid, `validate()` result, SPS magnet current, what one repetition delivers;
  - *Facilities*: cycles, protons, fluxes and currents over the run;
  - *Beams*: the intensity assumptions, main and parasitic beams;
  - *Time sharing*: chart of the shares;
  - *Compare*: any two open scenarios, or an edited one against its saved version. It shows the
    key numbers, the facilities with a chart of the relative changes, the supercycles, the beams
    that differ, and two supercycles one above the other with the differing BPs in red.
- In every table the figure of merit of each facility is in bold: the current for ISOLDE; the
  flux for nTOF and the East Area; cycles and protons for the North Area, SHiP, AWAKE and
  HiRadMat; cycles for the LHC. Tables can be sorted, copied (Ctrl+C) and exported to CSV
  (right-click).

**Locks and files**
- Every scenario read from disk (package or YAML file) opens locked. Ctrl+E unlocks the scenario
  shown; File > Duplicate (Ctrl+D) and File > New give editable scenarios.
- Files are written only by Save / Save as. The modules of `scenarios/` are never written: Save
  goes to Save as and writes a YAML file. Saving over a YAML file asks once.

**Editing (unlocked)**
- Supercycles table: double-click a name or a share to change it, tick *Avg.* to include the
  supercycle in the averages. The buttons add (empty, or a copy of any open supercycle),
  duplicate, remove, reorder and rescale the shares to 100 %. The run length can be typed in.
- Grid:
  - drag a cycle from the palette (searchable, grouped by destination). A preview shows where it
    lands (green) and what it replaces (red). Drop to place; Shift+drop to insert, which
    lengthens the supercycle;
  - click a cycle to select it with its injections. Drag it to move it, ←/→ to move it by one BP,
    Delete to remove it;
  - right-click for the rest: insert or remove BPs, fill the free BPs, clear a machine, remove and
    close the gap. The period can be typed above the grid.
- Beams tab: double-click an intensity or a transmission to change it for the whole scenario.
  The change is saved with the scenario; the catalogue files are not touched. Values that differ
  from the catalogue are in bold; right-click a row to reset it.
- Undo / redo: Ctrl+Z / Ctrl+Shift+Z. A refused edit changes nothing and says why in the message
  bar. An edit that makes a supercycle exceed a limit (length, power) is done, with a warning.

<br/><img src='images/gui_scenario_viewer.png' width='850'>


## Scenario generator (optimizer)

`supercycles/optimizer/` builds a scenario from what is asked, instead of by hand. What is asked is
a **problem file** (YAML); the **scenario generator** (`python -m supercycles.optimizer.gui`) edits
it, generates the scenario, compares it with a reference and hands it over to the scenario viewer.
The generated scenario is an ordinary `Schedule`: every number comes from the core, it is saved as
YAML and opened, edited and compared in the viewer like any other. Needs OR-tools
(`pip install ortools`).

```
python -m supercycles.optimizer.gui                       # the first example problem
python -m supercycles.optimizer.gui run4_ship_5p2e13      # an example problem by name
python -m supercycles.optimizer.gui my_problem.yaml       # a problem file
python -m supercycles.optimizer.gui --start run3          # a new problem from a scenario
```

<br/><img src='images/scenario_generator.png' width='850'>

**What is asked** (a problem file, `optimizer/specification.py`), from the most binding to the most free:

| | In the generator | In the file |
|---|---|---|
| Machine limits: SPS power (supercycle average), longest supercycle, beam intensities | 1 Limits & beams | `power_limits_MW`, `max_supercycle_length_s`, `beam_changes` |
| Requests, not negotiated: share of the run of each supercycle (fixed, or free within bounds), the cycles it must contain, its longest length (keeps the rate of its LHC / AWAKE / MD cycles), or kept as it is | 2 Supercycles | `supercycles` |
| Must meet: hard targets, absolute or relative to the reference, e.g. SHiP ≥ 4e19 protons, never fewer LHC cycles than the reference | 3 Targets | `targets` (`at_least`, `at_most`) |
| Wishes: soft targets with a weight, e.g. nTOF flux ≥ its Run 3 value | 3 Targets | `hard: false` |
| Objective: as much as possible of, e.g., NA spills and ISOLDE current | 3 Targets | `maximize` |
| Order rules, e.g. a dG right before the LHC-type PS cycles, the SPS zeros at the end, SHiP never right after a zero, the parallel MD right in front of an SFT cycle ("Add a set of rules"); fairness bands, hard (every user gets beam in every supercycle); minimum PS users per supercycle | 4 Rules & fairness | `rules`, `regularity`, `min_fill` |
| Freedom: cycles the generator may add, min-max per supercycle (e.g. 0-3 SFTLONG, 0-12 SHiP), PS users sharing the free PS BPs, fillers | 5 Freedom | `choices`, `fill`, `fillers` |

Three scenarios can be named: the **start** (where the supercycles and their requests come from), the
**reference** (the values of the "× reference" targets, e.g. never fewer LHC cycles than in Run 3) and
the scenario to **compare with** (e.g. a hand-made sheet).

The **checklist** on the right of the generator lists all of it in words; after Generate it shows what
the scenario achieves next to each line (✓ met, ✗ not met, ! wish short). The last two columns do the
same for the compared scenario: whether a hand-made sheet respects the problem, line by line (order
rules included). If the hard targets cannot all be met, the generator says which one and the best
value found ("SHiP protons / run ≥ 6e19: best found 5.48e19, -8.7 %"). The *Result* page shows the key
numbers against the compared scenario, the supercycles, and each generated supercycle drawn above the
compared one of the same name. *Open in the scenario viewer* (Ctrl+K) opens it there (locked: Ctrl+D
for an editable copy).

Example problems (`supercycles/optimizer/problems/`), all with no supercycle longer than 60 s:
`run4_pushed` (Run 4 with SHiP and SFTLONG, SPS power at its limit, requests of the hand-made sheet),
`run4_pushed_every_user` (every user at least as by hand), `run4_ship_5p2e13` (5.2e13 per SHiP cycle),
`run3_to_run4` (from Run 3, with generic principles; compared with the hand-made Run 4 sheet).

**From Python** (`examples/07_optimizer.py`):

```python
from supercycles.optimizer import optimize
from supercycles.optimizer.specification import Specification, presets

spec = Specification.load(presets()['run4_pushed'])     # or Specification.from_scenario('run3', ...)
result = optimize(spec.build(), progress=print)          # 10-60 s
result.targets_table()                                    # asked, predicted, achieved, met
result.roles_table()                                      # share, length, SPS sequence, power, PS / PSB
result.schedule.save('run4_generated.yaml')               # python -m supercycles.gui run4_generated.yaml
```

**How it solves** (three levels, each a small model):

| Level | Decides | Model |
|---|---|---|
| Run (`sharing.py`) | the composition of every supercycle (counts of SFTLONG, SHiP, Zero, ...; length), its hours, and its PS / PSB fill in whole cycles (EAST, TOF, ZERO, ISOLDE) | MILP, scipy / HiGHS |
| Placement (`placement.py`) | where every cycle goes on the BP grid, with the order rules | CP-SAT, OR-tools |
| Evaluation | everything delivered | `Supercycle` / `Schedule` |

The run level is linear: for a given composition, what a supercycle delivers per hour is fixed, and
the SPS power limit is linear in the counts (average power = sum n P t / T). It is solved in steps:
first with a relaxed fill (which also bounds the best possible objective), then with whole cycles,
then improving one supercycle at a time; the result says how far it can be from the best possible
plan (0.01 % in the examples). The placement is the model of the timing-lic scheduler
(`acc-co/timing/timing-lic`, `timing-lic-scheduler/bcd_model_cp_sat.py`), rewritten for the
catalogue: one boolean per (cycle type, start BP), every BP of every machine used once, min / max
counts, templated cycles and the same order rules (`JustAfter`, `JustBefore`, `NeverAfter`,
`NeverBefore`, `MaxInARow`, `MinDistance`, plus `PrecededBy` / `FollowedBy` and `AtTheEnd`), and
the requested cycles that come several times (2 AWAKE, 3 parallel MDs) spread evenly. Additions: the
supercycle wraps around, and the SPS power limit. The run level already skips the compositions that
the rules forbid (e.g. 2 parallel MDs but one SFTLONG, with "MD right in front of an SFT cycle");
when a supercycle has no possible composition left, the generator says which rule is the reason.

**Results of the examples** (against the hand-made Run 4 sheet, NA 1.887e5 spills per run):
- `run4_pushed_every_user`: the generator finds the hand-made SPS composition in all 9 supercycles and
  the same NA spills. Within this model the hand-made scenario cannot be improved without taking
  something from someone.
- `run4_pushed` (requests of the hand-made sheet): +0.5 % NA spills, the hand-made composition in 8
  of the 9 supercycles (Physics SFTLONG + 5 SHiP + 3 Zero). The longest supercycle decides Physics:
  without the 60 s limit it becomes SFTLONG + 8 SHiP (61 BP, 73 s) for +3.5 % NA spills; at 62.4 s
  SFTLONG + 6 SHiP + 2 Zero.
- `run3_to_run4` (from Run 3; the Run 4 calendar, beams and the 2-injection LHC pilot are inputs, the
  rest generic principles, see the problem description): +3.4 % NA spills, +1.3 % ISOLDE current, nTOF
  and East at their Run 3 fluxes, MD +9 %, with the hand-made Physics, Physics with parallel MD, LHC
  filling and HiRadMat compositions. LHC and AWAKE get +5 % and +1 % against Run 3 instead of +15 % and
  +7 % by hand (the hand-made LHC setup is 35 BP, shorter than Run 3's 46 BP). The hand-made sheet
  respects every limit, request, hard target and fairness band of this problem (only the new SPS order
  conventions not): the generated scenario is at least as good under these principles.
- Without the maximum lengths and the fairness bands: +50 % NA spills, by making 90 s supercycles
  (fewer LHC / AWAKE / MD cycles per hour) and giving each PS user its beam in a few supercycles only.
  These rules are what the hand-made sheets respect without writing it down.
- `run4_ship_5p2e13`: +34 % NA spills against `run4_pushed` (2.53e5), ISOLDE 1.53 µA, nTOF and East
  at their Run 3 fluxes.
- The SPS order conventions (zeros at the end, SHiP never right after a zero, the parallel MD right in
  front of an SFT cycle) change the order of the cycles, not the numbers. With them, the Run 3 request
  of 3 parallel MDs in a 45 BP supercycle cannot give each MD its SFTLONG (3 SFTLONG need at least
  61 BP for the SPS power).

Not modelled yet: PS power or RMS limits (the PS ZERO cycles come only from the competition with
ISOLDE for the PSB BPs), AD, ion cycles, an NA duty factor (only the longest supercycle). A
power limit set in the generator is not stored in scenario files (only beam changes are).


## Relevant presentations and notes

- **Studies on the Future Beam Sharing Across the CERN Injector Complex**
  [CERN EDMS 3288709 (ACC-OP-EN-0001)](https://edms.cern.ch/document/3288709/1.0) (2025)

- **SPS Operation and Future Proton Sharing Scenarios for the ECN3 facility**
  [CERN-PBC-NOTE 2023001](https://cds.cern.ch/record/2848908/files/CERN-PBC-Notes-2023-001.pdf) (2023)
