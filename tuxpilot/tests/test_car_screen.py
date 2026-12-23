"""The "car screen" settings page logic (tuxpilot/ui/car_screen_model.py): pairing flow (waiting for the certificate,
no network, QR/code/certificate check/countdown, expiry, one use, cancel), unpair all, offroad-only entries; plus
static checks of the raylib layer, which can't be rendered here."""
import ast
import asyncio
import json
import os

import pytest

from tuxpilot.bridge.tests import helpers  # noqa: F401  (env + stubs)
from tuxpilot.bridge.tests.helpers import Bridge, RawClient, run
from tuxpilot.bridge.auth import Pairing, TokenStore
from tuxpilot.bridge.store import MemoryStore
from tuxpilot.bridge.tls import ensure_cert, fingerprints, short_fingerprint
from tuxpilot.tests.fake_params import FakeParams
from tuxpilot.ui import car_screen_model as M

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


class Clock:
  def __init__(self):
    self.t = 1000.0

  def __call__(self):
    return self.t


def model(tmp_path, link=True, iface="127.0.0.1", store=None, cert=True, clock=None):
  params = FakeParams({M.ENABLED_KEY: link, "TuxBridgeInterface": iface})
  cert_dir = str(tmp_path / "tuxbridge")
  if cert:
    ensure_cert(cert_dir)
  return M.CarScreenModel(params, store or MemoryStore(), cert_dir, on_device=False, clock=clock or Clock()), params


def test_link_off(tmp_path):
  m, _ = model(tmp_path, link=False)
  assert m.new_pairing().update().state == "off"
  assert not m.pair_enabled(started=False)


def test_waits_for_the_certificate_and_never_creates_it(tmp_path):
  clock = Clock()
  m, _ = model(tmp_path, cert=False, clock=clock)
  flow = m.new_pairing()
  assert flow.update().state == "starting"
  clock.t += M.POLL_S
  assert flow.update().state == "starting"
  assert not os.path.exists(os.path.join(m.cert_dir, "cert.pem"))      # the page doesn't create it
  ensure_cert(m.cert_dir)                                              # tuxbridged starts up and creates it
  clock.t += M.POLL_S
  v = flow.update()
  assert v.state == "ready" and v.cert_check == short_fingerprint(fingerprints(os.path.join(m.cert_dir, "cert.pem"))["cert_sha256"])


def test_certificate_never_appears(tmp_path):
  clock = Clock()
  m, _ = model(tmp_path, cert=False, clock=clock)
  flow = m.new_pairing()
  flow.update()
  clock.t += M.CERT_WAIT_S + 1
  v = flow.update()
  assert v.state == "no_cert" and "off and on" in v.detail


def test_no_network_then_address(tmp_path):
  clock = Clock()
  m, params = model(tmp_path, iface="nonexistent0", clock=clock)
  flow = m.new_pairing()
  v = flow.update()
  assert (v.state, v.detail) == ("no_network", "connect to Wi-Fi or turn on tethering")
  assert Pairing(m.store).pending() is None                            # nothing pending without an address
  params.put("TuxBridgeInterface", "lo")                               # e.g. tethering switched on
  clock.t += M.POLL_S
  v = flow.update()
  assert v.state == "ready" and v.address == "127.0.0.1:8473"


def test_ready_view_matches_the_pair_cli_payload(tmp_path):
  clock = Clock()
  m, _ = model(tmp_path, clock=clock)
  v = m.new_pairing().update()
  payload = json.loads(v.qr_text)
  fp = fingerprints(os.path.join(m.cert_dir, "cert.pem"))
  assert set(payload) == {"v", "host", "port", "cert_sha256", "pairing_secret"}
  assert payload["v"] == 1 and payload["host"] == "127.0.0.1" and payload["port"] == 8473
  assert payload["cert_sha256"] == fp["cert_sha256"] and v.cert_check == short_fingerprint(fp["cert_sha256"])
  assert len(v.code) == 7 and v.code[3] == " " and (v.code[:3] + v.code[4:]).isdigit()
  assert v.title == v.code and v.seconds_left == 120 and "2:00 left" in v.detail
  from tuxpilot.bridge.qr import matrix
  assert len(matrix(v.qr_text)) <= 97                                  # fits a QR code (version <= 20)


