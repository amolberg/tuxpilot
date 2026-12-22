# TuxPilot mascot v2: design rounds

Each round's contact sheet is kept as `round<N>.png` (made with `build.py --round N`). The self-critique is written
after looking at the render, against the brief's quality bar: silhouette at 64 px, eyes and highlights, beak,
proportions (head about 45 %), shading, outline consistency, goggles detail, and readability across frames.

## Round 1 (`round1.png`)

First full rig: 2-tone shading per part (base + shifted-shade crescent), belly gradient, 8 px outlines, brass and
teal aviator goggles pushed up on the forehead, smug half-lids, a smirk line on the beak, six clips.

What works: the face reads at once (big eyes with two highlights each, the smug lids, goggles with lens shine). The
palette is clean, and 64 px still shows goggles, eyes, beak and feet. `happy` (hop with ^^ eyes) and `sleep` read well.

Problems:
- **Still "a head sitting on an egg"**, the exact v1 complaint: the head's full outline cuts across the chest, so the
  head looks like a separate ball. Fix: one silhouette. Draw the head and body outlines first and both fills on top
  ("union outline"), so the head flows into the body and only the outer contour is outlined.
- Head is about 51 % of the height (brief: about 45 %). Shrink the head a bit and lengthen the body.
- On `#1b1d22` the dark outline disappears and the charcoal body only barely separates from the background. Add a
  soft white rim light on the top-left edges of head and body.
- Pupils sit toward the nose, so it looks slightly cross-eyed. Center them.
- Flippers are stiff, symmetric petals. Make them wing-shaped (wider at the shoulder, tip curving outward).
- The belly's top almost meets the face mask, so there is no "chin". Start the belly lower.
- `thinking`: the flipper over the chin reads like a scarf, its tip sticks out past the beak. Shorter, tip under
  the beak.
- `sleep`: the z's are too small and dim at 200 px.

## Round 2 (`round2.png`)

Changes: union outline (head and body outlines are separate parts drawn below all fills, so only the outer contour
shows); head scaled to 0.94 in the rig and the body lengthened (head now about 45 % of the standing height); soft
white rim light on the top-left of head and body; pupils centered; belly starts lower so there is a dark "chin" band;
wing-shaped flippers.

What works: the head now flows into the body, one chubby silhouette instead of a ball on an egg. The rim light lifts
the charcoal off `#1b1d22`. The face (mask, eyes, goggles) is unchanged and still the strongest part.

Problems (looked at a 2x close-up of the face and the `thinking` pose):
- The flipper roots end in a flat cut with a hard corner at the shoulder.
- `thinking` still reads like a scarf: a rigid flipper rotated from the shoulder can't reach the chin; it only
  sweeps a dark band across the chest.
- The lids read tired more than smug (the left one is too low and cream-heavy).
- No cheeks; the face is a bit flat. The z's of `sleep` are still too small. The lower beak is hidden, so the smirk
  only comes from one small line.

## Round 3 (`round3.png`)

Changes: rounded flipper roots tucked into the body; a dedicated folded-wing sprite for `thinking` (sprite swap via
opacity: the wing bends at the elbow and its tip rests under the beak); symmetric, flat smug lids with a thicker
lash line; amber blush on the cheeks; lower beak offset to the right so the smirk shows; bigger z's.

What works: `thinking` now clearly reads as "hmm, flipper on the chin". The face has warmth (blush) and the smug look
reads. `happy`, `sleep` and `wave` key frames read at 200 px.

Problems (checked the in-between frames the contact sheet does not show: blink, glint, wave peak, flinch):
- Blink: the closed frames show the lids as blank cream ovals, it looks like the eyes vanish.
- `alert-sad`: the flinch itself is not readable, only the later sad lids are.
- `happy`'s hop and the raised flippers leave the 512 canvas (the build's edge check fails at 64 px).
- At 64 px (real pixels, zoomed with nearest-neighbour) the eyes become grey mush: thin outlines, cream lids and
  white sclera blur together.
- Size: 4.7 MB of truecolor sheets, over the ~3 MB budget.

## Round 4 (`round4.png`, final)

Changes: the blink swaps to the closed-eye arcs for its 3 closed frames (half lid, closed, half lid); the flinch
gets a wide-eyed beat (lids up) before the sad lids; a padded frame `view` in the rig, so hops and raised flippers
stay inside the cell; a small-size rule (lids are dropped below 96 px, face features are 1.14x at 64 px), so the
64 px icon and sheet show clear white eyes with dark pupils; a feather tuft on the head for a more distinctive
silhouette; the hop is a bit lower; sheets are palette PNGs via libimagequant without dithering (2.1 MB, no visible
difference against truecolor in a 2x side-by-side, no banding on the belly gradient).

Self-check against the brief: original penguin (no Tux geometry), reads "Linux penguin, pilot" through the goggles and
the optional wheel; confident, slightly smug (half lids and the smirk); head about 45 %; 2-tone shading on every
part plus a soft belly gradient; consistent 8 px outer outline, 6 to 7 px inner lines; reads at 64 px on dark and on
white; every clip has a clear key pose.

Known limits, for the reviewer: the clips are short (1 to 4 s) to keep the sheets small; the expressions that depend
on the lids (smug, sad, skeptical) are simplified at 64 px; the wheel is a rig option (`pilot` pose), shown in the
contact sheet but not used by any clip yet.
