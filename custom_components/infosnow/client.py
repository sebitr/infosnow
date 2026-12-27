"""HTTP client and URL helpers for InfoSnow."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import date, datetime, timedelta
import logging
from urllib.parse import parse_qs, parse_qsl, urlencode, urlparse, urlunparse
from zoneinfo import ZoneInfo

from aiohttp import ClientError, ClientResponse, ClientResponseError, ClientTimeout
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .const import SOURCE_CLASSIC, SOURCE_PORTAL, SOURCE_TIME_ZONE
from .integrity import InfoSnowDamagedError, inspect_classic, inspect_portal
from .models import (
    GASTRONOMY,
    LIFTS,
    PARKING,
    SLOPES,
    STATUS_CLOSED,
    InfoSnowData,
)
from .parser import (
    KIND,
    InfoSnowParseError,
    Slots,
    parse_classic,
    parse_portal,
    parse_resorts,
)

LOGGER = logging.getLogger(__name__)

BASE_URL = "https://www.infosnow.ch"
RESORTS_URL = f"{BASE_URL}/portal/?lang=en&p=1&saison=1"
REPORT_URL = f"{BASE_URL}/~apgmontagne/?lang=en&pid={{resort_id}}&tab=web-wi"
PORTAL_URL = (
    f"{BASE_URL}/portal/?type=ajax-raw&tab=map-1%2Fdlg-sys&lang=en"
    "&e={resort_id}&saison=1&ref=contentBox"
)
HEADERS = {"User-Agent": "HomeAssistant-InfoSnow/1.0"}
TIMEOUT = ClientTimeout(total=30)
RETRY_DELAY = 2
# The largest page seen has 0.2 MB.
MAX_PAGE_SIZE = 3_000_000
# Restaurants, car parks and hours change slowly, so ask for them less often.
EXTRAS_INTERVAL = timedelta(hours=1)
EXTRAS_MAX_AGE = timedelta(hours=3)
# Some resorts leave the last report of a season online for years.
OUTDATED_AFTER = timedelta(days=7)


def build_report_url(resort_id: str) -> str:
    """Return the InfoSnow report URL for a resort ID."""
    resort_id = str(resort_id).strip()
    if not resort_id.isdigit():
        raise ValueError("Resort ID must be numeric")
    return REPORT_URL.format(resort_id=resort_id)


def extract_resort_id(url: str) -> str:
    """Return the resort ID in a report URL."""
    query = parse_qs(urlparse(url).query)
    resort_id = (query.get("pid") or query.get("p") or [""])[0].strip()
    if not resort_id.isdigit():
        raise ValueError("Report URL holds no resort ID")
    return resort_id


def sanitize_report_url(url: str) -> str:
    """Return a report URL without its fragment and transport parameter."""
    return _rebuild(url, sort=False)


def canonicalize_report_identity(url: str) -> str:
    """Return the identity of a report URL, used as the entry's unique ID."""
    return _rebuild(url, sort=True)


def _rebuild(url: str, *, sort: bool) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Report URL must be a complete http or https address")
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key != "type"
    ]
    return urlunparse(
        parsed._replace(
            scheme=parsed.scheme.lower(),
            netloc=parsed.netloc.lower(),
            query=urlencode(sorted(query) if sort else query),
            fragment="",
        )
    )