def test_countdown_and_expiry(tmp_path):
  clock = Clock()
  m, _ = model(tmp_path, clock=clock)
  flow = m.new_pairing()
  secret = json.loads(flow.update().qr_text)["pairing_secret"]
  clock.t += 61
  v = flow.update()
  assert v.state == "ready" and v.seconds_left == 59 and "0:59 left" in v.detail
  clock.t += 60
  v = flow.update()
  assert v.state == "expired"
  assert not Pairing(m.store, clock=clock).consume(secret=secret)       # expired secrets are refused
  flow.restart()
  v2 = flow.update()
  assert v2.state == "ready" and json.loads(v2.qr_text)["pairing_secret"] != secret


def test_one_use_shows_paired(tmp_path):
  clock = Clock()
  store = MemoryStore()
  m, _ = model(tmp_path, store=store, clock=clock)
  flow = m.new_pairing()
  secret = json.loads(flow.update().qr_text)["pairing_secret"]
  server_side = Pairing(store, clock=clock)
  assert server_side.consume(secret=secret)                            # what tuxbridged does on `pair`
  TokenStore(store).add("MG4 head unit")
  assert not server_side.consume(secret=secret)                        # one use
  clock.t += M.POLL_S
  v = flow.update()
  assert (v.state, v.label) == ("paired", "MG4 head unit")
  assert m.paired_count() == 1 and M.paired_text(m.paired_count()) == "1 car screen paired"


def test_five_wrong_codes_cancel(tmp_path):
  clock = Clock()
  m, _ = model(tmp_path, clock=clock)
  flow = m.new_pairing()
  code = flow.update().code.replace(" ", "")
  wrong = f"{(int(code) + 1) % 10 ** 6:06d}"
  for _ in range(5):
    assert not Pairing(m.store, clock=clock).consume(code=wrong)
  clock.t += M.POLL_S
  assert flow.update().state == "cancelled"


def test_leaving_the_page_cancels_only_its_own_pairing(tmp_path):
  clock = Clock()
  m, _ = model(tmp_path, clock=clock)
  flow = m.new_pairing()
  secret = json.loads(flow.update().qr_text)["pairing_secret"]
  flow.close()
  assert Pairing(m.store, clock=clock).pending() is None
  assert not Pairing(m.store, clock=clock).consume(secret=secret)
  flow = m.new_pairing()
  flow.update()
  newer_secret, _ = Pairing(m.store, clock=clock).create()              # e.g. the SSH CLI, meanwhile
  flow.close()
  assert Pairing(m.store, clock=clock).consume(secret=newer_secret)     # the newer one still works


def test_unpair_all_and_offroad_only(tmp_path):
  clock = Clock()
  m, _ = model(tmp_path, clock=clock)
  for label in ("a", "b"):
    TokenStore(m.store).add(label)
  m.new_pairing().update()
  assert m.paired_count() == 2 and M.paired_text(2) == "2 car screens paired"
  assert m.unpair_enabled(started=False) and not m.unpair_enabled(started=True)
  assert m.pair_enabled(started=False) and not m.pair_enabled(started=True)
  assert m.entries_enabled(False) and not m.entries_enabled(True)
  assert m.unpair_all() == 2
  assert m.paired_count() == 0 and Pairing(m.store, clock=clock).pending() is None
  assert not m.unpair_enabled(started=False) and M.paired_text(0) == "no car screen paired"


def test_countdown_text():
  assert [M.countdown(s) for s in (120, 119.2, 61, 59.5, 0.2, 0, -3)] == ["2:00", "2:00", "1:01", "1:00", "0:01", "0:00", "0:00"]


