"""Test helpers: a raw WebSocket client (our own framing, masked like a real client), an in-process bridge, and
message builders. Every frame a client receives is validated against the generated JSON Schema."""
from __future__ import annotations

import asyncio
import json
import os
import ssl

from tuxpilot.tools import _env  # noqa: F401  (openpilot + opendbc on sys.path)
from tuxpilot.tests import stubs

stubs.install()

import jsonschema

from tuxpilot.bridge import protocol as P
from tuxpilot.bridge.hub import Hub
from tuxpilot.bridge.schema import build_schema
from tuxpilot.bridge.server import BridgeServer
from tuxpilot.bridge.source import FeedSM
from tuxpilot.bridge.store import MemoryStore
from tuxpilot.bridge.ws import OP_CLOSE, OP_PING, OP_PONG, OP_TEXT, encode_frame, new_mask, read_frame

SCHEMA = build_schema()


def _validator(ref: str) -> jsonschema.Draft202012Validator:
  s = {k: v for k, v in SCHEMA.items() if k != "oneOf"}
  s["$ref"] = ref
  return jsonschema.Draft202012Validator(s)


SERVER_VALIDATOR = _validator("#/$defs/server")
CLIENT_VALIDATOR = _validator("#/$defs/client")

CACHE_ROUTE = os.environ.get("TUXPILOT_BRIDGE_ROUTE_DIR",
                             "/root/projects/tuxpilot-wt/cache/logs/73d49d6e14131585/00000122--524c127afa")

PARAM_VALUES = {"LongitudinalPersonality": 1, "IsMetric": True, "ShowDebugInfo": False}


def validate_server(frame: dict) -> None:
  errs = sorted(SERVER_VALIDATOR.iter_errors(frame), key=lambda e: e.path)
  assert not errs, f"server frame violates schema: {frame}\n{errs[0].message[:500]}"


def validate_client(frame: dict) -> None:
  errs = list(CLIENT_VALIDATOR.iter_errors(frame))
  assert not errs, f"client frame violates schema: {frame}\n{errs[0].message[:500]}"


class Closed(Exception):
  def __init__(self, code, reason):
    super().__init__(f"{code} {reason}")
    self.code, self.reason = code, reason


class RawClient:
  def __init__(self):
    self.reader: asyncio.StreamReader | None = None
    self.writer: asyncio.StreamWriter | None = None
    self.received: list[dict] = []
    self.subprotocol: str | None = None

  async def connect(self, port: int, ssl_ctx=None, path: str = P.PATH, host: str = "127.0.0.1",
                    protocol: str | None = P.PROTOCOL, handshake: bool = True) -> RawClient:
    self.reader, self.writer = await asyncio.open_connection(host, port, ssl=ssl_ctx,
                                                             server_hostname="tuxbridge.local" if ssl_ctx else None)
    if handshake:
      await self.handshake(path, protocol)
    return self

  async def handshake(self, path: str = P.PATH, protocol: str | None = P.PROTOCOL, extra: str = "") -> int:
    lines = [f"GET {path} HTTP/1.1", "Host: tuxbridge.local", "Upgrade: websocket", "Connection: Upgrade",
             "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==", "Sec-WebSocket-Version: 13"]
    if protocol:
      lines.append(f"Sec-WebSocket-Protocol: {protocol}")
    self.writer.write(("\r\n".join(lines) + "\r\n" + extra + "\r\n").encode())
    head = await asyncio.wait_for(self.reader.readuntil(b"\r\n\r\n"), 3)
    status = int(head.split(b" ")[1])
    if status == 101:
      for line in head.decode().split("\r\n"):
        if line.lower().startswith("sec-websocket-protocol:"):
          self.subprotocol = line.split(":", 1)[1].strip()
    return status

  def send_frame(self, opcode: int, payload: bytes, fin: bool = True, masked: bool = True, rsv: int = 0) -> None:
    self.writer.write(encode_frame(opcode, payload, fin=fin, mask=new_mask() if masked else None, rsv=rsv))

  async def send(self, obj: dict, validate: bool = True) -> None:
    if validate:
      validate_client(obj)
    self.send_frame(OP_TEXT, json.dumps(obj).encode())
    await self.writer.drain()

  async def recv(self, wait_s: float = 3.0) -> dict:
    """Next JSON frame (schema-validated). Answers pings. Raises Closed on a close frame."""
    while True:
      fin, op, payload = await asyncio.wait_for(read_frame(self.reader, 1 << 24, require_mask=False), wait_s)
      if op == OP_PING:
        self.send_frame(OP_PONG, payload)
        continue
      if op == OP_PONG:
        continue
      if op == OP_CLOSE:
        code = int.from_bytes(payload[:2], "big") if len(payload) >= 2 else None
        try:
          self.send_frame(OP_CLOSE, payload[:2])
        except Exception:
          pass
        raise Closed(code, payload[2:].decode(errors="replace"))
      assert op == OP_TEXT and fin, "server sent a non-text or fragmented frame"
      frame = json.loads(payload)
      validate_server(frame)
      self.received.append(frame)
      return frame

  async def recv_type(self, t: str, wait_s: float = 3.0, topic: str | None = None) -> dict:
    loop = asyncio.get_running_loop()
    end = loop.time() + wait_s
    while True:
      f = await self.recv(max(0.01, end - loop.time()))
      if f["t"] == t and (topic is None or f.get("topic") == topic):
        return f

  async def expect_close(self, wait_s: float = 3.0) -> tuple[list[dict], int | None]:
    """Read until the server closes; returns (frames before the close, close code)."""
    frames = []
    try:
      while True:
        frames.append(await self.recv(wait_s))
    except Closed as c:
      return frames, c.code
    except (asyncio.IncompleteReadError, ConnectionError):
      return frames, None

  async def hello(self, token: str) -> dict:
    await self.send({"t": "hello", "v": 1, "token": token, "app": "test", "app_version": "0"})
    return await self.recv_type("welcome")

  async def close(self) -> None:
    if self.writer is not None:
      try:
        self.send_frame(OP_CLOSE, (1000).to_bytes(2, "big"))
        self.writer.close()
        await asyncio.wait_for(self.writer.wait_closed(), 1)
      except Exception:
        pass


