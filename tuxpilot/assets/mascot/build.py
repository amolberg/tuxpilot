"""TuxPilot mascot v2 build: rig (parts/*.svg + rig.json) + clips (anim/*.json) -> sprite sheets, manifest, statics,
previews. Dev-only. The device and the MG Utility plugin only ship the outputs (sheets/*.png + sheets/sheets.json).

  python3 -m venv .venv && .venv/bin/pip install -r tuxpilot/assets/mascot/requirements-dev.txt
  .venv/bin/python tuxpilot/assets/mascot/build.py              # rebuild everything (byte-identical for the same tool versions)
  .venv/bin/python tuxpilot/assets/mascot/build.py --round 4    # also keep the contact sheet as docs/tuxpilot/mascot/rounds/round4.png

See docs/tuxpilot/MASCOT-PLAYER.md for the manifest format and the frame-timing rule.
"""
import argparse
import copy
import hashlib
import io
import itertools
import json
import math
import os
import shutil
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SHEETS_DIR = os.path.join(HERE, "sheets")
DOCS_DIR = os.path.join(REPO, "docs", "tuxpilot", "mascot")

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

SHEET_SIZES = (64, 128, 256)
STATIC_SIZES = (64, 96, 180, 256, 512)
MAX_SHEET_WIDTH = 4096  # stay well inside GPU/raylib texture limits on both platforms
CLIPS = ("idle", "wave", "happy", "thinking", "sleep", "alert-sad")
UI_BG = (0x1B, 0x1D, 0x22)
CHANNELS = {"tx": 0.0, "ty": 0.0, "rot": 0.0, "sx": 1.0, "sy": 1.0, "opacity": 1.0, "z": None}

# ---------------------------------------------------------------- easing


def _out_back(t: float) -> float:
  c1 = 1.70158
  return 1 + (c1 + 1) * (t - 1) ** 3 + c1 * (t - 1) ** 2


EASINGS = {
  "linear": lambda t: t,
  "step": lambda t: 0.0,
  "inSine": lambda t: 1 - math.cos(t * math.pi / 2),
  "outSine": lambda t: math.sin(t * math.pi / 2),
  "inOutSine": lambda t: -(math.cos(math.pi * t) - 1) / 2,
  "inQuad": lambda t: t * t,
  "outQuad": lambda t: 1 - (1 - t) ** 2,
  "inOutQuad": lambda t: 2 * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 2 / 2,
  "outCubic": lambda t: 1 - (1 - t) ** 3,
  "inOutCubic": lambda t: 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2,
  "outBack": _out_back,
}

# ---------------------------------------------------------------- rig + clips


def load_json(path: str):
  with open(path) as f:
    return json.load(f)


class Rig:
  def __init__(self, path: str = os.path.join(HERE, "rig.json")):
    data = load_json(path)
    self.canvas = data["canvas"]
    self.view = data["view"]
    self.static_view = data["static_view"]
    self.small = data.get("small", {"max_size": 0, "scale": {}})
    self.outline = data["outline"]
    self.poses = data.get("poses", {})
    self.parts: dict[str, dict] = {}
    for order, p in enumerate(data["parts"]):
      if p.get("parent") is not None and p["parent"] not in self.parts:
        raise ValueError(f"rig: parent of {p['name']} must come first")
      p = dict(p, order=order)
      if "file" in p:
        p["defs"], p["body"], p["ids"] = self._load_part(os.path.join(HERE, p["file"]))
      self.parts[p["name"]] = p
    for p in self.parts.values():
      if "clip" in p and p["clip"]["id"] not in self.parts[p["clip"]["part"]]["ids"]:
        raise ValueError(f"rig: clip shape {p['clip']} not found")

  @staticmethod
  def _load_part(path: str):
    root = ET.parse(path).getroot()
    defs, body, ids = [], [], {}
    for el in root.iter():
      if el.get("id"):
        ids[el.get("id")] = el
    for child in root:
      if child.tag == f"{{{SVG_NS}}}defs":
        defs += [ET.tostring(c, encoding="unicode").strip() for c in child]
      else:
        body.append(ET.tostring(child, encoding="unicode").strip())
    return defs, body, ids

  def rest_values(self, name: str) -> dict:
    p = self.parts[name]
    v = dict(CHANNELS)
    v["z"] = p.get("z", 0)
    v.update(p.get("rest", {}))
    return v


