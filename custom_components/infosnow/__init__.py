"""The InfoSnow integration."""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .bulletin import async_get_bulletin
from .client import canonicalize_report_identity, sanitize_report_url
from .const import CONF_REPORT_IDENTITY, CONF_URL, DOMAIN, PLATFORMS
from .coordinator import (
    DATA_UNREADABLE_SINCE,
    InfoSnowConfigEntry,
    create_coordinator,
    slots_store,
    unchanged_store,
    unreadable_issue_id,
)

LOGGER = logging.getLogger(__name__)


async def async_migrate_entry(hass: HomeAssistant, entry: InfoSnowConfigEntry) -> bool:
    """Migrate older config entries to the latest URL model."""
    if entry.version > 2:
        LOGGER.error("Unsupported InfoSnow config entry version: %s", entry.version)
        return False

    if entry.version < 2:
        data = dict(entry.data)
        unique_id = entry.unique_id
        try:
            data[CONF_URL] = sanitize_report_url(entry.data[CONF_URL])
            unique_id = canonicalize_report_identity(entry.data[CONF_URL])
            data[CONF_REPORT_IDENTITY] = unique_id
        except KeyError, ValueError:
            LOGGER.warning(
                "The address of %s is not valid; reconfigure it", entry.title
            )
        hass.config_entries.async_update_entry(
            entry, data=data, unique_id=unique_id, version=2
        )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: InfoSnowConfigEntry) -> bool:
    """Set up InfoSnow from a config entry."""
    coordinator = create_coordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    if feed := coordinator.bulletin_feed:
        # A bulletin that cannot be reached does not hold up the resort.
        await async_get_bulletin(hass, feed).async_refresh_if_old()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: InfoSnowConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: InfoSnowConfigEntry) -> None:
    """Clean up after a removed config entry."""
    hass.data.get(DATA_UNREADABLE_SINCE, {}).pop(entry.entry_id, None)
    ir.async_delete_issue(hass, DOMAIN, unreadable_issue_id(entry))
    await slots_store(hass, entry).async_remove()
    await unchanged_store(hass, entry).async_remove()
