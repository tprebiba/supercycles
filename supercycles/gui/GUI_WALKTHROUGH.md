# GUI walkthrough

A guided tour of the supercycles GUI: looking at a scenario, building or changing one, saving it
and comparing it with another. The code is described in `__init__.py` (same folder).

```bash
cd ~/cernbox/EIC/Injectors/01_supercycles/supercycles
python -m supercycles.gui                      # the scenario you looked at last
python -m supercycles.gui run4_ship_ft9p6      # a scenario of the scenarios package
python -m supercycles.gui my_scenario.yaml     # a scenario saved from the GUI
```

Press **F1** at any time for the list of shortcuts and mouse gestures.

---

## 1. The window

![Overview](walkthrough_images/1_overview.png)

From top to bottom:

| Part | What it shows |
|---|---|
| Toolbar | Save, lock, undo / redo, compare, shortcuts |
| Header | Scenario name (`*` = unsaved changes), where it comes from, first line of its description. On the right: the lock. Click it, or press Ctrl+E, to lock or unlock |
| Message bar | Result of the last action: what was done (blue, disappears after a few seconds), a warning (amber) or why it was not possible (red, stays until the next action or ×) |
| Key numbers | ISOLDE average current, nTOF and East Area (T8, T9, TN) average fluxes, SHiP protons on target per run, North Area spills per run, highest SPS power against its 41.1 MW limit (green: within, red: above). The nTOF flux counts the dedicated TOF cycles plus the parasitic nTOF bunch of every EAST cycle. Hover a tile for the definition; the SPS power tile also lists the power of every supercycle |
| Left column | **Scenarios**: the open scenarios, grouped by origin (Ctrl+B hides the list). **Run**: run length, availability and downtime per machine. **Supercycles**: the supercycles of the scenario with their share of the run. Click a row to show it. The total of the shares is underneath (green when it is 100 %) |
| Tabs | **Supercycle**: the selected supercycle. **Facilities**: per supercycle and over the run. **Beams**: the intensity assumptions. **Time sharing**: bar chart of the shares. **Compare**: two scenarios side by side |

Every table can be sorted by clicking a header (the original order comes back with the next
change of the scenario). Ctrl+C copies the selected cells, which paste into a spreadsheet. Right-click
a table for *Copy table* or *Export CSV…*. Hover a header to see what the column means. Every
plot has the matplotlib toolbar underneath: zoom, pan, and the disk icon to save the figure.

The **Supercycle** tab shows:
- the grid: one row per machine. Hover a cycle to outline it together with its injections; the
  tooltip gives its BPs, its beam and its injections. A transparent cycle is an injection; hatched means downtime;
- a banner with the result of `validate()`: green within the limits, amber with warnings (e.g.
  free BPs; hover the banner for the full list), red when the length or the power limit is exceeded;
- the SPS magnet current, with the average power against the limit in the corner;
- what one repetition of the supercycle delivers, per facility.

The window remembers its size, the position of the dividers, the tab, the last scenario and
the recently opened files.

---

## 2. Locks and files

Everything read from disk **opens locked**: the scenarios package, and the YAML files opened
with File > Open. While a scenario is locked nothing can change it. Edits are refused and the
message bar says how to unlock.

- **Ctrl+E** (or the lock in the header) unlocks the scenario shown. The palette and the edit
  buttons appear. Press Ctrl+E again to lock it.
- **Ctrl+D** (*Duplicate scenario*) makes an editable copy next to the original. This is the
  quickest way to try a change and compare it with where you started.
- **Ctrl+N** (*New scenario*) starts empty or from a copy of any open scenario. It is editable
  from the start.

Unlocking never writes anything. Files are written **only** by File > Save / Save as:
- a scenario of the package is never overwritten: *Save* behaves as *Save as* and writes a YAML
  file. The scenario then takes the file name, and the package original stays in the list;
- *Save* on a scenario opened from a YAML file asks once before overwriting that file;
- *Revert to saved* throws away the unsaved changes (it can be undone with Ctrl+Z);
- closing the window or a scenario with unsaved changes asks first.

---

## 3. Building and changing a supercycle

![Editing](walkthrough_images/2_editing.png)

Unlock (Ctrl+E). The **palette** appears on the left of the grid: one tab per machine, cycles
grouped by where their beam goes, and a search box. Hover a cycle to see its length, beam, power
and injections.

**Putting cycles on the grid**
- **Drag a cycle onto the grid.** While you drag, a preview shows where it would go:
  - green dashed boxes: the cycle and the injections that come with it;
  - red boxes: the cycles in the way.

  **Drop** places the cycle and removes what is red. **Shift+drop** inserts it instead: the
  supercycle gets longer by the length of the cycle, and everything after it moves later.
- **Double-click a cycle in the palette** to append it after the last cycle of its machine. It
  goes in the free BPs there if it fits; otherwise the supercycle gets longer.

**Changing what is there**
- **Click** a cycle to select it. The selection (with its injections) is outlined in dark blue.
- **Drag** the selected cycle to move it. The same preview shows where it lands and what it
  would replace.
- **← / →** move the selected cycle by one BP. **Delete** (Backspace on the Mac) removes it with
  its injections. **Escape** clears the selection.
