# Implementation plan: scenario generator (GUI for the optimizer)

## Overview
A separate application, `python -m supercycles.optimizer.gui`, to write down everything a new scenario
must respect (machine limits, requests that are non-negotiable, targets, wishes, order rules, what may
change), generate the scenario with the optimizer, compare it with a reference and hand it to the
scenario viewer (`supercycles.gui`) for viewing and editing. The code under `supercycles/gui/` is not
modified; the generator only imports its widgets (tables, message bar, formats) and its window class.

## Architecture decisions
- **Problem files.** What is asked is a plain, saveable *specification* (`optimizer/specification.py`,
  YAML), not code: start scenario, reference, run length, beam assumptions, machine limits, one request
  per supercycle, targets, rules, regularity, freedom. `Specification.build()` gives the `Problem` of the
  solver. The example and the GUI use the same files; presets ship in `optimizer/presettings/`.
- **Non-negotiable requests** are explicit: a supercycle's share is fixed (or a minimum), its required
  cycles, its maximum length (keeps the rate of LHC / AWAKE / MD cycles), and the minimum / maximum of
  the targets relative to the reference (`Target('LHC', 'cycles_per_run', minimum=1.0, relative=True)`:
  never fewer LHC cycles). One `Target` per deliverable (since the 2026-12-17 housekeeping).
- **Machine limits** (SPS power, longest supercycle) can be changed per problem (a modified copy of
  the catalogue); the scenario files keep only the beam changes, as today.
- **Run level solved in steps** (`solve_run_level`): relaxed fill, whole cycles, then one supercycle at
  a time. Same optimum as the full MILP in the tests, but fast with every solver version (the full
  model needed > 120 s with scipy 1.18 on 2 cores).
- **Infeasible problems are explained**: the minimums and maximums are made soft and the shortfall of
  each is reported ("SHiP ...: the minimum cannot hold ...; best found 5.1e19").
- **Long runs off the UI thread** (QThread), with progress messages and a Stop button (checked
  between steps).

## Task list

### Phase 1: foundation (no Qt)
- [x] 1. Solver robustness: `solve_run_level` used by `optimize`; progress callback; stop flag.
- [x] 2. Targets relative to the reference; regularity for free shares; machine-limit overrides.
- [x] 3. Explain infeasible problems (soft re-solve, shortfall per hard target).
- [x] 4. `Specification`: from a scenario, to/from YAML, `build()`; presets (Run 4 pushed, 5.2e13).
### Checkpoint: example 07 rewritten on a preset gives the same numbers; tests pass.

### Phase 2: the application
- [x] 5. Window skeleton: header (problem, start, reference, Generate / Stop), message bar, pages, summary.
- [x] 6. Pages: Run & limits, Supercycles (requests), Targets, Rules & fairness, Freedom.
- [x] 7. Summary checklist: every constraint / target / wish / objective / freedom in words; after a
        run, the achieved value and a status per line.
- [x] 8. Results page: key numbers against the reference, supercycles table, supercycle plot; Save
        scenario, Open in the scenario viewer.
### Checkpoint: offscreen tests; screenshots of every page; Run 4 preset generated from the GUI.

### Phase 3: polish
- [x] 9. README section, design notes in the project, local tests.

## Risks and mitigations
| Risk | Impact | Mitigation |
|---|---|---|
| MILP time with other scipy / CPU | High | stepwise solve; time limit per step; status shown |
| HiGHS / CP-SAT hold the GIL, UI freezes during a solve | Medium | progress between steps; solves are seconds each |
| Free-text cycle lists mistyped | Medium | parsed with the catalogue, errors shown at once |
| Power limit changed but not saved in scenario files | Low | said in the summary and the README |

## Outcome (2026-12-15)
All tasks done; 197 local tests pass (12 new in tests/test_generator.py). The stepwise run level
gives the same optimum as the full MILP on the four example problems, in 13-30 s on 2 cores.

## Open questions
- Should the generator also accept new supercycles from scratch (e.g. an ion supercycle)? Supported
  (Add supercycle), but ions are not modelled.
