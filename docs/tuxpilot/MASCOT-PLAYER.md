# TuxPilot mascot player: sheets, manifest and timing (M13)

The TuxPilot mascot is animated with **pre-rendered sprite sheets**, so the comma four (mici, raylib) and the
MG Utility "Comma" plugin (Kotlin/Compose) show it **pixel-identical**: both platforms ship the same PNG files and
the same `sheets.json`, and both pick the frame with the same rule. Nobody needs a vector animation engine on the
device or in the app.

- Source of truth: `tuxpilot/assets/mascot/` (`parts/*.svg`, `rig.json`, `anim/*.json`, `build.py`).
- What ships: `tuxpilot/assets/mascot/sheets/` (the PNG sheets + `sheets.json`). Copy that directory as-is.
- Python player (comma four): `tuxpilot/ui/mascot.py`. A reference Compose player is below.
- Previews: `docs/tuxpilot/mascot/` (`preview.png` contact sheet, one GIF per clip, design rounds in `rounds/`).

## Clips

| Clip | Frames @ fps | Loop | Use |
|---|---|---|---|
| `idle` | 120 @ 30 (4 s) | yes | Breathing, one blink per loop, one goggle glint |
| `wave` | 48 @ 30 (1.6 s) | no | Hello. The About page plays `wave`, then `idle` |
| `happy` | 36 @ 30 (1.2 s) | no | A small hop with the eyes closed in a smile |
| `thinking` | 72 @ 30 (2.4 s) | yes | Looks sideways, flipper on the chin. Loading / "starting" |
| `sleep` | 90 @ 30 (3 s) | yes | Offroad idle |
| `alert-sad` | 30 @ 30 (1 s) | no | A short flinch. **Non-safety UI only** (a failed download, a missing setting), never next to a driving alert |

Every one-shot clip ends on exactly the first frame of `idle` (a test checks it), so `<one-shot>` then `idle`
never jumps. Every loop ends where it starts.

**Where it may appear on the comma four:** the About TuxPilot page and the offroad "TuxPilot starting" view. Never
on the onroad/driving view and never in alerts. The MG Utility plugin should follow the same spirit: no animation
next to driving-relevant information.

## `sheets.json`

```json
{
  "version": 1,
  "sizes": [64, 128, 256],
  "clips": {
    "idle": {
      "fps": 30, "frames": 120, "loop": true,
      "sheets": {
        "64":  {"file": "idle_64.png",  "frame_w": 64,  "frame_h": 64,  "cols": 64, "rows": 2, "width": 4096, "height": 128,  "bytes": 39281, "sha256": "..."},
        "128": {"file": "idle_128.png", "frame_w": 128, "frame_h": 128, "cols": 32, "rows": 4, "width": 4096, "height": 512,  "bytes": ...,   "sha256": "..."},
        "256": {"file": "idle_256.png", "frame_w": 256, "frame_h": 256, "cols": 16, "rows": 8, "width": 4096, "height": 2048, "bytes": ...,   "sha256": "..."}
      }
    }
  }
}
```

- `version`: 1. A player must refuse other versions (show no mascot).
- `sizes`: frame sizes in px. Every clip has a sheet for every size.
- Per clip: `fps` (30 for all clips today), `frames` (n), `loop`.
- Per sheet: `file` (relative to `sheets.json`, same directory), `frame_w`/`frame_h` (square frames),
  `cols`/`rows` of the grid, `width`/`height` of the PNG, `bytes` and `sha256` of the file (the build writes them;
  a test checks them against the files, a player may verify them once when it installs the files).
- Extra keys (`comment`, `timing`, `layout`) are informative; ignore unknown keys.

**Layout:** a row-major grid with no gutter. Frame `i` is the rectangle

```
x = (i mod cols) * frame_w,   y = floor(i / cols) * frame_h,   w = frame_w,   h = frame_h
```

The last row may be partly empty. Sheets are at most 4096 px wide.

