# Scenario generator: task list

## Done (2026-12-15)
- [x] 1. Solver robustness: `solve_run_level` (relaxed fill, whole cycles, one supercycle at a time), progress, Stop
- [x] 2. Targets relative to the reference (`of_reference`), regularity for free shares, machine-limit overrides
- [x] 3. Infeasible problems explained (`Infeasible.reasons`)
- [x] 4. Problem files: `Specification`, YAML, 4 example problems in `supercycles/optimizer/problems/`
- [x] 5-8. Generator window: header, 5 editing pages, checklist, Result page, open in the scenario viewer
- [x] 9. README, design notes, local tests

## Done (2026-12-15, evening): SPS order conventions
- [x] 10. `AtTheEnd` rule (zeros at the end); rules tell the run level which compositions they forbid
      (`Rule.allows`, `Rule.may_follow`); `NoComposition` explained as `Infeasible`
- [x] 11. Requested cycles that come several times spread evenly (`Request.spread`); anchor kept when no zeros
- [x] 12. Example problems: zeros at the end, SHiP never right after a zero, parallel MD right in front of an
      SFT cycle (run3_to_run4: never two parallel MDs in a row); GUI "Add a set of rules"

## Done (2026-12-16): Run 3 -> Run 4 with generic principles
- [x] 13. `run3_to_run4` rewritten: Run 4 calendar, beams and requests as inputs; generic principles (60 s,
      LHC not slower than Run 3, LHC / AWAKE never fewer cycles, others lose at most 20 %, PS wishes)
- [x] 14. `compare_with` (start / reference / compared scenario); checklist assesses the compared scenario
      line by line (`Rule.violations` checks order rules on existing supercycles)
- [x] 15. 60 s longest supercycle in all example problems; rules add only the missing dG cycles

## Next (not started)
- [ ] Confirm the 60 s principle (or replace it by the real NA requirement: spill period or duty factor)
- [ ] Run 4 LHC request: LHC setup at most 35 BP as by hand (+15 % LHC cycles, costs 5 % NA spills)?
- [ ] Strict "SHiP right after an SFT-like cycle" (JustAfter SHiP [SFTLONG, SFTPRO, SHiP]): forbids SHiP after
      LHC / AWAKE / MD cycles, as the hand-made sheets have; to decide
- [ ] PS power / RMS limit: `average_power_MW` for the PS cycles in ps.yaml and a limit in complex.yaml
      (the optimizer then applies it as for the SPS)
- [ ] NA spill regularity (a fairness band on NorthArea, or a maximum length for Physics)
- [ ] Requests as rates (LHC / AWAKE cycles per hour) instead of maximum lengths
- [ ] Sweeps: NA spills against the SHiP target or intensity (one problem per point, ~15 s each)
- [ ] Keep an existing layout as a hint (timing-lic `use_prev_bcd`): fewer changes against the reference
- [ ] AD (110 s period) and ions
