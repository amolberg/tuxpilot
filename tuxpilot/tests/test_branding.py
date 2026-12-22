"""TuxPilot: branding tests (M11). Offline, no UI build needed: checks constants, assets and that the upstream UI
hooks are still in place after an upstream sync (see docs/tuxpilot/PATCHES.md)."""
import os
import struct
import subprocess
import tempfile
import unittest
from unittest import mock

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
    self.assertTrue(os.path.isfile(os.path.join(branding.MASCOT_DIR, "mascot.svg")))
    for size in branding.MASCOT_SIZES:
      path = branding.mascot_path(size)
      self.assertIsNotNone(path)
      self.assertTrue(os.path.isabs(path))  # gui_app.texture() joins onto ASSETS_DIR; absolute paths win
      self.assertEqual(png_size(path), (size, size))
    self.assertEqual(branding.mascot_path(50), branding.mascot_path(64))
    self.assertEqual(branding.mascot_path(100), branding.mascot_path(180))
    self.assertEqual(branding.mascot_path(1000), branding.mascot_path(512))

  def test_mascot_falls_back_when_not_png(self):
    # On the device an LFS pointer (or missing file) must give "no icon", never a non-PNG passed to the UI.
    with tempfile.TemporaryDirectory() as tmp:
      pointer = "version https://git-lfs.github.com/spec/v1\noid sha256:" + "0" * 64 + "\nsize 8221\n"
      with open(os.path.join(tmp, "mascot_64.png"), "w") as f:
        f.write(pointer)
      with mock.patch.object(branding, "MASCOT_DIR", tmp):
        self.assertIsNone(branding.mascot_path(64))  # LFS pointer
        self.assertIsNone(branding.mascot_path(96))  # missing file
      self.assertFalse(branding.is_png(os.path.join(tmp, "mascot_64.png")))
    self.assertTrue(branding.is_png(branding.mascot_path(64)))

  def test_assets_not_in_lfs(self):
    # TuxPilot assets must be plain git blobs: the device's updater only fetches LFS objects from comma's bucket.
    # The mascot previews in docs/tuxpilot/mascot/ stay out of LFS too (small files, reviewed on GitHub).
    files = [os.path.relpath(os.path.join(d, f), REPO)
             for top in (branding.ASSETS_DIR, os.path.join(REPO, "docs", "tuxpilot", "mascot"))
             for d, _, names in os.walk(top) for f in names]
    files += ["tuxpilot/assets/mascot/sheets/new_clip_64.png", "docs/tuxpilot/mascot/new.gif"]  # future files too
    try:
      out = subprocess.run(["git", "-C", REPO, "check-attr", "filter", "--", *files], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
      self.skipTest("not a git checkout")
    self.assertGreater(len(files), 50)
    self.assertNotIn("filter: lfs", out)

  def test_mascot_is_original(self):
    svg = read(branding.MASCOT_DIR, "mascot.svg")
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
    self.assertIn("mascot.draw_starting(", read(MICI, "onroad", "augmented_road_view.py"))  # M13, see test_mascot.py
    self.assertIn("about_button(SettingsBigButton)", read(MICI, "layouts", "settings", "settings.py"))

  def test_safety_texts_untouched(self):
    # alerts and the onroad view stay stock: no branding in events.py or the alert renderer
    self.assertNotIn("branding", read(REPO, "openpilot", "selfdrive", "selfdrived", "events.py"))
    self.assertNotIn("branding", read(MICI, "onroad", "alert_renderer.py"))


if __name__ == "__main__":
  unittest.main()
