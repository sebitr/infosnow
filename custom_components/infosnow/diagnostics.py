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
    bulletin = async_get_bulletin(hass)
    regional = (bulletin.data or {}).get(region) if region else None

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
            "last_update_success": bulletin.last_update_success,
            "bulletin": asdict(regional) if regional else None,
        },
    }
