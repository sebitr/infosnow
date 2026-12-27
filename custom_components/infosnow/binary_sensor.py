"""Binary sensor platform for InfoSnow."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import InfoSnowConfigEntry, InfoSnowCoordinator
from .entity import InfoSnowEntity
from .models import LIFTS, SLOPES, STATUS_OPEN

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
    """Whether people can ski: a lift is running, and a slope is open.

    A lift alone is not enough. Some also serve a village, and run until midnight.
    """

    _attr_translation_key = "ski_area_open"

    def __init__(self, coordinator: InfoSnowCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_ski_area_open"

    @property
    def available(self) -> bool:
        return super().available and LIFTS in self.coordinator.data.totals

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        lifts = data.totals[LIFTS].open
        if not lifts:
            return None if lifts is None else False
        totals = data.totals.get(SLOPES)
        slopes = totals.open if totals else None
        if SLOPES not in data.items:
            # LiftRadar can give the count without the list.
            return slopes is None or slopes > 0
        statuses = {slope.status for slope in data.items[SLOPES].values()}
        if not any(statuses):
            # The resort never says whether its slopes are open.
            return True
        if totals is None:
            return STATUS_OPEN in statuses
        return None if slopes is None else slopes > 0
