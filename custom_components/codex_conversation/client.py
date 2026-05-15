"""HTTP client helpers for the Codex bridge."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlunparse

import aiohttp
from yarl import URL

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    AUTH_MODE_BASIC,
    CONF_AUTH_MODE,
    CONF_BRIDGE_URL,
    CONF_OUTPUT_FIELD,
    CONF_PASSWORD,
    CONF_TIMEOUT,
    CONF_USERNAME,
    CONF_VERIFY_TLS,
    DEFAULT_OUTPUT_FIELD,
    DEFAULT_TIMEOUT,
    DEFAULT_VERIFY_TLS,
    HEALTHZ_PATH,
)


class BridgeError(Exception):
    """Base exception for Codex bridge failures."""


class BridgeAuthError(BridgeError):
    """Raised when the bridge rejects authentication."""


class BridgeConnectError(BridgeError):
    """Raised when the bridge cannot be reached."""


class BridgeInvalidResponseError(BridgeError):
    """Raised when the bridge response cannot be used."""


class BridgeStatusError(BridgeError):
    """Raised when the bridge returns a non-success status."""


class BridgeStreamError(BridgeError):
    """Raised when the bridge reports an error while streaming."""


class BridgeTlsError(BridgeError):
    """Raised when TLS validation fails."""


class BridgeTimeoutError(BridgeError):
    """Raised when the bridge request times out."""


@dataclass(frozen=True)
class BridgeJsonFallback(Exception):
    """Raised internally when a streaming request returned plain JSON."""

    text: str


def normalize_bridge_url(value: str) -> str:
    """Normalize and validate a configured bridge conversation URL."""
    raw_value = value.strip()
    if not raw_value:
        raise ValueError("Bridge URL is required")

    try:
        url = URL(raw_value)
    except ValueError as err:
        raise ValueError("Bridge URL is invalid") from err

    if url.scheme not in {"http", "https"} or not url.host:
        raise ValueError("Bridge URL must use http or https")
    if url.user or url.password:
        raise ValueError("Bridge URL must not include credentials")
    if url.query_string or url.fragment:
        raise ValueError("Bridge URL must not include query strings or fragments")

    path = url.path or "/"
    if path != "/":
        path = path.rstrip("/")

    host = url.raw_host.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = host if url.port is None else f"{host}:{url.port}"
    return urlunparse((url.scheme.lower(), netloc, path, "", "", ""))


def healthz_url(bridge_url: str) -> str:
    """Return the health check URL for a bridge conversation URL."""
    url = URL(bridge_url)
    host = url.raw_host.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = host if url.port is None else f"{host}:{url.port}"
    return urlunparse((url.scheme.lower(), netloc, HEALTHZ_PATH, "", "", ""))


def _timeout(data: dict[str, Any]) -> aiohttp.ClientTimeout:
    return aiohttp.ClientTimeout(total=int(data.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)))


def _auth(data: dict[str, Any]) -> aiohttp.BasicAuth | None:
    if data.get(CONF_AUTH_MODE) != AUTH_MODE_BASIC:
        return None
    return aiohttp.BasicAuth(
        data.get(CONF_USERNAME, ""),
        data.get(CONF_PASSWORD, ""),
    )


def _session(hass: HomeAssistant, data: dict[str, Any]) -> aiohttp.ClientSession:
    verify_tls = bool(data.get(CONF_VERIFY_TLS, DEFAULT_VERIFY_TLS))
    return async_get_clientsession(hass, verify_ssl=verify_tls)


async def async_check_health(hass: HomeAssistant, data: dict[str, Any]) -> None:
    """Validate that the bridge health endpoint is reachable and healthy."""
    session = _session(hass, data)
    try:
        async with session.get(
            healthz_url(data[CONF_BRIDGE_URL]),
            auth=_auth(data),
            timeout=_timeout(data),
        ) as response:
            if response.status in (401, 403):
                raise BridgeAuthError("Bridge authentication failed")
            if response.status >= 400:
                raise BridgeStatusError(f"Bridge returned HTTP {response.status}")
            try:
                payload = await response.json(content_type=None)
            except (aiohttp.ContentTypeError, json.JSONDecodeError) as err:
                raise BridgeInvalidResponseError("Health response is not JSON") from err
    except asyncio.TimeoutError as err:
        raise BridgeTimeoutError("Bridge health check timed out") from err
    except aiohttp.ClientSSLError as err:
        raise BridgeTlsError("TLS validation failed") from err
    except aiohttp.ClientConnectorError as err:
        raise BridgeConnectError("Unable to connect to bridge") from err
    except aiohttp.ClientError as err:
        raise BridgeConnectError("Bridge request failed") from err

    if not isinstance(payload, dict) or payload.get("ok") is not True:
        raise BridgeInvalidResponseError("Health response did not include ok: true")


async def async_post_conversation(
    hass: HomeAssistant,
    data: dict[str, Any],
    payload: dict[str, Any],
) -> str:
    """Send a non-streaming conversation request and return response text."""
    session = _session(hass, data)
    try:
        async with session.post(
            data[CONF_BRIDGE_URL],
            json=payload,
            auth=_auth(data),
            timeout=_timeout(data),
        ) as response:
            if response.status in (401, 403):
                raise BridgeAuthError("Bridge authentication failed")
            if response.status >= 400:
                raise BridgeStatusError(f"Bridge returned HTTP {response.status}")
            try:
                response_payload = await response.json(content_type=None)
            except (aiohttp.ContentTypeError, json.JSONDecodeError) as err:
                raise BridgeInvalidResponseError(
                    "Conversation response is not JSON"
                ) from err
    except asyncio.TimeoutError as err:
        raise BridgeTimeoutError("Bridge conversation request timed out") from err
    except aiohttp.ClientSSLError as err:
        raise BridgeTlsError("TLS validation failed") from err
    except aiohttp.ClientConnectorError as err:
        raise BridgeConnectError("Unable to connect to bridge") from err
    except aiohttp.ClientError as err:
        raise BridgeConnectError("Bridge request failed") from err

    return _extract_output_text(response_payload, data)


async def async_stream_conversation(
    hass: HomeAssistant,
    data: dict[str, Any],
    payload: dict[str, Any],
) -> AsyncGenerator[dict[str, str | None], None]:
    """Stream a conversation response as Home Assistant assistant deltas."""
    session = _session(hass, data)
    try:
        async with session.post(
            data[CONF_BRIDGE_URL],
            json=payload,
            auth=_auth(data),
            timeout=_timeout(data),
        ) as response:
            if response.status in (401, 403):
                raise BridgeAuthError("Bridge authentication failed")
            if response.status >= 400:
                raise BridgeStatusError(f"Bridge returned HTTP {response.status}")

            buffered: list[bytes] = []
            saw_stream_item = False
            async for raw_line in response.content:
                buffered.append(raw_line)
                line = raw_line.strip()
                if not line:
                    continue

                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    if saw_stream_item:
                        raise BridgeInvalidResponseError(
                            "Streaming response contains invalid JSONL"
                        ) from None
                    continue

                if not isinstance(item, dict):
                    raise BridgeInvalidResponseError(
                        "Streaming response item is not an object"
                    )

                item_type = item.get("type")
                if item_type == "item":
                    saw_stream_item = True
                    content = item.get("content")
                    if not isinstance(content, str):
                        raise BridgeInvalidResponseError(
                            "Streaming response content is not text"
                        )
                    if content:
                        yield {"content": content}
                    continue

                if item_type == "error":
                    message = item.get("message")
                    if not isinstance(message, str):
                        message = "Bridge returned a streaming error"
                    raise BridgeStreamError(message)

                if not saw_stream_item:
                    raise BridgeJsonFallback(_extract_output_text(item, data))

                raise BridgeInvalidResponseError(
                    "Streaming response item has an unsupported type"
                )

            if not saw_stream_item:
                try:
                    fallback_payload = json.loads(b"".join(buffered))
                except json.JSONDecodeError as err:
                    raise BridgeInvalidResponseError(
                        "Streaming response was not JSONL or JSON"
                    ) from err
                raise BridgeJsonFallback(_extract_output_text(fallback_payload, data))
    except asyncio.TimeoutError as err:
        raise BridgeTimeoutError("Bridge conversation request timed out") from err
    except aiohttp.ClientSSLError as err:
        raise BridgeTlsError("TLS validation failed") from err
    except aiohttp.ClientConnectorError as err:
        raise BridgeConnectError("Unable to connect to bridge") from err
    except aiohttp.ClientError as err:
        raise BridgeConnectError("Bridge request failed") from err


def _extract_output_text(response_payload: Any, data: dict[str, Any]) -> str:
    """Extract the configured output field from a bridge JSON response."""
    if not isinstance(response_payload, dict):
        raise BridgeInvalidResponseError("Conversation response is not an object")

    output_field = data.get(CONF_OUTPUT_FIELD, DEFAULT_OUTPUT_FIELD)
    output = response_payload.get(output_field)
    if not isinstance(output, str) or not output:
        raise BridgeInvalidResponseError(
            f"Conversation response is missing text field {output_field!r}"
        )
    return output
