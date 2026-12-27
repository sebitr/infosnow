"""Constants for the InfoSnow integration."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "infosnow"

CONF_NAME = "name"
CONF_RESORT_ID = "resort_id"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_URL = "url"
CONF_REPORT_IDENTITY = "report_identity"
CONF_SOURCE = "source"
CONF_SLF_REGION = "slf_region"
CONF_COUNTRY = "country"

DEFAULT_NAME = "InfoSnow"
DEFAULT_RESORT_ID = "31"
DEFAULT_SCAN_INTERVAL_MINUTES = 10
MIN_SCAN_INTERVAL_MINUTES = 5

DEVICE_MANUFACTURER = "InfoSnow"
DEVICE_MODEL = "Snow Report"

# InfoSnow publishes each resort in up to two places, with different names and
# a different number of lifts. An entry sticks to one of them for its lifts,
# slopes, sledge runs and snow, because the entity IDs are built from the names.
SOURCE_CLASSIC = "classic"
SOURCE_PORTAL = "portal"
# Every resort outside Switzerland.
SOURCE_LIFTRADAR = "liftradar"

COUNTRY_INFOSNOW = "CH"
# The rest are the countries that LiftRadar covers.
COUNTRIES = [
    COUNTRY_INFOSNOW,
    *("AD", "AT", "BA", "BG", "CZ", "DE", "ES", "FI", "FR", "GB"),
    *("GR", "IT", "LI", "NO", "PL", "RO", "RS", "SE", "SI", "SK"),
]

# InfoSnow publishes local Swiss time, whatever time zone Home Assistant uses.
SOURCE_TIME_ZONE = "Europe/Zurich"

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]
