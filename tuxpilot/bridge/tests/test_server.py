"""The server over real sockets: handshake/auth/pairing, limits, liveness, staleness, rates. Every frame received is
validated against the generated schema (helpers.RawClient)."""
import asyncio
import hashlib
import itertools
import json

import pytest

from tuxpilot.bridge.tests.helpers import Bridge, RawClient, run
from tuxpilot.bridge import protocol as P
from tuxpilot.bridge.ws import OP_BINARY, OP_TEXT


def test_hello_welcome_and_subscribe_clamps():
  async def main():
    async with Bridge() as b:
      c = await b.client()
      assert c.subprotocol == P.PROTOCOL
      w = await c.hello(b.token("mg"))
      assert w["features"] == ["state", "params.read"] and w["limits"]["max_clients"] == 2
      assert w["device"]["mock"] is True and w["session"]["label"] == "mg"
      await c.send({"t": "sub", "v": 1, "id": 1, "topics": {"drive": 100, "dm": 0.01, "lead": None, "alert": 0}})
      s = await c.recv_type("subscribed")
      assert s["id"] == 1 and s["topics"] == {"alert": 0, "dm": P.MIN_HZ, "drive": 20, "lead": 10}
      drive = await c.recv_type("state", topic="drive")
      assert drive["data"]["state"] in ("enabled", "disabled") and drive["seq"] >= 1
      await c.send({"t": "unsub", "v": 1, "topics": ["drive", "dm", "lead", "alert"]})
      assert (await c.recv_type("subscribed"))["topics"] == {}
      await c.close()
  run(main())


def test_unknown_topic_reported_valid_ones_applied():
  async def main():
    async with Bridge() as b:
      c = await b.client(b.token())
      await c.send({"t": "sub", "v": 1, "topics": {"drive": 1, "nope": 1}}, validate=False)
      err = await c.recv_type("error")
      assert err["code"] == "unknown_topic" and err["topics"] == ["nope"]
      assert (await c.recv_type("subscribed"))["topics"] == {"drive": 1}
  run(main())


@pytest.mark.parametrize("first,code,close", [
  ({"t": "sub", "v": 1, "topics": {"drive": 1}}, "auth_required", 4401),
  ({"t": "hello", "v": 1, "token": "wrong"}, "auth_failed", 4401),
  ({"t": "hello", "v": 2, "token": "x"}, "unsupported_version", 4426),
  ({"t": "nope", "v": 1}, "unknown_type", 4400),
  ({"t": "pair", "v": 1}, "bad_request", 4400),
])
def test_auth_errors_close(first, code, close):
  async def main():
    async with Bridge(scenario=None) as b:
      c = await b.client()
      await c.send(first, validate=False)
      frames, got = await c.expect_close()
      assert [f["code"] for f in frames] == [code] and got == close
  run(main())


def test_not_json_before_auth_closes():
  async def main():
    async with Bridge(scenario=None) as b:
      c = await b.client()
      c.send_frame(OP_TEXT, b"{nope")
      frames, got = await c.expect_close()
      assert frames[0]["code"] == "bad_request" and got == 4400
  run(main())


def test_failed_auth_backoff_per_address():
  async def main():
    async with Bridge(scenario=None) as b:
      token = b.token()
      c = await b.client()
      await c.send({"t": "hello", "v": 1, "token": "bad"})
      frames, _ = await c.expect_close()
      assert frames[0]["retry_after_ms"] == 1000
      c = await b.client()  # immediately again, even with a valid token: blocked
      frames, code = await c.expect_close()
      assert frames[0]["code"] == "auth_backoff" and code == 4429 and frames[0]["retry_after_ms"] > 0
      await asyncio.sleep(1.05)
      c = await b.client()
      await c.hello(token)
      assert b.server.stats["auth_failures"] == 1
  run(main())


def test_auth_timeout(monkeypatch):
  monkeypatch.setattr(P, "AUTH_TIMEOUT_S", 0.3)

  async def main():
    async with Bridge(scenario=None) as b:
      c = await b.client()
      frames, code = await c.expect_close()
      assert frames[0]["code"] == "auth_timeout" and code == 4408
  run(main())


