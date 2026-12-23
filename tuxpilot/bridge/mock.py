#!/usr/bin/env python3
"""PC mock of tuxbridged: the exact same `tuxpilot.bridge.v1` server, fed by a recorded route or a synthetic
scenario instead of the car. For app development; no comma device needed. Quick start: docs/tuxpilot/bridge/MOCK.md

  python -m tuxpilot.bridge.mock                                  # synthetic "tour" scenario, TLS, 127.0.0.1:8473
  python -m tuxpilot.bridge.mock --scenario lane_change --interactive
  python -m tuxpilot.bridge.mock --route 73d49d6e14131585/00000122--524c127afa/20:26 --speed 2
  python -m tuxpilot.bridge.mock --host 0.0.0.0 ...               # reachable from a phone/head unit on the LAN

INSECURE dev options (mock only, refused on a comma device): --insecure-no-tls (plain ws://) and --dev-token
(a fixed token accepted without pairing).
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import threading
import time
from collections.abc import Callable

from tuxpilot.tools import _env  # noqa: F401  (sys.path: openpilot + opendbc without a build)


def on_comma_device() -> bool:
  if os.path.exists("/AGNOS") or os.path.isfile("/TICI"):
    return True
  try:
    from openpilot.common.hardware import PC
    return not PC
  except Exception:
    return False


def build_parser() -> argparse.ArgumentParser:
  from tuxpilot.bridge.pair import default_mock_state_dir
  from tuxpilot.bridge.protocol import PORT
  from tuxpilot.bridge.synthetic import SCENARIOS
  p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  src = p.add_mutually_exclusive_group()
  src.add_argument("--route", nargs="+", metavar="LOG",
                   help="replay rlog/qlog files, directories or public route ids (dongle/route[/segments][/q])")
  src.add_argument("--scenario", default=None, choices=sorted(SCENARIOS), help="synthetic scenario (default: tour)")
  p.add_argument("--speed", type=float, default=1.0, help="playback speed factor (route and scenario)")
  p.add_argument("--no-loop", action="store_true", help="stop at the end of the route instead of looping")
  p.add_argument("--interactive", action="store_true", help="read scenario commands from stdin (type help)")
  p.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1; 0.0.0.0 = all, mock only)")
  p.add_argument("--port", type=int, default=PORT, help="0 = pick a free port")
  p.add_argument("--state-dir", default=default_mock_state_dir(), help="cert, tokens, pairing (default %(default)s)")
  p.add_argument("--cache-dir", default=None, help="log download cache (default $TUXPILOT_CACHE or ~/.cache/tuxpilot)")
  p.add_argument("--pairing-ttl", type=float, default=600.0, help="validity of the pairing printed at start (s)")
  p.add_argument("--insecure-no-tls", action="store_true", help="INSECURE: plain ws:// instead of wss://")
  p.add_argument("--dev-token", default=None, help="INSECURE: also accept this fixed token without pairing")
  p.add_argument("--params", default=None,
                 help="JSON object of initial allowlisted param values (values the app wrote, kept in the state dir, win)")
  p.add_argument("--allow-writes", action="store_true",
                 help="switch on \"allow changes\": params.set works (v1.1); values are kept in <state-dir>/params.json")
  p.add_argument("--reset-params", action="store_true", help="forget the values the app wrote (delete params.json)")
  p.add_argument("--quiet-log", action="store_true", help="only warnings on stderr")
  p.add_argument("--port-file", default=None, help="write the bound port here once listening (for scripts/tests)")
  return p


DEFAULT_PARAMS = {"LongitudinalPersonality": 1, "IsMetric": True, "ShowDebugInfo": False, "IsLdwEnabled": True,
                  "AlwaysOnDM": False, "OpenpilotEnabledToggle": True, "RecordFront": False, "QuietMode": False,
                  "GreenLightAlert": False, "LeadDepartAlert": False, "BlinkerPauseLateralControl": 0,
                  "BlinkerMinLateralControlSpeed": 20, "BlinkerLateralReengageDelay": 0,
                  "RoadEdgeLaneChangeEnabled": False, "MaxTimeOffroad": 1800, "Mads": False}


def writes_command(line: str) -> bool | None:
  """`writes on` / `writes off` (interactive): the "allow changes" switch. None if the line is something else."""
  parts = line.split()
  if len(parts) == 2 and parts[0] == "writes" and parts[1] in ("on", "off"):
    return parts[1] == "on"
  return None


def _stdin_commands(loop: asyncio.AbstractEventLoop, queue: asyncio.Queue) -> None:
  for line in sys.stdin:
    loop.call_soon_threadsafe(queue.put_nowait, line)


async def run(args, stop: asyncio.Event, ready: Callable | None = None) -> None:
  import json

  from tuxpilot.bridge.auth import Pairing
  from tuxpilot.bridge.hub import Hub
  from tuxpilot.bridge.pair import pairing_payload
  from tuxpilot.bridge.protocol import WRITES_KEY
  from tuxpilot.bridge.server import BridgeServer
  from tuxpilot.bridge.settings import JsonParams, SettingsWriter
  from tuxpilot.bridge.source import FeedSM
  from tuxpilot.bridge.store import JsonFileStore
  from tuxpilot.bridge.tls import ensure_cert, fingerprints, server_context, short_fingerprint

  say = (lambda *a: None) if args.quiet_log else (lambda *a: print(*a, file=sys.stderr, flush=True))
  store = JsonFileStore(args.state_dir)
  cert, key = ensure_cert(args.state_dir)
  fp = fingerprints(cert)
  ssl_ctx = None if args.insecure_no_tls else server_context(cert, key)
  params = JsonParams(args.state_dir, dict(DEFAULT_PARAMS, **(json.loads(args.params) if args.params else {})))
  if args.reset_params:
    try:
      os.unlink(params.path)
    except FileNotFoundError:
      pass
  params.defaults[WRITES_KEY] = bool(args.allow_writes)  # in memory only, never in params.json

  sm = FeedSM()
  hub = Hub(sm, {"op_version": "mock", "branch": "mock"})
  srv = BridgeServer(hub, store, ssl_ctx, read_param=params.get, mock=True, dev_token=args.dev_token,
                     settings=SettingsWriter(params))
  port = await srv.start(args.host, args.port)
  if args.port_file:
    with open(args.port_file + ".tmp", "w") as f:  # noqa: ASYNC230  (once, at startup)
      f.write(str(port))
    os.replace(args.port_file + ".tmp", args.port_file)

  scheme = "ws" if args.insecure_no_tls else "wss"
  secret, code = Pairing(store).create(args.pairing_ttl)
  host_shown = args.host if args.host not in ("0.0.0.0", "::") else "<this PC's LAN IP>"
  say(f"tuxbridge mock: {scheme}://{host_shown}:{port}/v1  ({'NO TLS - INSECURE' if ssl_ctx is None else 'TLS'})")
  say(f"  cert_sha256 {fp['cert_sha256']}  ({short_fingerprint(fp['cert_sha256'])})")
  say(f"  pairing (valid {args.pairing_ttl:.0f} s, one use): " +
      f"{json.dumps(pairing_payload(host_shown, port, fp['cert_sha256'], secret), separators=(',', ':'))}")
  say(f"  pairing code: {code}    new pairing: python -m tuxpilot.bridge.pair --state-dir {args.state_dir}")
  if args.dev_token:
    say(f"  INSECURE dev token accepted: {args.dev_token}")
  say(f"  settings changes (params.set): {'ALLOWED' if args.allow_writes else 'off (--allow-writes)'}; " +
      f"values in {params.path}")

  tasks = []
  if args.route:
    from tuxpilot.bridge.replay import LogReplay
    replay = LogReplay(args.route, args.speed, not args.no_loop, args.cache_dir, log=say)
    say(f"  source: replay of {len(replay.paths)} log file(s) at {args.speed}x")

    async def feeder():
      await replay.run(sm, stop)
      if args.no_loop:
        stop.set()
    tasks.append(asyncio.ensure_future(feeder()))
    before = None
  else:
    from tuxpilot.bridge.synthetic import World
    world = World(args.scenario or "tour")
    t_start = time.monotonic()
    say(f"  source: synthetic scenario '{world.scenario}' ({world.cycle:.0f} s cycle) at {args.speed}x")

    def before():
      now = time.monotonic()
      world.step(sm, (now - t_start) * args.speed, now)

    if args.interactive:
      from tuxpilot.bridge.synthetic import COMMANDS
      queue: asyncio.Queue = asyncio.Queue()
      threading.Thread(target=_stdin_commands, args=(asyncio.get_running_loop(), queue), daemon=True).start()
      say(COMMANDS + "\n  writes on|off            the \"allow changes\" switch (connected apps reconnect)")

      async def commands():
        while not stop.is_set():
          line = await queue.get()
          on = writes_command(line)
          if on is not None:
            params.defaults[WRITES_KEY] = on
            say(f"settings changes {'allowed' if on else 'off'}")
            continue
          say(world.command(line))
      tasks.append(asyncio.ensure_future(commands()))

  if ready is not None:
    ready(port, fp, secret, code)
  try:
    await srv.hub_loop(stop, before)
  finally:
    for t in tasks:
      t.cancel()
    await srv.stop()


def main(argv=None) -> int:
  args = build_parser().parse_args(argv)
  if on_comma_device():
    print("error: the mock must not run on a comma device (use tuxbridged)", file=sys.stderr)
    return 2
  if args.insecure_no_tls or args.dev_token:
    print("WARNING: insecure dev options are on (" + ", ".join(
      n for n, on in (("--insecure-no-tls", args.insecure_no_tls), ("--dev-token", args.dev_token)) if on) +
      "). Never use them outside development.", file=sys.stderr)
  logging.basicConfig(level=logging.WARNING if args.quiet_log else logging.INFO, format="%(message)s")

  async def _main():
    import signal
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
      loop.add_signal_handler(sig, stop.set)
    await run(args, stop)

  asyncio.run(_main())
  return 0


if __name__ == "__main__":
  sys.exit(main())
