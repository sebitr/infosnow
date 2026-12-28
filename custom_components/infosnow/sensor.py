"""Sensor platform for InfoSnow."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    DEGREE,
    EntityCategory,
    UnitOfLength,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .bulletin import (
    BulletinCoordinator,
    RegionBulletin,
    async_get_bulletin,
)
from .const import DOMAIN
from .coordinator import (
    InfoSnowConfigEntry,
    InfoSnowCoordinator,
    LiftRadarCoordinator,
    status_unique_id,
)
from .entity import InfoSnowEntity, device_info
from .models import (
    CATEGORIES,
    CROSS_COUNTRY,
    FUNPARKS,
    GASTRONOMY,
    LIFTS,
    LINKS,
    OTHER,
    PARKING,
    SLEDGES,
    SLOPES,
    STATUS_CLOSED,
    STATUS_OPEN,
    STATUS_PREPARATION,
    TRAILS,
    ForecastDay,
    InfoSnowData,
    SnowLocation,
    StatusItem,
    WeatherStation,
)

PARALLEL_UPDATES = 0

STATUS_OPTIONS = [STATUS_OPEN, STATUS_PREPARATION, STATUS_CLOSED]
# InfoSnow's own words, which many resorts use instead of the name of a place.
STANDARD_SNOW_PLACES = {
    "in place": "in_place",
    "In the ski area above": "area_above",
    "In the ski area below": "area_below",
}
STATUS_TRANSLATION_KEYS = {
    LIFTS: "lift_status",
    SLOPES: "slope_status",
    SLEDGES: "sledge_status",
    LINKS: "link_status",
    FUNPARKS: "funpark_status",
    CROSS_COUNTRY: "cross_country_status",
    TRAILS: "trail_status",
    GASTRONOMY: "gastronomy_status",
    PARKING: "parking_status",
    OTHER: "other_status",
}
# A large resort lists hundreds of items. Of those, only the few that people
# plan a day around are on by default; the counts cover the rest.
ENABLED_CATEGORIES = {LINKS, SLEDGES}
MAX_STATE_LENGTH = 255


@dataclass(frozen=True, kw_only=True)
class InfoSnowSensorDescription(SensorEntityDescription):
    """Describes a sensor with one value for the whole resort."""

    value_fn: Callable[[InfoSnowData], str | int | float | date | datetime | None]
    exists_fn: Callable[[InfoSnowData], bool]
    attributes_fn: Callable[[InfoSnowData], dict[str, Any]] = lambda data: {}
    picture_fn: Callable[[InfoSnowData], str | None] = lambda data: None


def _count_attributes(category: str) -> Callable[[InfoSnowData], dict[str, Any]]:
    def attributes(data: InfoSnowData) -> dict[str, Any]:
        if (totals := data.totals.get(category)) is None:
            return {}
        result = _known(total=totals.total)
        if category not in data.items:
            # Empty lists would say that nothing is open.
            return result
        items = data.items.get(category, {}).values()
        for status in STATUS_OPTIONS:
            result[f"{status}_names"] = [i.name for i in items if i.status == status]
        by_type: dict[str, dict[str, int]] = {}
        for item in items:
            if item.type_name:
                counts = by_type.setdefault(item.type_name, {"open": 0, "total": 0})
                counts["total"] += 1
                counts["open"] += item.status == STATUS_OPEN
        if by_type:
            result["by_type"] = by_type
        return result

    return attributes


def _count_description(category: str) -> InfoSnowSensorDescription:
    return InfoSnowSensorDescription(
        key=f"{category}_open",
        translation_key=f"{category}_open",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: (t := data.totals.get(category)) and t.open,
        exists_fn=lambda data: category in data.totals,
        attributes_fn=_count_attributes(category),
        entity_registry_enabled_default=category not in (OTHER, PARKING),
    )


def _forecast_description(index: int, key: str) -> InfoSnowSensorDescription:
    def day(data: InfoSnowData):
        return data.forecast[index] if len(data.forecast) > index else None

    return InfoSnowSensorDescription(
        key=key,
        translation_key=key,
        value_fn=lambda data: (d := day(data)) and _forecast_text(d),
        exists_fn=lambda data: (d := day(data)) is not None and bool(_forecast_text(d)),
        attributes_fn=lambda data: _known(
            temperature=(d := day(data)) and d.temperature,
            temperature_low=d and d.temperature_low,
            description=d and d.text,
        ),
        picture_fn=lambda data: (d := day(data)) and d.icon_url,
    )


def _forecast_text(day: ForecastDay) -> str | None:
    """Return the condition, which has translations.

    A picture that is not known leaves the words of the resort, and without those
    the temperature.
    """
    if day.condition:
        return day.condition
    if day.text or day.temperature is None:
        return _shorten(day.text)
    return f"{day.temperature:g} °C"


def _known(**values: Any) -> dict[str, Any]:
    """Return the attributes that have a value."""
    return {key: value for key, value in values.items() if value not in (None, (), [])}


SENSORS: tuple[InfoSnowSensorDescription, ...] = (
    *(_count_description(category) for category in CATEGORIES),
    InfoSnowSensorDescription(
        key="slopes_open_km",
        translation_key="slopes_open_km",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: (t := data.totals.get(SLOPES)) and t.open_km,
        exists_fn=lambda data: (
            SLOPES in data.totals and data.totals[SLOPES].total_km is not None
        ),
        attributes_fn=lambda data: _known(
            total_km=(t := data.totals.get(SLOPES)) and t.total_km
        ),
    ),
    *(
        InfoSnowSensorDescription(
            key=key,
            translation_key=key,
            native_unit_of_measurement=UnitOfLength.CENTIMETERS,
            state_class=SensorStateClass.MEASUREMENT,
            value_fn=value_fn,
            exists_fn=lambda data, value_fn=value_fn: value_fn(data) is not None,
        )
        for key, value_fn in (
            ("mountain_snow_height", lambda data: data.mountain_snow_cm),
            ("valley_snow_height", lambda data: data.valley_snow_cm),
            ("resort_fresh_snow", lambda data: data.fresh_snow_cm),
        )
    ),
    InfoSnowSensorDescription(
        key="last_snowfall",
        translation_key="last_snowfall",
        device_class=SensorDeviceClass.DATE,
        value_fn=lambda data: data.last_snowfall,
        exists_fn=lambda data: data.last_snowfall is not None,
    ),
    InfoSnowSensorDescription(
        key="operating_hours",
        translation_key="operating_hours",
        value_fn=lambda data: (
            f"{data.hours.opens}–{data.hours.closes}" if data.hours else None
        ),
        exists_fn=lambda data: data.hours_text is not None,
        attributes_fn=lambda data: _known(
            opens=data.hours and data.hours.opens,
            closes=data.hours and data.hours.closes,
            details=data.hours_text,
        ),
    ),
    _forecast_description(0, "forecast_today"),
    _forecast_description(1, "forecast_tomorrow"),
    _forecast_description(2, "forecast_day_after_tomorrow"),
    InfoSnowSensorDescription(
        key="news",
        translation_key="news",
        value_fn=lambda data: _shorten(data.news),
        exists_fn=lambda data: data.news is not None,
        attributes_fn=lambda data: _known(text=data.news),
    ),
    InfoSnowSensorDescription(
        key="report_updated",
        translation_key="report_updated",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.reported_at,
        exists_fn=lambda data: data.reported_at is not None,
    ),
)


@dataclass(frozen=True, kw_only=True)
class WeatherSensorDescription(SensorEntityDescription):
    """Describes a sensor of a weather station."""

    value_fn: Callable[[WeatherStation], float | None]


WEATHER_SENSORS: tuple[WeatherSensorDescription, ...] = (
    WeatherSensorDescription(
        key="temperature",
        translation_key="station_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=0,
        value_fn=lambda station: station.temperature,
    ),
    WeatherSensorDescription(
        key="wind_speed",
        translation_key="station_wind_speed",
        device_class=SensorDeviceClass.WIND_SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        suggested_display_precision=0,
        value_fn=lambda station: station.wind_speed,
    ),
    WeatherSensorDescription(
        key="wind_direction",
        translation_key="station_wind_direction",
        device_class=SensorDeviceClass.WIND_DIRECTION,
        state_class=SensorStateClass.MEASUREMENT_ANGLE,
        native_unit_of_measurement=DEGREE,
        suggested_display_precision=0,
        value_fn=lambda station: station.wind_direction,
    ),
)


def _shorten(text: str | None) -> str | None:
    if text is None or len(text) <= MAX_STATE_LENGTH:
        return text
    return f"{text[: MAX_STATE_LENGTH - 1]}…"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: InfoSnowConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up InfoSnow sensors from a config entry."""
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    known: set[str] = set()

    _migrate_sledges(registry, coordinator)

    @callback
    def add_new_entities() -> None:
        """Add an entity for everything the report lists for the first time.

        Nothing is removed here. A page that is incomplete for one poll would
        otherwise cost people their entity settings, so an item that is gone
        becomes unavailable and can be deleted by hand.
        """
        entities = _build_entities(coordinator, registry)
        if (region := coordinator.slf_region) and (feed := coordinator.bulletin_feed):
            bulletin = async_get_bulletin(hass, feed)
            if bulletin.data is None:
                # The region may turn up after setup, on a later page.
                entry.async_create_background_task(
                    hass, bulletin.async_refresh_if_old(), "infosnow bulletin"
                )
            if isinstance(coordinator, LiftRadarCoordinator):
                entities.append(DangerSensor(bulletin, entry, region))
            else:
                entities.append(SlfDangerSensor(bulletin, entry, region))
                entities.append(SlfNewSnowSensor(bulletin, entry, region))
        elif coordinator.data.bulletin:
            entities.append(LiftRadarDangerSensor(coordinator, entry))
        entities = [entity for entity in entities if entity.unique_id not in known]
        known.update(entity.unique_id for entity in entities if entity.unique_id)
        if entities:
            async_add_entities(entities)

    add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(add_new_entities))