class Clip:
  def __init__(self, rig: Rig, path: str):
    data = load_json(path)
    self.name = data["name"]
    self.fps = int(data["fps"])
    self.frames = int(data["frames"])
    self.loop = bool(data["loop"])
    self.easing = data.get("easing", "inOutSine")
    self.tracks = data.get("tracks", {})
    for part, chans in self.tracks.items():
      if part not in rig.parts:
        raise ValueError(f"{path}: unknown part {part}")
      for chan, keys in chans.items():
        if chan not in CHANNELS:
          raise ValueError(f"{path}: unknown channel {part}.{chan}")
        frames = [k[0] for k in keys]
        if frames != sorted(frames):
          raise ValueError(f"{path}: keyframes of {part}.{chan} not sorted")
        for k in keys:
          if len(k) > 2 and k[2] not in EASINGS:
            raise ValueError(f"{path}: unknown easing {k[2]}")

  def sample(self, keys: list, f: float):
    if f <= keys[0][0]:
      return keys[0][1]
    for a, b in itertools.pairwise(keys):
      if a[0] <= f < b[0]:
        t = (f - a[0]) / (b[0] - a[0])
        ease = a[2] if len(a) > 2 else self.easing
        return a[1] + (b[1] - a[1]) * EASINGS[ease](t)
    return keys[-1][1]

  def pose(self, rig: Rig, frame: int) -> dict:
    values = {name: rig.rest_values(name) for name in rig.parts}
    for part, chans in self.tracks.items():
      for chan, keys in chans.items():
        v = self.sample(keys, frame)
        values[part][chan] = int(round(v)) if chan == "z" else v
    return values


def static_pose(rig: Rig, pose: str = "rest") -> dict:
  values = {name: rig.rest_values(name) for name in rig.parts}
  for part, chans in rig.poses[pose].items():
    values[part].update(chans)
  return values


def load_clips(rig: Rig) -> dict[str, Clip]:
  return {name: Clip(rig, os.path.join(HERE, "anim", f"{name}.json")) for name in CLIPS}

# ---------------------------------------------------------------- compose


def _mul(a, b):
  # 2D affine matrices as (a, b, c, d, e, f) like SVG matrix()
  return (a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1],
          a[0] * b[2] + a[2] * b[3], a[1] * b[2] + a[3] * b[3],
          a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5])


def local_matrix(v: dict, pivot) -> tuple:
  px, py = pivot
  r = math.radians(v["rot"])
  cos, sin = math.cos(r), math.sin(r)
  m = (1, 0, 0, 1, v["tx"] + px, v["ty"] + py)
  m = _mul(m, (cos, sin, -sin, cos, 0, 0))
  m = _mul(m, (v["sx"], 0, 0, v["sy"], 0, 0))
  return _mul(m, (1, 0, 0, 1, -px, -py))


def _fmt(x: float) -> str:
  s = f"{x:.4f}".rstrip("0").rstrip(".")
  return "0" if s in ("-0", "") else s


def _matrix_attr(m) -> str:
  return "matrix(" + " ".join(_fmt(x) for x in m) + ")"


