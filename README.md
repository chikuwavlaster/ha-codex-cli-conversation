# Codex Conversation for Home Assistant

Codex Conversation is a Home Assistant custom integration that lets Assist use
an external Codex bridge as a conversation agent.

It does not install or run Codex CLI, Node.js, or the Codex SDK inside Home
Assistant. The integration only sends HTTP requests from Home Assistant to a
bridge service that you run on another trusted machine.

```text
Home Assistant Assist
  -> custom integration: codex_conversation
  -> external Codex bridge HTTP API
  -> Codex SDK / Codex CLI on another machine
```

## Features

- Adds a selectable Assist conversation agent.
- Configures entirely from the Home Assistant UI.
- Supports multiple config entries, one per bridge URL.
- Supports optional Basic Auth.
- Supports JSONL streaming responses and plain JSON responses.
- Falls back to plain JSON when streaming is enabled but the bridge returns a
  non-streaming response.

Streaming support depends on what the bridge and Codex runtime emit. Some Codex
SDK responses arrive as one completed item instead of token-by-token deltas.

## Bridge Contract

The bridge must expose:

```text
GET  /healthz
POST /conversation
```

Example bridge URL:

```text
http://192.0.2.10:18189/conversation
```

`GET /healthz` must return JSON with:

```json
{
  "ok": true
}
```

For non-streaming responses, `POST /conversation` should return:

```json
{
  "output": "Assistant response text"
}
```

The output field is configurable and defaults to `output`.

For streaming responses, return newline-delimited JSON:

```jsonl
{"type":"item","content":"First chunk"}
{"type":"item","content":"Second chunk"}
```

To report a bridge-side error during streaming:

```jsonl
{"type":"error","message":"Short diagnostic message"}
```

## Installation

### HACS Custom Repository

1. Open HACS in Home Assistant.
2. Add this repository as a custom repository.
3. Select category `Integration`.
4. Install `Codex Conversation`.
5. Restart Home Assistant.

### Manual Copy

1. Copy `custom_components/codex_conversation` into your Home Assistant
   configuration directory under `custom_components/`.
2. Restart Home Assistant.

## Setup

1. Go to **Settings > Devices & services**.
2. Select **Add integration**.
3. Search for **Codex Conversation**.
4. Enter the bridge URL, output field, timeout, streaming setting, TLS setting,
   agent name, and authentication mode.
5. If Basic Auth is selected, enter the username and password.
6. Select the new agent in your Assist or Voice Assistant pipeline settings.

During setup, the integration calls `GET /healthz`. The bridge must be
reachable and return `ok: true`.

## Security

Run the Codex bridge only on a trusted network, or protect it with Basic Auth
or a reverse proxy. Do not expose the bridge directly to the internet without
authentication and transport security.

Do not put credentials in the bridge URL. Use the Basic Auth fields in the
integration setup flow instead.

## Troubleshooting

### Bridge unreachable

Check that the bridge machine is running, Home Assistant can reach its host and
port, and the configured URL points to `/conversation`.

### Auth failed

Reconfigure the integration and re-enter the Basic Auth username and password.
The integration never logs the password or authorization header.

### Timeout

Increase the request timeout or check the machine running Codex. Long Codex CLI
turns may need a higher timeout.

### Invalid response

Confirm that `/healthz` returns JSON with `ok: true`, and that
`/conversation` returns either the configured output field or JSONL stream
items with `type: "item"` and text `content`.