- **Right-click** the grid for everything else: place / replace / insert / append a cycle at that
  BP, remove a cycle and close the gap, insert or remove BPs, fill the free BPs of a machine,
  clear a machine.
- **Period** (above the grid): type a value and press Enter. BPs are added or removed at the end
  of the supercycle, before the injections that wrap around.
- **Fill free BPs** fills every free BP of a machine with a chosen cycle (e.g. ISOLDE on the PSB).

When you move a cycle, its injections are placed again at the offsets of the catalogue. If you
edited the injections of a cycle by hand, move it with right-click > Remove + Place instead.

**The list of supercycles** (unlocked):
- double-click a name or a share to change it. Hover the share to see its full precision;
- tick or untick **Avg.** to include a supercycle in the averaged fluxes and currents, or leave
  it out (e.g. dedicated MDs, downtime);
- the buttons and the right-click menu: **Add…** (empty, or a copy of any supercycle of any open
  scenario, Ctrl+Shift+N), **Duplicate**, **Remove**, **↑ / ↓** (Alt+Up / Alt+Down) and
  **Rescale to 100 %** (all shares except *Downtime*);
- the run length can be typed in the Run box (applied on Enter).

**Undo / redo**: Ctrl+Z / Ctrl+Shift+Z, up to 100 steps per scenario. Every message of an edit
reminds you of it. An edit that would break a rule (overlap, a cycle longer than the supercycle, …)
is refused, nothing changes, and the reason is shown in red. An edit that is allowed but makes the
supercycle exceed the length or power limit is done, and the message bar and the banner turn
amber / red.

---

## 4. Beam intensities

![Beams](walkthrough_images/5_beams.png)

The **Beams** tab lists the intensity assumptions of the scenario: one row per beam of each cycle
type. The **Beam** column says *main* for the cycle's own destination and *parasitic* for an extra
bunch sent elsewhere by the same cycle (e.g. the nTOF bunch of every EAST cycle: 0.35e13 with T8,
0.82e13 with T9 and TN). *Delivered* = intensity × transmission per cycle; *Cycles / run* is how
often this scenario plays the cycle. Untick *Only cycles played in this scenario* to see the whole
catalogue.

Unlocked:
- double-click an **intensity** or a **transmission** to change it (e.g. `4e12`). The change
  applies to every supercycle of the scenario that uses the cycle type. The key numbers follow at
  once, and the change is saved with the scenario;
- a value that differs from the catalogue files is **bold on amber**; hover it to see the file
  value;
- right-click a row: *Reset … to the catalogue values*.

The catalogue files themselves (`supercycles/data/catalogue/*.yaml`) are never written by the GUI.

---

## 5. Comparing scenarios

![Compare](walkthrough_images/3_compare.png)

**Ctrl+K** opens the **Compare** tab. Choose **A** and **B** (**⇄ Swap** swaps them). Every
change is B − A, in % of A. Blue means more in B, red less. A scenario with unsaved changes also
appears *as saved*, so you can compare your edits with the file. Right-click a scenario in the
list for *Compare with …* to open the tab with both chosen.

| Sub-tab | Content |
|---|---|
| Key numbers | the numbers of the strip for A and B |
| Facilities | one quantity per facility (protons, cycles, average flux or current) and a bar chart of the change. Facilities with nothing in either scenario are hidden |
| Supercycles / Cycles / Run | shares, lengths, repetitions; cycles played per type; run length and availability |
| Beams | the intensity assumptions that differ between A and B (the tab title gives their number) |
| Supercycle diff | one supercycle of A above one of B (the same name is chosen by default). Red marks the BPs of B whose cycle differs from A at the same BP, or that only one of the two has |

![Supercycle diff](walkthrough_images/4_supercycle_diff.png)

The diff compares the two BP by BP. When B only shifts a block of cycles, everything after the
shift shows as different.

---

## 6. A typical session

1. Open the scenario to start from (scenario list, or File > Open recent).
2. **Ctrl+D**: an editable copy next to it.
3. Change shares in the list, drag cycles on the grid, or change intensities in the Beams tab.
   Watch the key numbers and the banner.
4. **Ctrl+K**: compare the copy with the original (Key numbers, then Facilities).
5. **Ctrl+S**: save the copy as a YAML file (it then opens locked next time).

---

## 7. Changing the GUI itself

Each change below is one place in the code:

| To change | Edit |
|---|---|
| a key number of the strip (and of the comparison) | `KPIS` in `kpi.py` (helpers `facility_number`, `machine_power`) |
| a column header, unit, number format or tooltip | `COLUMNS` in `tables.py` |
| a menu entry, shortcut or toolbar button | `ACTIONS` in `actions.py` (the F1 sheet follows) |
| an edit operation | `ScenarioEditor` in `editing.py` (always through `apply_edit`) |
| what the mouse does on the grid | `GridInteractor` in `grid.py` |
| colours of messages, banner, preview | `LEVEL_COLOURS` and the overlay colours in `common.py` |
| a view | its file in `panels/`. A new view is a `Panel` subclass with `refresh()`, added as a tab in `main_window.py` |

Smoke tests of the GUI (local, not in git): `python -m pytest tests/test_gui.py -q`.

## 8. Known limits

- Only the SPS has magnet-current profiles in the catalogue, so only the SPS current is plotted.
- AD and ion cycles are not modelled (see `claude/scenario-editor-design.md` in the project).
