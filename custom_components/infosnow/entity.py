"""Base entity for InfoSnow."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_NAME,
    CONF_SOURCE,
    CONF_URL,
    DEFAULT_NAME,
    DEVICE_MANUFACTURER,
    DEVICE_MODEL,
    DOMAIN,
    SOURCE_LIFTRADAR,
)
from .coordinator import InfoSnowCoordinator


def device_info(entry: ConfigEntry) -> DeviceInfo:
    """Return the device that stands for the resort."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        entry_type=DeviceEntryType.SERVICE,
        manufacturer=(
            "LiftRadar"
            if entry.data.get(CONF_SOURCE) == SOURCE_LIFTRADAR
            else DEVICE_MANUFACTURER
        ),
        model=DEVICE_MODEL,
        name=entry.title or entry.data.get(CONF_NAME, DEFAULT_NAME),
        configuration_url=entry.data.get(CONF_URL),
    )


class InfoSnowEntity(CoordinatorEntity[InfoSnowCoordinator]):
    """Base for entities fed by the resort report."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: InfoSnowCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_device_info = device_info(coordinator.config_entry)

    @property
    def attribution(self) -> str | None:
        """Return the credit that the source asks for."""
        return self.coordinator.data.attribution
