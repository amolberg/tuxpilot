"""v1.1 settings writes over real sockets: the feature flag, the session close when "allow changes" is switched,
onroad gating (incl. unknown onroad state), errors that keep the connection open, the per-client write rate limit
(no strike), read-back, params.list `writable`/`reason`/`unit`, and v1.0 behaviour with writes off. Every frame is
validated against the generated schema (helpers.RawClient)."""
import asyncio

import pytest

from tuxpilot.bridge.tests.helpers import Bridge, run
from tuxpilot.bridge import protocol as P
from tuxpilot.tests.fake_params import FakeParams

INITIAL = {"QuietMode": False, "IsMetric": True, "LongitudinalPersonality": 1, "IsLdwEnabled": True,
           "MaxTimeOffroad": 1800, "Mads": False, "AlwaysOnDM": False}


def fparams(writes=True, **extra):
  return FakeParams({P.WRITES_KEY: writes, **INITIAL, **extra})


async def until(pred, wait_s=3.0):
  end = asyncio.get_running_loop().time() + wait_s
  while not pred():
    assert asyncio.get_running_loop().time() < end, "condition not reached"
    await asyncio.sleep(0.02)


async def onroad_known(b, want):
  await until(lambda: b.server.onroad_now() is want)


async def set_(c, key, value, msg_id=1):
  valid = key in P.PARAMS_ALLOWLIST and isinstance(value, (bool, int))  # schema-valid request: validate it too
  await c.send({"t": "params.set", "v": 1, "id": msg_id, "key": key, "value": value}, validate=valid)
  return await _reply(c)


async def _reply(c):
  while True:
    f = await c.recv(3)
    if f["t"] in ("result", "error"):
      return f


def test_welcome_feature_flag():
  async def main():
    for writes, features in ((True, ["state", "params.read", "params.write"]), (False, ["state", "params.read"])):
      async with Bridge(scenario=None, params=fparams(writes)) as b:
        c = await b.client()
        assert (await c.hello(b.token()))["features"] == features
        await c.close()
    async with Bridge(scenario=None) as b:  # no write support at all (like v1.0)
      c = await b.client()
      assert (await c.hello(b.token()))["features"] == ["state", "params.read"]
  run(main())


def test_write_offroad_reads_back_and_logs(caplog):
  async def main():
    async with Bridge(scenario="offroad", params=fparams()) as b:
      await onroad_known(b, False)
      c = await b.client(b.token("MG4 head unit"))
      with caplog.at_level("INFO", logger="tuxbridge"):
        r = await set_(c, "MaxTimeOffroad", 120, 9)
      assert r == {"t": "result", "v": 1, "id": 9, "ok": True, "data": {"key": "MaxTimeOffroad", "value": 120}}
      assert b.params.get("MaxTimeOffroad") == 120
      assert "params.set by 'MG4 head unit'" in caplog.text and "MaxTimeOffroad 1800 -> 120" in caplog.text
      await c.send({"t": "params.get", "v": 1, "id": 2, "keys": ["MaxTimeOffroad"]})
      assert (await c.recv_type("result"))["data"] == {"MaxTimeOffroad": 120}
  run(main())


def test_onroad_live_ok_offroad_refused():
  async def main():
    async with Bridge(scenario="drive", params=fparams()) as b:
      await onroad_known(b, True)
      c = await b.client(b.token())
      r = await set_(c, "QuietMode", True)
      assert r["t"] == "result" and r["data"] == {"key": "QuietMode", "value": True}
      await asyncio.sleep(P.WRITE_INTERVAL_S)
      r = await set_(c, "IsLdwEnabled", False, 2)
      assert (r["t"], r["code"], r["id"]) == ("error", "not_writable_onroad", 2)
      assert b.params.get("IsLdwEnabled") is True
      await c.send({"t": "ping", "v": 1})                      # still connected
      await c.recv_type("pong")
  run(main())


