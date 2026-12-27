"""Shared models for the InfoSnow integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .bulletin import RegionBulletin

STATUS_OPEN = "open"
STATUS_PREPARATION = "in_preparation"
STATUS_CLOSED = "closed"

LIFTS = "lifts"
SLOPES = "slopes"
SLEDGES = "sledges"
LINKS = "links"
FUNPARKS = "funparks"
CROSS_COUNTRY = "cross_country"
TRAILS = "trails"
GASTRONOMY = "gastronomy"
PARKING = "parking"
OTHER = "other"

CATEGORIES = (
    LIFTS,
    SLOPES,
    SLEDGES,
    LINKS,
    FUNPARKS,
    CROSS_COUNTRY,
    TRAILS,
    GASTRONOMY,
    PARKING,
    OTHER,
)


@dataclass(slots=True)
class AvalancheInfo:
    """Avalanche danger as shown by InfoSnow."""

    degree: int | None
    label: str | None
    source_url: str | None = None


@dataclass(slots=True)
class StatusItem:
    """Anything InfoSnow lists as open or closed."""

    key: str
    section: str | None
    name: str
    raw_name: str
    status: str | None
    type_id: str | None = None
    type_name: str | None = None
    number: str | None = None
    length_km: float | None = None
    condition: str | None = None
    detail: str | None = None
    features: tuple[str, ...] = ()


@dataclass(slots=True)
class SnowLocation:
    """Snow depth at one place."""

    key: str
    name: str
    raw_name: str
    elevation_m: int | None
    snow_height_cm: int | None
    fresh_snow_cm: int | None


@dataclass(slots=True)
class WeatherStation:
    """Current weather at one place."""

    key: str
    name: str
    elevation_m: int | None
    temperature: float | None
    wind_speed: float | None
    wind_direction: float | None


@dataclass(slots=True)
class ForecastDay:
    """Forecast for one day.

    The condition comes from the picture, so it does not depend on the language
    of the resort. The text is what the resort published.
    """

    condition: str | None
    text: str | None
    temperature: float | None
    temperature_low: float | None
    icon_url: str | None


@dataclass(slots=True)
class OperatingHours:
    """Operating hours for today."""

    opens: str
    closes: str


@dataclass(slots=True)
class Totals:
    """Open and total count for a category."""

    # None when the report is too old to tell.
    open: int | None
    # None when only the length is published.
    total: int | None
    open_km: float | None = None
    total_km: float | None = None


@dataclass(slots=True)
class InfoSnowData:
    """Parsed InfoSnow report."""

    source_url: str
    reported_at: datetime | None = None
    avalanche: AvalancheInfo | None = None
    # Warning region that an avalanche service publishes a bulletin for.
    # Empty: the region is known, but its service cannot be asked.
    slf_region: str | None = None
    # The bulletin itself, where LiftRadar has to pass it on.
    bulletin: RegionBulletin | None = None
    items: dict[str, dict[str, StatusItem]] = field(default_factory=dict)
    totals: dict[str, Totals] = field(default_factory=dict)
    snow: dict[str, SnowLocation] = field(default_factory=dict)
    # Depths for the whole resort, which only LiftRadar gives.
    mountain_snow_cm: int | None = None
    valley_snow_cm: int | None = None
    fresh_snow_cm: int | None = None
    last_snowfall: date | None = None
    weather: dict[str, WeatherStation] = field(default_factory=dict)
    forecast: list[ForecastDay] = field(default_factory=list)
    hours: OperatingHours | None = None
    hours_text: str | None = None
    news: str | None = None
    # Credit the source asks for.
    attribution: str | None = None
    # The type of every item that ever had a key, by key without its number.
    # See ``_assign_keys`` in the parser.
    slots: dict[str, list[str | None]] = field(default_factory=dict)
    # Titles of blocks that could not be read, for the diagnostics.
    skipped: list[str] = field(default_factory=list)
