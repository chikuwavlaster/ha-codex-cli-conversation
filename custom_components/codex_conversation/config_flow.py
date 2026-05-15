"""Config flow for the Codex Conversation integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlowResult,
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import (
    BridgeAuthError,
    BridgeConnectError,
    BridgeError,
    BridgeInvalidResponseError,
    BridgeStatusError,
    BridgeTlsError,
    BridgeTimeoutError,
    async_check_health,
    normalize_bridge_url,
)
from .const import (
    AUTH_MODE_BASIC,
    AUTH_MODE_NONE,
    AUTH_MODES,
    CONF_AGENT_NAME,
    CONF_AUTH_MODE,
    CONF_BRIDGE_URL,
    CONF_ENABLE_STREAMING,
    CONF_OUTPUT_FIELD,
    CONF_PASSWORD,
    CONF_TIMEOUT,
    CONF_USERNAME,
    CONF_VERIFY_TLS,
    DEFAULT_AGENT_NAME,
    DEFAULT_ENABLE_STREAMING,
    DEFAULT_OUTPUT_FIELD,
    DEFAULT_TIMEOUT,
    DEFAULT_VERIFY_TLS,
    DOMAIN,
    MAX_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)


class CodexConversationConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Codex Conversation."""

    VERSION = 1

    _pending_data: dict[str, Any] | None = None

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Handle the initial setup step."""
        return await self._async_step_base("user", user_input)

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Handle reconfiguration."""
        return await self._async_step_base("reconfigure", user_input)

    async def async_step_reauth(
        self,
        entry_data: dict[str, Any],
    ) -> ConfigFlowResult:
        """Handle reauthentication."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Confirm updated bridge authentication settings."""
        return await self._async_step_base("reauth_confirm", user_input)

    async def async_step_basic_auth(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Collect Basic Auth credentials."""
        return await self._async_step_basic_auth("basic_auth", user_input)

    async def async_step_basic_auth_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Collect Basic Auth credentials during reconfiguration."""
        return await self._async_step_basic_auth(
            "basic_auth_reconfigure", user_input
        )

    async def async_step_basic_auth_reauth(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Collect Basic Auth credentials during reauthentication."""
        return await self._async_step_basic_auth("basic_auth_reauth", user_input)

    async def _async_step_base(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Collect bridge settings."""
        errors: dict[str, str] = {}
        defaults = self._defaults_for_current_entry()

        if user_input is not None:
            try:
                data = self._build_base_data(user_input)
            except vol.Invalid as err:
                errors[CONF_BRIDGE_URL] = str(err) or "invalid_url"
            else:
                if self._url_already_configured(data[CONF_BRIDGE_URL]):
                    errors["base"] = "already_configured"
                elif data[CONF_AUTH_MODE] == AUTH_MODE_BASIC:
                    self._pending_data = data
                    return await self._show_basic_auth_step()
                else:
                    data[CONF_USERNAME] = ""
                    data[CONF_PASSWORD] = ""
                    errors = await self._validate_bridge(data)
                    if not errors:
                        return self._finish(data)

        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                _base_schema(defaults), user_input
            ),
            errors=errors,
        )

    async def _async_step_basic_auth(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Collect and validate Basic Auth credentials."""
        errors: dict[str, str] = {}
        if self._pending_data is None:
            return await self._async_step_base(self._base_step_id(), None)

        defaults = self._defaults_for_current_entry()
        if user_input is not None:
            username = str(user_input.get(CONF_USERNAME, "")).strip()
            password = str(user_input.get(CONF_PASSWORD, ""))
            if not username:
                errors[CONF_USERNAME] = "required"
            if not password:
                errors[CONF_PASSWORD] = "required"

            if not errors:
                data = {
                    **self._pending_data,
                    CONF_USERNAME: username,
                    CONF_PASSWORD: password,
                }
                errors = await self._validate_bridge(data)
                if not errors:
                    return self._finish(data)

        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                _basic_auth_schema(defaults), user_input
            ),
            errors=errors,
        )

    def _build_base_data(self, user_input: dict[str, Any]) -> dict[str, Any]:
        """Validate and normalize the base bridge settings."""
        try:
            bridge_url = normalize_bridge_url(str(user_input[CONF_BRIDGE_URL]))
        except ValueError as err:
            raise vol.Invalid("invalid_url") from err

        timeout = int(user_input[CONF_TIMEOUT])
        auth_mode = user_input[CONF_AUTH_MODE]
        if auth_mode not in AUTH_MODES:
            raise vol.Invalid("invalid_auth_mode")

        return {
            CONF_AGENT_NAME: str(
                user_input.get(CONF_AGENT_NAME) or DEFAULT_AGENT_NAME
            ).strip()
            or DEFAULT_AGENT_NAME,
            CONF_AUTH_MODE: auth_mode,
            CONF_BRIDGE_URL: bridge_url,
            CONF_ENABLE_STREAMING: bool(user_input[CONF_ENABLE_STREAMING]),
            CONF_OUTPUT_FIELD: str(
                user_input.get(CONF_OUTPUT_FIELD) or DEFAULT_OUTPUT_FIELD
            ).strip()
            or DEFAULT_OUTPUT_FIELD,
            CONF_TIMEOUT: timeout,
            CONF_VERIFY_TLS: bool(user_input[CONF_VERIFY_TLS]),
        }

    async def _validate_bridge(self, data: dict[str, Any]) -> dict[str, str]:
        """Validate bridge health and map failures to flow errors."""
        try:
            await async_check_health(self.hass, data)
        except BridgeAuthError:
            return {"base": "invalid_auth"}
        except BridgeTimeoutError:
            return {"base": "timeout"}
        except BridgeTlsError:
            return {"base": "ssl_error"}
        except BridgeInvalidResponseError:
            return {"base": "invalid_response"}
        except (BridgeConnectError, BridgeStatusError):
            return {"base": "cannot_connect"}
        except BridgeError:
            return {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Unexpected exception while validating Codex bridge")
            return {"base": "unknown"}
        return {}

    def _finish(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Create or update a config entry."""
        if entry := self._current_entry():
            return self.async_update_reload_and_abort(entry, data_updates=data)
        return self.async_create_entry(title=data[CONF_AGENT_NAME], data=data)

    def _url_already_configured(self, bridge_url: str) -> bool:
        """Return whether another config entry already uses this bridge URL."""
        current_entry = self._current_entry()
        current_entry_id = current_entry.entry_id if current_entry else None
        return any(
            entry.entry_id != current_entry_id
            and entry.data.get(CONF_BRIDGE_URL) == bridge_url
            for entry in self.hass.config_entries.async_entries(DOMAIN)
        )

    def _current_entry(self) -> ConfigEntry | None:
        """Return the current entry for reconfigure or reauth flows."""
        if self.source == SOURCE_RECONFIGURE:
            return self._get_reconfigure_entry()
        if self.source == SOURCE_REAUTH:
            return self._get_reauth_entry()
        return None

    def _defaults_for_current_entry(self) -> dict[str, Any]:
        """Return default form values for the current flow."""
        defaults: dict[str, Any] = {
            CONF_AGENT_NAME: DEFAULT_AGENT_NAME,
            CONF_AUTH_MODE: AUTH_MODE_NONE,
            CONF_BRIDGE_URL: "",
            CONF_ENABLE_STREAMING: DEFAULT_ENABLE_STREAMING,
            CONF_OUTPUT_FIELD: DEFAULT_OUTPUT_FIELD,
            CONF_TIMEOUT: DEFAULT_TIMEOUT,
            CONF_USERNAME: "",
            CONF_VERIFY_TLS: DEFAULT_VERIFY_TLS,
        }
        if entry := self._current_entry():
            defaults.update(entry.data)
        return defaults

    def _base_step_id(self) -> str:
        """Return the base step id for the current flow source."""
        if self.source == SOURCE_RECONFIGURE:
            return "reconfigure"
        if self.source == SOURCE_REAUTH:
            return "reauth_confirm"
        return "user"

    async def _show_basic_auth_step(self) -> ConfigFlowResult:
        """Show the right Basic Auth step for the current flow source."""
        if self.source == SOURCE_RECONFIGURE:
            return await self.async_step_basic_auth_reconfigure()
        if self.source == SOURCE_REAUTH:
            return await self.async_step_basic_auth_reauth()
        return await self.async_step_basic_auth()


def _base_schema(defaults: dict[str, Any]) -> vol.Schema:
    """Return the base setup form schema."""
    return vol.Schema(
        {
            vol.Required(
                CONF_BRIDGE_URL,
                default=defaults.get(CONF_BRIDGE_URL, ""),
            ): str,
            vol.Required(
                CONF_OUTPUT_FIELD,
                default=defaults.get(CONF_OUTPUT_FIELD, DEFAULT_OUTPUT_FIELD),
            ): str,
            vol.Required(
                CONF_TIMEOUT,
                default=defaults.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
            ): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_TIMEOUT)),
            vol.Required(
                CONF_ENABLE_STREAMING,
                default=defaults.get(
                    CONF_ENABLE_STREAMING, DEFAULT_ENABLE_STREAMING
                ),
            ): bool,
            vol.Required(
                CONF_VERIFY_TLS,
                default=defaults.get(CONF_VERIFY_TLS, DEFAULT_VERIFY_TLS),
            ): bool,
            vol.Required(
                CONF_AGENT_NAME,
                default=defaults.get(CONF_AGENT_NAME, DEFAULT_AGENT_NAME),
            ): str,
            vol.Required(
                CONF_AUTH_MODE,
                default=defaults.get(CONF_AUTH_MODE, AUTH_MODE_NONE),
            ): vol.In(AUTH_MODES),
        }
    )


def _basic_auth_schema(defaults: dict[str, Any]) -> vol.Schema:
    """Return the Basic Auth credentials form schema."""
    return vol.Schema(
        {
            vol.Required(
                CONF_USERNAME,
                default=defaults.get(CONF_USERNAME, ""),
            ): str,
            vol.Required(CONF_PASSWORD): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
        }
    )


@callback
def configured_instances(hass: Any) -> set[str]:
    """Return configured bridge URLs for diagnostics and tests."""
    return {
        entry.data[CONF_BRIDGE_URL]
        for entry in hass.config_entries.async_entries(DOMAIN)
    }
