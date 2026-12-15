"""Number entities: adjustable settings on the device page."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_DIS_SPEED,
    CONF_PROFIT_CT,
    CONF_PROFIT_PCT,
    CONF_RESERVE_PRICE,
    CONF_RESERVE_SOC,
    CONF_SELF_MARGIN,
    DEFAULTS,
)
from .coordinator import AccuPlannerConfigEntry
from .switch import _device

CT_KWH = "ct/kWh"


@dataclass(frozen=True)
class SettingNumberDescription:
    key: str
    icon: str
    min: float
    max: float
    step: float
    unit: str | None
    mode: NumberMode = NumberMode.BOX
    integer: bool = False


SETTING_NUMBERS = (
    # reaction speed of the discharge regulator: 1 = slow (ignore short peaks) .. 10 = fast
    SettingNumberDescription(CONF_DIS_SPEED, "mdi:speedometer", 1, 10, 1, None, NumberMode.SLIDER, integer=True),
    # minimum sell profit: a percentage and/or an amount (0 = not used; with both the higher sell price)
    SettingNumberDescription(CONF_PROFIT_PCT, "mdi:percent", 0, 500, 1, PERCENTAGE),
    SettingNumberDescription(CONF_PROFIT_CT, "mdi:cash-plus", 0, 200, 0.5, CT_KWH),
    # selling must beat using the energy in the house later by this much
    SettingNumberDescription(CONF_SELF_MARGIN, "mdi:home-lightning-bolt", 0, 100, 0.5, CT_KWH),
    # emergency reserve: below this price charge to at least the reserve SOC
    SettingNumberDescription(CONF_RESERVE_PRICE, "mdi:cash-lock", 0, 200, 0.5, CT_KWH),
    SettingNumberDescription(CONF_RESERVE_SOC, "mdi:battery-lock", 0, 100, 1, PERCENTAGE),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: AccuPlannerConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([SettingNumber(entry, d) for d in SETTING_NUMBERS])


class SettingNumber(NumberEntity):
    """A numeric setting from the Configure menu; changes are saved in the options without a reload."""

    _attr_has_entity_name = True

    def __init__(self, entry: AccuPlannerConfigEntry, desc: SettingNumberDescription) -> None:
        self._entry = entry
        self._desc = desc
        self._attr_translation_key = desc.key
        self._attr_icon = desc.icon
        self._attr_mode = desc.mode
        self._attr_native_min_value = desc.min
        self._attr_native_max_value = desc.max
        self._attr_native_step = desc.step
        self._attr_native_unit_of_measurement = desc.unit
        self._attr_unique_id = f"{entry.entry_id}_{desc.key}"
        self._attr_device_info = _device(entry)

    @property
    def native_value(self) -> float:
        value = self._entry.runtime_data.conf.get(self._desc.key)
        return float(value if value is not None else DEFAULTS[self._desc.key])

    async def async_set_native_value(self, value: float) -> None:
        await self._entry.runtime_data.async_set_option(
            self._desc.key, int(round(value)) if self._desc.integer else float(value)
        )
        self.async_write_ha_state()
