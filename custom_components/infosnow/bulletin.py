"""Official avalanche bulletins: the SLF in Switzerland, and services abroad."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
import json
import logging
from typing import Any

from aiohttp import ClientError
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .client import HEADERS, TIMEOUT
from .const import DOMAIN

LOGGER = logging.getLogger(__name__)

BULLETIN_URL = "https://aws.slf.ch/api/bulletin/caaml/en/json"
BULLETIN_PAGE = "https://www.slf.ch/en/avalanche-bulletin-and-snow-situation/"
UPDATE_INTERVAL = timedelta(hours=1)
RETRY_AFTER = 600
# A new bulletin comes out when the old one ends, but not to the minute.
EXPIRY_GRACE = timedelta(hours=2)

LEVELS = {"low": 1, "moderate": 2, "considerable": 3, "high": 4, "very_high": 5}
SUBDIVISIONS = {"minus": "-", "neutral": "=", "plus": "+"}


@dataclass(frozen=True, slots=True)
class Feed:
    """Bulletin of one avalanche warning service."""

    name: str
    url: str
    page: str
    attribution: str


def _albina(region: str, service: str, page: str, base: str, host: str) -> Feed:
    """Return a feed of the software that most services in the Alps share."""
    return Feed(
        name=service,
        url=f"{base}/latest/{region}_en_CAAMLv6.json",
        page=page,
        attribution=f"{service} ({host}), CC BY 4.0, summarised",
    )


def _euregio(region: str, service: str) -> Feed:
    return _albina(
        region,
        f"Avalanche Warning Service {service}",
        "https://avalanche.report/bulletin/latest",
        "https://avalanche.report/bulletins",
        "avalanche.report",
    )


def _aineva(region: str, service: str) -> Feed:
    return _albina(
        region,
        service,
        "https://bollettini-en.aineva.it",
        "https://bollettini.aineva.it/albina_files",
        "bollettini.aineva.it",
    )


SLF = Feed(
    name="SLF",
    url=BULLETIN_URL,
    page=BULLETIN_PAGE,
    attribution="WSL Institute for Snow and Avalanche Research SLF",
)
# By the start of the region ID. Only services whose licence allows this. For the
# rest of Austria and for Bavaria, nothing was found that says so.
FEEDS: dict[str, Feed | None] = {
    "CH": SLF,
    "LI": SLF,
    "AT-02": _euregio(
        "AT-02", "Carinthia, Office of the Carinthian Provincial Government"
    ),
    "AT-07": _euregio("AT-07", "of the Province of Tyrol"),
    "IT-21": _aineva("IT-21", "AINEVA, Arpa Piemonte"),
    "IT-23": _aineva("IT-23", "AINEVA, Valle d'Aosta"),
    "IT-25": _aineva("IT-25", "AINEVA, ARPA Lombardia"),
    # Livigno has a bulletin of its own, which is not on this server.
    "IT-25-SO-LI": None,
    "IT-32-BZ": _euregio("IT-32-BZ", "of the Autonomous Province of Bolzano"),
    "IT-32-TN": _euregio("IT-32-TN", "of the Autonomous Province of Trento"),
    "IT-34": _aineva("IT-34", "AINEVA, Veneto"),
    "IT-36": _aineva("IT-36", "AINEVA, Friuli Venezia Giulia"),
    "IT-57": _aineva("IT-57", "AINEVA, Marche"),
}


def feed_for(region_id: str) -> Feed | None:
    """Return the service that warns for a region, if its bulletin can be used."""
    parts = region_id.split("-")
    for length in range(len(parts), 0, -1):
        if (prefix := "-".join(parts[:length])) in FEEDS:
            return FEEDS[prefix]
    return None


@dataclass(slots=True)
class RegionBulletin:
    """Avalanche bulletin for one warning region."""

    region_id: str
    region_name: str
    level: int
    level_name: str
    subdivision: str | None
    valid_from: datetime | None
    valid_to: datetime
    problems: list[str] = field(default_factory=list)
    aspects: list[str] = field(default_factory=list)
    lower_elevation: int | None = None
    new_snow: dict[int, int] = field(default_factory=dict)
    grace: timedelta = EXPIRY_GRACE
    # Some services publish at 17:00 what is valid from midnight.
    following: RegionBulletin | None = None

    @property
    def expires(self) -> datetime:
        """Return when the bulletin must no longer be shown."""
        return self.valid_to + self.grace

    def started(self, now: datetime) -> bool:
        """Return whether the bulletin is already valid."""
        return self.valid_from is None or self.valid_from <= now

    def at(self, now: datetime) -> RegionBulletin | None:
        """Return the bulletin to show at a time: this one, the next, or none."""
        if self.following and (following := self.following.at(now)):
            return following
        return self if self.started(now) and now < self.expires else None

    def next_change(self, now: datetime) -> datetime | None:
        """Return when there is something else to show, if ever."""
        moments = [
            moment
            for bulletin in (self, self.following)
            if bulletin
            for moment in (bulletin.valid_from, bulletin.expires)
            if moment and moment > now
        ]
        return min(moments, default=None)


def parse_bulletins(text: str) -> dict[str, RegionBulletin]:
    """Parse the bulletin into one entry per warning region."""
    document = json.loads(text)
    if not isinstance(document, dict) or not isinstance(
        document.get("bulletins"), list
    ):
        raise ValueError("Unexpected bulletin format")

    regions: dict[str, RegionBulletin] = {}
    for bulletin in document["bulletins"]:
        ratings = [
            rating
            for rating in bulletin.get("dangerRatings", [])
            if rating.get("mainValue") in LEVELS
        ]
        if not ratings:
            continue
        # Wet and dry avalanches can have their own rating; the highest counts.
        rating = max(ratings, key=lambda item: LEVELS[item["mainValue"]])
        problems = [
            problem
            for problem in bulletin.get("avalancheProblems", [])
            if problem.get("problemType") != "no_distinct_avalanche_problem"
        ]
        swiss = "CH" in (bulletin.get("customData") or {})
        valid = bulletin.get("validTime", {})
        valid_to = dt_util.parse_datetime(valid.get("endTime") or "")
        if valid_to is None:
            # A danger level that never expires is not safe to show.
            continue
        for region in bulletin.get("regions", []):
            regions[region["regionID"]] = RegionBulletin(
                region_id=region["regionID"],
                region_name=region.get("name", region["regionID"]),
                level=LEVELS[rating["mainValue"]],
                level_name=rating["mainValue"],
                subdivision=SUBDIVISIONS.get(_swiss(rating).get("subdivision")),
                problems=list(dict.fromkeys(p["problemType"] for p in problems)),
                aspects=list(
                    dict.fromkeys(a for p in problems for a in p.get("aspects", []))
                ),
                lower_elevation=_lower_elevation(ratings, rating, problems, swiss),
                valid_from=dt_util.parse_datetime(valid.get("startTime") or ""),
                valid_to=valid_to,
                new_snow=_forecast_new_snow(bulletin, valid_to),
            )
    return regions


def _lower_elevation(
    ratings: list[dict[str, Any]],
    highest: dict[str, Any],
    problems: list[dict[str, Any]],
    swiss: bool,
) -> int | None:
    """Return above which elevation the danger level counts, if that is known."""

    def bounds(nodes: list[dict[str, Any]]) -> list[str]:
        return [str((n.get("elevation") or {}).get("lowerBound")) for n in nodes]

    if swiss:
        # The SLF gives an elevation for the problems, but not for the level.
        found = [bound for bound in bounds(problems) if bound.isdigit()]
    else:
        found = bounds([r for r in ratings if r["mainValue"] == highest["mainValue"]])
        if not all(bound.isdigit() for bound in found):
            # The level also holds everywhere, or above the treeline.
            return None
    return min(map(int, found), default=None)


def keep_current(
    new: dict[str, RegionBulletin],
    old: dict[str, RegionBulletin] | None,
    now: datetime,
) -> dict[str, RegionBulletin]:
    """Keep the bulletins of today until those that start later take over."""
    current: dict[str, RegionBulletin] = {}
    for region_id, bulletin in new.items():
        before = (old or {}).get(region_id)
        if not bulletin.started(now) and before and (today := before.at(now)):
            current[region_id] = replace(today, following=bulletin)
        else:
            current[region_id] = bulletin
    return current


def _swiss(node: dict[str, Any]) -> dict[str, Any]:
    return (node.get("customData") or {}).get("CH") or {}


def _forecast_new_snow(bulletin: dict[str, Any], valid_to: datetime) -> dict[int, int]:
    """Return the snow expected in the 24 hours up to the end of the bulletin.

    The bulletin also reports the two days before, so match the period.
    """
    for weather in _swiss(bulletin).get("weather", []):
        end = dt_util.parse_datetime(weather.get("period", {}).get("end") or "")
        if end is not None and end >= valid_to:
            return {
                snow["elevationM"]: snow["snowCm"]
                for snow in weather.get("newSnow", [])
                if isinstance(snow.get("snowCm"), int)
                and isinstance(snow.get("elevationM"), int)
            }
    return {}


class BulletinCoordinator(DataUpdateCoordinator[dict[str, RegionBulletin]]):
    """Fetch the bulletin of one service once for all resorts."""

    def __init__(self, hass: HomeAssistant, feed: Feed = SLF) -> None:
        super().__init__(
            hass,
            LOGGER,
            config_entry=None,
            name=f"{feed.name} avalanche bulletin",
            update_interval=UPDATE_INTERVAL,
            always_update=False,
        )
        self.feed = feed
        self._fetched_at: datetime | None = None

    async def async_refresh_if_old(self) -> None:
        """Fetch the bulletin, unless that was done within the hour.

        Nothing is fetched while no resort is set up, so data can be old.
        """
        if (
            self._fetched_at is None
            or dt_util.utcnow() - self._fetched_at >= UPDATE_INTERVAL
        ):
            await self.async_refresh()

    async def _async_update_data(self) -> dict[str, RegionBulletin]:
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                self.feed.url, headers=HEADERS, timeout=TIMEOUT
            ) as response:
                response.raise_for_status()
                text = await response.text()
            regions = await self.hass.async_add_executor_job(parse_bulletins, text)
        except (ClientError, TimeoutError) as err:
            raise UpdateFailed(
                f"Cannot reach {self.feed.name}: {err}", retry_after=RETRY_AFTER
            ) from err
        except (ValueError, KeyError, TypeError, AttributeError) as err:
            raise UpdateFailed(
                f"Cannot read the bulletin of {self.feed.name}: {err!r}"
            ) from err
        self._fetched_at = dt_util.utcnow()
        return keep_current(regions, self.data, self._fetched_at)


DATA_BULLETIN: HassKey[dict[str, BulletinCoordinator]] = HassKey(f"{DOMAIN}_bulletin")


@callback
def async_get_bulletin(hass: HomeAssistant, feed: Feed = SLF) -> BulletinCoordinator:
    """Return the bulletin of a service, shared by all entries."""
    bulletins = hass.data.setdefault(DATA_BULLETIN, {})
    if feed.url not in bulletins:
        bulletins[feed.url] = BulletinCoordinator(hass, feed)
    return bulletins[feed.url]


async def async_get_regions(hass: HomeAssistant) -> dict[str, str]:
    """Return the names of the warning regions, or nothing if unreachable."""
    bulletin = async_get_bulletin(hass)
    await bulletin.async_refresh_if_old()
    return {
        region.region_id: region.region_name
        for region in sorted(
            (bulletin.data or {}).values(), key=lambda region: region.region_name
        )
    }