class InfoSnowClient:
    """Fetch and parse InfoSnow reports."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._session = async_get_clientsession(hass)
        self._known_mismatches: dict[str, str | None] = {}
        self._extras: InfoSnowData | None = None
        self._extras_at: datetime | None = None

    async def async_fetch_resorts(self) -> dict[str, str]:
        """Fetch the names of all resorts, by ID."""
        html = await self._async_get(RESORTS_URL)
        return await self._hass.async_add_executor_job(parse_resorts, html)

    async def async_fetch(
        self, resort_id: str, source: str, slots: Slots | None = None
    ) -> InfoSnowData:
        """Fetch a report from the source that the entry uses."""
        if source == SOURCE_PORTAL:
            return await self._async_fetch_portal(resort_id, slots)

        if self._extras_are_newer_than(EXTRAS_INTERVAL):
            report = await self._async_fetch_classic(resort_id, slots)
        else:
            report, extras = await asyncio.gather(
                self._async_fetch_classic(resort_id, slots),
                self._async_fetch_portal(resort_id, slots),
                return_exceptions=True,
            )
            if isinstance(extras, InfoSnowData):
                self._extras = extras
                self._extras_at = dt_util.utcnow()
            elif isinstance(extras, (ClientError, TimeoutError, InfoSnowParseError)):
                LOGGER.debug("No details for resort %s: %s", resort_id, extras)
            else:
                raise extras
            if isinstance(report, BaseException):
                raise report

        if self._extras and self._extras_are_newer_than(EXTRAS_MAX_AGE):
            _add_extras(report, self._extras)
        return report

    def _extras_are_newer_than(self, age: timedelta) -> bool:
        """Return whether the details are recent, and from today."""
        if self._extras_at is None:
            return False
        now = dt_util.utcnow()
        return now - self._extras_at < age and _day(now) == _day(self._extras_at)

    async def async_detect(
        self, resort_id: str, slots: Slots | None = None
    ) -> dict[str, InfoSnowData]:
        """Fetch every source that holds a report, the best one first.

        A failed request raises instead of counting as a missing report, so an
        outage never decides which source an entry uses.
        """
        results = await asyncio.gather(
            self._async_fetch_classic(resort_id, slots),
            self._async_fetch_portal(resort_id, slots),
            return_exceptions=True,
        )
        reports: dict[str, InfoSnowData] = {}
        for source, result in zip(
            (SOURCE_CLASSIC, SOURCE_PORTAL), results, strict=True
        ):
            if isinstance(result, InfoSnowParseError) and not isinstance(
                result, InfoSnowDamagedError
            ):
                continue
            if isinstance(result, BaseException):
                raise result
            reports[source] = result

        if not reports:
            raise InfoSnowParseError(f"Resort {resort_id} publishes no report")

        # The portal knows more about each item, so it wins unless it lists less.
        ranked = sorted(
            reports, key=lambda s: (_size(reports[s]), s == SOURCE_PORTAL), reverse=True
        )
        if len(reports) == 2:
            _add_extras(reports[SOURCE_CLASSIC], reports[SOURCE_PORTAL])
        return {source: reports[source] for source in ranked}

    async def _async_fetch_classic(
        self, resort_id: str, slots: Slots | None
    ) -> InfoSnowData:
        url = build_report_url(resort_id)
        html = await self._async_get_page(
            f"{url}&type=ajax", inspect_classic, resort_id
        )
        return await self._hass.async_add_executor_job(
            _parse, parse_classic, html, url, slots
        )

    async def _async_fetch_portal(
        self, resort_id: str, slots: Slots | None
    ) -> InfoSnowData:
        url = PORTAL_URL.format(resort_id=resort_id)
        document = await self._async_get_page(url, inspect_portal, resort_id)
        return await self._hass.async_add_executor_job(
            _parse, parse_portal, document, url, slots
        )

    async def _async_get_page(
        self, url: str, inspect: Callable[[str, str], str | None], resort_id: str
    ) -> str:
        """Download a page that is whole.

        A few resorts have a flaw in their page that is always the same. Any
        other tag mismatch is damage, so a new one is compared with a second
        download before it is accepted.
        """

        async def attempt() -> tuple[str, str | None]:
            page = await self._async_get(url)
            return page, await self._hass.async_add_executor_job(
                inspect, page, resort_id
            )

        try:
            page, mismatch = await attempt()
            if mismatch is None or mismatch == self._known_mismatches.get(url):
                return page
        except InfoSnowDamagedError as err:
            LOGGER.debug("Fetching %s again: %s", url, err)
            mismatch = None

        await asyncio.sleep(RETRY_DELAY)
        page, again = await attempt()
        if again is not None:
            if again != mismatch:
                raise InfoSnowDamagedError("The page is damaged")
            self._known_mismatches[url] = again
        return page

    async def _async_get(self, url: str) -> str:
        """Download a page, with one retry for a passing problem."""
        try:
            return await self._async_get_once(url)
        except ClientResponseError as err:
            if err.status < 500 or retry_after(err):
                raise
        except ClientError, TimeoutError:
            pass
        await asyncio.sleep(RETRY_DELAY)
        return await self._async_get_once(url)

    async def _async_get_once(self, url: str) -> str:
        async with self._session.get(url, headers=HEADERS, timeout=TIMEOUT) as response:
            response.raise_for_status()
            return await async_read(response)


async def async_read(response: ClientResponse) -> str:
    """Return the text of an answer, unless it is far too long."""
    page = bytearray()
    async for chunk in response.content.iter_chunked(65536):
        page += chunk
        if len(page) > MAX_PAGE_SIZE:
            raise InfoSnowDamagedError("The page is far too large")
    return page.decode("utf-8", errors="replace")


def retry_after(err: Exception) -> float | None:
    """Return for how many seconds the server asks to be left alone."""
    if not isinstance(err, ClientResponseError) or err.status not in (429, 503):
        return None
    value = (err.headers or {}).get("Retry-After", "")
    return min(max(int(value), 60), 3600) if value.isdecimal() else None


def _day(moment: datetime) -> date:
    return moment.astimezone(ZoneInfo(SOURCE_TIME_ZONE)).date()


def _parse(
    parser: Callable[..., InfoSnowData], page: str, url: str, slots: Slots | None
) -> InfoSnowData:
    now = dt_util.utcnow()
    try:
        data = parser(page, url, _day(now), slots)
    except InfoSnowParseError:
        raise
    except Exception as err:
        raise InfoSnowParseError(f"Unexpected page: {err!r}") from err
    if data.reported_at and now - data.reported_at > OUTDATED_AFTER:
        drop_outdated(data)
    return data


def drop_outdated(data: InfoSnowData) -> None:
    """Forget what an old report cannot know: what is open, and the snow."""
    for items in data.items.values():
        for item in items.values():
            if item.status != STATUS_CLOSED:
                item.status = None
    for totals in data.totals.values():
        if totals.open or totals.open_km:
            totals.open = totals.open_km = None
    for location in data.snow.values():
        location.snow_height_cm = location.fresh_snow_cm = None
    data.mountain_snow_cm = data.valley_snow_cm = data.fresh_snow_cm = None
    data.avalanche = None
    data.hours = None


def _size(data: InfoSnowData) -> int:
    return sum(len(data.items.get(category, {})) for category in (LIFTS, SLOPES))


def _add_extras(report: InfoSnowData, portal: InfoSnowData) -> None:
    """Add what only the portal publishes.

    Lifts, slopes and snow are never taken from here: the portal names them
    differently, so they would show up as new entities.
    """
    for category in (GASTRONOMY, PARKING):
        if category not in report.items and category in portal.items:
            report.items[category] = portal.items[category]
            report.totals[category] = portal.totals[category]
            prefix = f"{KIND[category]}_"
            report.slots.update(
                (base, types)
                for base, types in portal.slots.items()
                if base.startswith(prefix)
            )
    report.last_snowfall = report.last_snowfall or portal.last_snowfall
    report.hours = report.hours or portal.hours
    report.hours_text = report.hours_text or portal.hours_text
    report.news = report.news or portal.news
