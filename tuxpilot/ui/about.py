"""TuxPilot: "About TuxPilot" settings page for the comma four (mici) UI. Display only: reads Params, writes nothing."""
import raylib_nb as rl
from openpilot.common.params import Params
from openpilot.selfdrive.ui.mici.widgets.button import BigButton, GreyBigButton
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.widgets.scroller import NavScroller

from tuxpilot import branding
from tuxpilot.ui.mascot import MascotPlayer


def mascot_texture(size: int):
  """The mascot as a texture, or None (no icon) if the asset is missing or not a real PNG."""
  path = branding.mascot_path(size)
  if path is None:
    return None
  try:
    return gui_app.texture(path, size, size)
  except Exception:
    return None


class MascotHeader(GreyBigButton):
  """Name + tagline, with the animated mascot (wave, then idle) where the static icon goes. It waves again each time the
  page opens. Falls back to the static icon (or none) if the sprite sheets are missing."""
  ICON = 96

  def __init__(self):
    super().__init__(branding.NAME, branding.TAGLINE, mascot_texture(self.ICON))
    self._player = MascotPlayer(("wave", "idle"), self.ICON, restart_on_show=True)

  def _title_width_hint(self) -> int:
    return int(self._rect.width - self.LABEL_HORIZONTAL_PADDING * 2 - (self.ICON if self.value else 0))

  def _draw_content(self, btn_y: float):
    static, self._txt_icon = self._txt_icon, None
    try:
      super()._draw_content(btn_y)
    finally:
      self._txt_icon = static
    # same spot as BigButton's icon: top right, 30 px padding
    icon_rect = rl.Rectangle(self._rect.x + self._rect.width - 30 - self.ICON, btn_y + 30, self.ICON, self.ICON)
    if not self._player.render(icon_rect) and static is not None:
      rl.draw_texture_ex(static, rl.Vector2(icon_rect.x, icon_rect.y), 0, 1.0, rl.WHITE)


class AboutTuxPilotLayout(NavScroller):
  def __init__(self):
    super().__init__()
    params = Params()
    header = MascotHeader()
    cards = [GreyBigButton("", text) for text in
             branding.about_lines(params.get("Version"), params.get("GitBranch"), params.get("GitCommit"))]
    self._scroller.add_widgets([header, *cards])


def about_button(button_cls=BigButton) -> BigButton:
  """The settings entry that opens the About TuxPilot page."""
  panel = AboutTuxPilotLayout()
  btn = button_cls(branding.NAME.lower(), "", mascot_texture(64))
  btn.set_click_callback(lambda: gui_app.push_widget(panel))
  return btn
