"""The `tuxpilot.bridge.v1` server: TLS + WebSocket + auth + subscriptions + rate limits, on one asyncio loop.

Used unchanged by the device process (bridged.py) and the PC mock (mock.py); only the source, the store and the
TLS/bind settings differ.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections import deque
from collections.abc import Callable

from tuxpilot.bridge import protocol as P
from tuxpilot.bridge.auth import AuthLimiter, Pairing, TokenStore, clean_label
from tuxpilot.bridge.hub import Hub
from tuxpilot.bridge.settings import SettingsError, SettingsWriter, coerce
from tuxpilot.bridge.topics import TOPICS
from tuxpilot.bridge.ws import ConnectionClosed, HandshakeError, WebSocket, server_handshake

log = logging.getLogger("tuxbridge")

V = P.PROTOCOL_VERSION


def dumps(obj) -> str:
  return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


class RequestError(Exception):
  def __init__(self, code: str, msg: str, **extra):
    super().__init__(msg)
    self.code, self.msg, self.extra = code, msg, extra


def error_frame(code: str, msg: str, msg_id=None, **extra) -> dict:
  f = {"t": "error", "v": V, "code": code, "msg": msg}
  if msg_id is not None:
    f["id"] = msg_id
  f.update(extra)
  return f


def parse_message(text: str) -> dict:
  """JSON object with a supported `v` and a string `t`, else RequestError."""
  try:
    msg = json.loads(text)
  except ValueError as e:
    raise RequestError("bad_request", "not valid JSON") from e
  if not isinstance(msg, dict):
    raise RequestError("bad_request", "frame must be a JSON object")
  msg_id = msg.get("id")
  if msg_id is not None and not ((isinstance(msg_id, str) and len(msg_id) <= 64) or
                                 (isinstance(msg_id, int) and not isinstance(msg_id, bool))):
    raise RequestError("bad_request", "`id` must be an integer or a string of <= 64 chars")
  v = msg.get("v")
  if not isinstance(v, int) or isinstance(v, bool):
    raise RequestError("bad_request", "`v` (protocol version) missing or not an integer")
  if v not in P.SUPPORTED_VERSIONS:
    raise RequestError("unsupported_version", f"protocol version {v} not supported",
                       supported=list(P.SUPPORTED_VERSIONS))
  if not isinstance(msg.get("t"), str):
    raise RequestError("bad_request", "`t` (message type) missing")
  return msg


def _is_num(x) -> bool:
  return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def effective_hz(topic: str, hz) -> float:
  t = TOPICS[topic]
  if hz is None:
    hz = t.default_hz
  if hz == 0:
    return 0
  eff = float(min(t.max_hz, max(P.MIN_HZ, hz)))
  return int(eff) if eff.is_integer() else eff


class Session:
  def __init__(self, server: BridgeServer, ws: WebSocket, ip: str, token: dict):
    self.server, self.ws, self.ip, self.token = server, ws, ip, token
    self.clock = server.clock
    now = self.clock()
    self.subs: dict[str, float] = {}
    self.next_due: dict[str, float] = {}
    self.sent_change: dict[str, int] = {}
    self.sent_at: dict[str, float] = {}
    self.due: set[str] = set()
    self.wake = asyncio.Event()
    self.bucket, self.bucket_t = float(P.REQ_BURST), now
    self.strikes: deque[float] = deque()
    self.last_ping = now
    self.closing = False
    self.frames_sent = 0
    self.write_feature = server.writes_on  # `params.write` was in this session's welcome

  # ---------------------------------------------------------- outgoing

  def send(self, frame: dict) -> None:
    if not self.closing:
      self.ws.send_text_nowait(dumps(frame))

  def schedule(self, now: float, quiet_changed: bool) -> None:
    """Called after every hub update: decide which topics are due (latest value wins, nothing queues)."""
    if self.closing:
      return
    if now - self.ws.last_frame > P.IDLE_TIMEOUT_S:
      self.server.spawn(self.close_with("timeout", f"no frame from the client for {P.IDLE_TIMEOUT_S:.0f} s"))
      return
    if now - self.last_ping >= P.SERVER_PING_INTERVAL_S:
      self.last_ping = now
      try:
        self.ws.ping_nowait(b"tuxbridge")
      except ConnectionClosed:
        return
    hub = self.server.hub
    for topic, hz in self.subs.items():
      snap = hub.snapshot(topic)
      if snap is None:
        continue
      if topic == "context" and quiet_changed:
        self.due.add(topic)
      elif hz == 0:
        if snap.change_seq != self.sent_change.get(topic) and \
           now - self.sent_at.get(topic, -1e9) >= 1.0 / TOPICS[topic].max_hz - 1e-3:
          self.due.add(topic)
      elif now >= self.next_due.get(topic, 0.0) - 1e-3:
        self.due.add(topic)
        nd = self.next_due.get(topic, now) + 1.0 / hz
        self.next_due[topic] = nd if nd > now else now + 1.0 / hz
    if self.due:
      self.wake.set()

  def state_frame(self, topic: str, now: float) -> dict | None:
    snap = self.server.hub.snapshot(topic)
    if snap is None:
      return None
    age_ms = max(0, int((now - snap.src_mono) * 1000))
    stale_ms = TOPICS[topic].stale_ms
    self.sent_change[topic], self.sent_at[topic] = snap.change_seq, now
    return {"t": "state", "v": V, "topic": topic, "seq": snap.seq, "mono_ms": int(snap.src_mono * 1000),
            "age_ms": age_ms, "stale": bool(stale_ms and age_ms > stale_ms), "data": snap.data}

  async def sender(self) -> None:
    while not self.closing:
      await self.wake.wait()
      self.wake.clear()
      now = self.clock()
      due, self.due = sorted(self.due), set()
      for topic in due:
        if topic in self.subs and (frame := self.state_frame(topic, now)) is not None:
          self.send(frame)
          self.frames_sent += 1
      try:
        await asyncio.wait_for(self.ws.writer.drain(), P.SLOW_CLIENT_TIMEOUT_S)
      except TimeoutError:
        log.warning("tuxbridge: closing slow client %s (%d bytes buffered)", self.ip, self.ws.buffered())
        await self.ws.close(4429, "slow client")
        return

  # ---------------------------------------------------------- incoming

  def _take_token(self) -> bool:
    now = self.clock()
    self.bucket = min(float(P.REQ_BURST), self.bucket + (now - self.bucket_t) * P.REQ_RATE)
    self.bucket_t = now
    if self.bucket >= 1.0:
      self.bucket -= 1.0
      return True
    return False

  async def receiver(self) -> None:
    while not self.closing:
      text = await self.ws.recv()
      if not self._take_token():
        now = self.clock()
        self.strikes.append(now)
        while self.strikes and now - self.strikes[0] > P.RATE_STRIKE_WINDOW_S:
          self.strikes.popleft()
        if len(self.strikes) >= P.RATE_STRIKES:
          self.send(error_frame("rate_limited", "too many requests, closing"))
          await self.ws.close(4429, "rate limited")
          return
        self.send(error_frame("rate_limited", f"more than {P.REQ_RATE:.0f} frames/s"))
        continue
      msg_id = None
      try:
        msg = parse_message(text)
        msg_id = msg.get("id")
        reply = await self.params_set(msg) if msg["t"] == "params.set" else self.handle(msg)
      except RequestError as e:
        self.send(error_frame(e.code, e.msg, msg_id, **e.extra))
        if P.ERRORS[e.code].close:
          await self.ws.close(P.ERRORS[e.code].close, e.code)
          return
        continue
      except Exception:
        log.exception("tuxbridge: request failed")
        self.send(error_frame("internal_error", "internal error", msg_id))
        continue
      for frame in reply:
        self.send(frame)
      await self.ws.writer.drain()

  def handle(self, msg: dict) -> list[dict]:
    t, msg_id = msg["t"], msg.get("id")
    idf = {"id": msg_id} if msg_id is not None else {}
    if t == "ping":
      return [{"t": "pong", "v": V, **idf, "mono_ms": int(self.clock() * 1000)}]
    if t == "sub":
      return self._sub(msg, idf)
    if t == "unsub":
      return self._unsub(msg, idf)
    if t == "params.get":
      keys = msg.get("keys")
      if not isinstance(keys, list) or not 1 <= len(keys) <= 32 or not all(isinstance(k, str) for k in keys):
        raise RequestError("bad_request", "`keys` must be a list of 1..32 strings")
      bad = [k for k in keys if k not in P.PARAMS_ALLOWLIST]
      if bad:
        raise RequestError("not_allowed", "not on the allowlist", keys=bad)
      return [{"t": "result", "v": V, **idf, "ok": True, "data": {k: self.server.read_param(k) for k in keys}}]
    if t == "params.list":
      return [{"t": "result", "v": V, **idf, "ok": True,
               "data": {"params": self.server.params_list(self.write_feature)}}]
    if t == "params.set":  # handled by params_set(); never reached from receiver()
      raise RequestError("not_supported", "no params.write feature")
    if t in ("hello", "pair"):
      raise RequestError("bad_request", "already authenticated")
    raise RequestError("unknown_type", f"unknown message type {t!r}")

  async def params_set(self, msg: dict) -> list[dict]:
    """v1.1 settings write: feature gate, then every rule in settings.py, the per-client rate limit, the write (in a
    thread: Params writes block on disk) and the read-back."""
    srv, msg_id = self.server, msg.get("id")
    idf = {"id": msg_id} if msg_id is not None else {}
    if srv.settings is None or not self.write_feature or not srv.writes_on:
      raise RequestError("not_supported", "settings changes are off (no params.write feature on this connection)")
    if not isinstance(msg.get("key"), str) or "value" not in msg:
      raise RequestError("bad_request", "params.set needs `key` (string) and `value`")
    key, value = msg["key"], msg["value"]
    try:
      srv.settings.check(key, value, srv.onroad_now())
    except SettingsError as e:
      raise RequestError(e.code, e.msg, **e.extra) from None
    token_id = str(self.token.get("id", ""))
    wait = srv.write_wait(token_id)
    if wait > 0:
      raise RequestError("write_rate_limited", f"at most one change per {P.WRITE_INTERVAL_S:g} s",
                         retry_after_ms=max(1, math.ceil(wait * 1000)))
    srv.last_write[token_id] = self.clock()
    who = f"{self.token.get('label', '')!r} ({token_id})"
    async with srv.write_lock:
      try:
        new = await asyncio.get_running_loop().run_in_executor(None, srv.settings.write, key, value,
                                                                srv.onroad_now(), who)
      except SettingsError as e:
        raise RequestError(e.code, e.msg, **e.extra) from None
    return [{"t": "result", "v": V, **idf, "ok": True, "data": {"key": key, "value": new}}]

  def _sub(self, msg: dict, idf: dict) -> list[dict]:
    topics = msg.get("topics")
    if not isinstance(topics, dict) or not topics:
      raise RequestError("bad_request", "`topics` must be a non-empty object {topic: Hz or null}")
    for name, hz in topics.items():
      if hz is not None and (not _is_num(hz) or hz < 0):
        raise RequestError("bad_request", f"rate for {name!r} must be a number >= 0 or null")
    out: list[dict] = []
    unknown = sorted(n for n in topics if n not in TOPICS)
    if unknown:
      out.append(error_frame("unknown_topic", "unknown topic(s) ignored", idf.get("id"), topics=unknown))
    for name, hz in topics.items():
      if name in TOPICS:
        self.subs[name] = effective_hz(name, hz)
        self.next_due[name] = 0.0          # send the current value right away
        self.sent_change.pop(name, None)
        self.sent_at.pop(name, None)
    self.server.subscriptions_changed()
    out.append({"t": "subscribed", "v": V, **idf, "topics": dict(sorted(self.subs.items()))})
    return out

  def _unsub(self, msg: dict, idf: dict) -> list[dict]:
    topics = msg.get("topics")
    if not isinstance(topics, list) or not all(isinstance(n, str) for n in topics):
      raise RequestError("bad_request", "`topics` must be a list of topic names")
    out: list[dict] = []
    unknown = sorted(n for n in topics if n not in TOPICS)
    if unknown:
      out.append(error_frame("unknown_topic", "unknown topic(s) ignored", idf.get("id"), topics=unknown))
    for name in topics:
      self.subs.pop(name, None)
      self.due.discard(name)
    self.server.subscriptions_changed()
    out.append({"t": "subscribed", "v": V, **idf, "topics": dict(sorted(self.subs.items()))})
    return out

  async def close_with(self, code: str, msg: str) -> None:
    if self.closing:
      return
    try:
      self.send(error_frame(code, msg))
    except ConnectionClosed:
      pass
    self.closing = True
    self.wake.set()
    await self.ws.close(P.ERRORS[code].close or 1000, code)

  async def close_plain(self, code: int, reason: str) -> None:
    """Close without an error frame (1001: reconnect, e.g. after "allow changes" was switched)."""
    if self.closing:
      return
    self.closing = True
    self.wake.set()
    await self.ws.close(code, reason)


class BridgeServer:
  def __init__(self, hub: Hub, store, ssl_context=None, read_param: Callable | None = None,
               clock=time.monotonic, mock: bool = False, dev_token: str | None = None,
               on_wanted: Callable[[set[str]], None] | None = None, settings: SettingsWriter | None = None):
    self.hub = hub
    self.tokens = TokenStore(store)
    self.pairing = Pairing(store)
    self.limiter = AuthLimiter(clock)
    self.ssl_context = ssl_context
    self._read_param = read_param or (lambda key: None)
    self.clock = clock
    self.mock = mock
    self.dev_token = dev_token  # mock only: an extra accepted token (insecure, refused on device by mock.py)
    self.on_wanted = on_wanted
    self.settings = settings            # None: no write support at all (behaves like a v1.0 server)
    self.writes_on = settings.enabled() if settings is not None else False
    self._writes_polled = clock()
    self.last_write: dict[str, float] = {}  # token id -> clock() of its last params.set write
    self.write_lock = asyncio.Lock()
    self.sessions: list[Session] = []
    self.pending = 0
    self.pending_ws: set[WebSocket] = set()
    self.server: asyncio.base_events.Server | None = None
    self.wanted: set[str] = set()
    self._tasks: set[asyncio.Task] = set()
    self.stats = {"connections": 0, "auth_failures": 0, "frames_sent": 0}

  # ---------------------------------------------------------- lifecycle

  def spawn(self, coro) -> asyncio.Task:
    task = asyncio.ensure_future(coro)
    self._tasks.add(task)
    task.add_done_callback(self._tasks.discard)
    return task

  async def start(self, host: str, port: int) -> int:
    self.server = await asyncio.start_server(
      self._handle, host, port, ssl=self.ssl_context, limit=P.MAX_HTTP_HEADER_BYTES,
      ssl_handshake_timeout=P.HANDSHAKE_TIMEOUT_S if self.ssl_context else None, reuse_address=True)
    sock = self.server.sockets[0]
    bound = sock.getsockname()[1]
    log.info("tuxbridge: listening on %s:%d (%s)", host, bound, "TLS" if self.ssl_context else "NO TLS")
    return bound

  async def stop(self, code: int = 1001, reason: str = "server shutting down") -> None:
    if self.server is not None:
      self.server.close()
    for s in list(self.sessions):
      s.closing = True
      s.wake.set()
    await asyncio.gather(*(s.ws.close(code, reason) for s in list(self.sessions)),
                         *(ws.close(code, reason) for ws in list(self.pending_ws)), return_exceptions=True)
    if self.server is not None:
      try:
        await asyncio.wait_for(self.server.wait_closed(), 2.0)
      except TimeoutError:
        pass
      self.server = None
    for task in list(self._tasks):
      task.cancel()

  async def hub_loop(self, stop: asyncio.Event, before_update: Callable | None = None) -> None:
    next_t = self.clock()
    while not stop.is_set():
      self.tick(before_update)
      period = 1.0 / (P.MAX_HZ if self.sessions else P.IDLE_HZ)  # nobody connected: just track context
      next_t += period
      now = self.clock()
      if next_t < now - period:  # fell behind (e.g. a slow tick): don't try to catch up
        next_t = now
      await asyncio.sleep(max(0.0, next_t - now))  # plain sleep: no task/timer churn per tick

  def tick(self, before_update: Callable | None = None) -> None:
    if before_update is not None:
      before_update()
    self.hub.sm.update(0)
    quiet_changed = self.hub.update(self.wanted)
    now = self.clock()
    if now - self._writes_polled >= P.WRITES_POLL_S:
      self.poll_writes()
      self.close_revoked()
    for s in list(self.sessions):
      s.schedule(now, quiet_changed)

  def subscriptions_changed(self) -> None:
    wanted = set()
    for s in self.sessions:
      wanted |= set(s.subs)
    if wanted != self.wanted:
      self.wanted = wanted
      if self.on_wanted is not None:
        self.on_wanted(wanted)

  # ---------------------------------------------------------- params

  def read_param(self, key: str):
    try:
      val = self._read_param(key)
    except Exception:
      log.exception("tuxbridge: reading %s failed", key)
      return None
    return coerce(P.PARAMS_ALLOWLIST[key], val)

  def onroad_now(self) -> bool | None:
    """deviceState.started if deviceState is fresh, else None (unknown; counts as onroad for writes)."""
    sm = self.hub.sm
    if not sm.seen.get("deviceState") or self.clock() - sm.recv_time["deviceState"] > P.DEVICE_FRESH_S:
      return None
    return bool(sm["deviceState"].started)

  def params_list(self, write_feature: bool = False) -> list[dict]:
    """The allowlist with values; `writable` = this connection could write it right now, else `reason`."""
    onroad = self.onroad_now()
    enabled = write_feature and self.settings is not None and self.settings.enabled()
    out = []
    for key, spec in P.PARAMS_ALLOWLIST.items():
      if self.settings is not None:
        writable, reason = self.settings.status(key, onroad, enabled)
      else:
        writable, reason = False, "locked" if spec.read_only else "writes_disabled"
      entry = {"key": key, "type": spec.type, "when": spec.when, "label": spec.label,
               "value": self.read_param(key), "writable": writable}
      if reason is not None:
        entry["reason"] = reason
      if spec.minimum is not None:
        entry["min"], entry["max"] = spec.minimum, spec.maximum
      if spec.unit is not None:
        entry["unit"] = spec.unit
      out.append(entry)
    return out

  def write_wait(self, token_id: str) -> float:
    """Seconds until this client (token) may write again; 0 = now."""
    last = self.last_write.get(token_id)
    return 0.0 if last is None else max(0.0, P.WRITE_INTERVAL_S - (self.clock() - last))

  def poll_writes(self) -> bool:
    """Re-read TuxBridgeWrites. On a change every session is closed with 1001, so the clients reconnect and get the
    new `features`. Returns the current value."""
    self._writes_polled = self.clock()
    if self.settings is None:
      return False
    on = self.settings.enabled()
    if on != self.writes_on:
      self.writes_on = on
      log.info("tuxbridge: settings changes %s on the comma, closing %d session(s)", "allowed" if on else "disallowed",
               len(self.sessions))
      for s in list(self.sessions):
        self.spawn(s.close_plain(1001, "allow changes switched"))
    return on

  def close_revoked(self) -> None:
    """Close sessions whose token was revoked meanwhile ("unpair all" on the comma): auth_failed, 4401."""
    if not self.sessions:
      return
    ids = {t.get("id") for t in self.tokens.list()}
    for s in list(self.sessions):
      tid = s.token.get("id")
      if tid not in ids and not (self.dev_token is not None and tid == "dev"):
        log.info("tuxbridge: token %s was revoked, closing its session", tid)
        self.spawn(s.close_with("auth_failed", "this car screen was unpaired on the comma"))

  # ---------------------------------------------------------- connections

  def welcome(self, token: dict, write_feature: bool = False) -> dict:
    ctx = self.hub.context
    return {
      "t": "welcome", "v": V, "server": P.SERVER_NAME, "server_version": P.SERVER_VERSION, "protocol": P.PROTOCOL,
      "features": list(P.FEATURES) + ([P.FEATURE_WRITE] if write_feature else []),
      "device": {"onroad": ctx.onroad, "op_version": str(self.hub.device_info.get("op_version", "")),
                 "branch": str(self.hub.device_info.get("branch", "")), "mock": self.mock},
      "limits": dict(P.LIMITS),
      "topics": {n: {"default_hz": t.default_hz, "max_hz": t.max_hz} for n, t in TOPICS.items()},
      "session": {"token_id": token.get("id", ""), "label": token.get("label", "")},
      "mono_ms": int(self.clock() * 1000),
    }

  async def _fail(self, ws: WebSocket, code: str, msg: str, **extra) -> None:
    try:
      ws.send_text_nowait(dumps(error_frame(code, msg, **extra)))
    except ConnectionClosed:
      pass
    await ws.close(P.ERRORS[code].close or 4400, code)

  async def _authenticate(self, ws: WebSocket, ip: str) -> dict | None:
    """hello (or pair, then hello) within AUTH_TIMEOUT_S. Returns the token entry, or None (connection closed)."""
    deadline = self.clock() + P.AUTH_TIMEOUT_S
    while True:
      remaining = deadline - self.clock()
      try:
        text = await asyncio.wait_for(ws.recv(), max(0.0, remaining))
      except TimeoutError:
        await self._fail(ws, "auth_timeout", f"no hello within {P.AUTH_TIMEOUT_S:.0f} s")
        return None
      try:
        msg = parse_message(text)
      except RequestError as e:
        await self._fail(ws, e.code, e.msg, **e.extra)
        return None
      t = msg["t"]
      if t == "hello":
        token = msg.get("token")
        entry = None
        if self.dev_token is not None and isinstance(token, str) and token == self.dev_token:
          entry = {"id": "dev", "label": "dev-token (mock, insecure)"}
        else:
          entry = self.tokens.verify(token)
        if entry is None:
          self.stats["auth_failures"] += 1
          wait = self.limiter.failure(ip)
          await self._fail(ws, "auth_failed", "unknown or revoked token", retry_after_ms=int(wait * 1000))
          return None
        self.limiter.success(ip)
        return entry
      if t == "pair":
        secret, code = msg.get("secret"), msg.get("code")
        if not (isinstance(secret, str) or isinstance(code, str)):
          await self._fail(ws, "bad_request", "pair needs `secret` (from the QR code) or `code` (6 digits)")
          return None
        if not self.pairing.consume(secret=secret, code=None if isinstance(secret, str) else code):
          self.stats["auth_failures"] += 1
          wait = self.limiter.failure(ip)
          await self._fail(ws, "pairing_invalid", "pairing secret/code wrong, expired or already used",
                           retry_after_ms=int(wait * 1000))
          return None
        self.limiter.success(ip)
        token, entry = self.tokens.add(clean_label(msg.get("label")))
        log.info("tuxbridge: paired %s (%s) from %s", entry["id"], entry["label"], ip)
        ws.send_text_nowait(dumps({"t": "paired", "v": V, "token": token, "token_id": entry["id"],
                                   "label": entry["label"]}))
        await ws.writer.drain()
        deadline = self.clock() + P.AUTH_TIMEOUT_S  # now send hello with the new token
        continue
      if t in ("sub", "unsub", "ping", "params.get", "params.list", "params.set"):
        await self._fail(ws, "auth_required", "send hello (or pair) first")
      else:
        await self._fail(ws, "unknown_type", f"unknown message type {t!r}")
      return None

  async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    peer = writer.get_extra_info("peername") or ("?", 0)
    ip = str(peer[0])
    self.stats["connections"] += 1
    if self.pending >= P.MAX_PENDING:
      writer.close()
      return
    self.pending += 1
    ws: WebSocket | None = None
    try:
      try:
        sub = await asyncio.wait_for(server_handshake(reader, writer, P.PATH, P.PROTOCOL, P.MAX_HTTP_HEADER_BYTES),
                                     P.HANDSHAKE_TIMEOUT_S)
      except (TimeoutError, HandshakeError, ConnectionClosed, ConnectionError, OSError):
        writer.close()
        return
      ws = WebSocket(reader, writer, P.MAX_MESSAGE_BYTES, sub)
      self.pending_ws.add(ws)
      retry = self.limiter.retry_after(ip)
      if retry > 0:
        await self._fail(ws, "auth_backoff", "too many failed attempts, retry later", retry_after_ms=int(retry * 1000) + 1)
        return
      try:
        token = await self._authenticate(ws, ip)
      except ConnectionClosed:
        return
    finally:
      self.pending -= 1
      if ws is not None:
        self.pending_ws.discard(ws)
    if token is None:
      return

    for old in [s for s in self.sessions if s.token.get("id") == token.get("id")]:
      log.info("tuxbridge: session %s replaced by a new connection", token.get("id"))
      self.sessions.remove(old)
      await old.close_with("replaced", "replaced by a newer connection with the same token")
    if len(self.sessions) >= P.MAX_CLIENTS:
      await self._fail(ws, "too_many_clients", f"at most {P.MAX_CLIENTS} clients")
      return

    self.poll_writes()  # fresh value for this welcome (closes the other sessions if it just changed)
    session = Session(self, ws, ip, token)
    self.sessions.append(session)
    try:
      session.send(self.welcome(token, session.write_feature))
      await writer.drain()
      tasks = [asyncio.ensure_future(session.receiver()), asyncio.ensure_future(session.sender())]
      done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
      for t in pending:
        t.cancel()
      for t in done:
        if not t.cancelled() and t.exception() is not None and not isinstance(t.exception(), ConnectionClosed):
          log.error("tuxbridge: session error: %r", t.exception())
    except (ConnectionClosed, ConnectionError, OSError):
      pass
    finally:
      session.closing = True
      if session in self.sessions:
        self.sessions.remove(session)
      self.stats["frames_sent"] += session.frames_sent
      self.subscriptions_changed()
      await ws.close(1000, "bye") if not ws.closed else await ws.abort()
