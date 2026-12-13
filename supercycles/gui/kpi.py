"""
Key numbers of a scenario, shown in a strip at the top of the window and compared in the
Compare tab.

To add, remove or reorder a key number, edit KPIS at the bottom of this file. Each one is a
label, a function schedule -> KpiValue, and a help text (tooltip). The helpers facility_number()
and machine_power() cover the usual cases.
"""
import math
from dataclasses import dataclass
from typing import Callable

from matplotlib.backends.qt_compat import QtWidgets

from supercycles.gui.common import LEVEL_COLOURS
from supercycles.gui.tables import format_value
from supercycles.schedule import Schedule


@dataclass
class KpiValue:
    value: float          # NaN if unknown (e.g. a beam without intensity in the catalogue)
    text: str             # what the tile shows
    level: str = 'info'   # 'info', 'ok', 'warning' or 'error' (colour of the tile)
    detail: str = ''      # added to the tooltip


@dataclass(frozen=True)
class Kpi:
    label: str
    compute: Callable[[Schedule], KpiValue]
    help: str


# ---------------------------------------------------------------------------
# Helpers to build key numbers
# ---------------------------------------------------------------------------
def facility_number(facility: str, column: str, kind: str, unit: str = '') -> Callable[[Schedule], KpiValue]:
    """A value of Schedule.facility_table() for one facility (0 if the scenario does not deliver to it)."""
    def compute(schedule: Schedule) -> KpiValue:
        table = schedule.facility_table().set_index('facility')
        value = float(table.loc[facility, column]) if facility in table.index else 0.0
        if math.isnan(value):
            return KpiValue(value, '–', detail='unknown: no beam intensity in the catalogue')
        return KpiValue(value, f'{format_value(value, kind)} {unit}'.strip())
    return compute


def machine_power(machine: str) -> Callable[[Schedule], KpiValue]:
    """Highest supercycle-averaged magnet power of a machine over the supercycles, against its limit."""
    def compute(schedule: Schedule) -> KpiValue:
        powers = {name: sc.average_power_MW(machine) for name, sc in schedule.supercycles.items()}
        if not powers:
            return KpiValue(math.nan, '–')
        worst = max(powers, key=powers.get)
        limit = schedule.catalogue.machines[machine].average_power_limit_MW
        text = f'{powers[worst]:.1f}' + (f' / {limit:g} MW' if limit is not None else ' MW')
        level = 'info' if limit is None else 'error' if powers[worst] > limit else 'ok'
        detail = f'highest: {worst}\n' + '\n'.join(f'{name}: {p:.1f} MW' for name, p in powers.items())
        return KpiValue(powers[worst], text, level, detail)
    return compute


# ---------------------------------------------------------------------------
# The key numbers (edit here)
# ---------------------------------------------------------------------------
AVERAGED = 'averaged over the supercycles included in the averages'
KPIS = [
    Kpi('ISOLDE current', facility_number('ISOLDE', 'average_current_uA', 'fixed2', 'µA'), f'ISOLDE average current, {AVERAGED}'),
    Kpi('nTOF flux', facility_number('nTOF', 'average_flux_p_per_s', 'sci', 'p/s'),
        f'n_TOF average flux (dedicated TOF cycles + parasitic bunch of every EAST cycle), {AVERAGED}'),
    Kpi('East T8 flux', facility_number('EAST_T8', 'average_flux_p_per_s', 'sci', 'p/s'), f'East Area T8 average flux, {AVERAGED}'),
    Kpi('East T9 flux', facility_number('EAST_T9', 'average_flux_p_per_s', 'sci', 'p/s'), f'East Area T9 average flux, {AVERAGED}'),
    Kpi('East TN flux', facility_number('EAST_TN', 'average_flux_p_per_s', 'sci', 'p/s'), f'East Area TN average flux, {AVERAGED}'),
    Kpi('SHiP PoT / run', facility_number('SHiP', 'protons_per_run', 'sci'), 'Protons on the SHiP target over the run'),
    Kpi('NA spills / run', facility_number('NorthArea', 'cycles_per_run', 'count'), 'North Area spills (SFTPRO-type cycles) over the run'),
    Kpi('SPS power', machine_power('SPS'), 'Highest supercycle-averaged SPS magnet power, against the limit of the catalogue'),
]


def kpi_values(schedule: Schedule) -> list:
    """[(Kpi, KpiValue)] for a schedule."""
    return [(kpi, kpi.compute(schedule)) for kpi in KPIS]


# ---------------------------------------------------------------------------
# The strip
# ---------------------------------------------------------------------------
class KpiStrip(QtWidgets.QWidget):
    """One small tile per key number, in one row."""

    def __init__(self):
        super().__init__()
        self.layout_ = QtWidgets.QHBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(6)
        self.tiles = []
        for kpi in KPIS:
            label, value = QtWidgets.QLabel(kpi.label), QtWidgets.QLabel('–')
            label.setStyleSheet('font-size: 11px;')
            value.setStyleSheet('font-size: 14px; font-weight: 500;')
            tile = QtWidgets.QFrame()
            box = QtWidgets.QVBoxLayout(tile)
            box.setContentsMargins(8, 3, 8, 3)
            box.setSpacing(0)
            box.addWidget(label)
            box.addWidget(value)
            self.layout_.addWidget(tile, stretch=1)
            self.tiles.append((tile, label, value))

    def show_schedule(self, schedule: Schedule) -> None:
        for (tile, label, value), (kpi, result) in zip(self.tiles, kpi_values(schedule)):
            background, foreground = LEVEL_COLOURS[result.level] if result.level != 'info' else ('palette(alternate-base)', 'palette(text)')
            tile.setStyleSheet(f'QFrame {{ background: {background}; border-radius: 4px; }}'
                               f'QLabel {{ color: {foreground}; background: transparent; }}')
            value.setText(result.text)
            tile.setToolTip(kpi.help + (f'\n\n{result.detail}' if result.detail else ''))
