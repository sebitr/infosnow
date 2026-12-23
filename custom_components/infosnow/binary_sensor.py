"""Binary sensor platform for InfoSnow."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import InfoSnowConfigEntry, InfoSnowCoordinator
from .entity import InfoSnowEntity
from .models import LIFTS

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: InfoSnowConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensor."""
    if LIFTS in entry.runtime_data.data.totals:
        async_add_entities([InfoSnowOpenSensor(entry.runtime_data)])


class InfoSnowOpenSensor(InfoSnowEntity, BinarySensorEntity):
    """Whether at least one lift is running."""

    _attr_translation_key = "ski_area_open"

    def __init__(self, coordinator: InfoSnowCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_ski_area_open"

    @property
    def available(self) -> bool:
        return super().available and LIFTS in self.coordinator.data.totals

    @property
    def is_on(self) -> bool | None:
        count = self.coordinator.data.totals[LIFTS].open
        return None if count is None else count > 0
