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

## Done (2026-12-17): presettings, free shares, scenarios
- [x] 16. Rule "never two SFTLONG in a row" (MaxInARow with a run-level count check), in the default
- [x] 17. presettings/ (was problems/): File > Open a presetting / Save as presetting; default opened at start
- [x] 18. Free shares: Run 3 calendar for what is set by time, free where cycles or splits decide (free_shares)
- [x] 19. Fixes: calibration only for hard targets (both directions); whole fill at the planned shares;
      polishing fallback; full-solve safety net; infeasibility names the targets at their limit
- [x] 20. Presettings ship_5p4e13, no_awake, best_case; private HOW_IT_WORKS.md (in .git/info/exclude)

## Done (2026-12-17, evening): bands for users with no request for more
- [x] 21. LHC 1.0-1.01 x Run 3; HiRadMat and MD 0.8-1.0 x Run 3 + wish 1.0 (weight 1) in the Run 3 -> Run 4
      presettings; default: LHC setup 4-8 % and Physics free; GUI target set "bands"; SHiP rule = convention

## Done (2026-12-17, night): housekeeping
- [x] 22. One `Target` per deliverable (minimum / aim / maximum / maximize, weight, relative) replaces
      AtLeast / AtMost / Maximize; aims one-sided; `Problem.soft_bounds` for the explanation and polishing;
      old files still load (kinds and share_free / share_min / share_max converted)
- [x] 23. `SupercycleRequest.share_range` (None: fixed share) instead of share_free / share_min / share_max
- [x] 24. GUI: one target row per deliverable (At least / Aim / At most / Maximize / Weight), one "Targets"
      group in the checklist (change vs the reference), TARGET_SETS shared with the presettings
- [x] 25. Five presettings with one principle: default (Run 4 calendar, other shares free, users kept),
      ship_5p4e13, no_awake, best_case, run4_hand_made (free_shares, run4_pushed*, run4_ship_5p2e13 removed)

## Next (not started)
- [ ] NA requirement: spill period / duty factor instead of "longest supercycle 60 s"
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
