"""
The checklist of the scenario generator: everything the optimizer respects, in words, grouped from
the most binding to the most free, and, after a run, what the generated scenario achieves.

No Qt here: checklist(spec, problem, result, compared) returns plain Groups and Items, drawn by
window.py. ``compared`` is any scenario (e.g. a hand-made one) assessed line by line in the same way:
does it respect the problem, and how far is it from the generated one?

    Machine limits          SPS power, longest supercycle, beam assumptions
    Requests                share, contents and longest length of every supercycle (not negotiated)
    Targets                 one line per deliverable: at least / aim / at most / maximize
    Order rules             rules.py
    Fairness                regularity bands, minimum PS users per supercycle
    Freedom                 what the optimizer may change
"""
import math
from dataclasses import dataclass, field
from typing import Optional

from supercycles.optimizer.problem import Problem, within

QUANTITY_NAMES = {'cycles_per_run': 'cycles / run', 'cycles_per_day': 'cycles / day',
                  'protons_per_run': 'protons / run', 'average_flux_p_per_s': 'average flux [p/s]',
                  'average_current_uA': 'average current [µA]'}

# status of an item: met / not met / partly (e.g. short of an aim) / information only
OK, FAIL, WARN, INFO = 'ok', 'fail', 'warn', 'info'


@dataclass
class Item:
    text: str                      # what is asked, in words
    asked: str = ''                # the value asked (short)
    achieved: str = ''             # after a run: the value of the generated scenario
    status: str = INFO
    detail: str = ''               # tooltip
    compared: str = ''             # the value of the compared scenario
    compared_status: str = INFO


@dataclass
class Group:
    key: str
    title: str
    explanation: str
    items: list = field(default_factory=list)


