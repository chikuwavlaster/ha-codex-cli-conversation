"""The Codex Conversation integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

from .client import (
    BridgeAuthError,
    BridgeError,
    BridgeTimeoutError,
    async_check_health,
)

PLATFORMS: list[Platform] = [Platform.CONVERSATION]

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Codex Conversation from a config entry."""
    try:
        await async_check_health(hass, dict(entry.data))
    except BridgeAuthError as err:
        raise ConfigEntryAuthFailed("Codex bridge authentication failed") from err
    except BridgeTimeoutError as err:
        raise ConfigEntryNotReady("Codex bridge health check timed out") from err
    except BridgeError as err:
        _LOGGER.debug("Codex bridge health check failed: %s", err)
        raise ConfigEntryNotReady("Codex bridge is not ready") from err

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a Codex Conversation config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
