"""Official avalanche bulletin of the SLF, the Swiss avalanche institute."""

from __future__ import annotations

from dataclasses import dataclass, field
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

    @property
    def expires(self) -> datetime:
        """Return when the bulletin must no longer be shown."""
        return self.valid_to + EXPIRY_GRACE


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
        valid = bulletin.get("validTime", {})
        valid_to = dt_util.parse_datetime(valid.get("endTime") or "")
        if valid_to is None:
            # A danger level that never expires is not safe to show.
            continue
        lower = [
            int(bound)
            for problem in problems
            if (bound := str(problem.get("elevation", {}).get("lowerBound"))).isdigit()
        ]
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
                lower_elevation=min(lower) if lower else None,
                valid_from=dt_util.parse_datetime(valid.get("startTime") or ""),
                valid_to=valid_to,
                new_snow=_forecast_new_snow(bulletin, valid_to),
            )
    return regions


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
    """Fetch the bulletin once for all resorts."""

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(
            hass,
            LOGGER,
            config_entry=None,
            name="SLF avalanche bulletin",
            update_interval=UPDATE_INTERVAL,
            always_update=False,
        )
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
                BULLETIN_URL, headers=HEADERS, timeout=TIMEOUT
            ) as response:
                response.raise_for_status()
                text = await response.text()
            regions = await self.hass.async_add_executor_job(parse_bulletins, text)
        except (ClientError, TimeoutError) as err:
            raise UpdateFailed(
                f"Cannot reach the SLF: {err}", retry_after=RETRY_AFTER
            ) from err
        except (ValueError, KeyError, TypeError, AttributeError) as err:
            raise UpdateFailed(f"Cannot read the SLF bulletin: {err!r}") from err
        self._fetched_at = dt_util.utcnow()
        return regions


DATA_BULLETIN: HassKey[BulletinCoordinator] = HassKey(f"{DOMAIN}_bulletin")


@callback
def async_get_bulletin(hass: HomeAssistant) -> BulletinCoordinator:
    """Return the bulletin shared by all entries."""
    if DATA_BULLETIN not in hass.data:
        hass.data[DATA_BULLETIN] = BulletinCoordinator(hass)
    return hass.data[DATA_BULLETIN]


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