def compose_svg(rig: Rig, values: dict, comment: str = "", view=None, size: int | None = None) -> str:
  if size is not None and size <= rig.small["max_size"]:  # small renders: bolder features (scales multiply the pose's)
    values = {k: dict(v) for k, v in values.items()}
    for part, k in rig.small["scale"].items():
      values[part]["sx"] *= k
      values[part]["sy"] *= k
  world, alpha = {}, {}
  for name, p in rig.parts.items():  # parents come first
    m = local_matrix(values[name], p["pivot"])
    o = max(0.0, min(1.0, values[name]["opacity"]))
    if p.get("parent"):
      m = _mul(world[p["parent"]], m)
      o *= alpha[p["parent"]]
    world[name], alpha[name] = m, o

  defs, layers = [], []
  drawn = sorted((p for p in rig.parts.values() if "file" in p and alpha[p["name"]] > 0.001 and (size or 9999) >= p.get("min_size", 0)),
                 key=lambda p: (values[p["name"]]["z"], p["order"]))
  for p in rig.parts.values():
    if "file" in p:
      defs += p["defs"]
  for p in drawn:
    name = p["name"]
    op = f' opacity="{_fmt(alpha[name])}"' if alpha[name] < 0.999 else ""
    g = f'<g transform="{_matrix_attr(world[name])}"{op}>' + "".join(p["body"]) + "</g>"
    if "clip" in p:
      src = rig.parts[p["clip"]["part"]]
      shape = copy.deepcopy(src["ids"][p["clip"]["id"]])
      del shape.attrib["id"]
      for attr in ("fill", "stroke", "stroke-width"):
        shape.attrib.pop(attr, None)
      shape.set("transform", _matrix_attr(world[src["name"]]))
      cid = f"clip-{name}"
      defs.append(f'<clipPath id="{cid}">' + ET.tostring(shape, encoding="unicode").strip() + "</clipPath>")
      g = f'<g clip-path="url(#{cid})">{g}</g>'
    layers.append(g)

  vx, vy, vw, vh = view or rig.view
  head = f"<!-- {comment} -->\n" if comment else ""
  svg_open = f'<svg xmlns="{SVG_NS}" viewBox="{_fmt(vx)} {_fmt(vy)} {_fmt(vw)} {_fmt(vh)}" width="{_fmt(vw)}" height="{_fmt(vh)}">'
  return f'<?xml version="1.0" encoding="UTF-8"?>\n{head}{svg_open}\n<defs>{"".join(defs)}</defs>\n' + "\n".join(layers) + "\n</svg>\n"

# ---------------------------------------------------------------- render + encode


def render(svg: str, size: int, background: tuple | None = None):
  import resvg_py
  from PIL import Image
  img = Image.open(io.BytesIO(bytes(resvg_py.svg_to_bytes(svg_string=svg, width=size, height=size)))).convert("RGBA")
  if background is not None:
    bg = Image.new("RGBA", img.size, background + (255,))
    bg.alpha_composite(img)
    return bg
  return img


def _rgb(hex_colour: str) -> tuple:
  return tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))


def premultiplied_safe(img, outline_hex: str):
  """Give fully transparent pixels the outline colour. Every silhouette edge is the outline colour, so bilinear sampling
  with straight alpha shows no light/dark fringe, and premultiplying on load gives (0,0,0,0) as usual."""
  from PIL import Image
  fill = Image.new("RGBA", img.size, _rgb(outline_hex) + (0,))
  mask = img.getchannel("A").point(lambda v: 255 if v == 0 else 0)
  out = img.copy()
  out.paste(fill, (0, 0), mask)
  return out


def quantize(img, outline_hex: str, colors: int = 256):
  """RGBA -> palette PNG with alpha (libimagequant, no dithering: deterministic and visually lossless for this art).
  The fully transparent palette entries get the outline colour too (premultiplied-safe, as above)."""
  import imagequant
  q = imagequant.quantize_pil_image(img.convert("RGBA"), dithering_level=0.0, max_colors=colors, min_quality=0, max_quality=100)
  pal = q.getpalette("RGBA")
  rgb = _rgb(outline_hex)
  for i in range(0, len(pal), 4):
    if pal[i + 3] == 0:
      pal[i:i + 3] = rgb
  q.putpalette(pal, "RGBA")
  return q


def encode_png(img) -> bytes:
  import oxipng
  buf = io.BytesIO()
  img.save(buf, "PNG", compress_level=9)
  return oxipng.optimize_from_memory(buf.getvalue(), level=4, strip=oxipng.StripChunks.all())


def write_bytes(path: str, data: bytes) -> None:
  os.makedirs(os.path.dirname(path), exist_ok=True)
  with open(path, "wb") as f:
    f.write(data)


def check_margin(img, what: str, margin: int = 1) -> None:
  a = img.getchannel("A")
  w, h = img.size
  for box in ((0, 0, w, margin), (0, h - margin, w, h), (0, 0, margin, h), (w - margin, 0, w, h)):
    if a.crop(box).getextrema()[1] != 0:
      raise SystemExit(f"{what}: the character touches the frame edge, it would be cut off")