class Bridge:
  """In-process BridgeServer on 127.0.0.1:<free port> with a FeedSM, optionally stepped by a synthetic world."""

  def __init__(self, scenario: str | None = "drive", ssl_ctx=None, dev_token: str | None = None, speed: float = 1.0,
               params=None):
    """params: a FakeParams-like object -> the server gets a SettingsWriter on it (v1.1 writes, gated by its
    TuxBridgeWrites); None -> no write support at all and the fixed PARAM_VALUES (v1.0 behaviour)."""
    import time
    from tuxpilot.bridge.settings import SettingsWriter
    from tuxpilot.bridge.synthetic import World
    self.sm = FeedSM()
    self.hub = Hub(self.sm, {"op_version": "test", "branch": "test"})
    self.store = MemoryStore()
    self.params = params
    self.server = BridgeServer(self.hub, self.store, ssl_ctx, read_param=params.get if params else PARAM_VALUES.get,
                               mock=True, dev_token=dev_token,
                               settings=SettingsWriter(params) if params is not None else None)
    self.world = World(scenario) if scenario else None
    self.t0 = time.monotonic()
    self.speed = speed
    self.stop = asyncio.Event()
    self.port = 0
    self._loop_task = None

  def _before(self):
    import time
    if self.world is not None:
      now = time.monotonic()
      self.world.step(self.sm, (now - self.t0) * self.speed, now)

  async def __aenter__(self) -> Bridge:
    self.port = await self.server.start("127.0.0.1", 0)
    self._loop_task = asyncio.ensure_future(self.server.hub_loop(self.stop, self._before))
    return self

  async def __aexit__(self, *exc) -> None:
    self.stop.set()
    await self._loop_task
    await self.server.stop()

  def token(self, label: str = "test") -> str:
    return self.server.tokens.add(label)[0]

  async def client(self, token: str | None = None, **kw) -> RawClient:
    c = await RawClient().connect(self.port, **kw)
    if token is not None:
      await c.hello(token)
    return c


def run(coro):
  return asyncio.run(asyncio.wait_for(coro, 60))


def client_ssl_context() -> ssl.SSLContext:
  """Like the app: no CA, no hostname check; the certificate is pinned by fingerprint after the handshake."""
  ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
  ctx.check_hostname = False
  ctx.verify_mode = ssl.CERT_NONE
  return ctx
