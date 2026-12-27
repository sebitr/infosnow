"""Diagnostics support for the InfoSnow integration."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from .bulletin import async_get_bulletin
from .coordinator import InfoSnowConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: InfoSnowConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry.

    Everything here is public information about a ski resort, so nothing
    needs to be redacted.
    """
    coordinator = entry.runtime_data
    region = coordinator.slf_region
    feed = coordinator.bulletin_feed
    bulletin = async_get_bulletin(hass, feed) if feed else None
    regional = (bulletin.data or {}).get(region) if bulletin else None

    return {
        "entry": {
            "title": entry.title,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "last_update_success": coordinator.last_update_success,
        "report": asdict(coordinator.data),
        "slf": {
            "region": region,
            "service": feed.name if feed else None,
            "last_update_success": bulletin.last_update_success if bulletin else None,
            "bulletin": asdict(regional) if regional else None,
        },
    }
