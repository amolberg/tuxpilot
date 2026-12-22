"""Tokens, pairing secrets/codes, per-address backoff, and the store's key restriction."""
import json

import pytest

from tuxpilot.bridge.tests import helpers  # noqa: F401  (env + stubs)
from tuxpilot.bridge import protocol as P
from tuxpilot.bridge.auth import AuthLimiter, Pairing, TokenStore, clean_label, sha256_hex
from tuxpilot.bridge.store import PAIRING_KEY, TOKENS_KEY, JsonFileStore, MemoryStore, ParamsStore
from tuxpilot.tests.fake_params import FakeParams


class Clock:
  def __init__(self, t=1000.0):
    self.t = t

  def __call__(self):
    return self.t


def test_token_is_256_bit_and_only_hash_stored():
  store = MemoryStore()
  tokens = TokenStore(store)
  token, entry = tokens.add("MG head unit")
  assert len(token) == 43  # token_urlsafe(32) = 256 bits
  raw = store.data[TOKENS_KEY]
  assert token not in raw and sha256_hex(token) in raw
  assert tokens.verify(token)["id"] == entry["id"]
  assert tokens.verify(token + "x") is None
  assert tokens.verify("") is None and tokens.verify(None) is None and tokens.verify(123) is None
  assert "sha256" not in tokens.verify(token) and all("sha256" not in t for t in tokens.list())


def test_max_tokens_evicts_oldest_and_revoke_all():
  wall = Clock()
  tokens = TokenStore(MemoryStore(), wall=wall)
  toks = []
  for i in range(P.MAX_TOKENS + 2):
    wall.t += 10
    toks.append(tokens.add(f"t{i}")[0])
  assert len(tokens.list()) == P.MAX_TOKENS
  assert tokens.verify(toks[0]) is None and tokens.verify(toks[1]) is None
  assert tokens.verify(toks[-1]) is not None
  assert tokens.revoke_all() == P.MAX_TOKENS
  assert tokens.verify(toks[-1]) is None


def test_label_cleaning():
  assert clean_label("  Car\x00\x1b[31m ") == "Car[31m"
  assert clean_label("x" * 200) == "x" * P.LABEL_MAX_LEN
  assert clean_label(None) == "unnamed" and clean_label("") == "unnamed"


def test_pairing_secret_one_use():
  store = MemoryStore()
  pairing = Pairing(store)
  secret, code = pairing.create()
  assert len(code) == 6 and code.isdigit()
  rec = json.loads(store.data[PAIRING_KEY])
  assert secret not in store.data[PAIRING_KEY] and code not in json.dumps({k: v for k, v in rec.items()
                                                                           if k != "code_salt"})
  assert pairing.consume(secret=secret)
  assert not pairing.consume(secret=secret)  # replayed
  assert PAIRING_KEY not in store.data


def test_pairing_code_one_use():
  pairing = Pairing(MemoryStore())
  _, code = pairing.create()
  assert pairing.consume(code=code)
  assert not pairing.consume(code=code)


def test_pairing_expires():
  clock, wall = Clock(), Clock(1.7e9)
  pairing = Pairing(MemoryStore(), clock=clock, wall=wall)
  secret, _ = pairing.create(ttl=120)
  clock.t += 121
  wall.t += 121
  assert not pairing.consume(secret=secret)
  assert pairing.pending() is None


def test_pairing_expires_on_wall_clock_too():
  """A file store survives a reboot, the monotonic clock doesn't: both must be inside the window."""
  clock, wall = Clock(5000), Clock(1.7e9)
  pairing = Pairing(MemoryStore(), clock=clock, wall=wall)
  secret, _ = pairing.create(ttl=120)
  clock.t = 10  # "rebooted": monotonic is small again
  wall.t += 3600
  assert not pairing.consume(secret=secret)


def test_wrong_codes_invalidate_pairing():
  pairing = Pairing(MemoryStore())
  secret, code = pairing.create()
  wrong = f"{(int(code) + 1) % 10 ** 6:06d}"
  for _ in range(P.PAIRING_MAX_CODE_FAILURES - 1):
    assert not pairing.consume(code=wrong)
  assert pairing.pending() is not None
  assert not pairing.consume(code=wrong)
  assert pairing.pending() is None
  assert not pairing.consume(code=code) and not pairing.consume(secret=secret)


@pytest.mark.parametrize("bad", [{"code": "12345"}, {"code": "abcdef"}, {"secret": ""}, {}])
def test_malformed_attempts_fail(bad):
  pairing = Pairing(MemoryStore())
  pairing.create()
  assert not pairing.consume(**bad)


def test_backoff_exponential_and_reset():
  clock = Clock()
  lim = AuthLimiter(clock)
  assert lim.retry_after("1.2.3.4") == 0
  waits = [lim.failure("1.2.3.4") for _ in range(8)]
  assert waits[:4] == [1, 2, 4, 8] and waits[-1] == P.AUTH_BACKOFF_MAX_S
  assert lim.retry_after("1.2.3.4") == pytest.approx(P.AUTH_BACKOFF_MAX_S)
  assert lim.retry_after("5.6.7.8") == 0  # per address
  clock.t += P.AUTH_BACKOFF_RESET_S + 1
  assert lim.retry_after("1.2.3.4") == 0
  assert lim.failure("1.2.3.4") == 1
  lim.success("1.2.3.4")
  assert lim.retry_after("1.2.3.4") == 0


def test_stores_refuse_other_keys(tmp_path):
  params = FakeParams()
  for store in (MemoryStore(), JsonFileStore(str(tmp_path)), ParamsStore(params)):
    for op in (lambda s: s.put_json("TuxBridgeEnabled", True), lambda s: s.get_json("GithubSshKeys"),
               lambda s: s.remove("LongitudinalPersonality")):
      with pytest.raises(PermissionError):
        op(store)


def test_params_store_roundtrip_via_params_keys():
  """TuxBridgeTokens / TuxBridgePairing are JSON params registered in params_keys.h."""
  params = FakeParams()
  tokens = TokenStore(ParamsStore(params))
  token, _ = tokens.add("x")
  assert tokens.verify(token) is not None
  assert params.keys["TuxBridgeTokens"] == ("PERSISTENT | DONT_LOG", "JSON", None)
  assert params.keys["TuxBridgePairing"] == ("CLEAR_ON_MANAGER_START | DONT_LOG", "JSON", None)
  pairing = Pairing(ParamsStore(params))
  secret, _ = pairing.create()
  assert pairing.consume(secret=secret)
