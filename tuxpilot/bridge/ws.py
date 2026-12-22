"""Minimal RFC 6455 WebSocket server side on asyncio streams (stdlib only: the device venv is fixed).

Supported: the HTTP/1.1 upgrade, text frames (fragmented or not), ping/pong, the close handshake. Not supported (by
design): binary messages (close 1003), extensions (permessage-deflate is never negotiated), HTTP/2.
Client frames MUST be masked; server frames are never masked. `encode_frame(mask=...)` is also used by the tests'
raw client.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import struct
import time

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA
DATA_OPS = (OP_CONT, OP_TEXT, OP_BINARY)
CONTROL_OPS = (OP_CLOSE, OP_PING, OP_PONG)

CLOSE_TIMEOUT_S = 1.0


class HandshakeError(Exception):
  def __init__(self, status: int, reason: str, headers: dict[str, str] | None = None):
    super().__init__(f"{status} {reason}")
    self.status, self.reason, self.headers = status, reason, headers or {}


class ProtocolError(Exception):
  """Peer violated RFC 6455 (or our limits). `code` is the close code to send."""

  def __init__(self, code: int, reason: str):
    super().__init__(f"{code} {reason}")
    self.code, self.reason = code, reason


class ConnectionClosed(Exception):
  def __init__(self, code: int | None, reason: str = ""):
    super().__init__(f"{code} {reason}")
    self.code, self.reason = code, reason


def accept_key(key: str) -> str:
  return base64.b64encode(hashlib.sha1(key.encode() + GUID).digest()).decode()


# ---------------------------------------------------------------- handshake

def _status_line(status: int) -> str:
  return {101: "Switching Protocols", 400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed",
          426: "Upgrade Required", 431: "Request Header Fields Too Large", 503: "Service Unavailable"}.get(status, "Error")


def parse_upgrade_request(raw: bytes, path: str, protocol: str) -> tuple[str, str | None]:
  """Validate a client upgrade request. Returns (Sec-WebSocket-Accept, subprotocol to echo or None)."""
  try:
    text = raw.decode("latin-1")
  except UnicodeDecodeError as e:  # pragma: no cover (latin-1 decodes everything)
    raise HandshakeError(400, "bad encoding") from e
  lines = text.split("\r\n")
  parts = lines[0].split(" ")
  if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
    raise HandshakeError(400, "bad request line")
  method, target, version = parts
  if version != "HTTP/1.1":
    raise HandshakeError(400, "HTTP/1.1 required")
  if method != "GET":
    raise HandshakeError(405, "GET required")
  if target.split("?", 1)[0] != path:
    raise HandshakeError(404, f"unknown path, use {path}")
  headers: dict[str, str] = {}
  for line in lines[1:]:
    if not line:
      continue
    if ":" not in line:
      raise HandshakeError(400, "bad header line")
    k, v = line.split(":", 1)
    k = k.strip().lower()
    headers[k] = f"{headers[k]}, {v.strip()}" if k in headers else v.strip()
  tokens = lambda h: {t.strip().lower() for t in headers.get(h, "").split(",")}  # noqa: E731
  if "websocket" not in tokens("upgrade") or "upgrade" not in tokens("connection"):
    raise HandshakeError(426, "WebSocket upgrade required", {"Upgrade": "websocket", "Connection": "Upgrade"})
  if headers.get("sec-websocket-version") != "13":
    raise HandshakeError(426, "WebSocket version 13 required", {"Sec-WebSocket-Version": "13"})
  key = headers.get("sec-websocket-key", "")
  try:
    if len(base64.b64decode(key, validate=True)) != 16:
      raise ValueError
  except ValueError as e:
    raise HandshakeError(400, "bad Sec-WebSocket-Key") from e
  offered = [p.strip() for p in headers.get("sec-websocket-protocol", "").split(",") if p.strip()]
  return accept_key(key), (protocol if protocol in offered else None)


def handshake_response(accept: str, subprotocol: str | None) -> bytes:
  lines = ["HTTP/1.1 101 Switching Protocols", "Upgrade: websocket", "Connection: Upgrade",
           f"Sec-WebSocket-Accept: {accept}"]
  if subprotocol:
    lines.append(f"Sec-WebSocket-Protocol: {subprotocol}")
  return ("\r\n".join(lines) + "\r\n\r\n").encode()


def error_response(status: int, reason: str, headers: dict[str, str] | None = None) -> bytes:
  body = (reason + "\n").encode()
  lines = [f"HTTP/1.1 {status} {_status_line(status)}", "Content-Type: text/plain", f"Content-Length: {len(body)}",
           "Connection: close"] + [f"{k}: {v}" for k, v in (headers or {}).items()]
  return ("\r\n".join(lines) + "\r\n\r\n").encode() + body


async def server_handshake(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, path: str, protocol: str,
                           max_header: int) -> str | None:
  """Read and answer the upgrade request. Returns the negotiated subprotocol. Raises HandshakeError (already
  answered with an HTTP error) or ConnectionClosed."""
  try:
    raw = await reader.readuntil(b"\r\n\r\n")
  except asyncio.LimitOverrunError as e:
    writer.write(error_response(431, "request headers too large"))
    raise HandshakeError(431, "headers too large") from e
  except (asyncio.IncompleteReadError, ConnectionError) as e:
    raise ConnectionClosed(None, "closed during handshake") from e
  if len(raw) > max_header:
    writer.write(error_response(431, "request headers too large"))
    raise HandshakeError(431, "headers too large")
  try:
    accept, sub = parse_upgrade_request(raw[:-4], path, protocol)
  except HandshakeError as e:
    writer.write(error_response(e.status, e.reason, e.headers))
    raise
  writer.write(handshake_response(accept, sub))
  await writer.drain()
  return sub


# ---------------------------------------------------------------- frames

def encode_frame(opcode: int, payload: bytes, fin: bool = True, mask: bytes | None = None, rsv: int = 0) -> bytes:
  b0 = (0x80 if fin else 0) | (rsv << 4) | opcode
  n = len(payload)
  mbit = 0x80 if mask is not None else 0
  if n < 126:
    head = struct.pack("!BB", b0, mbit | n)
  elif n < 1 << 16:
    head = struct.pack("!BBH", b0, mbit | 126, n)
  else:
    head = struct.pack("!BBQ", b0, mbit | 127, n)
  if mask is None:
    return head + payload
  return head + mask + _xor(payload, mask)


def _xor(data: bytes, mask: bytes) -> bytes:
  if not data:
    return data
  n = len(data)
  key = int.from_bytes((mask * (n // 4 + 1))[:n], "big")
  return (int.from_bytes(data, "big") ^ key).to_bytes(n, "big")


def close_payload(code: int, reason: str = "") -> bytes:
  return struct.pack("!H", code) + reason.encode()[:123]


def _valid_close_code(code: int) -> bool:
  return code in (1000, 1001, 1002, 1003, 1007, 1008, 1009, 1010, 1011, 1012, 1013, 1014) or 3000 <= code <= 4999


async def read_frame(reader: asyncio.StreamReader, max_payload: int, require_mask: bool = True) -> tuple[bool, int, bytes]:
  """One frame -> (fin, opcode, unmasked payload). Raises ProtocolError on any violation."""
  b0, b1 = await reader.readexactly(2)
  fin, rsv, opcode = bool(b0 & 0x80), (b0 >> 4) & 0x7, b0 & 0x0F
  masked, n = bool(b1 & 0x80), b1 & 0x7F
  if rsv:
    raise ProtocolError(1002, "RSV bits set without an extension")
  if opcode not in DATA_OPS + CONTROL_OPS:
    raise ProtocolError(1002, f"reserved opcode {opcode:#x}")
  if require_mask and not masked:
    raise ProtocolError(1002, "client frames must be masked")
  if opcode in CONTROL_OPS and (not fin or n > 125):
    raise ProtocolError(1002, "control frames must be unfragmented and <= 125 bytes")
  if n == 126:
    n = struct.unpack("!H", await reader.readexactly(2))[0]
  elif n == 127:
    n = struct.unpack("!Q", await reader.readexactly(8))[0]
    if n >> 63:
      raise ProtocolError(1002, "64-bit length with the high bit set")
  if n > max_payload:
    raise ProtocolError(1009, "message too big")
  mask = await reader.readexactly(4) if masked else b""
  payload = await reader.readexactly(n) if n else b""
  return fin, opcode, (_xor(payload, mask) if masked else payload)


class WebSocket:
  """Server side of one connection after the upgrade."""

  def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, max_message: int,
               subprotocol: str | None = None):
    self.reader, self.writer = reader, writer
    self.max_message = max_message
    self.subprotocol = subprotocol
    self.closed = False          # we sent a close frame (or the transport is gone)
    self.close_code: int | None = None
    self.pongs = 0
    self.last_frame = time.monotonic()  # any frame from the peer, incl. ping/pong (liveness)
    self._reading = False               # a coroutine is inside recv(): only it may read the stream
    self._peer_closed = asyncio.Event()  # the peer's close frame arrived (or the connection dropped)

  # ---------------------------------------------------------- sending

  def _write(self, frame: bytes) -> None:
    if self.closed or self.writer.is_closing():
      raise ConnectionClosed(self.close_code, "connection closed")
    self.writer.write(frame)

  def send_text_nowait(self, text: str) -> None:
    self._write(encode_frame(OP_TEXT, text.encode()))

  async def send_text(self, text: str) -> None:
    self.send_text_nowait(text)
    await self.writer.drain()

  def ping_nowait(self, data: bytes = b"") -> None:
    self._write(encode_frame(OP_PING, data[:125]))

  def buffered(self) -> int:
    transport = self.writer.transport
    return transport.get_write_buffer_size() if transport is not None else 0

  async def close(self, code: int = 1000, reason: str = "") -> None:
    """Send a close frame (once), wait briefly for the peer's close, then drop the TCP/TLS connection."""
    if not self.closed and not self.writer.is_closing():
      self.close_code = code
      try:
        self.writer.write(encode_frame(OP_CLOSE, close_payload(code, reason)))
        self.closed = True
        if self._reading:  # the receiving coroutine will see the peer's close frame
          await asyncio.wait_for(self._peer_closed.wait(), CLOSE_TIMEOUT_S)
        else:
          await asyncio.wait_for(self._drain_until_close(), CLOSE_TIMEOUT_S)
      except (TimeoutError, ConnectionError, asyncio.IncompleteReadError, ProtocolError, OSError):
        pass
    self.closed = True
    await self.abort()

  async def _drain_until_close(self) -> None:
    await self.writer.drain()
    while True:
      _, opcode, _ = await read_frame(self.reader, self.max_message)
      if opcode == OP_CLOSE:
        return

  async def abort(self) -> None:
    self.closed = True
    try:
      self.writer.close()
      await asyncio.wait_for(self.writer.wait_closed(), CLOSE_TIMEOUT_S)
    except (TimeoutError, ConnectionError, OSError, AttributeError):
      pass
    except Exception:  # ssl shutdown errors on a dead peer
      pass

  # ---------------------------------------------------------- receiving

  async def recv(self) -> str:
    """Next complete text message. Answers pings, counts pongs. Raises ConnectionClosed when the peer closes or
    violates the protocol (after sending the matching close frame)."""
    self._reading = True
    try:
      return await self._recv()
    except ProtocolError as e:
      self._reading = False
      await self.close(e.code, e.reason)
      raise ConnectionClosed(e.code, e.reason) from e
    except (asyncio.IncompleteReadError, ConnectionError, OSError) as e:
      self.closed = True
      self._peer_closed.set()
      raise ConnectionClosed(1006, "connection lost") from e
    finally:
      self._reading = False

  async def _recv(self) -> str:
    parts: list[bytes] = []
    size = 0
    msg_op: int | None = None
    while True:
      fin, opcode, payload = await read_frame(self.reader, self.max_message)
      self.last_frame = time.monotonic()
      if opcode == OP_PING:
        if not self.closed:
          self._write(encode_frame(OP_PONG, payload))
        continue
      if opcode == OP_PONG:
        self.pongs += 1
        continue
      if opcode == OP_CLOSE:
        code, reason = self._parse_close(payload)
        self._peer_closed.set()
        if not self.closed:  # echo the close
          self.close_code = code
          try:
            self.writer.write(encode_frame(OP_CLOSE, close_payload(code if code is not None else 1000)))
          except (ConnectionError, RuntimeError):
            pass
          self.closed = True
        await self.abort()
        raise ConnectionClosed(code, reason)
      if self.closed:  # we already sent close: ignore data until the peer's close arrives
        continue
      # data frames
      if opcode == OP_CONT:
        if msg_op is None:
          raise ProtocolError(1002, "continuation frame without a message")
      else:
        if msg_op is not None:
          raise ProtocolError(1002, "new data frame inside a fragmented message")
        msg_op = opcode
      size += len(payload)
      if size > self.max_message:
        raise ProtocolError(1009, "message too big")
      parts.append(payload)
      if not fin:
        continue
      if msg_op == OP_BINARY:
        raise ProtocolError(1003, "binary messages are not supported")
      try:
        return b"".join(parts).decode("utf-8")
      except UnicodeDecodeError as e:
        raise ProtocolError(1007, "invalid UTF-8") from e

  @staticmethod
  def _parse_close(payload: bytes) -> tuple[int | None, str]:
    if not payload:
      return None, ""
    if len(payload) == 1:
      raise ProtocolError(1002, "close payload of 1 byte")
    code = struct.unpack("!H", payload[:2])[0]
    if not _valid_close_code(code):
      raise ProtocolError(1002, f"invalid close code {code}")
    try:
      reason = payload[2:].decode("utf-8")
    except UnicodeDecodeError as e:
      raise ProtocolError(1007, "invalid UTF-8 in close reason") from e
    return code, reason


def new_mask() -> bytes:
  return os.urandom(4)