def test_unknown_onroad_state_counts_as_onroad(monkeypatch):
  async def main():
    async with Bridge(scenario=None, params=fparams()) as b:     # no deviceState at all
      assert b.server.onroad_now() is None
      c = await b.client(b.token())
      assert (await set_(c, "IsLdwEnabled", False))["code"] == "not_writable_onroad"
      await asyncio.sleep(P.WRITE_INTERVAL_S)
      assert (await set_(c, "IsMetric", False))["t"] == "result"  # live keys still work
    monkeypatch.setattr(P, "DEVICE_FRESH_S", 0.3)
    async with Bridge(scenario="offroad", params=fparams()) as b:  # deviceState stops: offroad -> unknown
      await onroad_known(b, False)
      b.world.command("pause")
      await onroad_known(b, None)
      c = await b.client(b.token())
      assert (await set_(c, "IsLdwEnabled", False))["code"] == "not_writable_onroad"
      lst = await list_(c)
      assert lst["IsLdwEnabled"]["writable"] is False and lst["IsLdwEnabled"]["reason"] == "onroad"
  run(main())


async def list_(c):
  await c.send({"t": "params.list", "v": 1, "id": 77})
  return {p["key"]: p for p in (await c.recv_type("result"))["data"]["params"]}


def test_params_list_writable_reason_unit():
  async def main():
    async with Bridge(scenario="drive", params=fparams(AlwaysOnDMLock=True)) as b:
      await onroad_known(b, True)
      c = await b.client(b.token())
      lst = await list_(c)
      assert set(lst) == set(P.PARAMS_ALLOWLIST)
      for key, e in lst.items():
        spec = P.PARAMS_ALLOWLIST[key]
        if spec.read_only or spec.lock_key == "AlwaysOnDMLock":
          assert (e["writable"], e["reason"]) == (False, "locked"), key
        elif spec.when == "live":
          assert e["writable"] is True and "reason" not in e, key
        else:
          assert (e["writable"], e["reason"]) == (False, "onroad"), key
        assert e.get("unit") == spec.unit
      assert lst["BlinkerMinLateralControlSpeed"]["unit"] == "speed" and lst["MaxTimeOffroad"]["unit"] == "min"
      assert lst["BlinkerMinLateralControlSpeed"]["min"] == 0 and lst["BlinkerMinLateralControlSpeed"]["max"] == 130
    async with Bridge(scenario="offroad", params=fparams()) as b:
      await onroad_known(b, False)
      c = await b.client(b.token())
      lst = await list_(c)
      assert all(e["writable"] for k, e in lst.items() if k != "Mads") and lst["Mads"]["reason"] == "locked"
  run(main())


def test_errors_keep_the_connection_open():
  async def main():
    async with Bridge(scenario="offroad", params=fparams(AlwaysOnDMLock=True)) as b:
      await onroad_known(b, False)
      c = await b.client(b.token())
      cases = [("SshEnabled", True, "not_allowed"), ("TuxBridgeWrites", False, "not_allowed"),
               ("AlwaysOnDM", True, "locked"), ("Mads", True, "locked"),
               ("LongitudinalPersonality", True, "invalid_value"), ("LongitudinalPersonality", 3, "invalid_value"),
               ("QuietMode", 1, "invalid_value"), ("MaxTimeOffroad", 1801, "invalid_value")]
      for i, (key, value, code) in enumerate(cases):
        r = await set_(c, key, value, i)
        assert (r["t"], r["code"], r["id"]) == ("error", code, i), (key, value, r)
        if code == "not_allowed":
          assert r["keys"] == [key]
        await asyncio.sleep(0.11)  # stay under the 10 frames/s request limit
      await c.send({"t": "params.set", "v": 1, "key": "QuietMode"}, validate=False)
      assert (await _reply(c))["code"] == "bad_request"
      assert b.params.get("SshEnabled") is None and b.params.get("Mads") is False and b.params.get("AlwaysOnDM") is False
      await c.send({"t": "ping", "v": 1})
      await c.recv_type("pong")
  run(main())


