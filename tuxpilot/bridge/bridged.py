#!/usr/bin/env python3
"""tuxbridged: the on-device bridge process (started by manager when the param TuxBridgeEnabled is on).

Observe-only towards the car: it subscribes to cereal services with conflated SubMasters and serves them as
`tuxpilot.bridge.v1` over TLS WebSocket on the Wi-Fi/hotspot address only. No PubMaster, no CAN, no panda. It writes
Params only through store.py (its own TuxBridgeTokens / TuxBridgePairing) and, while the owner has switched on
"allow changes" (TuxBridgeWrites), through settings.py (the allowlisted settings, protocol v1.1).

Enable on the device (SSH):  echo -n 1 > /data/params/d/TuxBridgeEnabled   (manager starts it within a second)
Pair a head unit:            python -m tuxpilot.bridge.pair
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal

from tuxpilot.bridge.protocol import PORT

log = logging.getLogger("tuxbridge")

REBIND_CHECK_S = 5.0
STATE_DIRNAME = "tuxbridge"


def params_root(params) -> str:
  """/data/params on the device (the parent of the `d` key directory)."""
  return os.path.dirname(params.get_param_path().rstrip("/"))


def state_dir(params) -> str:
  """TLS key + cert live here (next to the params dir, persistent, never in git)."""
  return os.path.join(params_root(params), STATE_DIRNAME)


def device_info(params) -> dict:
  def s(key):
    try:
      v = params.get(key)
    except Exception:
      return ""
    return v.decode() if isinstance(v, bytes) else (v or "")
  return {"op_version": s("Version"), "branch": s("GitBranch")}


class _CloudlogHandler(logging.Handler):
  def emit(self, record: logging.LogRecord) -> None:
    from openpilot.common.swaglog import cloudlog
    msg = self.format(record)
    if record.levelno >= logging.ERROR:
      cloudlog.error(msg)
    elif record.levelno >= logging.WARNING:
      cloudlog.warning(msg)
    else:
      cloudlog.info(msg)


async def _wait(stop: asyncio.Event, seconds: float) -> None:
  try:
    await asyncio.wait_for(stop.wait(), seconds)
  except TimeoutError:
    pass


async def run(params, stop: asyncio.Event, on_device: bool) -> None:
  from tuxpilot.bridge.hub import Hub
  from tuxpilot.bridge.netif import BindRefused, resolve_bind_address
  from tuxpilot.bridge.server import BridgeServer
  from tuxpilot.bridge.settings import SettingsWriter
  from tuxpilot.bridge.source import DeviceSM
  from tuxpilot.bridge.store import ParamsStore
  from tuxpilot.bridge.tls import ensure_cert, fingerprints, server_context

  cert, key = ensure_cert(state_dir(params))
  log.info("tuxbridge: cert_sha256 %s", fingerprints(cert)["cert_sha256"])
  sm = DeviceSM()
  hub = Hub(sm, device_info(params))
  srv = BridgeServer(hub, ParamsStore(params), server_context(cert, key), read_param=params.get,
                     on_wanted=lambda wanted: sm.want_gps("gps" in wanted), settings=SettingsWriter(params))
  hub_task = asyncio.ensure_future(srv.hub_loop(stop))
  bound: str | None = None
  try:
    while not stop.is_set():
      try:
        addr = resolve_bind_address(params.get("TuxBridgeInterface"), on_device=on_device)
      except (BindRefused, ValueError) as e:
        log.warning("tuxbridge: %s", e)
        addr = None
      if addr != bound:
        if bound is not None:
          log.info("tuxbridge: address %s gone or changed, unbinding", bound)
          await srv.stop(1001, "address changed")
          bound = None
        if addr is not None:
          try:
            await srv.start(addr, PORT)
            bound = addr
          except OSError as e:
            log.warning("tuxbridge: bind %s:%d failed: %s", addr, PORT, e)
      await _wait(stop, REBIND_CHECK_S)
  finally:
    await srv.stop()
    stop.set()
    await hub_task


def main() -> None:
  from openpilot.common.hardware import PC
  from openpilot.common.params import Params

  logging.getLogger("tuxbridge").addHandler(_CloudlogHandler())
  logging.getLogger("tuxbridge").setLevel(logging.INFO)
  params = Params()
  if not params.get_bool("TuxBridgeEnabled"):
    log.info("tuxbridge: TuxBridgeEnabled is off, exiting")
    return
  try:
    os.nice(10)
  except OSError:
    pass

  async def _main():
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
      loop.add_signal_handler(sig, stop.set)
    await run(params, stop, on_device=not PC)

  asyncio.run(_main())


if __name__ == "__main__":
  main()
