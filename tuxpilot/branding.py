"""TuxPilot branding constants, kept in one place so the upstream UI hooks stay one-liners (see docs/tuxpilot/BRANDING.md)."""
import os

NAME = "TuxPilot"
TAGLINE = "sudo drive"  # owner decision, exact text

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")

# The TuxPilot mascot is an original flat penguin drawn for TuxPilot (tuxpilot/assets/mascot.svg),
# not the Larry Ewing Tux artwork. PNG renders at the sizes the mici UI uses.
MASCOT_SIZES = (64, 96, 180)


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def is_png(path: str) -> bool:
  """True only for a real PNG file. A Git LFS pointer or a missing file is not, so the UI never loads one."""
  try:
    with open(path, "rb") as f:
      return f.read(len(PNG_MAGIC)) == PNG_MAGIC
  except OSError:
    return False


def mascot_path(size: int = 64) -> str | None:
  """Absolute path to the mascot PNG closest to (and not smaller than) `size`, for gui_app.texture().
  None if that file isn't a real PNG (e.g. an LFS pointer), so callers fall back to no icon."""
  best = next((s for s in MASCOT_SIZES if s >= size), MASCOT_SIZES[-1])
  path = os.path.join(ASSETS_DIR, f"mascot_{best}.png")
  return path if is_png(path) else None


def starting_text() -> str:
  return f"{NAME} starting"


SUNNYPILOT_ACK = " ".join([
  "This project uses software from Haibin Wen and SUNNYPILOT LLC",
  "and is licensed under a custom license requiring permission for use.",
])


def about_lines(version: str | None, branch: str | None, commit: str | None) -> list[str]:
  """Text cards for the About TuxPilot settings page. The upstream openpilot version always stays visible."""
  lines = [
    f"openpilot {version or 'unknown'}" + (f"\n{branch} {commit[:7]}" if branch and commit else ""),
    "a personal openpilot fork for the MG4 EV",
    "MG4 port by Lukas Lötkolben",
    "openpilot by comma.ai (MIT)",
    SUNNYPILOT_ACK,
    "the driver is always responsible",
  ]
  return lines