def number(value: float) -> str:
    """Short text of a value: 4.00e19, 1.47, 93 216."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return '–'
    if value != 0 and (abs(value) >= 1e6 or abs(value) < 1e-2):
        mantissa, exponent = f'{value:.3e}'.split('e')
        return f'{mantissa}e{int(exponent)}'
    if abs(value) >= 1000:
        return f'{value:,.0f}'.replace(',', ' ')
    return f'{value:.4g}'


def short_key(key: str) -> str:
    """'SPS.LHC_filling' -> 'SPS LHC_filling'."""
    return key.replace('.', ' ', 1)


def counts_text(counts: dict) -> str:
    """{'SPS.AWAKE': 2, 'PS.MD': 1} -> '2 SPS AWAKE, PS MD'."""
    return ', '.join(f'{n} {short_key(k)}' if n != 1 else short_key(k) for k, n in counts.items()) or 'nothing'


def ranges_text(choices: dict) -> str:
    """{'SPS.SHiP': (0, 12)} -> '0-12 SPS SHiP'."""
    return ', '.join(f'{low}-{high} {short_key(k)}' for k, (low, high) in choices.items()) or 'nothing'


def target_text(target, problem: Optional[Problem], facility_names: dict) -> tuple:
    """(words, asked, detail) of a target, e.g. ('nTOF average flux [p/s]', '≥ 0.8 x ref, aim 1, w 10')."""
    words = f'{facility_names.get(target.facility, target.facility)} {QUANTITY_NAMES.get(target.quantity, target.quantity)}'
    text = (lambda v: f'{v:g}') if target.relative else number
    low, high = target.minimum, target.maximum
    parts = []
    if low is not None and high is not None:
        parts.append(f'{text(low)}-{text(high)}')
    elif low is not None or high is not None:
        parts.append(f'≥ {text(low)}' if low is not None else f'≤ {text(high)}')
    if target.aim is not None:
        parts.append(f'aim {text(target.aim)}')
    if parts and target.relative:
        parts[0] += ' x ref'                         # the unit of every value of the line
    if target.maximize:
        parts.append('maximize')
    if target.aim is not None or target.maximize:
        parts.append(f'w {target.weight:g}')
    asked = ', '.join(parts)
    detail = ''
    if problem is not None and problem.reference is not None:
        reference = problem.reference_value(target.facility, target.quantity)
        values = [f'{name} {number(v)}' for name, v in zip(('at least', 'aim', 'at most'), problem.asked(target))
                  if v is not None]
        detail = '; '.join(values + [f'reference {number(reference)}'])
        if target.aim is not None or target.maximize:
            detail += f'; weight {target.weight:g}'
        if target.maximize and reference:
            detail += f' per 1 % = {number(reference / 100)}'
    return words, asked, detail


def checklist(spec, problem: Optional[Problem] = None, result=None, compared=None) -> list:
    """
    The groups of the checklist. spec: Specification; problem: spec.build() if it could be built
    (gives the reference values); result: optimize() Result, to show what is achieved; compared: a
    Schedule assessed in the same way (Item.compared, Item.compared_status).
    """
    groups = _checklist(spec, problem, result.schedule if result is not None else None)
    if compared is not None:
        for group, other in zip(groups, _checklist(spec, problem, compared)):
            for item, assessed in zip(group.items, other.items):
                item.compared, item.compared_status = assessed.achieved, assessed.status
    return groups


def rule_violations(rule, spec, schedule) -> dict:
    """{supercycle: [where]} for the supercycles that the problem generates (not those kept)."""
    found = {}
    for request in spec.supercycles:
        if request.keep or request.name not in schedule.supercycles:
            continue
        where = rule.violations(schedule.supercycles[request.name])
        if where:
            found[request.name] = where
    return found


def _checklist(spec, problem: Optional[Problem], schedule) -> list:
    """The groups, with what ``schedule`` achieves (None: only what is asked)."""
    catalogue = problem.catalogue if problem is not None else spec.catalogue()
    facility_names = {f.id: f.name for f in catalogue.facilities.values()}
    achieved = schedule.facility_table().set_index('facility') if schedule is not None else None

    def value_of(facility, quantity):
        if achieved is None:
            return None
        return float(achieved.loc[facility, quantity]) if facility in achieved.index else 0.0

    groups = []

    # ------------------------------------------------------------------ machine limits
    limits = Group('limits', 'Machine limits', 'Never exceeded: a scenario that breaks one is not generated.')
    for machine, data in catalogue.machines.items():
        if data.average_power_limit_MW is None:
            continue
        item = Item(f'{machine} magnet power, averaged over each supercycle',
                    f'<= {data.average_power_limit_MW:g} MW',
                    detail='Linear in the counts of the cycles: sum(n x power x length) / period.')
        if schedule is not None:
            powers = {n: sc.average_power_MW(machine) for n, sc in schedule.supercycles.items()}
            worst = max(powers, key=powers.get)
            item.achieved = f'{powers[worst]:.2f} MW ({worst})'
            item.status = OK if powers[worst] <= data.average_power_limit_MW + 1e-9 else FAIL
        limits.items.append(item)
    longest = catalogue.max_supercycle_length_s
    item = Item('Length of each supercycle', f'<= {longest:g} s ({int(longest / catalogue.basic_period_s + 1e-9)} BP)')
    if schedule is not None:
        lengths = {n: sc.length_s for n, sc in schedule.supercycles.items()}
        worst = max(lengths, key=lengths.get)
        item.achieved = f'{lengths[worst]:.1f} s ({worst})'
        item.status = OK if lengths[worst] <= longest + 1e-9 else FAIL
    limits.items.append(item)
    for key, fields in spec.beam_changes.items():
        changed = {k: v for k, v in fields.items() if k != 'parasitic'}
        if changed:
            limits.items.append(Item(f'Beam assumption: {short_key(key)}',
                                     ', '.join(f'{k} {number(v)}' for k, v in changed.items())))
        for destination, beam in (fields.get('parasitic') or {}).items():
            limits.items.append(Item(f'Beam assumption: {short_key(key)} bunch to {destination}',
                                     ', '.join(f'{k} {number(v)}' for k, v in beam.items())))
    groups.append(limits)

    # ------------------------------------------------------------------ requests
    requests = Group('requests', 'Requests (not negotiated)',
                     'Every supercycle of the scenario: its share of the run, what it must contain and how '
                     'long it may be. A maximum length keeps the rate of its LHC / AWAKE / MD cycles.')
    for request in spec.supercycles:
        if request.keep:
            text = f'{request.name}: kept as in {spec.start}'
        else:
            text = (f'{request.name}: contains {counts_text(request.required)}' if request.required
                    else f'{request.name}: no cycle required')
            if request.max_length_bp:
                text += f', at most {request.max_length_bp} BP'
        asked = (f'{request.share_range[0]:g}-{request.share_range[1]:g} % (free)' if request.share_range
                 else f'{request.share:g} % of the run')
        item = Item(text, asked, detail='' if request.in_averages else 'Left out of the averaged fluxes and currents.')
        if schedule is not None and request.name in schedule.supercycles:
            sc = schedule.supercycles[request.name]
            item.achieved = f'{schedule.time_shares[request.name]:.4g} %, {sc.period_bp} BP'
            counts = {}
            for machine in sc.machines:
                counts.update(sc.cycle_counts(machine))
            missing = [k for k, n in request.required.items() if counts.get(k, 0) < n]
            too_long = bool(request.max_length_bp) and sc.period_bp > request.max_length_bp
            share = schedule.time_shares[request.name]
            share_ok = (request.share_range[0] - 1e-6 <= share <= request.share_range[1] + 1e-6 if request.share_range
                        else abs(share - request.share) < 1e-6)
            item.status = FAIL if (missing or too_long or not share_ok) else OK
        requests.items.append(item)
    groups.append(requests)

    # ------------------------------------------------------------------ targets
    targets = Group('targets', 'Targets', 'One line per deliverable. At least / at most: never crossed (no scenario '
                    'is generated otherwise). Aim: at least this if possible, each 1 % short costs weight / 100. '
                    'Maximize: each 1 % more is worth weight / 100. "x ref": a factor of the reference scenario. '
                    'In brackets: the change against the reference.')
    for target in spec.targets:
        words, asked, detail = target_text(target, problem, facility_names)
        item = Item(words, asked, detail=detail)
        value = value_of(target.facility, target.quantity)
        if value is not None and problem is not None:
            minimum, aim, maximum = problem.asked(target)
            item.achieved = number(value)
            reference = problem.reference_value(target.facility, target.quantity) if problem.reference else None
            if reference:
                item.achieved += f' ({100 * (value - reference) / reference:+.1f} %)'
            if not within(value, minimum, maximum):
                item.status = FAIL
            elif aim is not None and value < aim * (1 - 5e-3):
                item.status = WARN                     # the aim was given up a little for the others
            else:
                item.status = OK
        targets.items.append(item)
    groups.append(targets)

    # ------------------------------------------------------------------ order rules and fairness
    rules = Group('rules', 'Order rules', 'Respected in every generated supercycle (the placement enforces '
                  'them). A cycle block "at the end" is checked up to a rotation.')
    for rule in spec.rules:
        item = Item(str(rule))
        if schedule is not None:
            broken = rule_violations(rule, spec, schedule)
            item.achieved = ('broken in ' + ', '.join(broken)) if broken else 'respected'
            item.status = FAIL if broken else OK
            item.detail = '\n'.join(f'{name}: {", ".join(where)}' for name, where in broken.items())
        rules.items.append(item)
    groups.append(rules)

    fairness = Group('fairness', 'Fairness', 'Hard limits (no weight): every user gets beam in every '
                     'generated supercycle.')
    for facility, (low, high) in spec.regularity.items():
        item = Item(f'{facility_names.get(facility, facility)} flux in each supercycle',
                    f'{low:g}-{high:g} x its run average')
        if schedule is not None and achieved is not None and facility in achieved.index:
            average = achieved.loc[facility, 'average_flux_p_per_s']
            ratios = []
            for request in spec.supercycles:
                if request.keep or not request.in_averages or request.name not in schedule.supercycles:
                    continue
                table = schedule.supercycles[request.name].facility_table().set_index('facility')
                protons = table.loc[facility, 'protons_per_supercycle'] if facility in table.index else 0.0
                ratios.append(protons / schedule.supercycles[request.name].length_s / average if average else 0.0)
            if ratios:
                item.achieved = f'{min(ratios):.2f}-{max(ratios):.2f}'
                item.status = OK if min(ratios) >= low - 1e-6 and max(ratios) <= high + 1e-6 else FAIL
        fairness.items.append(item)
    for cycle, minimum in spec.min_fill.items():
        item = Item(f'{short_key(cycle)} in each generated supercycle', f'at least {minimum}')
        if schedule is not None:
            machine = cycle.split('.', 1)[0]
            counts = {r.name: schedule.supercycles[r.name].cycle_counts(machine).get(cycle, 0)
                      for r in spec.supercycles if not r.keep and r.name in schedule.supercycles}
            fewest = min(counts, key=counts.get) if counts else None
            if fewest is not None:
                item.achieved = f'{counts[fewest]} ({fewest})'
                item.status = OK if counts[fewest] >= minimum else FAIL
        fairness.items.append(item)
    groups.append(fairness)

    # ------------------------------------------------------------------ freedom
    freedom = Group('freedom', 'Freedom', 'What the generator decides.')
    freedom.items.append(Item('Cycles it may add to each supercycle (min-max per supercycle)',
                              ranges_text(spec.choices)))
    for request in spec.supercycles:
        if request.choices is not None and not request.keep:
            freedom.items.append(Item(f'{request.name}: cycles it may add (instead)', ranges_text(request.choices)))
    freedom.items.append(Item('Length of each supercycle', f'shortest possible to +{spec.max_extra_bps} BP'))
    freedom.items.append(Item('PS users sharing the free PS BPs', ', '.join(short_key(k) for k in spec.fill)))
    freedom.items.append(Item('What is left', ', '.join(f'{m}: {short_key(k).split(" ", 1)[-1]}'
                                                          for m, k in spec.fillers.items())))
    groups.append(freedom)
    return groups
