"""Coordinator for InfoSnow reports."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .client import InfoSnowClient, extract_resort_id, retry_after
from .const import (
    CONF_SCAN_INTERVAL,
    CONF_SLF_REGION,
    CONF_SOURCE,
    CONF_URL,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MIN_SCAN_INTERVAL_MINUTES,
)
from .models import LIFTS, SLOPES, InfoSnowData
from .parser import InfoSnowParseError, Slots

LOGGER = logging.getLogger(__name__)

# How long a page may be unreadable before the user is told about it.
UNREADABLE_GRACE = timedelta(hours=24)
DATA_UNREADABLE_SINCE: HassKey[dict[str, datetime]] = HassKey(
    f"{DOMAIN}_unreadable_since"
)

STORAGE_VERSION = 1


def slots_store(hass: HomeAssistant, entry: ConfigEntry) -> Store[Slots]:
    """Return the store that remembers which item each key stands for."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")


type InfoSnowConfigEntry = ConfigEntry[InfoSnowCoordinator]


def get_scan_interval_minutes(entry: ConfigEntry) -> int:
    """Return the polling interval in minutes."""
    value = entry.options.get(
        CONF_SCAN_INTERVAL,
        entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES),
    )
    try:
        return max(int(value), MIN_SCAN_INTERVAL_MINUTES)
    except TypeError, ValueError:
        return DEFAULT_SCAN_INTERVAL_MINUTES


def status_unique_id(entry: ConfigEntry, category: str, item_key: str) -> str:
    """Return the unique ID of a lift, slope or other listed item."""
    return f"{entry.entry_id}_{category}_{item_key}"


class InfoSnowCoordinator(DataUpdateCoordinator[InfoSnowData]):
    """Fetch the report of one resort."""

    config_entry: InfoSnowConfigEntry

    def __init__(self, hass: HomeAssistant, entry: InfoSnowConfigEntry) -> None:
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=f"InfoSnow {entry.title}",
            update_interval=timedelta(minutes=get_scan_interval_minutes(entry)),
            always_update=False,
        )
        self._client = InfoSnowClient(hass)
        self._store = slots_store(hass, entry)
        self._slots: Slots = {}

    @property
    def slf_region(self) -> str | None:
        """Return the warning region: the user's choice, else the resort's own."""
        chosen = self.config_entry.options.get(CONF_SLF_REGION)
        if chosen is not None:
            return chosen or None
        return self.config_entry.data.get(CONF_SLF_REGION)

    async def _async_setup(self) -> None:
        self._slots = await self._store.async_load() or {}

    async def _async_update_data(self) -> InfoSnowData:
        entry = self.config_entry
        try:
            resort_id = extract_resort_id(entry.data[CONF_URL])
        except (KeyError, ValueError) as err:
            raise UpdateFailed(f"Invalid InfoSnow address: {err}") from err

        try:
            if source := entry.data.get(CONF_SOURCE):
                data = await self._client.async_fetch(resort_id, source, self._slots)
            else:
                data = await self._async_choose_source(resort_id)
        except InfoSnowParseError as err:
            self._report_unreadable()
            raise UpdateFailed(f"Cannot read the InfoSnow page: {err}") from err
        except (ClientError, TimeoutError) as err:
            raise UpdateFailed(
                f"Cannot reach InfoSnow: {err!r}", retry_after=retry_after(err)
            ) from err

        self._clear_unreadable()
        if data.slots != self._slots:
            self._slots = data.slots
            await self._store.async_save(self._slots)
        if data.slf_region and data.slf_region != entry.data.get(CONF_SLF_REGION):
            # Kept, because the link is not on every version of the page.
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_SLF_REGION: data.slf_region}
            )
        return data

    async def _async_choose_source(self, resort_id: str) -> InfoSnowData:
        """Choose the source for an entry made before the source was stored.

        Its entities already exist, so take the source that has them.
        """
        entry = self.config_entry
        reports = await self._client.async_detect(resort_id, self._slots)
        registry = er.async_get(self.hass)
        existing = {
            entity.unique_id
            for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
            if entity.unique_id.startswith(
                (f"{entry.entry_id}_{LIFTS}_", f"{entry.entry_id}_{SLOPES}_")
            )
        }

        def matches(source: str) -> int:
            return len(
                existing
                & {
                    status_unique_id(entry, category, key)
                    for category in (LIFTS, SLOPES)
                    for key in reports[source].items.get(category, {})
                }
            )

        source = max(reports, key=matches)
        if matches(source) * 2 < len(existing):
            # The right source is probably down. The two share a few names, so a
            # single match does not make the other one right.
            raise InfoSnowParseError(
                "The page lists too few of the known lifts and slopes"
            )

        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_SOURCE: source}
        )
        return reports[source]

    def _report_unreadable(self) -> None:
        """Raise a repair issue once the page has been unreadable for a day."""
        # Kept outside the coordinator, which is replaced on every setup retry.
        since = self.hass.data.setdefault(DATA_UNREADABLE_SINCE, {}).setdefault(
            self.config_entry.entry_id, dt_util.utcnow()
        )
        if dt_util.utcnow() - since < UNREADABLE_GRACE:
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            unreadable_issue_id(self.config_entry),
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="page_unreadable",
            translation_placeholders={
                "resort": self.config_entry.title,
                "url": self.config_entry.data[CONF_URL],
            },
        )

    def _clear_unreadable(self) -> None:
        self.hass.data.get(DATA_UNREADABLE_SINCE, {}).pop(
            self.config_entry.entry_id, None
        )
        ir.async_delete_issue(self.hass, DOMAIN, unreadable_issue_id(self.config_entry))


def unreadable_issue_id(entry: ConfigEntry) -> str:
    """Return the ID of the repair issue for an unreadable page."""
    return f"page_unreadable_{entry.entry_id}"
