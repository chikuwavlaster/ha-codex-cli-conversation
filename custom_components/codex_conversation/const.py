"""Constants for the Codex Conversation integration."""

from __future__ import annotations

DOMAIN = "codex_conversation"

CONF_AGENT_NAME = "agent_name"
CONF_AUTH_MODE = "auth_mode"
CONF_BRIDGE_URL = "bridge_url"
CONF_ENABLE_STREAMING = "enable_streaming"
CONF_OUTPUT_FIELD = "output_field"
CONF_PASSWORD = "password"
CONF_TIMEOUT = "timeout"
CONF_USERNAME = "username"
CONF_VERIFY_TLS = "verify_tls"

AUTH_MODE_BASIC = "basic"
AUTH_MODE_NONE = "none"
AUTH_MODES = [AUTH_MODE_NONE, AUTH_MODE_BASIC]

DEFAULT_AGENT_NAME = "Codex"
DEFAULT_ENABLE_STREAMING = True
DEFAULT_OUTPUT_FIELD = "output"
DEFAULT_TIMEOUT = 240
DEFAULT_VERIFY_TLS = True
MAX_TIMEOUT = 600

HEALTHZ_PATH = "/healthz"
MAX_HISTORY_MESSAGES = 20

USER_SAFE_AUTH_ERROR = "Codex bridge authentication failed."
USER_SAFE_BRIDGE_ERROR = "Codex bridge is unavailable."
USER_SAFE_INVALID_RESPONSE = "Codex bridge returned an invalid response."
USER_SAFE_TIMEOUT = "Codex bridge timed out."
