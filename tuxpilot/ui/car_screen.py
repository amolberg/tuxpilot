"""TuxPilot: "car screen" settings page for the comma four (mici) UI, next to About TuxPilot.

Thin raylib layer over tuxpilot/ui/car_screen_model.py (all logic and its tests live there), built only from stock
mici widgets: BigParamControl for the two switches (as in the driving/developer pages), BigButton entries, the QR
widget and refresh pattern of the prime pairing page, and BigConfirmationDialog for "unpair all". Every entry is
disabled onroad, and the pairing page closes itself when the car starts.

NOT RUN ON A DEVICE YET: rendered on PC only (536x240, headless raylib, stubbed ui_state and Params); check it on a comma four.
"""
import raylib_nb as rl
from openpilot.common.params import Params
from openpilot.selfdrive.ui.mici.widgets.button import BigButton, BigParamControl, GreyBigButton
from openpilot.selfdrive.ui.mici.widgets.dialog import BigConfirmationDialog
from openpilot.selfdrive.ui.mici.widgets.qr import QR
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.widgets.scroller import NavScroller

from tuxpilot.ui.car_screen_model import ENABLED_KEY, CarScreenModel, PairingFlow, countdown, paired_text
from tuxpilot.bridge.protocol import WRITES_KEY

REFRESH_S = 1.0  # paired count / switch states are re-read at most this often (Params reads, not every frame)

LINK_DESCRIPTION = ("Show openpilot on the car's own screen (MG Utility app). The comma serves it over its Wi-Fi or " +
                    "tethering only, never over LTE.")
WRITES_DESCRIPTION = ("Let paired car screens change a few settings: driving personality, units, quiet mode, alerts, " +
                      "and (parked only) the other TuxPilot options. Off: car screens can only show data.")


def _texture(path: str, w: int, h: int):
  try:
    return gui_app.texture(path, w, h)
  except Exception:
    return None


def build_model() -> CarScreenModel:
  from openpilot.common.hardware import PC
  from tuxpilot.bridge.bridged import state_dir
  from tuxpilot.bridge.store import ParamsStore
  params = Params()
  return CarScreenModel(params, ParamsStore(params), state_dir(params), on_device=not PC)


class CodeCard(GreyBigButton):
  """The 6-digit code, large (the head unit without a camera types it in)."""

  def _get_label_font_size(self):
    return 64 if self.text[:1].isdigit() else 36  # status texts need the room for a two-line explanation


class PairQR(QR):
  """QR widget whose payload can change (a new code); draws nothing while there is none."""

  def __init__(self):
    super().__init__("")
    self._text = ""

  def _generate_qr_code(self):
    return super()._generate_qr_code() if self._url else None

  def set_text(self, text: str) -> None:
    if text == self._text:
      return
    self._text = text
    if self._texture and self._texture.id != 0:
      rl.unload_texture(self._texture)
    self._url = text
    self._texture = self._generate_qr_code() if text else None

  def _render(self, rect: rl.Rectangle):
    if self._text:
      super()._render(rect)


class PairPage(NavScroller):
  def __init__(self, flow: PairingFlow):
    super().__init__()
    self._flow = flow
    self._qr = PairQR()
    self._qr.set_visible(lambda: bool(self._qr._text))
    self._code = CodeCard("", "")
    self._address = GreyBigButton("", "")
    self._address.set_visible(lambda: self._state == "ready")
    self._new_code = BigButton("new code", "")
    self._new_code.set_click_callback(self._flow.restart)
    self._new_code.set_visible(lambda: self._state in ("expired", "cancelled", "no_cert", "paired"))
    self._state = ""
    self._scroller.add_widgets([self._qr, self._code, self._address, self._new_code])

  def _update_layout_rects(self):
    super()._update_layout_rects()
    self._qr.set_rect(rl.Rectangle(self._qr.rect.x, self._qr.rect.y, self._rect.height, self._rect.height))

  def _update_state(self):
    super()._update_state()
    if ui_state.started:  # usable offroad only
      if not self.is_dismissing:
        self._flow.close()
        self.dismiss()
      return
    view = self._flow.update()
    self._state = view.state
    self._qr.set_text(view.qr_text or "")
    self._code.set_text(view.title)
    self._code.set_value(view.detail)
    if view.address:
      self._address.set_text("address")
      self._address.set_value(f"{view.address}\ncode valid for {countdown(view.seconds_left)}")

  def hide_event(self):
    super().hide_event()
    self._flow.close()  # don't leave a valid code behind


class CarScreenLayout(NavScroller):
  def __init__(self, model: CarScreenModel | None = None):
    super().__init__()
    self._model = model or build_model()
    self._last_refresh = -1e9
    self._paired = 0
    self._link_on = False

    self._link = BigParamControl("car screen link", ENABLED_KEY, description=LINK_DESCRIPTION)
    self._writes = BigParamControl("allow changes", WRITES_KEY, description=WRITES_DESCRIPTION)
    self._pair = BigButton("pair", "", _texture("icons_mici/settings/device/phone.png", 85, 64))
    self._pair.set_click_callback(lambda: gui_app.push_widget(PairPage(self._model.new_pairing())))
    self._unpair = BigButton("unpair all", paired_text(0), _texture("icons_mici/settings/network/new/trash.png", 54, 64))
    self._unpair.set_click_callback(self._confirm_unpair)

    offroad = lambda: self._model.entries_enabled(ui_state.started)  # noqa: E731
    self._link.set_enabled(offroad)
    self._writes.set_enabled(offroad)
    self._pair.set_enabled(lambda: offroad() and self._link_on)
    self._unpair.set_enabled(lambda: offroad() and self._paired > 0)

    self._scroller.add_widgets([self._link, self._writes, self._pair, self._unpair])

  def _confirm_unpair(self):
    icon = _texture("icons_mici/settings/network/new/trash.png", 54, 64)
    gui_app.push_widget(BigConfirmationDialog("unpair all\ncar screens", icon, self._unpair_all, red=True))

  def _unpair_all(self):
    self._model.unpair_all()
    self._refresh(force=True)

  def _refresh(self, force: bool = False):
    now = rl.get_time()
    if not force and now - self._last_refresh < REFRESH_S:
      return
    self._last_refresh = now
    self._link_on = self._model.link_on()
    self._paired = self._model.paired_count()
    self._unpair.set_value(paired_text(self._paired))

  def show_event(self):
    super().show_event()
    self._link.refresh()
    self._writes.refresh()
    self._refresh(force=True)

  def _update_state(self):
    super()._update_state()
    self._refresh()


def car_screen_button(button_cls=BigButton) -> BigButton:
  """The settings entry that opens the car screen page."""
  panel = CarScreenLayout()
  btn = button_cls("car screen", "", _texture("icons_mici/settings/network/tethering.png", 64, 54))
  btn.set_click_callback(lambda: gui_app.push_widget(panel))
  return btn
