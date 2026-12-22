"""TuxPilot: "About TuxPilot" settings page for the comma four (mici) UI. Display only: reads Params, writes nothing."""
from openpilot.common.params import Params
from openpilot.selfdrive.ui.mici.widgets.button import BigButton, GreyBigButton
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.widgets.scroller import NavScroller

from tuxpilot import branding


def mascot_texture(size: int):
  """The mascot as a texture, or None (no icon) if the asset is missing or not a real PNG."""
  path = branding.mascot_path(size)
  if path is None:
    return None
  try:
    return gui_app.texture(path, size, size)
  except Exception:
    return None


class AboutTuxPilotLayout(NavScroller):
  def __init__(self):
    super().__init__()
    params = Params()
    header = GreyBigButton(branding.NAME, branding.TAGLINE, mascot_texture(96))
    cards = [GreyBigButton("", text) for text in
             branding.about_lines(params.get("Version"), params.get("GitBranch"), params.get("GitCommit"))]
    self._scroller.add_widgets([header, *cards])


def about_button(button_cls=BigButton) -> BigButton:
  """The settings entry that opens the About TuxPilot page."""
  panel = AboutTuxPilotLayout()
  btn = button_cls(branding.NAME.lower(), "", mascot_texture(64))
  btn.set_click_callback(lambda: gui_app.push_widget(panel))
  return btn
