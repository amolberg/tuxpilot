#!/usr/bin/env python3
"""Start pairing a car screen: prints the QR payload (+ ASCII QR) and the 6-digit fallback code.

On the device:         Settings -> car screen -> pair (tuxpilot/ui/car_screen.py, same functions as below), or over SSH:
                       python -m tuxpilot.bridge.pair
Against the PC mock:   python -m tuxpilot.bridge.pair --state-dir ~/.cache/tuxpilot/bridge-mock --host 127.0.0.1

The secret and the code are valid for 2 minutes and for one successful pairing. Running this again replaces the
pending pairing. Only hashes are stored (TuxBridgePairing / the mock state dir); the running bridge reads them.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass

from tuxpilot.bridge.protocol import PAIRING_TTL_S, PORT


def default_mock_state_dir() -> str:
  cache = os.environ.get("TUXPILOT_CACHE") or os.path.join(os.path.expanduser("~"), ".cache", "tuxpilot")
  return os.path.join(cache, "bridge-mock")


def pairing_payload(host: str, port: int, cert_sha256: str, secret: str) -> dict:
  """The exact QR JSON (CONTRACT.md "Pairing QR payload")."""
  return {"v": 1, "host": host, "port": port, "cert_sha256": cert_sha256, "pairing_secret": secret}


@dataclass(frozen=True)
class PairingOffer:
  """One pending pairing as the user sees it: QR payload, 6-digit code, certificate check."""
  payload: dict
  code: str
  ttl_s: float
  cert_sha256: str
  spki_sha256: str

  @property
  def qr_text(self) -> str:
    return json.dumps(self.payload, separators=(",", ":"))

  @property
  def code_display(self) -> str:
    return f"{self.code[:3]} {self.code[3:]}"

  @property
  def cert_check(self) -> str:
    """`XXXX XXXX`: the first 8 hex digits of cert_sha256, compared by the user during code pairing."""
    from tuxpilot.bridge.tls import short_fingerprint
    return short_fingerprint(self.cert_sha256)


def create_offer(store, cert_path: str, host: str, port: int = PORT, ttl: float = PAIRING_TTL_S,
                 pairing=None) -> PairingOffer:
  """A new pending pairing (replaces any previous one) for an existing certificate. Never creates the certificate:
  that is tuxbridged's job (or ensure_cert() in the CLI)."""
  from tuxpilot.bridge.auth import Pairing
  from tuxpilot.bridge.tls import fingerprints
  fp = fingerprints(cert_path)
  secret, code = (pairing or Pairing(store)).create(ttl)
  return PairingOffer(pairing_payload(host, port, fp["cert_sha256"], secret), code, ttl, fp["cert_sha256"],
                      fp["spki_sha256"])


def device_host(params, on_device: bool) -> str | None:
  """The address tuxbridged binds to (TuxBridgeInterface), or None while it has none (Wi-Fi/tethering off)."""
  from tuxpilot.bridge.netif import resolve_bind_address
  try:
    return resolve_bind_address(params.get("TuxBridgeInterface"), on_device=on_device)
  except ValueError:
    return None


def open_backend(state_dir: str | None):
  """(store, cert dir, default host). state_dir=None -> the device's Params."""
  from tuxpilot.bridge.store import JsonFileStore, ParamsStore
  if state_dir:
    return JsonFileStore(state_dir), state_dir, "127.0.0.1"
  from openpilot.common.hardware import PC
  from openpilot.common.params import Params
  from tuxpilot.bridge.bridged import state_dir as device_state_dir
  from tuxpilot.bridge.netif import HOTSPOT_IP
  params = Params()
  host = device_host(params, on_device=not PC)
  if host is None:
    print(f"warning: no address on the bridge interface yet (hotspot off?), assuming {HOTSPOT_IP}", file=sys.stderr)
    host = HOTSPOT_IP
  return ParamsStore(params), device_state_dir(params), host


def main(argv=None) -> int:
  p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  p.add_argument("--state-dir", help="mock/PC state dir (JSON files + cert) instead of the device's Params")
  p.add_argument("--host", help="address to put in the QR code (default: the bridge's bind address)")
  p.add_argument("--port", type=int, default=PORT)
  p.add_argument("--ttl", type=float, default=PAIRING_TTL_S, help="seconds the secret/code stay valid (default 120)")
  p.add_argument("--json", action="store_true", help="print only {payload, code, ...} as JSON (for scripts)")
  p.add_argument("--no-qr", action="store_true", help="don't draw the ASCII QR code")
  p.add_argument("--light-terminal", action="store_true", help="QR colors for a light terminal background")
  p.add_argument("--list", action="store_true", help="list paired devices and exit")
  p.add_argument("--unpair-all", action="store_true", help="revoke every paired device and exit")
  p.add_argument("--cancel", action="store_true", help="cancel a pending pairing and exit")
  args = p.parse_args(argv)

  from tuxpilot.bridge.auth import Pairing, TokenStore
  from tuxpilot.bridge.tls import ensure_cert

  store, cert_dir, host = open_backend(args.state_dir)
  if args.list:
    for t in TokenStore(store).list():
      print(json.dumps(t))
    return 0
  if args.unpair_all:
    print(f"revoked {TokenStore(store).revoke_all()} token(s)")
    return 0
  if args.cancel:
    Pairing(store).cancel()
    print("pending pairing cancelled")
    return 0

  cert, _ = ensure_cert(cert_dir)
  offer = create_offer(store, cert, args.host or host, args.port, args.ttl)
  if args.json:
    print(json.dumps({"payload": offer.payload, "code": offer.code, "ttl_s": args.ttl,
                      "cert_sha256": offer.cert_sha256, "spki_sha256": offer.spki_sha256}))
    return 0

  text = offer.qr_text
  if not args.no_qr:
    from tuxpilot.bridge.qr import matrix, to_ascii
    print(to_ascii(matrix(text), dark_terminal=not args.light_terminal))
  print(f"\nQR payload: {text}")
  print(f"Code (type it on the car screen if it has no camera): {offer.code_display}")
  print(f"Certificate: {offer.cert_check}  (sha256 {offer.cert_sha256})")
  print(f"             OkHttp pin sha256/{offer.spki_sha256}")
  print(f"Valid for {args.ttl:.0f} s, one use.")
  return 0


if __name__ == "__main__":
  sys.exit(main())
