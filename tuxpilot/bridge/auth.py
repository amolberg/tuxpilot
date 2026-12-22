"""Device tokens, one-time pairing secrets and per-address backoff for failed attempts.

- Tokens: 256-bit random (`secrets.token_urlsafe(32)`, 43 chars). Only their SHA-256 is stored (TuxBridgeTokens).
- Pairing: `python -m tuxpilot.bridge.pair` creates a 128-bit secret (for the QR code) and a 6-digit code (typed
  by hand), stores only their hashes (TuxBridgePairing) with an expiry of 2 minutes. The first successful `pair`
  consumes it; 5 wrong codes invalidate it.
- Backoff: per source IP, 1 s, 2 s, 4 s, ... (max 60 s) after each failed `hello`/`pair`; forgotten after 10 min.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time

from tuxpilot.bridge.protocol import (AUTH_BACKOFF_BASE_S, AUTH_BACKOFF_MAX_S, AUTH_BACKOFF_RESET_S, LABEL_MAX_LEN,
                                      MAX_TOKENS, PAIRING_MAX_CODE_FAILURES, PAIRING_TTL_S)
from tuxpilot.bridge.store import PAIRING_KEY, TOKENS_KEY

log = logging.getLogger("tuxbridge")

LAST_SEEN_WRITE_S = 3600.0  # don't rewrite the token param on every reconnect


def sha256_hex(s: str) -> str:
  return hashlib.sha256(s.encode()).hexdigest()


def clean_label(label) -> str:
  if not isinstance(label, str):
    return "unnamed"
  label = "".join(ch for ch in label if ch.isprintable()).strip()[:LABEL_MAX_LEN]
  return label or "unnamed"


class TokenStore:
  def __init__(self, store, wall=time.time):  # noqa: TID251  (persisted timestamps need wall time)
    self.store = store
    self.wall = wall

  def _load(self) -> list[dict]:
    data = self.store.get_json(TOKENS_KEY)
    if not isinstance(data, dict) or not isinstance(data.get("tokens"), list):
      return []
    return [t for t in data["tokens"] if isinstance(t, dict) and isinstance(t.get("sha256"), str)]

  def _save(self, tokens: list[dict]) -> None:
    self.store.put_json(TOKENS_KEY, {"v": 1, "tokens": tokens})

  def list(self) -> list[dict]:
    """Entries without the hash (for display)."""
    return [{k: v for k, v in t.items() if k != "sha256"} for t in self._load()]

  def add(self, label: str) -> tuple[str, dict]:
    token = secrets.token_urlsafe(32)
    now = int(self.wall())
    entry = {"id": secrets.token_hex(4), "sha256": sha256_hex(token), "label": clean_label(label),
             "created": now, "last_seen": now}
    tokens = sorted(self._load(), key=lambda t: t.get("last_seen", 0))
    tokens = tokens[-(MAX_TOKENS - 1):] if MAX_TOKENS > 1 else []
    self._save(tokens + [entry])
    return token, entry

  def verify(self, token) -> dict | None:
    if not isinstance(token, str) or not token or len(token) > 256:
      return None
    digest = sha256_hex(token)
    tokens = self._load()
    match = None
    for t in tokens:
      if hmac.compare_digest(t["sha256"], digest):
        match = t
    if match is None:
      return None
    now = int(self.wall())
    if now - int(match.get("last_seen", 0)) >= LAST_SEEN_WRITE_S:
      match["last_seen"] = now
      self._save(tokens)
    return {k: v for k, v in match.items() if k != "sha256"}

  def revoke_all(self) -> int:
    n = len(self._load())
    self.store.remove(TOKENS_KEY)
    return n


class Pairing:
  def __init__(self, store, clock=time.monotonic, wall=time.time):  # noqa: TID251  (expiry must also hold across reboots)
    self.store = store
    self.clock = clock
    self.wall = wall

  def create(self, ttl: float = PAIRING_TTL_S) -> tuple[str, str]:
    """New pending pairing (replaces any previous one). Returns (secret, 6-digit code)."""
    secret = secrets.token_urlsafe(16)
    code = f"{secrets.randbelow(10 ** 6):06d}"
    salt = secrets.token_hex(8)
    self.store.put_json(PAIRING_KEY, {
      "v": 1, "secret_sha256": sha256_hex(secret), "code_salt": salt, "code_sha256": sha256_hex(salt + code),
      "expires_mono": self.clock() + ttl, "expires_unix": self.wall() + ttl, "failures": 0,
    })
    return secret, code

  def pending(self) -> dict | None:
    rec = self.store.get_json(PAIRING_KEY)
    if not isinstance(rec, dict):
      return None
    if self.clock() > rec.get("expires_mono", 0) or self.wall() > rec.get("expires_unix", 0):
      self.store.remove(PAIRING_KEY)
      return None
    return rec

  def cancel(self) -> None:
    self.store.remove(PAIRING_KEY)

  def consume(self, secret=None, code=None) -> bool:
    """True (and the pairing is used up) if the secret or code matches a pending, unexpired pairing."""
    rec = self.pending()
    if rec is None:
      return False
    ok = False
    if isinstance(secret, str) and secret:
      ok = hmac.compare_digest(rec.get("secret_sha256", ""), sha256_hex(secret))
    elif isinstance(code, str) and len(code) == 6 and code.isdigit():
      ok = hmac.compare_digest(rec.get("code_sha256", ""), sha256_hex(rec.get("code_salt", "") + code))
    if ok:
      self.store.remove(PAIRING_KEY)
      return True
    rec["failures"] = int(rec.get("failures", 0)) + 1
    if rec["failures"] >= PAIRING_MAX_CODE_FAILURES:
      log.warning("tuxbridge: pending pairing invalidated after %d failed attempts", rec["failures"])
      self.store.remove(PAIRING_KEY)
    else:
      self.store.put_json(PAIRING_KEY, rec)
    return False


class AuthLimiter:
  """Exponential backoff per source address for failed hello/pair attempts."""

  def __init__(self, clock=time.monotonic):
    self.clock = clock
    self.state: dict[str, tuple[int, float, float]] = {}  # ip -> (failures, last failure, blocked until)

  def retry_after(self, ip: str) -> float:
    st = self.state.get(ip)
    if st is None:
      return 0.0
    now = self.clock()
    if now - st[1] > AUTH_BACKOFF_RESET_S:
      del self.state[ip]
      return 0.0
    return max(0.0, st[2] - now)

  def failure(self, ip: str) -> float:
    now = self.clock()
    n, last, _ = self.state.get(ip, (0, now, now))
    if now - last > AUTH_BACKOFF_RESET_S:
      n = 0
    n += 1
    wait = min(AUTH_BACKOFF_MAX_S, AUTH_BACKOFF_BASE_S * 2 ** (n - 1))
    self.state[ip] = (n, now, now + wait)
    if len(self.state) > 1024:  # bound memory; drop the oldest entries
      for k in sorted(self.state, key=lambda k: self.state[k][1])[:512]:
        del self.state[k]
    log.warning("tuxbridge: auth failure %d from %s, backoff %.0f s", n, ip, wait)
    return wait

  def success(self, ip: str) -> None:
    self.state.pop(ip, None)
