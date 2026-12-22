"""TuxPilot: "About TuxPilot" settings page for the comma four (mici) UI. Display only: reads Params, writes nothing."""
from openpilot.common.params import Params
from openpilot.selfdrive.ui.mici.widgets.button import BigButton, GreyBigButton
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.widgets.scroller import NavScroller

from tuxpilot import branding


class AboutTuxPilotLayout(NavScroller):
  def __init__(self):
    super().__init__()
    params = Params()
    header = GreyBigButton(branding.NAME, branding.TAGLINE, gui_app.texture(branding.mascot_path(96), 96, 96))
    cards = [GreyBigButton("", text) for text in
             branding.about_lines(params.get("Version"), params.get("GitBranch"), params.get("GitCommit"))]
    self._scroller.add_widgets([header, *cards])


def about_button(button_cls=BigButton) -> BigButton:
  """The settings entry that opens the About TuxPilot page."""
  panel = AboutTuxPilotLayout()
  btn = button_cls(branding.NAME.lower(), "", gui_app.texture(branding.mascot_path(64), 64, 64))
  btn.set_click_callback(lambda: gui_app.push_widget(panel))
  return btn