def test_pairing_with_secret_then_hello_and_replay_refused():
  async def main():
    async with Bridge() as b:
      secret, _ = b.server.pairing.create()
      c = await b.client()
      await c.send({"t": "pair", "v": 1, "secret": secret, "label": "MG head unit", "app": "mg-utility"})
      paired = await c.recv_type("paired")
      assert paired["label"] == "MG head unit"
      assert b.store.get_json("TuxBridgeTokens")["tokens"][0]["sha256"] == hashlib.sha256(
        paired["token"].encode()).hexdigest()
      w = await c.hello(paired["token"])          # same connection
      assert w["session"]["token_id"] == paired["token_id"]
      c2 = await b.client()
      await c2.send({"t": "pair", "v": 1, "secret": secret})  # replayed secret
      frames, code = await c2.expect_close()
      assert frames[0]["code"] == "pairing_invalid" and code == 4401
  run(main())


def test_pairing_with_code_and_expired_secret():
  async def main():
    async with Bridge(scenario=None) as b:
      _, code = b.server.pairing.create()
      c = await b.client()
      await c.send({"t": "pair", "v": 1, "code": code})
      token = (await c.recv_type("paired"))["token"]
      await c.close()
      await (await b.client()).hello(token)        # and on a new connection
      secret, _ = b.server.pairing.create(ttl=0.05)
      await asyncio.sleep(0.1)
      c = await b.client()
      await c.send({"t": "pair", "v": 1, "secret": secret})
      frames, close = await c.expect_close()
      assert frames[0]["code"] == "pairing_invalid" and close == 4401
  run(main())


def test_max_clients_and_same_token_replaces():
  async def main():
    async with Bridge(scenario=None) as b:
      t1, t2, t3 = b.token("a"), b.token("b"), b.token("c")
      c1 = await b.client(t1)
      c2 = await b.client(t2)  # noqa: F841  (keep the connection open)
      c3 = await b.client()
      await c3.send({"t": "hello", "v": 1, "token": t3})
      frames, code = await c3.expect_close()
      assert frames[0]["code"] == "too_many_clients" and code == 4409
      c1b = await b.client(t1)                     # app restarted: replaces its old session
      frames, code = await c1.expect_close()
      assert frames[-1]["code"] == "replaced" and code == 4409
      await c1b.send({"t": "ping", "v": 1, "id": "x"})
      pong = await c1b.recv_type("pong")
      assert pong["id"] == "x" and len(b.server.sessions) == 2
  run(main())


def test_unauthenticated_connections_limited():
  async def main():
    async with Bridge(scenario=None) as b:
      idle = [await b.client() for _ in range(P.MAX_PENDING)]
      extra = RawClient()
      extra.reader, extra.writer = await asyncio.open_connection("127.0.0.1", b.port)
      assert await extra.reader.read() == b""  # dropped before the upgrade
      for c in idle:
        await c.close()
  run(main())


def test_request_rate_limit_then_close():
  async def main():
    async with Bridge(scenario=None) as b:
      c = await b.client(b.token())
      for _ in range(P.REQ_BURST + 3):
        await c.send({"t": "ping", "v": 1})
      frames, code = await c.expect_close()
      codes = [f.get("code") for f in frames if f["t"] == "error"]
      assert codes.count("rate_limited") == P.RATE_STRIKES and code == 4429
      assert sum(f["t"] == "pong" for f in frames) == P.REQ_BURST
  run(main())


def test_rate_limit_single_offence_keeps_connection():
  async def main():
    async with Bridge(scenario=None) as b:
      c = await b.client(b.token())
      for _ in range(P.REQ_BURST + 1):
        await c.send({"t": "ping", "v": 1})
      got = [await c.recv() for _ in range(P.REQ_BURST + 1)]
      assert [f["code"] for f in got if f["t"] == "error"] == ["rate_limited"]
      await asyncio.sleep(0.3)
      await c.send({"t": "ping", "v": 1})
      assert (await c.recv_type("pong"))["t"] == "pong"
  run(main())


def test_params_read_only():
  async def main():
    async with Bridge(scenario=None) as b:
      c = await b.client(b.token())
      await c.send({"t": "params.set", "v": 1, "id": 9, "key": "LongitudinalPersonality", "value": 2})
      err = await c.recv_type("error")
      assert (err["code"], err["id"]) == ("not_supported", 9)
      await c.send({"t": "params.get", "v": 1, "id": 7, "keys": ["LongitudinalPersonality", "IsMetric", "RecordFront"]})
      res = await c.recv_type("result")
      assert res["data"] == {"LongitudinalPersonality": 1, "IsMetric": True, "RecordFront": None}
      await c.send({"t": "params.get", "v": 1, "id": 8, "keys": ["GithubSshKeys"]}, validate=False)
      err = await c.recv_type("error")
      assert err["code"] == "not_allowed" and err["keys"] == ["GithubSshKeys"]
      await c.send({"t": "params.list", "v": 1, "id": 10})
      lst = (await c.recv_type("result"))["data"]["params"]
      assert {p["key"] for p in lst} == set(P.PARAMS_ALLOWLIST) and not any(p["writable"] for p in lst)
      await c.send({"t": "ping", "v": 1})            # still connected
      await c.recv_type("pong")
  run(main())