def _migrate_sledges(
    registry: er.EntityRegistry, coordinator: InfoSnowCoordinator
) -> None:
    """Rename sledge runs that version 0.1.0 named after their length."""
    entry = coordinator.config_entry
    for item in coordinator.data.items.get(SLEDGES, {}).values():
        if item.length_km is None:
            continue
        length = f"{item.length_km:g}".replace(".", "_")
        entity_id = registry.async_get_entity_id(
            "sensor",
            DOMAIN,
            status_unique_id(entry, SLEDGES, f"sledge_sledge_{length}_km"),
        )
        new_unique_id = status_unique_id(entry, SLEDGES, item.key)
        if entity_id and not registry.async_get_entity_id(
            "sensor", DOMAIN, new_unique_id
        ):
            registry.async_update_entity(entity_id, new_unique_id=new_unique_id)


def _build_entities(
    coordinator: InfoSnowCoordinator, registry: er.EntityRegistry
) -> list[SensorEntity]:
    data = coordinator.data
    entities: list[SensorEntity] = [
        InfoSnowValueSensor(coordinator, description)
        for description in SENSORS
        if description.exists_fn(data)
    ]

    if data.avalanche is not None:
        entities.append(InfoSnowAvalancheSensor(coordinator))
    entities.extend(
        InfoSnowSnowSensor(coordinator, location, metric)
        for location in data.snow.values()
        for metric in ("snow_height", "fresh_snow")
    )
    entities.extend(
        InfoSnowWeatherSensor(coordinator, station, description)
        for station in data.weather.values()
        for description in WEATHER_SENSORS
        if description.value_fn(station) is not None
    )
    for category, items in data.items.items():
        enabled = category in ENABLED_CATEGORIES or _category_in_use(
            coordinator, registry, category
        )
        entities.extend(
            InfoSnowStatusSensor(coordinator, category, item, enabled)
            for item in items.values()
        )
    return entities


