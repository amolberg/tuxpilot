"""TuxPilot: logic of the "car screen" settings page (tuxpilot/ui/car_screen.py), without raylib so it runs in PC tests.

The page has two switches (the bridge itself, `TuxBridgeEnabled`, and "allow changes", `TuxBridgeWrites`; the raylib
layer writes them with the stock BigParamControl), a "pair" flow, the number of paired screens and "unpair all".
Pairing reuses the CLI's functions (tuxpilot/bridge/pair.py) and stores only hashes through tuxpilot/bridge/store.py,
exactly like `python -m tuxpilot.bridge.pair`. Nothing here writes any other param.

Pairing flow (PairingFlow.update() -> PairingView, polled by the page):
  off          the car screen link is switched off
  starting     the link was just switched on and tuxbridged hasn't created its certificate yet (waits CERT_WAIT_S;
               the page never creates the certificate itself, so it can't race the bridge into two of them)
  no_cert      no certificate after CERT_WAIT_S
  no_network   no address on the bridge interface: "connect to Wi-Fi or turn on tethering"
  ready        QR code + 6-digit code + certificate check + countdown
  paired       the code was used: a new car screen is paired (one use)
  expired      the 2 minutes are over
  cancelled    the pending pairing went away without a new screen (5 wrong codes, or replaced by another pairing)
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from tuxpilot.bridge.auth import Pairing, TokenStore, sha256_hex
from tuxpilot.bridge.pair import PairingOffer, create_offer, device_host
from tuxpilot.bridge.protocol import PAIRING_TTL_S, PORT, WRITES_KEY
from tuxpilot.bridge.tls import existing_cert

ENABLED_KEY = "TuxBridgeEnabled"
CERT_WAIT_S = 30.0   # tuxbridged starts within ~1 s of the switch and creates the certificate right away
POLL_S = 0.5         # how often the pairing flow re-reads the store (the countdown is computed every call)


def paired_text(n: int) -> str:
  return "no car screen paired" if n == 0 else "1 car screen paired" if n == 1 else f"{n} car screens paired"


def countdown(seconds: float) -> str:
  s = max(0, int(seconds + 0.999))
  return f"{s // 60}:{s % 60:02d}"


@dataclass(frozen=True)
class PairingView:
  state: str
  title: str
  detail: str
  qr_text: str | None = None
  code: str | None = None          # "482 913"
  cert_check: str | None = None    # "3F0C 5E8A"
  address: str | None = None       # "192.168.43.1:8473"
  seconds_left: int = 0
  label: str | None = None         # paired: the new screen's label


class PairingFlow:
  def __init__(self, params, store, cert_dir: str, on_device: bool, clock=time.monotonic,
               ttl: float = PAIRING_TTL_S, port: int = PORT):
    self.params, self.store, self.cert_dir, self.on_device = params, store, cert_dir, on_device
    self.clock, self.ttl, self.port = clock, ttl, port
    self.tokens = TokenStore(store)
    self.pairing = Pairing(store, clock=clock)
    self.started = clock()
    self.offer: PairingOffer | None = None
    self.host: str | None = None
    self.expires = 0.0
    self._ids_before: set[str] = set()
    self._last_poll = -1e9
    self._final: PairingView | None = None
    self._waiting: PairingView | None = None   # last view before a code exists (re-checked every POLL_S)

  # -------------------------------------------------------------- actions

  def restart(self) -> None:
    """A new code (after expiry, or on request). The previous pending pairing of this page is replaced."""
    self.offer, self._final, self._waiting, self._last_poll, self.started = None, None, None, -1e9, self.clock()

  def close(self) -> None:
    """Page left: cancel our pairing if it is still the pending one (a newer one, e.g. from the CLI, stays)."""
    if self.offer is not None and self._still_pending():
      self.pairing.cancel()
    self.offer, self._waiting = None, None

  # -------------------------------------------------------------- state

  def _still_pending(self) -> bool:
    rec = self.pairing.pending()
    return rec is not None and self.offer is not None and \
      rec.get("secret_sha256") == sha256_hex(self.offer.payload["pairing_secret"])

  def _ids(self) -> set[str]:
    return {str(t.get("id")) for t in self.tokens.list()}

  def _create(self, cert: str) -> None:
    self._ids_before = self._ids()
    self.offer = create_offer(self.store, cert, self.host, self.port, self.ttl, pairing=self.pairing)
    self.expires = self.clock() + self.ttl

  def update(self) -> PairingView:
    if self._final is not None:
      return self._final
    now = self.clock()
    if self.offer is not None:
      left = self.expires - now
      if now - self._last_poll >= POLL_S or left <= 0:
        self._last_poll = now
        if not self._still_pending():
          return self._finish(left)
      return self._ready(left)

    if self._waiting is not None and now - self._last_poll < POLL_S:
      return self._waiting
    self._last_poll = now
    self._waiting = self._prepare(now)
    return self._waiting

  def _prepare(self, now: float) -> PairingView:
    """No code yet: wait for the switch, the certificate and an address, then create the pairing."""
    if not bool(self.params.get_bool(ENABLED_KEY)):
      return PairingView("off", "car screen link is off", "switch on \"car screen link\" first")
    cert = existing_cert(self.cert_dir)
    if cert is None:
      if now - self.started < CERT_WAIT_S:
        return PairingView("starting", "starting...", "the car screen link is starting up")
      return PairingView("no_cert", "link didn't start", "switch \"car screen link\" off and on, then try again")
    self.host = device_host(self.params, self.on_device)
    if self.host is None:
      return PairingView("no_network", "no network", "connect to Wi-Fi or turn on tethering")
    self._create(cert)
    return self._ready(self.expires - now)

  def _ready(self, left: float) -> PairingView:
    o = self.offer
    assert o is not None
    return PairingView("ready", o.code_display, f"certificate {o.cert_check}  ·  {countdown(left)} left",
                       qr_text=o.qr_text, code=o.code_display, cert_check=o.cert_check,
                       address=f"{self.host}:{self.port}", seconds_left=max(0, int(left + 0.999)))

  def _finish(self, left: float) -> PairingView:
    """Our pending pairing is gone: used (a new token), expired, or cancelled."""
    new = [t for t in self.tokens.list() if str(t.get("id")) not in self._ids_before]
    self.offer = None
    if new:
      label = str(max(new, key=lambda t: t.get("created", 0)).get("label", ""))
      self._final = PairingView("paired", "paired", f"\"{label}\" is paired", label=label)
    elif left <= 0:
      self._final = PairingView("expired", "code expired", "tap \"new code\" for another one")
    else:
      self._final = PairingView("cancelled", "pairing cancelled", "too many wrong codes, or a newer pairing; tap \"new code\"")
    return self._final


class CarScreenModel:
  """The main page: switch states, paired count, unpair all, and new pairing flows. Usable offroad only."""

  def __init__(self, params, store, cert_dir: str, on_device: bool, clock=time.monotonic):
    self.params, self.store, self.cert_dir, self.on_device, self.clock = params, store, cert_dir, on_device, clock
    self.tokens = TokenStore(store)

  def link_on(self) -> bool:
    return bool(self.params.get_bool(ENABLED_KEY))

  def writes_on(self) -> bool:
    return bool(self.params.get_bool(WRITES_KEY))

  def paired_count(self) -> int:
    return len(self.tokens.list())

  @staticmethod
  def entries_enabled(started: bool) -> bool:
    """Every entry of the page is disabled onroad."""
    return not started

  def pair_enabled(self, started: bool) -> bool:
    return not started and self.link_on()

  def unpair_enabled(self, started: bool) -> bool:
    return not started and self.paired_count() > 0

  def unpair_all(self) -> int:
    """Revoke every token and cancel a pending pairing. The bridge closes connected screens within about 1 s."""
    Pairing(self.store, clock=self.clock).cancel()
    return self.tokens.revoke_all()

  def new_pairing(self, **kw) -> PairingFlow:
    return PairingFlow(self.params, self.store, self.cert_dir, self.on_device, clock=self.clock, **kw)