def test_bad_requests_after_auth_keep_connection():
  async def main():
    async with Bridge(scenario=None) as b:
      c = await b.client(b.token())
      for bad in ({"t": "sub", "v": 1, "topics": {"drive": -1}}, {"t": "sub", "v": 1, "topics": []},
                  {"t": "params.get", "v": 1, "keys": "IsMetric"}, {"t": "nope", "v": 1}, {"v": 1},
                  {"t": "ping", "v": 1, "id": True}, {"t": "hello", "v": 1, "token": "x"}):
        await c.send(bad, validate=False)
        err = await c.recv_type("error")
        assert err["code"] in ("bad_request", "unknown_type")
      c.send_frame(OP_TEXT, b"[1,2]")
      assert (await c.recv_type("error"))["code"] == "bad_request"
      c.send_frame(OP_BINARY, b"\x00")              # protocol-level: closes
      _, code = await c.expect_close()
      assert code == 1003
  run(main())


def test_liveness_timeout(monkeypatch):
  monkeypatch.setattr(P, "IDLE_TIMEOUT_S", 0.6)
  monkeypatch.setattr(P, "SERVER_PING_INTERVAL_S", 0.2)

  async def main():
    async with Bridge(scenario=None) as b:
      c = await b.client(b.token())
      # RawClient.recv answers WebSocket pings, which counts as liveness; don't read at all -> timeout
      await asyncio.sleep(1.0)
      frames, code = await c.expect_close()
      assert any(f.get("code") == "timeout" for f in frames) and code == 4408
  run(main())


def test_pings_keep_alive(monkeypatch):
  monkeypatch.setattr(P, "IDLE_TIMEOUT_S", 0.6)

  async def main():
    async with Bridge(scenario=None) as b:
      c = await b.client(b.token())
      for _ in range(5):
        await asyncio.sleep(0.25)
        await c.send({"t": "ping", "v": 1})
        await c.recv_type("pong")
  run(main())


def test_staleness_and_age():
  async def main():
    async with Bridge(scenario=None) as b:
      from tuxpilot.bridge.tests.test_context import feed
      import time
      feed(b.sm, time.monotonic(), services=("carState", "selfdriveState", "carControl"), v=12.0)
      c = await b.client(b.token())
      await c.send({"t": "sub", "v": 1, "topics": {"drive": 5}})
      first = await c.recv_type("state", topic="drive")
      assert first["stale"] is False and first["age_ms"] < 300 and first["data"]["v_ego"] == 12.0
      frames = [await c.recv_type("state", topic="drive") for _ in range(5)]
      assert frames[-1]["stale"] is True and frames[-1]["age_ms"] > 500
      assert len({f["seq"] for f in frames + [first]}) == 1  # same data, re-sent with a growing age
      assert all(b2["age_ms"] >= a["age_ms"] for a, b2 in itertools.pairwise(frames))
  run(main())


def test_rates_and_on_change():
  async def main():
    async with Bridge(scenario="alert") as b:
      c = await b.client(b.token())
      await c.send({"t": "sub", "v": 1, "topics": {"drive": 5, "alert": 0, "path": 20}})
      await c.recv_type("subscribed")
      loop = asyncio.get_running_loop()
      end = loop.time() + 3.0
      frames = []
      while loop.time() < end:
        f = await c.recv(1.0)
        if f["t"] == "state":
          frames.append(f)
      n = {t: sum(f["topic"] == t for f in frames) for t in ("drive", "alert", "path")}
      assert 12 <= n["drive"] <= 18, n    # 5 Hz
      assert 45 <= n["path"] <= 62, n     # 20 Hz
      alerts = [f["data"] for f in frames if f["topic"] == "alert"]
      assert all(a != b2 for a, b2 in itertools.pairwise(alerts))  # only on change
  run(main())