def _category_in_use(
    coordinator: InfoSnowCoordinator, registry: er.EntityRegistry, category: str
) -> bool:
    """Return whether most items of a category are on.

    That is the case for entries from version 0.1.0, where a new lift should
    then be on as well.
    """
    entry_id = coordinator.config_entry.entry_id
    keys = coordinator.data.items[category]
    registered = [
        entity
        for entity in er.async_entries_for_config_entry(registry, entry_id)
        if entity.unique_id.removeprefix(f"{entry_id}_{category}_") in keys
    ]
    enabled = sum(entity.disabled_by is None for entity in registered)
    return enabled * 2 > len(registered)


class InfoSnowValueSensor(InfoSnowEntity, SensorEntity):
    """One value for the whole resort."""

    entity_description: InfoSnowSensorDescription
    _unrecorded_attributes = frozenset(
        {
            "by_type",
            "closed_names",
            "details",
            "in_preparation_names",
            "open_names",
            "text",
        }
    )

    def __init__(
        self, coordinator: InfoSnowCoordinator, description: InfoSnowSensorDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{description.key}"

    @property
    def available(self) -> bool:
        return super().available and self.entity_description.exists_fn(
            self.coordinator.data
        )

    @property
    def native_value(self) -> str | int | float | date | datetime | None:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.entity_description.attributes_fn(self.coordinator.data)

    @property
    def entity_picture(self) -> str | None:
        return self.entity_description.picture_fn(self.coordinator.data)


class InfoSnowAvalancheSensor(InfoSnowEntity, SensorEntity):
    """Avalanche danger as the resort shows it."""

    _attr_translation_key = "avalanche_risk_degree"

    def __init__(self, coordinator: InfoSnowCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = (
            f"{coordinator.config_entry.entry_id}_avalanche_risk_degree"
        )

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.avalanche is not None

    @property
    def native_value(self) -> int | None:
        avalanche = self.coordinator.data.avalanche
        return avalanche.degree if avalanche else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if (avalanche := self.coordinator.data.avalanche) is None:
            return {}
        return _known(label=avalanche.label, bulletin_url=avalanche.source_url)


class InfoSnowStatusSensor(InfoSnowEntity, SensorEntity):
    """Status of a lift, slope or other listed item."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATUS_OPTIONS

    def __init__(
        self,
        coordinator: InfoSnowCoordinator,
        category: str,
        item: StatusItem,
        enabled: bool,
    ) -> None:
        super().__init__(coordinator)
        self._category = category
        self._key = item.key
        self._attr_unique_id = status_unique_id(
            coordinator.config_entry, category, item.key
        )
        self._attr_translation_key = STATUS_TRANSLATION_KEYS[category]
        self._attr_translation_placeholders = {"name": item.name}
        self._attr_entity_registry_enabled_default = enabled

    @property
    def _item(self) -> StatusItem | None:
        return self.coordinator.data.items.get(self._category, {}).get(self._key)

    @property
    def available(self) -> bool:
        return super().available and self._item is not None

    @property
    def native_value(self) -> str | None:
        return item.status if (item := self._item) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if (item := self._item) is None:
            return {}
        return _known(
            raw_name=item.raw_name,
            section=item.section,
            type=item.type_name,
            number=item.number,
            length_km=item.length_km,
            condition=item.condition,
            detail=item.detail,
            features=list(item.features),
        )


class InfoSnowSnowSensor(InfoSnowEntity, SensorEntity):
    """Snow depth at one place."""

    _attr_native_unit_of_measurement = UnitOfLength.CENTIMETERS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator: InfoSnowCoordinator, location: SnowLocation, metric: str
    ) -> None:
        super().__init__(coordinator)
        self._key = location.key
        self._metric = metric
        self._attr_unique_id = (
            f"{coordinator.config_entry.entry_id}_{location.key}_{metric}"
        )
        if place := STANDARD_SNOW_PLACES.get(location.name):
            self._attr_translation_key = f"{metric}_{place}"
        else:
            self._attr_translation_key = metric
            self._attr_translation_placeholders = {"name": location.name}

    @property
    def _location(self) -> SnowLocation | None:
        return self.coordinator.data.snow.get(self._key)

    @property
    def available(self) -> bool:
        return super().available and self._location is not None

    @property
    def native_value(self) -> int | None:
        if (location := self._location) is None:
            return None
        if self._metric == "snow_height":
            return location.snow_height_cm
        return location.fresh_snow_cm

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if (location := self._location) is None:
            return {}
        return _known(elevation_m=location.elevation_m, raw_name=location.raw_name)


class InfoSnowWeatherSensor(InfoSnowEntity, SensorEntity):
    """One measurement of a weather station."""

    entity_description: WeatherSensorDescription

    def __init__(
        self,
        coordinator: InfoSnowCoordinator,
        station: WeatherStation,
        description: WeatherSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._key = station.key
        self._attr_unique_id = (
            f"{coordinator.config_entry.entry_id}_{station.key}_{description.key}"
        )
        self._attr_translation_placeholders = {"name": station.name}

    @property
    def _station(self) -> WeatherStation | None:
        return self.coordinator.data.weather.get(self._key)

    @property
    def available(self) -> bool:
        return super().available and self._station is not None

    @property
    def native_value(self) -> float | None:
        station = self._station
        return self.entity_description.value_fn(station) if station else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        station = self._station
        return _known(elevation_m=station.elevation_m) if station else {}


class BulletinSensor[C: BulletinCoordinator | InfoSnowCoordinator](
    CoordinatorEntity[C], SensorEntity
):
    """Base for sensors fed by an avalanche bulletin."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: C,
        entry: InfoSnowConfigEntry,
        region: str | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._region = region
        self._attr_device_info = device_info(entry)
        self._attr_unique_id = f"{entry.entry_id}_{self.translation_key}"
        self._cancel_change: CALLBACK_TYPE | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._schedule_change()
        self.async_on_remove(self._unschedule_change)

    @callback
    def _handle_coordinator_update(self) -> None:
        self._schedule_change()
        super()._handle_coordinator_update()

    @callback
    def _schedule_change(self) -> None:
        """Change or take down the level on time, even if nobody can be reached."""
        self._unschedule_change()
        if (published := self._published) and (
            moment := published.next_change(dt_util.utcnow())
        ):
            self._cancel_change = async_track_point_in_utc_time(
                self.hass, self._change, moment
            )

    @callback
    def _unschedule_change(self) -> None:
        if self._cancel_change:
            self._cancel_change()
            self._cancel_change = None

    @callback
    def _change(self, now: datetime) -> None:
        self._cancel_change = None
        self._schedule_change()
        self.async_write_ha_state()

    @property
    def _published(self) -> RegionBulletin | None:
        """Return the bulletin, which may have ended or not started yet."""
        return (self.coordinator.data or {}).get(self._region)

    @property
    def attribution(self) -> str | None:
        """Return the credit of the avalanche service."""
        return self.coordinator.feed.attribution

    @property
    def _page(self) -> str | None:
        """Return the address of the whole bulletin."""
        return self.coordinator.feed.page

    @property
    def _bulletin(self) -> RegionBulletin | None:
        published = self._published
        return published.at(dt_util.utcnow()) if published else None

    @property
    def available(self) -> bool:
        # An hour without the service does not make a bulletin wrong while it is valid.
        return self._bulletin is not None


class DangerSensor(BulletinSensor):
    """Avalanche danger level from 1 to 5."""

    _attr_translation_key = "avalanche_danger"

    @property
    def native_value(self) -> int | None:
        return bulletin.level if (bulletin := self._bulletin) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if (bulletin := self._bulletin) is None:
            return {}
        return _known(
            level_name=bulletin.level_name,
            level_with_subdivision=(
                f"{bulletin.level}{bulletin.subdivision}"
                if bulletin.subdivision
                else None
            ),
            problems=bulletin.problems,
            aspects=bulletin.aspects,
            above_elevation_m=bulletin.lower_elevation,
            region=bulletin.region_name,
            region_id=bulletin.region_id,
            valid_from=bulletin.valid_from,
            valid_to=bulletin.valid_to,
            bulletin_url=self._page,
        )


class SlfDangerSensor(DangerSensor):
    """Avalanche danger level for a resort that InfoSnow covers."""

    _attr_translation_key = "slf_danger_level"


class LiftRadarDangerSensor(DangerSensor):
    """Avalanche danger level that LiftRadar passes on."""

    coordinator: InfoSnowCoordinator

    @property
    def _published(self) -> RegionBulletin | None:
        return self.coordinator.data.bulletin

    @property
    def attribution(self) -> str | None:
        """Return the credit of LiftRadar and its sources."""
        return self.coordinator.data.attribution

    @property
    def _page(self) -> str | None:
        # LiftRadar does not say where the bulletin is.
        return None


class SlfNewSnowSensor(BulletinSensor):
    """New snow the SLF expects at the highest elevation it gives."""

    _attr_translation_key = "slf_new_snow_forecast"
    _attr_native_unit_of_measurement = UnitOfLength.CENTIMETERS

    @property
    def available(self) -> bool:
        return super().available and bool(self._bulletin and self._bulletin.new_snow)

    @property
    def native_value(self) -> int | None:
        if (bulletin := self._bulletin) is None or not bulletin.new_snow:
            return None
        return bulletin.new_snow[max(bulletin.new_snow)]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if (bulletin := self._bulletin) is None:
            return {}
        return {
            f"at_{elevation}_m": snow
            for elevation, snow in sorted(bulletin.new_snow.items())
        } | _known(until=bulletin.valid_to, region=bulletin.region_name)
