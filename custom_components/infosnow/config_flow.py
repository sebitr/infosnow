"""Config flow for the InfoSnow integration."""

from __future__ import annotations

from typing import Any

from aiohttp import ClientError
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
import voluptuous as vol

from .bulletin import async_get_regions
from .client import (
    InfoSnowClient,
    build_report_url,
    canonicalize_report_identity,
    extract_resort_id,
)
from .const import (
    CONF_NAME,
    CONF_REPORT_IDENTITY,
    CONF_RESORT_ID,
    CONF_SCAN_INTERVAL,
    CONF_SLF_REGION,
    CONF_SOURCE,
    CONF_URL,
    DEFAULT_RESORT_ID,
    DOMAIN,
    MIN_SCAN_INTERVAL_MINUTES,
)
from .coordinator import get_scan_interval_minutes, slots_store
from .integrity import InfoSnowDamagedError
from .parser import InfoSnowParseError


def _dropdown(names: dict[str, str]) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(value=value, label=label)
                for value, label in names.items()
            ],
            mode=SelectSelectorMode.DROPDOWN,
        )
    )


class InfoSnowConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle an InfoSnow config flow."""

    VERSION = 2

    def __init__(self) -> None:
        self._resorts: dict[str, str] = {}
        self._data: dict[str, Any] = {}
        self._detected_region: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> InfoSnowOptionsFlow:
        """Create the options flow."""
        return InfoSnowOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the resort."""
        errors: dict[str, str] = {}
        if not await self._async_load_resorts():
            return self.async_abort(reason="cannot_load_resorts")

        if user_input is not None:
            identity = self._identity(user_input[CONF_RESORT_ID])
            await self.async_set_unique_id(identity)
            self._abort_if_unique_id_configured()
            if not (errors := await self._async_check(user_input)):
                return await self.async_step_avalanche()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                self._resort_schema(DEFAULT_RESORT_ID), user_input
            ),
            errors=errors,
        )

    async def async_step_avalanche(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the avalanche warning region."""
        if user_input is not None:
            return self._create_entry(
                {CONF_SLF_REGION: user_input.get(CONF_SLF_REGION, "")}
            )

        regions = await async_get_regions(self.hass)
        if not regions:
            # Out of season or unreachable: it can still be set in the options.
            return self._create_entry({})
        return self.async_show_form(
            step_id="avalanche",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Optional(CONF_SLF_REGION): _dropdown(regions)}),
                {CONF_SLF_REGION: self._detected_region}
                if self._detected_region in regions
                else None,
            ),
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the name or the resort, or read the resort page anew."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if not await self._async_load_resorts():
            return self.async_abort(reason="cannot_load_resorts")

        try:
            current_id = extract_resort_id(entry.data[CONF_URL])
        except KeyError, ValueError:
            current_id = DEFAULT_RESORT_ID

        if user_input is not None:
            resort_id = user_input[CONF_RESORT_ID]
            same_resort = resort_id == current_id
            identity = entry.unique_id if same_resort else self._identity(resort_id)
            if any(
                other.unique_id == identity
                for other in self._async_current_entries()
                if other.entry_id != entry.entry_id
            ):
                return self.async_abort(reason="already_configured")

            errors = await self._async_check(user_input, entry if same_resort else None)
            if not errors:
                options = dict(entry.options)
                if not same_resort:
                    options.pop(CONF_SLF_REGION, None)
                    # Without a link on the new page, the old region would stay.
                    self._data[CONF_SLF_REGION] = self._detected_region
                    self._remove_entities(entry)
                    await slots_store(self.hass, entry).async_remove()
                self._data[CONF_REPORT_IDENTITY] = identity
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=identity,
                    title=self._data[CONF_NAME],
                    data={**entry.data, **self._data},
                    options=options,
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                self._resort_schema(current_id),
                user_input or {CONF_NAME: entry.title, CONF_RESORT_ID: current_id},
            ),
            errors=errors,
        )

    async def _async_load_resorts(self) -> bool:
        if not self._resorts:
            try:
                self._resorts = await InfoSnowClient(self.hass).async_fetch_resorts()
            except ClientError, TimeoutError, InfoSnowParseError:
                return False
        return True

    def _resort_schema(self, default: str) -> vol.Schema:
        resort = (
            vol.Required(CONF_RESORT_ID, default=default)
            if default in self._resorts
            else vol.Required(CONF_RESORT_ID)
        )
        return vol.Schema(
            {resort: _dropdown(self._resorts), vol.Optional(CONF_NAME): str}
        )

    @staticmethod
    def _identity(resort_id: str) -> str:
        return canonicalize_report_identity(build_report_url(resort_id))

    async def _async_check(
        self, user_input: dict[str, Any], entry: ConfigEntry | None = None
    ) -> dict[str, str]:
        """Read the resort page, and keep what the entry needs from it.

        An entry that keeps its resort also keeps its source: the other one has
        other names, which would replace all its entities.
        """
        resort_id = user_input[CONF_RESORT_ID]
        try:
            reports = await InfoSnowClient(self.hass).async_detect(resort_id)
        except ClientError, TimeoutError, InfoSnowDamagedError:
            return {"base": "cannot_connect"}
        except InfoSnowParseError:
            return {"base": "invalid_report"}

        name = user_input.get(CONF_NAME, "").strip() or self._resorts[resort_id]
        if entry is not None:
            if entry.data.get(CONF_SOURCE, next(iter(reports))) not in reports:
                return {"base": "source_missing"}
            self._data = {CONF_NAME: name}
            return {}

        self._detected_region = next(
            (r.slf_region for r in reports.values() if r.slf_region), None
        )
        self._data = {
            CONF_NAME: name,
            CONF_REPORT_IDENTITY: self._identity(resort_id),
            CONF_URL: build_report_url(resort_id),
            CONF_SOURCE: next(iter(reports)),
        }
        return {}

    def _create_entry(self, options: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(
            title=self._data[CONF_NAME], data=self._data, options=options
        )

    def _remove_entities(self, entry: ConfigEntry) -> None:
        """Remove the entities of the resort that the entry no longer stands for."""
        registry = er.async_get(self.hass)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            registry.async_remove(entity.entity_id)


class InfoSnowOptionsFlow(OptionsFlowWithReload):
    """Manage InfoSnow options."""

    def __init__(self) -> None:
        self._regions: dict[str, str] = {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the integration options."""
        entry = self.config_entry
        region = entry.options.get(CONF_SLF_REGION, entry.data.get(CONF_SLF_REGION))
        if user_input is None:
            self._regions = await async_get_regions(self.hass)
            if self._regions and region:
                # Showing the field empty would turn the bulletin off on saving.
                self._regions.setdefault(region, region)
        regions = self._regions

        if user_input is not None:
            options = {
                **entry.options,
                CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
            }
            chosen = user_input.get(CONF_SLF_REGION, "")
            if regions and chosen != (region or ""):
                # Cleared means: no avalanche bulletin.
                options[CONF_SLF_REGION] = chosen
            return self.async_create_entry(data=options)

        schema: dict[vol.Marker, Any] = {
            vol.Required(CONF_SCAN_INTERVAL): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_SCAN_INTERVAL_MINUTES,
                    max=240,
                    step=1,
                    unit_of_measurement="min",
                    mode=NumberSelectorMode.BOX,
                )
            )
        }
        if regions:
            schema[vol.Optional(CONF_SLF_REGION)] = _dropdown(regions)

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(schema),
                {
                    CONF_SCAN_INTERVAL: get_scan_interval_minutes(entry),
                    CONF_SLF_REGION: region if region in regions else None,
                },
            ),
        )
