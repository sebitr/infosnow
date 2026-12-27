"""LiftRadar, the source for resorts outside Switzerland.

https://liftradar.eu/ publishes JSON files under CC BY 4.0. A value that a resort
does not publish is null.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime, timedelta
import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

from aiohttp import ClientError, ClientResponseError
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from . import client as infosnow
from .bulletin import LEVELS, RegionBulletin, feed_for
from .client import OUTDATED_AFTER, TIMEOUT, async_read, drop_outdated, retry_after
from .models import (
    LIFTS,
    SLOPES,
    STATUS_CLOSED,
    STATUS_OPEN,
    STATUS_PREPARATION,
    InfoSnowData,
    SnowLocation,
    StatusItem,
    Totals,
    WeatherStation,
)
from .parser import KIND, InfoSnowParseError, slugify, unique

LOGGER = logging.getLogger(__name__)

BASE_URL = "https://liftradar.eu"
INDEX_URL = f"{BASE_URL}/json/index.json"
# LiftRadar asks apps to say what they are and where to reach their maker.
HEADERS = {
    "User-Agent": "HomeAssistant-InfoSnow/1.0 (+https://github.com/sebitr/infosnow)"
}
ATTRIBUTION = "LiftRadar (liftradar.eu), CC BY 4.0"
RESORT_ID_RE = re.compile(r"[a-z0-9-]+")
# There are three runs a day. After two days without one, LiftRadar is stuck.
RUN_OUTDATED_AFTER = timedelta(days=2)
# The evening run is two hours after most new bulletins, and the next check up to
# an hour after that. Without the wait, the danger alert would repeat every evening.
BULLETIN_GRACE = timedelta(hours=4)
STATUSES = {
    "open": STATUS_OPEN,
    "preparation": STATUS_PREPARATION,
    "closed": STATUS_CLOSED,
}
MAX_SNOW_CM = 1500


def report_url(country: str, resort_id: str) -> str:
    """Return the address of a resort's report."""
    if not RESORT_ID_RE.fullmatch(resort_id):
        raise ValueError("Not a LiftRadar resort")
    return f"{BASE_URL}/json/{country.lower()}/{resort_id}.json"


