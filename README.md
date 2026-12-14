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
    data/catalogue/*.yaml      machines & limits, facilities, cycle types of PSB / PS / SPS
    data/profiles/*.csv        SPS magnet current profiles
scenarios/                     one module per scenario of the reference spreadsheet (see below)
examples/                      01_catalogue, 02_build_supercycle, 03_checks_and_deliverables,
                               04_plotting, 05_scenarios, 06_edit_save_compare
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


## Relevant presentations and notes

- **Studies on the Future Beam Sharing Across the CERN Injector Complex**
  [CERN EDMS 3288709 (ACC-OP-EN-0001)](https://edms.cern.ch/document/3288709/1.0) (2025)

- **SPS Operation and Future Proton Sharing Scenarios for the ECN3 facility**
  [CERN-PBC-NOTE 2023001](https://cds.cern.ch/record/2848908/files/CERN-PBC-Notes-2023-001.pdf) (2023)