# ---------------------------------------------------------------- outputs


def build_sheets(rig: Rig, clips: dict[str, Clip]) -> dict:
  from PIL import Image
  manifest = {
    "version": 1,
    "comment": "TuxPilot mascot v2 sprite sheets, generated by tuxpilot/assets/mascot/build.py. Do not edit. Format: docs/tuxpilot/MASCOT-PLAYER.md",
    "timing": "frame = floor(t * fps) mod frames if loop else min(floor(t * fps), frames - 1); t = seconds the clip has been visible",
    "layout": "row-major grid, no gutter: frame i is at x = (i mod cols) * frame_w, y = floor(i / cols) * frame_h",
    "sizes": list(SHEET_SIZES),
    "clips": {},
  }
  for name, clip in clips.items():
    poses = [clip.pose(rig, f) for f in range(clip.frames)]
    entry = {"fps": clip.fps, "frames": clip.frames, "loop": clip.loop, "sheets": {}}
    for size in SHEET_SIZES:
      cols = min(clip.frames, MAX_SHEET_WIDTH // size)
      rows = math.ceil(clip.frames / cols)
      sheet = Image.new("RGBA", (cols * size, rows * size), (0, 0, 0, 0))
      for i, pose in enumerate(poses):
        frame = render(compose_svg(rig, pose, size=size), size)
        check_margin(frame, f"{name} frame {i} @{size}")
        sheet.paste(frame, ((i % cols) * size, (i // cols) * size))
      data = encode_png(quantize(premultiplied_safe(sheet, rig.outline), rig.outline))
      fname = f"{name}_{size}.png"
      write_bytes(os.path.join(SHEETS_DIR, fname), data)
      entry["sheets"][str(size)] = {"file": fname, "frame_w": size, "frame_h": size, "cols": cols, "rows": rows,
                                    "width": cols * size, "height": rows * size, "bytes": len(data),
                                    "sha256": hashlib.sha256(data).hexdigest()}
      print(f"  {fname}: {cols}x{rows} frames, {len(data) / 1024:.0f} KiB")
    manifest["clips"][name] = entry
  write_bytes(os.path.join(SHEETS_DIR, "sheets.json"), (json.dumps(manifest, indent=2) + "\n").encode())
  return manifest


STATIC_COMMENT = " ".join([
  "TuxPilot mascot v2: an original penguin co-pilot drawn for TuxPilot. Not the Larry Ewing Tux artwork.",
  "Licence: MIT, same as TuxPilot's own code. Generated from parts/ + rig.json by build.py (rest pose).",
])


def build_statics(rig: Rig) -> None:
  write_bytes(os.path.join(HERE, "mascot.svg"), compose_svg(rig, static_pose(rig), STATIC_COMMENT, rig.static_view).encode())
  for size in STATIC_SIZES:
    svg = compose_svg(rig, static_pose(rig), view=rig.static_view, size=size)
    write_bytes(os.path.join(HERE, f"mascot_{size}.png"), encode_png(premultiplied_safe(render(svg, size), rig.outline)))


def _font(size: int):
  from PIL import ImageFont
  return ImageFont.load_default(size=size)


def build_previews(rig: Rig, clips: dict[str, Clip]) -> None:
  from PIL import Image, ImageDraw
  os.makedirs(DOCS_DIR, exist_ok=True)

  # one GIF per clip, on the UI background (GIF has no real alpha). One shared palette per clip keeps the frame deltas small.
  gif = 160
  for name, clip in clips.items():
    strip = Image.new("RGBA", (gif, gif * clip.frames))
    for f in range(clip.frames):
      strip.paste(render(compose_svg(rig, clip.pose(rig, f)), gif, UI_BG), (0, f * gif))
    q = quantize(strip, rig.outline, 64)
    frames = [q.crop((0, f * gif, gif, (f + 1) * gif)) for f in range(clip.frames)]
    durations = [(30, 30, 40)[i % 3] for i in range(len(frames))]  # 33.3 ms average = 30 fps in 10 ms GIF ticks
    buf = io.BytesIO()
    frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=durations, loop=0 if clip.loop else 1,
                   optimize=False, disposal=1)
    write_bytes(os.path.join(DOCS_DIR, f"{name}.gif"), buf.getvalue())

  # contact sheet
  pad, label_h = 24, 34
  white = (255, 255, 255)
  big = 512
  cell = 200
  clip_w = 3 * cell + 2 * 8
  width = max(pad * 3 + big * 2 + 300, pad * 3 + clip_w * 2)
  clip_rows = math.ceil(len(clips) / 2)
  height = pad + label_h + big + pad + clip_rows * (label_h + cell + pad)
  sheet = Image.new("RGB", (width, height), (0x2A, 0x2D, 0x34))
  draw = ImageDraw.Draw(sheet)
  f_label = _font(22)

  rest = compose_svg(rig, static_pose(rig), view=rig.static_view)  # exactly the static exports
  x, y = pad, pad
  draw.text((x, y), "static 512 on #1b1d22", fill=white, font=f_label)
  sheet.paste(render(rest, big, UI_BG).convert("RGB"), (x, y + label_h))
  x += big + pad
  draw.text((x, y), "static 512 on white", fill=white, font=f_label)
  sheet.paste(render(rest, big, (255, 255, 255)).convert("RGB"), (x, y + label_h))
  x += big + pad
  draw.text((x, y), "64 px (1:1)", fill=white, font=f_label)
  rest64 = compose_svg(rig, static_pose(rig), view=rig.static_view, size=64)
  sheet.paste(render(rest64, 64, UI_BG).convert("RGB"), (x, y + label_h))
  sheet.paste(render(rest64, 64, (255, 255, 255)).convert("RGB"), (x + 64 + 12, y + label_h))
  draw.text((x, y + label_h + 64 + 14), "128 px", fill=white, font=f_label)
  sheet.paste(render(rest, 128, UI_BG).convert("RGB"), (x, y + label_h + 64 + 14 + label_h))
  py = y + label_h + 64 + 14 + label_h + 128 + 14
  draw.text((x, py), "pilot pose (wheel)", fill=white, font=f_label)
  sheet.paste(render(compose_svg(rig, static_pose(rig, "pilot"), view=rig.static_view), 256, UI_BG).convert("RGB"), (x, py + label_h))

  y = pad + label_h + big + pad
  for i, (name, clip) in enumerate(clips.items()):
    cx = pad + (i % 2) * (clip_w + pad)
    cy = y + (i // 2) * (label_h + cell + pad)
    picks = (0, clip.frames // 2, clip.frames - 1)
    draw.text((cx, cy), f"{name}  ({clip.frames} f @ {clip.fps} fps, {'loop' if clip.loop else 'once'})  frames {picks}", fill=white, font=f_label)
    for j, fi in enumerate(picks):
      sheet.paste(render(compose_svg(rig, clip.pose(rig, fi)), cell, UI_BG).convert("RGB"), (cx + j * (cell + 8), cy + label_h))
  write_bytes(os.path.join(DOCS_DIR, "preview.png"), encode_png(quantize(sheet, rig.outline)))


def main(argv=None) -> int:
  ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  ap.add_argument("--round", type=int, help="also copy the contact sheet to docs/tuxpilot/mascot/rounds/round<N>.png")
  ap.add_argument("--preview-only", action="store_true", help="only the contact sheet and GIFs (fast design iteration)")
  args = ap.parse_args(argv)
  try:
    import oxipng  # noqa: F401
    import PIL  # noqa: F401
    import imagequant  # noqa: F401
    import resvg_py  # noqa: F401
  except ImportError as e:
    print(f"missing dev dependency ({e}); install tuxpilot/assets/mascot/requirements-dev.txt into a venv", file=sys.stderr)
    return 1
  rig = Rig()
  clips = load_clips(rig)
  if not args.preview_only:
    print("sheets:")
    build_sheets(rig, clips)
    build_statics(rig)
  build_previews(rig, clips)
  if args.round:
    dst = os.path.join(DOCS_DIR, "rounds", f"round{args.round}.png")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(os.path.join(DOCS_DIR, "preview.png"), dst)
    print(f"kept {os.path.relpath(dst, REPO)}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