class LiftRadarClient:
    """Fetch and parse LiftRadar reports."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._session = async_get_clientsession(hass)
        # The last answer of each address with its ETag.
        self._answers: dict[str, tuple[str, str]] = {}

    async def async_fetch_resorts(self, country: str) -> dict[str, str]:
        """Fetch the names of the resorts of a country, by ID."""
        page = await self._async_get(INDEX_URL)
        return await self._hass.async_add_executor_job(parse_index, page, country)

    async def async_fetch(self, country: str, resort_id: str) -> InfoSnowData:
        """Fetch a report, with the single lifts and slopes if they are listed."""
        url = report_url(country, resort_id)
        try:
            report = await self._async_get(url)
        except ClientResponseError as err:
            if err.status in (404, 410):
                raise InfoSnowParseError("LiftRadar has no such resort") from err
            raise
        details = None
        try:
            details = await self._async_get(url.replace(".json", ".details.json"))
        except (ClientError, TimeoutError, InfoSnowParseError) as err:
            # This file is experimental, and the counts do not depend on it.
            LOGGER.debug("No lifts and slopes for %s: %r", resort_id, err)
        return await self._hass.async_add_executor_job(
            parse_report, report, details, dt_util.utcnow()
        )

    async def _async_get(self, url: str) -> str:
        """Download a file, with one retry for a passing problem."""
        try:
            return await self._async_get_once(url)
        except ClientResponseError as err:
            if err.status < 500 or retry_after(err):
                raise
        except ClientError, TimeoutError:
            pass
        await asyncio.sleep(infosnow.RETRY_DELAY)
        return await self._async_get_once(url)

    async def _async_get_once(self, url: str) -> str:
        known = self._answers.get(url)
        headers = HEADERS | ({"If-None-Match": known[0]} if known else {})
        async with self._session.get(url, headers=headers, timeout=TIMEOUT) as response:
            if response.status == 304 and known:
                return known[1]
            response.raise_for_status()
            text = await async_read(response)
            if etag := response.headers.get("ETag"):
                self._answers[url] = (etag, text)
            return text


def parse_index(page: str, country: str) -> dict[str, str]:
    """Return the names of the resorts of a country, by ID."""
    resorts = _load(page).get("resorts")
    if not isinstance(resorts, list):
        raise InfoSnowParseError("LiftRadar lists no resorts")
    names = {
        resort["id"]: resort["name"]
        for resort in resorts
        if isinstance(resort, dict)
        and str(resort.get("country")).upper() == country
        and RESORT_ID_RE.fullmatch(str(resort.get("id")))
        and _text(resort.get("name"))
    }
    return dict(sorted(names.items(), key=lambda item: slugify(item[1])))


def parse_report(page: str, details: str | None, now: datetime) -> InfoSnowData:
    """Turn a report into the data that InfoSnow reports become as well."""
    report = _load(page)
    try:
        return _parse_report(report, details, now)
    except InfoSnowParseError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as err:
        raise InfoSnowParseError(f"Unexpected LiftRadar report: {err!r}") from err


def _parse_report(
    report: dict[str, Any], details: str | None, now: datetime
) -> InfoSnowData:
    status = report["status"]
    # When a run cannot read the resort, the values are from an earlier one.
    read_at = _time(report.get("status_from")) or _time(report["fetched_at"])
    if status not in ("open", "closed", "no_report") or read_at is None:
        raise InfoSnowParseError("Not a LiftRadar report")

    snow = report["snow"]
    data = InfoSnowData(
        source_url=_website(report),
        reported_at=_time(report.get("lifts_updated_at")),
        mountain_snow_cm=_snow(snow.get("mountain_cm")),
        valley_snow_cm=_snow(snow.get("valley_cm")),
        fresh_snow_cm=_snow(snow.get("fresh_cm")),
        last_snowfall=dt_util.parse_date(snow.get("last_snowfall") or ""),
        attribution=_attribution(report.get("source_details") or {}),
    )
    for category in (LIFTS, SLOPES):
        if totals := _totals(report.get(category), status):
            data.totals[category] = totals
    _add_stations(data, snow.get("stations") or [])
    _add_avalanche(data, report.get("avalanche") or {})

    data.items = _items(details, now)
    if status == "no_report":
        for items in data.items.values():
            for item in items.values():
                item.status = None

    if now - read_at > RUN_OUTDATED_AFTER or (
        data.reported_at and now - data.reported_at > OUTDATED_AFTER
    ):
        drop_outdated(data)
        data.weather = {}
    return data


def _load(page: str) -> dict[str, Any]:
    try:
        document = json.loads(page)
    except ValueError as err:
        raise InfoSnowParseError("LiftRadar did not send JSON") from err
    if not isinstance(document, dict):
        raise InfoSnowParseError("Unexpected LiftRadar file")
    return document


def _totals(counts: dict[str, Any] | None, status: str) -> Totals | None:
    if not counts:
        return None
    # Without a report, LiftRadar gives 0 open lifts. Nobody counted those.
    unknown = status == "no_report"
    totals = Totals(
        open=None if unknown else _number(counts.get("open")),
        total=_number(counts.get("total")),
        # Not the estimate of LiftRadar, only what the resort says.
        open_km=None
        if unknown or counts.get("open_km_estimated")
        else _length(counts.get("open_km")),
        total_km=_length(counts.get("total_km")),
    )
    if None not in (totals.open, totals.total) and totals.open > totals.total:
        totals.open = None
    return totals if totals != Totals(open=None, total=None) else None


def _add_stations(data: InfoSnowData, stations: list[dict[str, Any]]) -> None:
    for station in stations:
        if (name := _text(station.get("name"))) is None:
            continue
        elevation = _number(station.get("elevation_m"))
        depth = _snow(station.get("depth_cm"))
        fresh = _snow(station.get("fresh_cm"))
        if depth is not None or fresh is not None:
            key, label = unique(f"snow_snow_{slugify(name)}", name, data.snow)
            data.snow[key] = SnowLocation(key, label, name, elevation, depth, fresh)
        temperature = station.get("temperature_c")
        if isinstance(temperature, int | float) and -60 <= temperature <= 50:
            key, label = unique(f"weather_{slugify(name)}", name, data.weather)
            data.weather[key] = WeatherStation(
                key, label, elevation, float(temperature), None, None
            )


def _add_avalanche(data: InfoSnowData, avalanche: dict[str, Any]) -> None:
    """Name the region if its service can be asked, else take the level from here."""
    if (region := _text(avalanche.get("region_id"))) is None:
        return
    if feed_for(region):
        data.slf_region = region
        return
    data.slf_region = ""
    level_name = avalanche.get("danger")
    valid_to = _time(avalanche.get("valid_until"))
    if level_name not in LEVELS or valid_to is None:
        return
    if avalanche.get("danger_level") != LEVELS[level_name]:
        return
    lower = [
        rating["lower_bound"]
        for rating in avalanche.get("ratings") or []
        if rating.get("level") == level_name
    ]
    data.bulletin = RegionBulletin(
        region_id=region,
        region_name=_text(avalanche.get("region")) or region,
        level=LEVELS[level_name],
        level_name=level_name,
        subdivision=None,
        valid_from=_time(avalanche.get("valid_from")),
        valid_to=valid_to,
        problems=list(avalanche.get("problems") or []),
        # The level may also hold everywhere, or above the treeline.
        lower_elevation=min(lower)
        if lower and all(isinstance(bound, int) for bound in lower)
        else None,
        grace=BULLETIN_GRACE,
    )


def _items(page: str | None, now: datetime) -> dict[str, dict[str, StatusItem]]:
    """Return the single lifts and slopes, or nothing if they cannot be read."""
    if page is None:
        return {}
    try:
        details = _load(page)
        fetched_at = _time(details.get("fetched_at"))
    except InfoSnowParseError:
        return {}
    if fetched_at is None or now - fetched_at > RUN_OUTDATED_AFTER:
        return {}

    items: dict[str, dict[str, StatusItem]] = {}
    for category, kind in ((LIFTS, "type"), (SLOPES, "difficulty")):
        rows = details.get(category)
        if not isinstance(rows, list) or (
            # Lifts drawn on a map, which nobody reports on.
            category == LIFTS and details.get("lifts_from_map")
        ):
            continue
        rows = [
            row
            for row in rows
            if isinstance(row, dict) and _text(row.get("id")) and _text(row.get("name"))
        ]
        seen: Counter[str] = Counter()
        found: dict[str, StatusItem] = {}
        # By ID, so that the number of a name does not depend on the order.
        for row in sorted(rows, key=lambda row: row["id"]):
            name = row["name"].strip()
            seen[name] += 1
            length = _number(row.get("length_m"))
            key = f"{KIND[category]}_{row['id']}"
            found[key] = StatusItem(
                key=key,
                section=None,
                name=name if seen[name] == 1 else f"{name} ({seen[name]})",
                raw_name=name,
                status=STATUSES.get(str(row.get("status"))),
                type_name=_text(row.get(kind)),
                number=_text(row.get("ref")),
                length_km=length / 1000 if length else None,
            )
        if found:
            items[category] = found
    return items


def _attribution(details: dict[str, Any]) -> str:
    """Credit LiftRadar, and its sources unless they are known not to ask for it."""
    hosts = dict.fromkeys(
        host.removeprefix("www.")
        for group in ("conditions", "resort_info")
        for source in details.get(group) or []
        if source.get("attribution_required") is not False
        and (host := urlparse(source.get("url") or "").hostname)
    )
    return f"{ATTRIBUTION}. Sources: {', '.join(hosts)}" if hosts else ATTRIBUTION


def _website(report: dict[str, Any]) -> str:
    website = _text(report.get("website")) or ""
    return website if urlparse(website).scheme in ("http", "https") else BASE_URL


def _text(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _time(value: Any) -> datetime | None:
    """Read a time, unless it lacks its time zone."""
    time = dt_util.parse_datetime(value) if isinstance(value, str) else None
    return time if time and time.tzinfo else None


def _number(value: Any) -> int | None:
    # True is an int as well.
    return value if type(value) is int and value >= 0 else None


def _snow(value: Any) -> int | None:
    number = _number(value)
    return number if number is not None and number <= MAX_SNOW_CM else None


def _length(value: Any) -> float | None:
    return value if type(value) in (int, float) and value >= 0 else None
