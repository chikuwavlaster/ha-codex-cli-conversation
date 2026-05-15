"""Conversation platform for Codex Conversation."""

from __future__ import annotations

import logging
from typing import Any, Literal

from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, intent
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .client import (
    BridgeAuthError,
    BridgeConnectError,
    BridgeInvalidResponseError,
    BridgeJsonFallback,
    BridgeStatusError,
    BridgeStreamError,
    BridgeTlsError,
    BridgeTimeoutError,
    async_post_conversation,
    async_stream_conversation,
)
from .const import (
    CONF_AGENT_NAME,
    CONF_ENABLE_STREAMING,
    CONF_OUTPUT_FIELD,
    DEFAULT_AGENT_NAME,
    DEFAULT_ENABLE_STREAMING,
    DOMAIN,
    MAX_HISTORY_MESSAGES,
    USER_SAFE_AUTH_ERROR,
    USER_SAFE_BRIDGE_ERROR,
    USER_SAFE_INVALID_RESPONSE,
    USER_SAFE_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Codex conversation entities."""
    async_add_entities([CodexConversationEntity(config_entry)])


class CodexConversationEntity(
    conversation.ConversationEntity,
    conversation.AbstractConversationAgent,
):
    """Codex-backed Home Assistant conversation agent."""

    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry) -> None:
        """Initialize the conversation agent."""
        self.entry = entry
        self._attr_unique_id = entry.entry_id
        self._attr_name = entry.data.get(CONF_AGENT_NAME, DEFAULT_AGENT_NAME)
        self._attr_supports_streaming = bool(
            entry.data.get(CONF_ENABLE_STREAMING, DEFAULT_ENABLE_STREAMING)
        )

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        """Return supported languages."""
        return MATCH_ALL

    async def async_added_to_hass(self) -> None:
        """Register this entity as a conversation agent."""
        await super().async_added_to_hass()
        conversation.async_set_agent(self.hass, self.entry, self)

    async def async_will_remove_from_hass(self) -> None:
        """Unregister this entity as a conversation agent."""
        conversation.async_unset_agent(self.hass, self.entry)
        await super().async_will_remove_from_hass()

    async def _async_handle_message(
        self,
        user_input: conversation.ConversationInput,
        chat_log: conversation.ChatLog,
    ) -> conversation.ConversationResult:
        """Send user input to the Codex bridge."""
        payload = await self._build_payload(user_input, chat_log)
        data = dict(self.entry.data)

        try:
            if data.get(CONF_ENABLE_STREAMING, DEFAULT_ENABLE_STREAMING):
                await self._handle_streaming_response(user_input, chat_log, payload)
            else:
                await self._handle_non_streaming_response(
                    user_input, chat_log, payload
                )
        except BridgeAuthError:
            _LOGGER.warning("Codex bridge rejected authentication")
            return _error_result(user_input, USER_SAFE_AUTH_ERROR)
        except BridgeTimeoutError:
            _LOGGER.warning("Codex bridge request timed out")
            return _error_result(user_input, USER_SAFE_TIMEOUT)
        except BridgeInvalidResponseError as err:
            _LOGGER.warning("Codex bridge returned an invalid response: %s", err)
            return _error_result(user_input, USER_SAFE_INVALID_RESPONSE)
        except BridgeStreamError as err:
            _LOGGER.warning("Codex bridge stream returned an error: %s", err)
            return _error_result(user_input, USER_SAFE_BRIDGE_ERROR)
        except (BridgeConnectError, BridgeStatusError, BridgeTlsError) as err:
            _LOGGER.warning("Codex bridge request failed: %s", err)
            return _error_result(user_input, USER_SAFE_BRIDGE_ERROR)

        return conversation.async_get_result_from_chat_log(user_input, chat_log)

    async def _handle_non_streaming_response(
        self,
        user_input: conversation.ConversationInput,
        chat_log: conversation.ChatLog,
        payload: dict[str, Any],
    ) -> None:
        """Handle a plain JSON bridge response."""
        payload["stream"] = False
        output = await async_post_conversation(self.hass, dict(self.entry.data), payload)
        chat_log.async_add_assistant_content_without_tools(
            conversation.AssistantContent(
                agent_id=user_input.agent_id,
                content=output,
            )
        )

    async def _handle_streaming_response(
        self,
        user_input: conversation.ConversationInput,
        chat_log: conversation.ChatLog,
        payload: dict[str, Any],
    ) -> None:
        """Handle a JSONL bridge response."""
        payload["stream"] = True
        try:
            stream = async_stream_conversation(self.hass, dict(self.entry.data), payload)
            async for _content in chat_log.async_add_delta_content_stream(
                user_input.agent_id,
                stream,
            ):
                pass
        except BridgeJsonFallback as fallback:
            _LOGGER.debug(
                "Codex bridge returned JSON while streaming was enabled; using %s",
                self.entry.data.get(CONF_OUTPUT_FIELD),
            )
            chat_log.async_add_assistant_content_without_tools(
                conversation.AssistantContent(
                    agent_id=user_input.agent_id,
                    content=fallback.text,
                )
            )

    async def _build_payload(
        self,
        user_input: conversation.ConversationInput,
        chat_log: conversation.ChatLog,
    ) -> dict[str, Any]:
        """Build the bridge request payload."""
        user_name = await self._async_user_name(user_input)
        return {
            "conversation_id": user_input.conversation_id or chat_log.conversation_id,
            "query": user_input.text,
            "messages": _messages_from_chat_log(chat_log),
            "stream": bool(
                self.entry.data.get(CONF_ENABLE_STREAMING, DEFAULT_ENABLE_STREAMING)
            ),
            "language": user_input.language,
            "agent_id": user_input.agent_id,
            "device_id": user_input.device_id,
            "device_info": self._device_info(user_input.device_id),
            "user_id": user_input.context.user_id,
            "user_name": user_name,
            "exposed_entities": [],
        }

    async def _async_user_name(
        self,
        user_input: conversation.ConversationInput,
    ) -> str | None:
        """Return the Home Assistant user name for the request, if available."""
        user_id = user_input.context.user_id
        if user_id is None:
            return None
        user = await self.hass.auth.async_get_user(user_id)
        return user.name if user else None

    def _device_info(self, device_id: str | None) -> dict[str, Any]:
        """Return basic device metadata for the request, if available."""
        if device_id is None:
            return {}
        device = dr.async_get(self.hass).async_get(device_id)
        if device is None:
            return {}

        return {
            key: value
            for key, value in {
                "id": device.id,
                "name": device.name_by_user or device.name,
                "manufacturer": device.manufacturer,
                "model": device.model,
            }.items()
            if value is not None
        }


def _messages_from_chat_log(
    chat_log: conversation.ChatLog,
) -> list[dict[str, str]]:
    """Return recent user/assistant messages from the HA chat log."""
    messages: list[dict[str, str]] = []
    for content in chat_log.content:
        role = getattr(content, "role", None)
        if role not in {"user", "assistant"}:
            continue
        text = getattr(content, "content", None)
        if not isinstance(text, str) or not text:
            continue
        messages.append({"role": role, "content": text})
    return messages[-MAX_HISTORY_MESSAGES:]


def _error_result(
    user_input: conversation.ConversationInput,
    message: str,
) -> conversation.ConversationResult:
    """Return a short user-safe Assist error."""
    response = intent.IntentResponse(language=user_input.language)
    response.async_set_error(intent.IntentResponseErrorCode.UNKNOWN, message)
    return conversation.ConversationResult(
        response=response,
        conversation_id=user_input.conversation_id,
    )
