"""Protocol constants of `tuxpilot.bridge.v1`: transport, limits, error codes, the params allowlist.

Everything the contract (docs/tuxpilot/bridge/CONTRACT.md) and the JSON Schema (schema.py) state about limits and
errors comes from here, so code, schema and docs can't drift apart (tests/test_schema.py checks the docs too).
"""
from __future__ import annotations

from dataclasses import dataclass

PROTOCOL = "tuxpilot.bridge.v1"     # also the WebSocket subprotocol name
PROTOCOL_VERSION = 1                # the `v` field of every frame
SUPPORTED_VERSIONS = (1,)
SERVER_NAME = "tuxbridged"
SERVER_VERSION = "1.0.0"

PORT = 8473
PATH = "/v1"

FEATURES = ("state", "params.read")  # v2 adds "params.write"

# limits (CONTRACT.md "Limits")
MAX_CLIENTS = 2                 # authenticated sessions
MAX_PENDING = 4                 # connections that haven't authenticated yet
MAX_HZ = 20                     # global clamp; each topic has its own max_hz <= MAX_HZ
IDLE_HZ = 5                     # hub loop rate while no client is connected (context tracking only)
MIN_HZ = 0.1                    # a requested rate > 0 is clamped up to this
MAX_MESSAGE_BYTES = 64 * 1024   # client -> server, after reassembly of fragments
MAX_HTTP_HEADER_BYTES = 8 * 1024
REQ_RATE = 10.0                 # client frames per second (token bucket, burst REQ_BURST)
REQ_BURST = 10
RATE_STRIKES = 3                # rate-limit errors within RATE_STRIKE_WINDOW_S -> close
RATE_STRIKE_WINDOW_S = 10.0
HANDSHAKE_TIMEOUT_S = 3.0       # TCP/TLS accept -> WebSocket upgrade done
AUTH_TIMEOUT_S = 3.0            # upgrade -> valid `hello` (or `pair`, then `hello`)
IDLE_TIMEOUT_S = 15.0           # no frame at all from the client -> close
CLIENT_PING_INTERVAL_S = 5.0    # what the client SHOULD do
SERVER_PING_INTERVAL_S = 5.0    # WebSocket-level ping from the server
SLOW_CLIENT_BUFFER_BYTES = 256 * 1024
SLOW_CLIENT_TIMEOUT_S = 5.0     # write buffer above SLOW_CLIENT_BUFFER_BYTES for this long -> close
AUTH_BACKOFF_BASE_S = 1.0       # per source IP: 1, 2, 4, ... s after each failed hello/pair
AUTH_BACKOFF_MAX_S = 60.0
AUTH_BACKOFF_RESET_S = 600.0    # failure count forgotten after this long without failures
PAIRING_TTL_S = 120.0
PAIRING_MAX_CODE_FAILURES = 5   # wrong 6-digit codes before the pending pairing is invalidated
MAX_TOKENS = 8                  # paired devices; the oldest is evicted
LABEL_MAX_LEN = 64
RECENT_EVENTS = 10              # context.recent_events length

LIMITS = {"max_hz": MAX_HZ, "max_clients": MAX_CLIENTS, "max_message_bytes": MAX_MESSAGE_BYTES,
          "req_per_s": REQ_RATE, "idle_timeout_s": IDLE_TIMEOUT_S, "ping_interval_s": CLIENT_PING_INTERVAL_S}


@dataclass(frozen=True)
class ErrorCode:
  code: str
  close: int | None   # WebSocket close code if the server closes the connection after this error, else None
  desc: str


ERRORS: dict[str, ErrorCode] = {e.code: e for e in (
  ErrorCode("bad_request", None, ("Malformed frame: not a JSON object, missing/invalid field, or wrong type. " +
            "Before authentication the connection is closed (4400).")),
  ErrorCode("unsupported_version", 4426, "`v` is not a protocol version this server speaks; `supported` lists them."),
  ErrorCode("unknown_type", None, "Unknown `t`. Before authentication the connection is closed (4400)."),
  ErrorCode("auth_required", 4401, "The first frame was not `hello` or `pair`."),
  ErrorCode("auth_failed", 4401, "Unknown or revoked token."),
  ErrorCode("auth_timeout", 4408, "No valid `hello` within 3 s of the upgrade."),
  ErrorCode("auth_backoff", 4429, "Too many failed `hello`/`pair` attempts from this address; `retry_after_ms` says when to retry."),
  ErrorCode("pairing_invalid", 4401, "Pairing secret/code wrong, expired, already used, or no pairing is pending."),
  ErrorCode("too_many_clients", 4409, "Already 2 authenticated clients (a reconnect with the same token replaces the old session instead)."),
  ErrorCode("replaced", 4409, "This session was replaced by a newer connection with the same token."),
  ErrorCode("unknown_topic", None, "A `sub`/`unsub` named a topic that doesn't exist; the valid ones were applied."),
  ErrorCode("rate_limited", None, "More than 10 frames/s. After 3 of these within 10 s the connection is closed (4429)."),
  ErrorCode("not_allowed", None, "Param key is not on the allowlist."),
  ErrorCode("not_supported", None, "Operation not supported by this server version (v1: every `params.set`)."),
  ErrorCode("timeout", 4408, "No frame from the client for 15 s."),
  ErrorCode("internal_error", None, "Server bug; the request had no effect."),
)}

# close codes without a matching `error` frame (sent only as WebSocket close)
CLOSE_CODES = {
  1000: "normal closure",
  1001: "server shutting down (or bound address went away)",
  1002: "WebSocket protocol error (unmasked frame, bad opcode, bad fragmentation, RSV bits, ...)",
  1003: "binary frame (only text frames are accepted)",
  1007: "text frame is not valid UTF-8",
  1009: "message larger than 64 KiB",
  1011: "internal server error",
  4400: "bad_request / unknown_type before authentication",
  4401: "auth_required / auth_failed / pairing_invalid",
  4408: "auth_timeout / timeout (liveness)",
  4409: "too_many_clients / replaced",
  4426: "unsupported_version",
  4429: "auth_backoff / repeated rate_limited / slow client",
}

@dataclass(frozen=True)
class AllowedParam:
  key: str
  type: str        # "bool" | "int"
  when: str        # "live" | "offroad": when a v2 write would be allowed
  label: str
  minimum: int | None = None
  maximum: int | None = None


# Readable over the bridge (CAR-BRIDGE.md section 6). v1: read-only, every entry reports writable=false.
PARAMS_ALLOWLIST: dict[str, AllowedParam] = {p.key: p for p in (
  AllowedParam("LongitudinalPersonality", "int", "live", "Driving personality (0 aggressive, 1 standard, 2 relaxed)", 0, 2),
  AllowedParam("IsMetric", "bool", "live", "Use metric units"),
  AllowedParam("ShowDebugInfo", "bool", "live", "Show debug info"),
  AllowedParam("IsLdwEnabled", "bool", "offroad", "Lane departure warnings"),
  AllowedParam("AlwaysOnDM", "bool", "offroad", "Always-on driver monitoring"),
  AllowedParam("OpenpilotEnabledToggle", "bool", "offroad", "Enable openpilot"),
  AllowedParam("RecordFront", "bool", "offroad", "Record driver camera"),
  AllowedParam("QuietMode", "bool", "live", "Quiet mode (mute engage/disengage sounds)"),
)}