**Pixels:** 8-bit palette PNG with alpha (tRNS), sRGB, straight (non-premultiplied) alpha. Fully transparent pixels
carry the outline colour `#16181D`, and every silhouette edge is that outline colour, so bilinear filtering shows no
fringe with straight alpha, and premultiplying on load (Android's default for `Bitmap`) gives `(0,0,0,0)` there as
usual. The character never touches a frame edge (the build fails otherwise), so frames don't bleed into each other.
Decode as RGBA; don't recolour.

**Picking a size:** use the smallest size that is at least the display size in physical pixels, else the largest.
Draw 1:1 when you can (crisp, and cheap on the comma four's CPU renderer); otherwise scale down with bilinear
filtering. Don't scale up past 256.

## Timing rule (identical on both platforms)

```
t      = seconds the clip has been visible (monotonic wall clock)
frame  = floor(t * fps) mod frames          if loop
frame  = min(floor(t * fps), frames - 1)    if not loop (holds the last frame)
```

- **Wall clock, not a frame counter.** A slow UI frame skips animation frames, it does not slow the animation.
  Python uses `time.monotonic()`, Compose the frame clock (`withFrameNanos`, monotonic).
- **Visible time only.** The clock pauses while the mascot is not drawn. A gap of more than **0.25 s** between two
  draws counts as "was hidden" and adds nothing.
- **Sequences** (e.g. `wave` then `idle`): play each one-shot clip once, subtract its duration (`frames / fps`) from
  `t`, move to the next. The last clip loops (or holds its last frame if it's a one-shot).
- **Restart on show** (the About page): when the mascot comes back after being hidden, start the sequence again
  from `t = 0`, so it waves every time the page opens. Otherwise (the "starting" view) it resumes.
- **Missing or corrupt files:** no manifest, an unknown version, a sheet that is not a PNG (e.g. a Git LFS pointer)
  or whose size doesn't match the manifest means **no mascot**, never a crash or a placeholder.

The Python reference is `MascotPlayer.tick()` in `tuxpilot/ui/mascot.py`; its tests
(`tuxpilot/tests/test_mascot.py`) pin these rules.

## Reference Compose player

For the MG Utility team. It's a sketch against the rules above (kotlinx.serialization for the manifest, the sheets
loaded once as `ImageBitmap`s by the plugin), not a file in this repo.

```kotlin
@Serializable data class SheetInfo(val file: String, val frame_w: Int, val frame_h: Int, val cols: Int, val rows: Int,
                                   val width: Int, val height: Int, val bytes: Long, val sha256: String)
@Serializable data class ClipInfo(val fps: Int, val frames: Int, val loop: Boolean, val sheets: Map<String, SheetInfo>)
@Serializable data class MascotManifest(val version: Int, val sizes: List<Int>, val clips: Map<String, ClipInfo>)

private val json = Json { ignoreUnknownKeys = true }

/** null = no mascot (missing, corrupt or unknown version). */
fun parseManifest(text: String): MascotManifest? =
    runCatching { json.decodeFromString<MascotManifest>(text) }.getOrNull()?.takeIf { it.version == 1 }

/** The shared timing rule. */
fun frameIndex(t: Double, fps: Int, frames: Int, loop: Boolean): Int {
    val n = floor(t * fps).toInt().coerceAtLeast(0)
    return if (loop) n % frames else minOf(n, frames - 1)
}

/** Clip and local time for a sequence like listOf("wave", "idle"). */
fun resolve(m: MascotManifest, sequence: List<String>, visible: Double): Pair<ClipInfo, Double> {
    var t = visible
    var i = 0
    var clip = m.clips.getValue(sequence[0])
    while (!clip.loop && i < sequence.lastIndex && t >= clip.frames.toDouble() / clip.fps) {
        t -= clip.frames.toDouble() / clip.fps
        clip = m.clips.getValue(sequence[++i])
    }
    return clip to t
}

private const val MAX_GAP_S = 0.25

@Composable
fun MascotSprite(
    manifest: MascotManifest,
    sequence: List<String>,            // e.g. listOf("wave", "idle"), listOf("thinking")
    sheet: (file: String) -> ImageBitmap?,  // the plugin's loaded sheets; null = missing/corrupt -> draws nothing
    size: Dp,
    restartOnShow: Boolean = false,
    modifier: Modifier = Modifier,
) {
    if (sequence.isEmpty() || sequence.any { it !in manifest.clips }) return
    var visible by remember(sequence) { mutableDoubleStateOf(0.0) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(sequence, restartOnShow) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {  // the clock only runs while shown
            if (restartOnShow) visible = 0.0
            var last = -1L
            while (true) withFrameNanos { now ->
                if (last >= 0) {
                    val dt = (now - last) / 1e9
                    if (dt <= MAX_GAP_S) visible += dt  // a longer gap means we were hidden: it doesn't count
                }
                last = now
            }
        }
    }
    val px = with(LocalDensity.current) { size.roundToPx() }
    val frameSize = manifest.sizes.sorted().firstOrNull { it >= px } ?: manifest.sizes.max()
    val (clip, t) = resolve(manifest, sequence, visible)
    val info = clip.sheets[frameSize.toString()] ?: return
    val bitmap = sheet(info.file)?.takeIf { it.width == info.width && it.height == info.height } ?: return
    val i = frameIndex(t, clip.fps, clip.frames, clip.loop)
    Canvas(modifier.size(size)) {
        drawImage(
            image = bitmap,
            srcOffset = IntOffset((i % info.cols) * info.frame_w, (i / info.cols) * info.frame_h),
            srcSize = IntSize(info.frame_w, info.frame_h),
            dstSize = IntSize(this.size.width.roundToInt(), this.size.height.roundToInt()),
            filterQuality = FilterQuality.Low,  // bilinear
        )
    }
}
```

Usage: `MascotSprite(manifest, listOf("wave", "idle"), sheets::get, 96.dp, restartOnShow = true)` for an "about"
screen, `MascotSprite(manifest, listOf("thinking"), sheets::get, 96.dp)` while connecting.

## Rebuilding

Only needed after changing a part, the rig or a clip. Dev-only tools, never on the device:

```
python3 -m venv .venv && .venv/bin/pip install -r tuxpilot/assets/mascot/requirements-dev.txt
.venv/bin/python tuxpilot/assets/mascot/build.py               # sheets, sheets.json, statics, previews
.venv/bin/python tuxpilot/assets/mascot/build.py --round 5     # also keeps the contact sheet as rounds/round5.png
```

The build is reproducible: two runs with the pinned versions give byte-identical files (sheets, manifest, statics,
GIFs, contact sheet). Other versions of resvg, libimagequant or oxipng may change the bytes (and so the `sha256`
values) but not the look. After a rebuild, `pytest tuxpilot/tests/test_mascot.py` checks the manifest against the
files, and that the loops are seamless and the one-shots end on `idle`'s first frame.

Rig and clip format, briefly (details in `rig.json`'s `comment`): every part is an SVG in one shared 512x512
canvas with a pivot, a z-order and an optional parent; a clip has per-part tracks for `tx`, `ty`, `rot` (degrees),
`sx`, `sy`, `opacity` and `z`, each a list of `[frame, value, easing]` keyframes (`linear`, `step`, `inSine`,
`outSine`, `inOutSine`, `inQuad`, `outQuad`, `inOutQuad`, `outCubic`, `inOutCubic`, `outBack`; the easing shapes
the segment that starts at that keyframe).