def test_page_pairing_over_the_wire_then_unpair_all_disconnects(tmp_path):
  """End to end with the real server: pair with the page's QR secret, then with its code; a replay is refused;
  "unpair all" on the page closes the connected screen (auth_failed, 4401) and its token stops working."""
  async def main():
    async with Bridge(scenario=None) as b:
      m, _ = model(tmp_path, store=b.store, clock=__import__("time").monotonic)
      flow = m.new_pairing()
      secret = json.loads(flow.update().qr_text)["pairing_secret"]
      c = await b.client()
      await c.send({"t": "pair", "v": 1, "secret": secret, "label": "MG4 head unit"})
      token = (await c.recv_type("paired"))["token"]
      await c.hello(token)
      await asyncio.sleep(M.POLL_S)
      assert flow.update().state == "paired"
      r = await RawClient().connect(b.port)
      await r.send({"t": "pair", "v": 1, "secret": secret, "label": "replay"})
      frames, code = await r.expect_close()
      assert frames[0]["code"] == "pairing_invalid" and code == 4401
      b.server.limiter.success("127.0.0.1")                           # forget the backoff from the replay

      flow.restart()
      digits = flow.update().code.replace(" ", "")
      c2 = await b.client()
      await c2.send({"t": "pair", "v": 1, "code": digits, "label": "second"})
      await c2.recv_type("paired")
      assert m.paired_count() == 2

      assert m.unpair_all() == 2
      frames, code = await c.expect_close(3)
      assert [f["code"] for f in frames if f["t"] == "error"] == ["auth_failed"] and code == 4401
      again = await b.client()
      await again.send({"t": "hello", "v": 1, "token": token})
      frames, code = await again.expect_close()
      assert frames[0]["code"] == "auth_failed" and code == 4401
  run(main())


# ---------------------------------------------------------------- the raylib layer (not rendered here)

UI_FILE = os.path.join(REPO, "tuxpilot", "ui", "car_screen.py")
MODEL_FILE = os.path.join(REPO, "tuxpilot", "ui", "car_screen_model.py")
SETTINGS_FILE = os.path.join(REPO, "openpilot", "selfdrive", "ui", "mici", "layouts", "settings", "settings.py")


@pytest.mark.parametrize("path", [UI_FILE, MODEL_FILE])
def test_page_code_writes_no_params_itself(path):
  """The switches are stock BigParamControls (they write their own key); pairing/unpair go through store.py."""
  tree = ast.parse(open(path).read())
  writers = {"put", "put_bool", "put_nonblocking", "remove", "clear_all", "put_json"}
  calls = [n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
           and n.func.attr in writers]
  assert calls == [], calls


def test_ui_layer_shape():
  src = open(UI_FILE).read()
  tree = ast.parse(src)
  params_controls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "BigParamControl"]
  keys = sorted(ast.unparse(n.args[1]) for n in params_controls)
  assert keys == ["ENABLED_KEY", "WRITES_KEY"]
  for widget in ("_link", "_writes", "_pair", "_unpair"):               # every entry is disabled onroad
    assert f"self.{widget}.set_enabled(" in src
  assert src.count("offroad()") >= 2 and "entries_enabled(ui_state.started)" in src
  assert "if ui_state.started:" in src and "self._flow.close()" in src  # the pair page closes when driving
  assert "BigConfirmationDialog(" in src                                # unpair all needs a confirmation
  assert "NOT RENDERED YET" in src


def test_settings_hook_next_to_about():
  src = open(SETTINGS_FILE).read()
  assert "from tuxpilot.ui.car_screen import car_screen_button  # TuxPilot" in src
  i, j = src.index("car_screen_button(SettingsBigButton)"), src.index("about_button(SettingsBigButton)")
  assert i < j and src[i:j].count("\n") == 1
