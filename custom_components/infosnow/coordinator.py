"""Coordinator for InfoSnow reports."""

from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import logging
from typing import TypedDict

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .bulletin import SLF, Feed, feed_for, keep_current
from .client import (
    OUTDATED_AFTER,
    InfoSnowClient,
    drop_outdated,
    extract_resort_id,
    retry_after,
)
from .const import (
    CONF_COUNTRY,
    CONF_RESORT_ID,
    CONF_SCAN_INTERVAL,
    CONF_SLF_REGION,
    CONF_SOURCE,
    CONF_URL,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MIN_SCAN_INTERVAL_MINUTES,
    SOURCE_LIFTRADAR,
)
from .liftradar import BASE_URL, LiftRadarClient
from .models import LIFTS, SLOPES, InfoSnowData
from .parser import InfoSnowParseError, Slots

LOGGER = logging.getLogger(__name__)

# How long a page may be unreadable before the user is told about it.
UNREADABLE_GRACE = timedelta(hours=24)
DATA_UNREADABLE_SINCE: HassKey[dict[str, datetime]] = HassKey(
    f"{DOMAIN}_unreadable_since"
)

STORAGE_VERSION = 1

# LiftRadar asks for no more than this, and runs three times a day.
LIFTRADAR_INTERVAL = timedelta(hours=1)
LIFTRADAR_RETRY_AFTER = 600


def slots_store(hass: HomeAssistant, entry: ConfigEntry) -> Store[Slots]:
    """Return the store that remembers which item each key stands for."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")


class Unchanged(TypedDict):
    """What an undated report said, and since when."""

    content: str
    since: str


def unchanged_store(hass: HomeAssistant, entry: ConfigEntry) -> Store[Unchanged]:
    """Return the store that remembers since when an undated report is the same."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.unchanged")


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
    source_name = "InfoSnow"
    unreadable_issue = "page_unreadable"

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
        self._unchanged_store = unchanged_store(hass, entry)
        self._unchanged: Unchanged | None = None

    @property
    def slf_region(self) -> str | None:
        """Return the warning region: the user's choice, else the resort's own."""
        chosen = self.config_entry.options.get(CONF_SLF_REGION)
        if chosen is not None:
            return chosen or None
        return self.config_entry.data.get(CONF_SLF_REGION)

    @property
    def bulletin_feed(self) -> Feed | None:
        """Return the avalanche service that warns for the region."""
        return SLF if self.slf_region else None

    @property
    def source_page(self) -> str:
        """Return where people can check the report themselves."""
        return self.config_entry.data[CONF_URL]

    async def _async_setup(self) -> None:
        self._slots = await self._store.async_load() or {}
        self._unchanged = await self._unchanged_store.async_load()

    async def _async_fetch(self) -> InfoSnowData:
        """Fetch the report from the source of the entry."""
        entry = self.config_entry
        try:
            resort_id = extract_resort_id(entry.data[CONF_URL])
        except (KeyError, ValueError) as err:
            raise UpdateFailed(f"Invalid InfoSnow address: {err}") from err
        if source := entry.data.get(CONF_SOURCE):
            return await self._client.async_fetch(resort_id, source, self._slots)
        return await self._async_choose_source(resort_id)

    def _wait_after(self, err: Exception) -> float | None:
        """Return after how many seconds to try again, if not at the next poll."""
        return retry_after(err)

    async def _async_update_data(self) -> InfoSnowData:
        entry = self.config_entry
        try:
            data = await self._async_fetch()
        except InfoSnowParseError as err:
            self._report_unreadable()
            raise UpdateFailed(
                f"Cannot read the {self.source_name} page: {err}"
            ) from err
        except (ClientError, TimeoutError) as err:
            raise UpdateFailed(
                f"Cannot reach {self.source_name}: {err!r}",
                retry_after=self._wait_after(err),
            ) from err

        self._clear_unreadable()
        if data.slots != self._slots:
            self._slots = data.slots
            await self._store.async_save(self._slots)
        if data.slf_region is not None and data.slf_region != entry.data.get(
            CONF_SLF_REGION, ""
        ):
            before = self.slf_region
            # Kept, because the link is not on every version of the page.
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_SLF_REGION: data.slf_region}
            )
            if self.slf_region != before and entry.state is ConfigEntryState.LOADED:
                # The avalanche sensors belong to a region, and maybe a service.
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
        if data.reported_at is None:
            await self._async_check_undated(data)
        return data

    async def _async_check_undated(self, data: InfoSnowData) -> None:
        """Forget an undated report once it has been the same for too long.

        A resort that is running closes its lifts in the evening, so a report
        that never changes is one that nobody keeps up to date.
        """
        content = _content(data)
        now = dt_util.utcnow()
        if self._unchanged is None or self._unchanged["content"] != content:
            self._unchanged = {"content": content, "since": now.isoformat()}
            await self._unchanged_store.async_save(self._unchanged)
        elif now - datetime.fromisoformat(self._unchanged["since"]) > OUTDATED_AFTER:
            drop_outdated(data)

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
            translation_key=self.unreadable_issue,
            translation_placeholders={
                "resort": self.config_entry.title,
                "url": self.source_page,
            },
        )

    def _clear_unreadable(self) -> None:
        self.hass.data.get(DATA_UNREADABLE_SINCE, {}).pop(
            self.config_entry.entry_id, None
        )
        ir.async_delete_issue(self.hass, DOMAIN, unreadable_issue_id(self.config_entry))


