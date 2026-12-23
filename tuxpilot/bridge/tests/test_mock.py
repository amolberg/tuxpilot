"""The PC mock and the pairing CLI: as separate processes (like an app developer runs them), the insecure dev mode,
route replay, and the ASCII QR code (decoded back with openpilot's own QR decoder)."""
import asyncio
import json
import os
import signal
import ssl
import subprocess
import sys
import time

import numpy as np
import pytest

from tuxpilot.bridge.tests.helpers import CACHE_ROUTE, RawClient, client_ssl_context, run
from tuxpilot.bridge import mock
from tuxpilot.bridge.qr import _qrcode, matrix, to_ascii

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
ENV = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, (REPO, os.environ.get("PYTHONPATH"))))}


def _py(*args, **kw):
  return subprocess.run([sys.executable, *args], cwd=REPO, env=ENV, capture_output=True, text=True, timeout=60, **kw)


def test_mock_and_pair_cli_end_to_end(tmp_path):
  state, port_file = tmp_path / "state", tmp_path / "port"
  proc = subprocess.Popen([sys.executable, "-m", "tuxpilot.bridge.mock", "--scenario", "tour", "--speed", "4",
                           "--port", "0", "--port-file", str(port_file), "--state-dir", str(state), "--quiet-log"],
                          cwd=REPO, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
  try:
    for _ in range(200):
      if port_file.exists() or proc.poll() is not None:
        break
      time.sleep(0.05)
    assert port_file.exists(), proc.stderr.read() if proc.poll() is not None else "mock didn't start"
    port = int(port_file.read_text())
    out = _py("-m", "tuxpilot.bridge.pair", "--state-dir", str(state), "--json", "--port", str(port))
    assert out.returncode == 0, out.stderr
    info = json.loads(out.stdout)
    payload = info["payload"]
    assert set(payload) == {"v", "host", "port", "cert_sha256", "pairing_secret"} and payload["port"] == port

    async def client():
      c = await RawClient().connect(port, ssl_ctx=client_ssl_context())
      import hashlib
      der = c.writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
      assert hashlib.sha256(der).hexdigest() == payload["cert_sha256"]
      await c.send({"t": "pair", "v": 1, "secret": payload["pairing_secret"], "label": "cli-test"})
      token = (await c.recv_type("paired"))["token"]
      await c.hello(token)
      await c.send({"t": "sub", "v": 1, "topics": {"context": 2, "drive": 5}})
      await c.recv_type("state", topic="context")
      await c.recv_type("state", topic="drive", wait_s=10)  # tour starts offroad (8 s / 4)
      await c.close()
    run(client())
    listed = _py("-m", "tuxpilot.bridge.pair", "--state-dir", str(state), "--list")
    assert '"label": "cli-test"' in listed.stdout
    assert "revoked 1 token" in _py("-m", "tuxpilot.bridge.pair", "--state-dir", str(state), "--unpair-all").stdout
  finally:
    proc.send_signal(signal.SIGTERM)
    try:
      proc.wait(10)
    except subprocess.TimeoutExpired:
      proc.kill()
      proc.wait()
  assert proc.returncode == 0


def _args(*extra):
  return mock.build_parser().parse_args(["--port", "0", "--quiet-log", *extra])


def test_insecure_dev_mode_in_process(tmp_path):
  async def main():
    stop = asyncio.Event()
    ready = asyncio.get_running_loop().create_future()
    args = _args("--insecure-no-tls", "--dev-token", "devtoken", "--state-dir", str(tmp_path), "--scenario", "drive")
    task = asyncio.ensure_future(mock.run(args, stop, lambda port, *rest: ready.set_result(port)))
    port = await asyncio.wait_for(ready, 10)
    c = await RawClient().connect(port)                     # plain ws://
    w = await c.hello("devtoken")
    assert w["session"]["token_id"] == "dev" and w["device"]["mock"] is True
    await c.send({"t": "sub", "v": 1, "topics": {"drive": 10}})
    assert (await c.recv_type("state", topic="drive"))["data"]["enabled"] is True
    await c.close()
    stop.set()
    await task
  run(main())


def test_tls_mock_refuses_plain_client(tmp_path):
  async def main():
    stop = asyncio.Event()
    ready = asyncio.get_running_loop().create_future()
    task = asyncio.ensure_future(mock.run(_args("--state-dir", str(tmp_path)), stop,
                                          lambda port, *rest: ready.set_result(port)))
    port = await asyncio.wait_for(ready, 10)
    c = RawClient()
    c.reader, c.writer = await asyncio.open_connection("127.0.0.1", port)
    with pytest.raises((asyncio.IncompleteReadError, ConnectionError, asyncio.TimeoutError)):
      await c.handshake()
    with pytest.raises(ssl.SSLError):                        # and TLS without the right cert still works only
      ctx = ssl.create_default_context()                     # with pinning, not with the system CAs
      await asyncio.open_connection("127.0.0.1", port, ssl=ctx, server_hostname="tuxbridge.local")
    stop.set()
    await task
  run(main())


SEG = os.path.join(CACHE_ROUTE, "23", "rlog.zst")


@pytest.mark.skipif(not os.path.exists(SEG), reason="MG4 route not cached")
def test_replay_mode(tmp_path):
  async def main():
    stop = asyncio.Event()
    ready = asyncio.get_running_loop().create_future()
    args = _args("--route", SEG, "--speed", "5", "--insecure-no-tls", "--dev-token", "t", "--state-dir", str(tmp_path))
    task = asyncio.ensure_future(mock.run(args, stop, lambda port, *rest: ready.set_result(port)))
    port = await asyncio.wait_for(ready, 10)
    c = await RawClient().connect(port)
    await c.hello("t")
    await c.send({"t": "sub", "v": 1, "topics": {"drive": 10, "path": 10, "lead": 10, "device": 1, "context": 1}})
    got = set()
    loop = asyncio.get_running_loop()
    end = loop.time() + 6
    while loop.time() < end and got != {"drive", "path", "lead", "device", "context"}:
      f = await c.recv(5)
      if f["t"] == "state":
        got.add(f["topic"])
        if f["topic"] == "drive":
          assert f["data"]["gear"] == "drive"
    assert got == {"drive", "path", "lead", "device", "context"}
    await c.close()
    stop.set()
    await task
  run(main())


def test_qr_roundtrip_with_openpilot_decoder():
  payload = json.dumps({"v": 1, "host": "192.168.43.1", "port": 8473, "cert_sha256": "ab" * 32,
                        "pairing_secret": "Qm9vdHN0cmFwU2VjcmV0MT"}, separators=(",", ":"))
  modules = matrix(payload)
  assert _qrcode().decode_matrix(np.array(modules, dtype=bool)) == payload
  # the ASCII rendering itself: rebuild an image from the half blocks and decode it like a camera would
  art = to_ascii(modules, border=4, dark_terminal=True)
  rows = []
  for line in art.split("\n"):
    top = [ch in "█▀" for ch in line]
    bot = [ch in "█▄" for ch in line]
    rows += [top, bot]
  light = np.array(rows, dtype=bool)                         # dark terminal: printed = light module
  gray = np.repeat(np.repeat(np.where(light, 255, 0).astype(np.uint8), 8, axis=0), 8, axis=1)
  assert _qrcode().decode(gray) == payload
  assert "raylib_nb" not in sys.modules                      # the import stand-in doesn't leak


def test_pair_cli_text_output(tmp_path):
  out = _py("-m", "tuxpilot.bridge.pair", "--state-dir", str(tmp_path), "--host", "10.0.0.5")
  assert out.returncode == 0, out.stderr
  assert '"host":"10.0.0.5"' in out.stdout and "Code (type it" in out.stdout and "█" in out.stdout


def test_scenario_commands_reach_every_quiet_reason():
  from tuxpilot.bridge.hub import Hub
  from tuxpilot.bridge.source import FeedSM
  from tuxpilot.bridge.synthetic import COMMANDS, SCENARIOS, World
  clock = [0.0]
  sm = FeedSM(clock=lambda: clock[0])
  hub = Hub(sm, clock=lambda: clock[0])
  world = World("drive")
  reasons = set()

  def go(seconds):
    for _ in range(int(seconds * 20)):
      clock[0] += 0.05
      world.step(sm, clock[0], clock[0])
      hub.update(set())
      reasons.add(hub.context.quiet_reason)

  go(6)
  for cmd, secs in (("alert critical", 1), ("alert off", 1), ("dm 2", 1), ("autoalerts off", 0), ("dm 1", 1),
                    ("dm 0", 1), ("lc starting left", 1), ("lc off", 1), ("disengage", 1), ("resume", 6), ("pause", 3),
                    ("resume", 1)):
    assert world.command(cmd) != COMMANDS, cmd
    go(secs)
  assert {"startup", "alert", "dm_warning", "lane_change", "takeover", "no_data", None} <= reasons
  assert world.command("bogus 1") == COMMANDS
  for name in SCENARIOS:  # every scenario runs a full cycle without errors
    w = World(name)
    s = FeedSM(clock=lambda: clock[0])
    for i in range(int(w.cycle * 4)):
      w.step(s, i * 0.25, clock[0] + i * 0.25)


def _mock_session(tmp_path, *extra):
  """A coroutine function that starts the mock in-process (plain ws, dev token `dt`): (stop event, task, port)."""
  async def start():
    stop = asyncio.Event()
    ready = asyncio.get_running_loop().create_future()
    args = _args("--insecure-no-tls", "--dev-token", "dt", "--state-dir", str(tmp_path), *extra)
    task = asyncio.ensure_future(mock.run(args, stop, lambda port, *rest: ready.set_result(port)))
    port = await asyncio.wait_for(ready, 10)
    return stop, task, port
  return start


async def _set(c, key, value):
  await c.send({"t": "params.set", "v": 1, "id": 1, "key": key, "value": value})
  while True:
    f = await c.recv(3)
    if f["t"] in ("result", "error"):
      return f


def test_mock_allow_writes_keeps_values_in_state_dir(tmp_path):
  async def main():
    start = _mock_session(tmp_path, "--scenario", "offroad", "--allow-writes")
    stop, task, port = await start()
    c = await RawClient().connect(port)
    assert "params.write" in (await c.hello("dt"))["features"]
    await asyncio.sleep(0.3)                                # first deviceState (offroad) must have arrived
    r = await _set(c, "MaxTimeOffroad", 90)
    assert r["t"] == "result" and r["data"] == {"key": "MaxTimeOffroad", "value": 90}
    await c.close()
    stop.set()
    await task
    assert json.loads((tmp_path / "params.json").read_text()) == {"MaxTimeOffroad": 90}

    stop, task, port = await _mock_session(tmp_path, "--scenario", "drive")()   # restart, writes off
    c = await RawClient().connect(port)
    assert "params.write" not in (await c.hello("dt"))["features"]
    await c.send({"t": "params.get", "v": 1, "keys": ["MaxTimeOffroad", "QuietMode"]})
    assert (await c.recv_type("result"))["data"] == {"MaxTimeOffroad": 90, "QuietMode": False}
    assert (await _set(c, "QuietMode", True))["code"] == "not_supported"
    await c.close()
    stop.set()
    await task

    stop, task, port = await _mock_session(tmp_path, "--reset-params")()
    c = await RawClient().connect(port)
    await c.hello("dt")
    await c.send({"t": "params.get", "v": 1, "keys": ["MaxTimeOffroad"]})
    assert (await c.recv_type("result"))["data"] == {"MaxTimeOffroad": 1800}
    await c.close()
    stop.set()
    await task
  run(main())


def test_mock_writes_command():
  assert mock.writes_command("writes on") is True and mock.writes_command(" writes  off\n") is False
  assert mock.writes_command("writes") is None and mock.writes_command("offroad") is None
