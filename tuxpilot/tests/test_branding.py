"""TuxPilot: branding tests (M11). Offline, no UI build needed: checks constants, assets and that the upstream UI
hooks are still in place after an upstream sync (see docs/tuxpilot/PATCHES.md)."""
import os
import struct
import unittest

from tuxpilot import branding

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MICI = os.path.join(REPO, "openpilot", "selfdrive", "ui", "mici")


def png_size(path: str) -> tuple[int, int]:
  with open(path, "rb") as f:
    head = f.read(24)
  assert head[:8] == b"\x89PNG\r\n\x1a\n", path
  return struct.unpack(">II", head[16:24])


def read(*parts: str) -> str:
  with open(os.path.join(*parts)) as f:
    return f.read()


class TestBranding(unittest.TestCase):
  def test_name_and_tagline(self):
    self.assertEqual(branding.NAME, "TuxPilot")
    self.assertEqual(branding.TAGLINE, "sudo drive")  # exact owner decision
    self.assertEqual(branding.starting_text(), "TuxPilot starting")

  def test_mascot_assets(self):
    self.assertTrue(os.path.isfile(os.path.join(branding.ASSETS_DIR, "mascot.svg")))
    for size in branding.MASCOT_SIZES:
      path = branding.mascot_path(size)
      self.assertTrue(os.path.isabs(path))  # gui_app.texture() joins onto ASSETS_DIR; absolute paths win
      self.assertEqual(png_size(path), (size, size))
    self.assertEqual(branding.mascot_path(50), branding.mascot_path(64))
    self.assertEqual(branding.mascot_path(1000), branding.mascot_path(180))

  def test_mascot_is_original(self):
    svg = read(branding.ASSETS_DIR, "mascot.svg")
    self.assertIn("original", svg)
    self.assertNotIn("Larry Ewing", svg.replace("Not the Larry Ewing Tux artwork", ""))

  def test_about_keeps_upstream_version_visible(self):
    lines = branding.about_lines("1.0.1", "tuxpilot", "abcdef1234")
    self.assertTrue(lines[0].startswith("openpilot 1.0.1"))
    self.assertIn("tuxpilot abcdef1", lines[0])
    self.assertTrue(any("SUNNYPILOT LLC" in line for line in lines))  # required sunnypilot acknowledgment
    self.assertTrue(branding.about_lines(None, None, None)[0].startswith("openpilot unknown"))

  def test_upstream_hooks_present(self):
    self.assertIn("UnifiedLabel(branding.NAME", read(MICI, "layouts", "home.py"))
    self.assertIn("branding.starting_text()", read(MICI, "onroad", "augmented_road_view.py"))
    self.assertIn("about_button(SettingsBigButton)", read(MICI, "layouts", "settings", "settings.py"))

  def test_safety_texts_untouched(self):
    # alerts and the onroad view stay stock: no branding in events.py or the alert renderer
    self.assertNotIn("branding", read(REPO, "openpilot", "selfdrive", "selfdrived", "events.py"))
    self.assertNotIn("branding", read(MICI, "onroad", "alert_renderer.py"))


if __name__ == "__main__":
  unittest.main()