def test_quiet_change_pushes_context_immediately():
  async def main():
    async with Bridge(scenario="alert") as b:  # 6 s quiet=false, then a prompt alert (quiet=true)
      c = await b.client(b.token())
      await c.send({"t": "sub", "v": 1, "topics": {"context": 0.1}})
      loop = asyncio.get_running_loop()
      first = await c.recv_type("state", topic="context")
      t_first = loop.time()
      assert first["data"]["quiet"] is True  # startup (or no_data before the first deviceState)
      f = await c.recv_type("state", topic="context", wait_s=12)
      # at 0.1 Hz the next periodic frame would come 10 s after the first; this one is the quiet change
      assert f["data"]["quiet"] is False and loop.time() - t_first < 7.0
      f = await c.recv_type("state", topic="context", wait_s=12)
      assert (f["data"]["quiet"], f["data"]["quiet_reason"]) == (True, "alert")
  run(main())


def test_latest_value_wins_for_slow_client():
  async def main():
    async with Bridge() as b:
      c = await b.client(b.token())
      await c.send({"t": "sub", "v": 1, "topics": {"drive": 20, "path": 20, "lead": 20, "context": 2}})
      await c.recv_type("subscribed")
      session = b.server.sessions[0]
      session.wake.set = lambda: None   # sender never runs: as if stuck in drain()
      await asyncio.sleep(1.0)          # ~20 hub ticks
      assert session.due <= {"drive", "path", "lead", "context"}  # at most one pending frame per topic
  run(main())


class PinMismatch(Exception):
  pass


def check_pin(ws, pin: str) -> None:
  """What the app does right after the TLS handshake: SHA-256 of the server's DER certificate == QR cert_sha256."""
  der = ws.transport.get_extra_info("ssl_object").getpeercert(binary_form=True)
  if hashlib.sha256(der).hexdigest() != pin:
    raise PinMismatch("certificate does not match the pinned cert_sha256")


def test_tls_end_to_end_with_pinned_cert(tmp_path):
  """websockets (an independent client implementation) over TLS, pinning the certificate like the app does."""
  websockets = pytest.importorskip("websockets.asyncio.client")
  from tuxpilot.bridge.tests.helpers import client_ssl_context, validate_server
  from tuxpilot.bridge.tls import ensure_cert, fingerprints, server_context

  cert, key = ensure_cert(str(tmp_path))
  pin = fingerprints(cert)["cert_sha256"]

  async def main():
    async with Bridge(scenario="tour", ssl_ctx=server_context(cert, key), speed=4.0) as b:
      secret, _ = b.server.pairing.create()
      url = f"wss://127.0.0.1:{b.port}/v1"
      async with websockets.connect(url, ssl=client_ssl_context(), subprotocols=[P.PROTOCOL],
                                    server_hostname="tuxbridge.local") as ws:
        check_pin(ws, pin)
        await ws.send(json.dumps({"t": "pair", "v": 1, "secret": secret, "label": "e2e"}))
        token = json.loads(await ws.recv())["token"]
        await ws.send(json.dumps({"t": "hello", "v": 1, "token": token}))
        validate_server(json.loads(await ws.recv()))
        await ws.send(json.dumps({"t": "sub", "v": 1, "topics": dict.fromkeys(("drive", "alert", "lead", "path", "dm", "car", "device", "gps", "context"))}))
        topics = set()
        loop = asyncio.get_running_loop()
        end = loop.time() + 4
        while loop.time() < end:
          f = json.loads(await asyncio.wait_for(ws.recv(), 2))
          validate_server(f)
          if f["t"] == "state":
            topics.add(f["topic"])
        assert {"drive", "alert", "lead", "path", "dm", "car", "device", "gps", "context"} <= topics

      # a different pin (e.g. a spoofed hotspot client's cert) must be refused before anything is sent
      async with websockets.connect(url, ssl=client_ssl_context(), server_hostname="tuxbridge.local") as ws:
        with pytest.raises(PinMismatch):
          check_pin(ws, "0" * 64)

      # plain ws:// against the TLS port fails
      from websockets.exceptions import WebSocketException
      with pytest.raises((WebSocketException, OSError, EOFError, TimeoutError)):
        async with websockets.connect(f"ws://127.0.0.1:{b.port}/v1", open_timeout=2):
          pass
  run(main())


def test_server_close_frames_have_reason_codes():
  async def main():
    async with Bridge(scenario=None) as b:
      c = await b.client()
      await b.server.stop()
      _, code = await c.expect_close()
      assert code == 1001
  run(main())


def test_wrong_path_gets_404():
  async def main():
    async with Bridge(scenario=None) as b:
      c = await RawClient().connect(b.port, handshake=False)
      assert await c.handshake(path="/v2") == 404
  run(main())