def _content(data: InfoSnowData) -> str:
    """Return a hash of what the report says about lifts, slopes and snow.

    Weather is left out, because it changes without anybody at the resort.
    """
    said = [
        *(
            (category, key, item.status)
            for category, items in data.items.items()
            for key, item in items.items()
        ),
        *(
            (key, place.snow_height_cm, place.fresh_snow_cm)
            for key, place in data.snow.items()
        ),
    ]
    return hashlib.sha256(repr(sorted(said, key=repr)).encode()).hexdigest()


class LiftRadarCoordinator(InfoSnowCoordinator):
    """Fetch the report of one resort outside Switzerland."""

    source_name = "LiftRadar"
    unreadable_issue = "report_missing"

    def __init__(self, hass: HomeAssistant, entry: InfoSnowConfigEntry) -> None:
        super().__init__(hass, entry)
        self.update_interval = LIFTRADAR_INTERVAL
        self._liftradar = LiftRadarClient(hass)

    @property
    def bulletin_feed(self) -> Feed | None:
        """Return the avalanche service that warns for the region."""
        return feed_for(self.slf_region) if self.slf_region else None

    @property
    def source_page(self) -> str:
        """Return where people can check the report themselves."""
        return BASE_URL

    async def _async_fetch(self) -> InfoSnowData:
        entry = self.config_entry
        try:
            data = await self._liftradar.async_fetch(
                entry.data[CONF_COUNTRY], entry.data[CONF_RESORT_ID]
            )
        except (KeyError, ValueError) as err:
            raise UpdateFailed(f"Invalid LiftRadar resort: {err!r}") from err
        if bulletin := data.bulletin:
            before = self.data.bulletin if self.data else None
            data.bulletin = keep_current(
                {bulletin.region_id: bulletin},
                {before.region_id: before} if before else None,
                dt_util.utcnow(),
            ).get(bulletin.region_id)
        return data

    async def _async_check_undated(self, data: InfoSnowData) -> None:
        """Keep a report that stays the same.

        LiftRadar reads by day, when everything can be open for weeks. It says
        itself when it could not read a resort.
        """

    def _wait_after(self, err: Exception) -> float | None:
        return retry_after(err) or LIFTRADAR_RETRY_AFTER


def create_coordinator(
    hass: HomeAssistant, entry: InfoSnowConfigEntry
) -> InfoSnowCoordinator:
    """Return the coordinator for the source of an entry."""
    if entry.data.get(CONF_SOURCE) == SOURCE_LIFTRADAR:
        return LiftRadarCoordinator(hass, entry)
    return InfoSnowCoordinator(hass, entry)


def unreadable_issue_id(entry: ConfigEntry) -> str:
    """Return the ID of the repair issue for an unreadable page."""
    return f"page_unreadable_{entry.entry_id}"