def test_write_rate_limit_is_not_a_strike(monkeypatch):
  monkeypatch.setattr(P, "WRITE_INTERVAL_S", 2.0)  # 1 s in production; longer here so a loaded PC can't race it
  async def main():
    async with Bridge(scenario="offroad", params=fparams()) as b:
      await onroad_known(b, False)
      token = b.token()
      c = await b.client(token)
      assert (await set_(c, "QuietMode", True, 0))["t"] == "result"
      for i in range(1, 6):            # 5 more within the interval: refused, never closed (5 > RATE_STRIKES)
        r = await set_(c, "QuietMode", False, i)
        assert r["code"] == "write_rate_limited" and 0 < r["retry_after_ms"] <= 2000, r
      assert b.params.get("QuietMode") is True
      await c.send({"t": "ping", "v": 1})
      await c.recv_type("pong")
      c2 = await b.client(token)       # a reconnect with the same token doesn't reset the limit
      r = await set_(c2, "QuietMode", False, 7)
      assert r["code"] == "write_rate_limited"
      await asyncio.sleep(r["retry_after_ms"] / 1000 + 0.05)
      assert (await set_(c2, "QuietMode", False, 8))["data"]["value"] is False
      other = await b.client(b.token("second screen"))  # per client: another token isn't limited by this one
      assert (await set_(other, "IsMetric", False, 9))["t"] == "result"
  run(main())


class StuckParams(FakeParams):
  """Writes to QuietMode don't stick once `frozen` is set (another writer, a full disk, ...)."""
  frozen = False

  def put(self, key, value, block=False):
    if not (self.frozen and key == "QuietMode"):
      super().put(key, value, block)


def test_read_back_mismatch_over_the_wire():
  async def main():
    p = StuckParams({P.WRITES_KEY: True, **INITIAL})
    p.frozen = True
    async with Bridge(scenario="offroad", params=p) as b:
      await onroad_known(b, False)
      c = await b.client(b.token())
      r = await set_(c, "QuietMode", True)
      assert r["code"] == "write_failed" and "read back false" in r["msg"]
      await c.send({"t": "ping", "v": 1})
      await c.recv_type("pong")
  run(main())


def test_switching_allow_changes_closes_sessions_with_1001():
  async def main():
    p = fparams(writes=False)
    async with Bridge(scenario="offroad", params=p) as b:
      await onroad_known(b, False)
      token = b.token()
      c = await b.client(token)
      assert (await set_(c, "QuietMode", True))["code"] == "not_supported"   # v1.0 behaviour while off
      p.put_bool(P.WRITES_KEY, True)
      frames, code = await c.expect_close(3)
      assert code == 1001 and not [f for f in frames if f["t"] == "error"]
      c = await b.client()
      assert "params.write" in (await c.hello(token))["features"]
      assert (await set_(c, "QuietMode", True))["t"] == "result"
      p.put_bool(P.WRITES_KEY, False)
      # writes stop at once, even before the session is closed: every write re-reads the switch
      await c.send({"t": "params.set", "v": 1, "id": 2, "key": "QuietMode", "value": False})
      frames, code = await c.expect_close(3)
      assert code == 1001
      assert [f["code"] for f in frames if f["t"] == "error"] in ([], ["not_supported"])
      assert not [f for f in frames if f["t"] == "result"]
      assert b.params.get("QuietMode") is True
      c = await b.client()
      assert (await c.hello(token))["features"] == ["state", "params.read"]
  run(main())


def test_writes_off_is_v1_0_behaviour():
  async def main():
    async with Bridge(scenario="offroad", params=fparams(writes=False)) as b:
      await onroad_known(b, False)
      c = await b.client(b.token())
      r = await set_(c, "LongitudinalPersonality", 2, 9)
      assert (r["code"], r["id"]) == ("not_supported", 9)
      lst = await list_(c)
      assert not any(e["writable"] for e in lst.values())
      assert {e["reason"] for e in lst.values()} == {"writes_disabled", "locked"}
      v10_fields = {"key", "type", "when", "label", "value", "writable"}
      assert all(v10_fields <= set(e) for e in lst.values())
      assert b.params.get("LongitudinalPersonality") == 1
  run(main())


@pytest.mark.parametrize("key", [k for k, s in P.PARAMS_ALLOWLIST.items() if not s.read_only])
def test_every_writable_key_over_the_wire_offroad(key):
  async def main():
    async with Bridge(scenario="offroad", params=fparams()) as b:
      await onroad_known(b, False)
      c = await b.client(b.token())
      spec = P.PARAMS_ALLOWLIST[key]
      value = True if spec.type == "bool" else spec.maximum
      r = await set_(c, key, value)
      assert r["t"] == "result" and r["data"] == {"key": key, "value": value}
      assert b.params.get(key) == value
  run(main())
