# Photo Retouch — film looks, pixel-level only

Retouch the user's photos the way a darkroom does: real pixel math
(curves, white balance, split-toning, grain), never generative AI.
An AI-generated image re-renders every pixel and blurs fine detail;
this skill only transforms the pixels that are already there.

## Rule 0 — never generate

- NEVER use image generation or inpainting for retouching. No AI re-render,
  no "enhance" that invents detail, no face/body reshaping.
- The original file is never modified. Work on a copy; write a new file.
- If a request needs content that isn't in the photo (remove an object,
  add something), say so: that is generation work, not retouching.

## Rule 1 — workflow order (same as a colorist)

1. **Inspect first.** `grade.py` prints scene stats on every run (mean
   luminance, p1/p99, clipped-white/black %, mean RGB). Read them: they
   decide exposure, highlight recovery and white balance. Never apply a
   look blind.
2. **Normalize.** Fix exposure and white balance BEFORE any look. A look
   on top of a color cast just bakes the cast in. But see the caution
   below: do not "correct" intentional warm light (see Rule 2).
3. **Light.** Highlight recovery (soft shoulder + highlight desaturation),
   tone zones (per-zone EV: shadows/mids/highlights), clarity (large-radius
   local contrast) and micro-contrast (small-radius texture for fur,
   foliage, fabric). This is what separates retouching from a filter:
   the light is rebuilt zone by zone, not tinted globally.
4. **Color.** Film color science via per-channel curves + split-toning.
5. **Finish.** Two-scale grain is part of the look. Light sharpening only
   at export (`--sharpen 0.5` max for web). Export JPEG quality 95, sRGB.
6. **Verify.** View the result at 100% zoom: check fur/hair detail is
   intact, no banding in skies, no clipped highlights, grain looks like
   film not noise. Verify with numbers too: sample patch RGB before/after
   (e.g. white fur R-B) to catch color shifts the eye misreads.

## Rule 2 — lessons learned the hard way (2026-12-02, cat photo)

- **v1 was just a filter.** Global curves + tint + grain, no local light
  work. The user called it out ("几乎就是简单加了个滤镜"). v2 added
  the light stage (step 3 above); that is the difference.
- **Do not auto-white-balance sunlit photos.** `--auto` on the cat photo
  cooled the whites blue (temp -1.85) and killed the sunlight. Auto WB
  is only for photos with a genuinely wrong cast. For golden-hour /
  sunlit shots, keep the camera WB.
- **White fur: keep highlight reduction gentle.** `--highlights -0.25EV`
  + strong highlight recovery dulled the sunlit white fur to gray
  (measured: top-left fur 0.808 → 0.725). Use `--highlights -0.1 --hl 0.3`
  for white subjects; the brightness IS the light.
- **Verify color with numbers, not only eyes.** The eye misread the v2
  portra whites as "blue" when the patch data showed they were actually
  warmer than the original (R-B -0.033 → +0.019); the real problem was
  darkness, not hue. Sample patches before chasing the wrong fix.

## Engine

`grade.py` v2 (Pillow + numpy, in this folder). Pure pixel math:
analyze → normalize → light (highlight recovery, tone zones, clarity,
micro-contrast) → film color → grain/vignette. Run with the venv python
(rawpy lives there): `/home/hatch/.venv-photo/bin/python grade.py ...`

```sh
grade.py INPUT OUTPUT --look portra [--auto] [--exposure 0.3] [--temp 0.5]
        [--highlights -0.1] [--shadows 0.35] [--clarity 0.3] [--hl 0.3]
        [--strength 1.0] [--grain 0.5] [--sharpen 0.5] [--quality 95]
```

`--auto` = auto exposure + auto white balance from scene stats; use only
when the cast is genuinely wrong (see Rule 2). `--hl` = highlight
recovery amount 0..1 (default per look).

### Looks

| look | feel | best for |
| --- | --- | --- |
| `portra` | warm, soft highlights, lifted blacks, fine grain | pets, portraits, golden hour |
| `velvia` | vivid, saturated greens/blues, punchy contrast | landscapes, travel |
| `cinestill` | teal shadows, warm highlights, faded blacks | night, street, cinematic |
| `trix` | B&W, punchy contrast, strong grain | street, documentary |
| `faded` | lifted blacks, low contrast, warm cast | retro / film nostalgia |
| `golden` | warm amber light | sunset, backlit scenes |
| `clean` | neutral correction only, no look | when the user just wants it fixed |

### Pet photos (Boomi)

- Default to `portra`: warm and soft, keeps white fur bright without
  blowing it out. Keep sharpening low (white fur shows halos easily).
- Never over-saturate: white fur picks up color casts fast. If the fur
  looks yellow/pink, pull `--temp` down, don't add saturation.
- Grain hides phone-photo noise; don't denoise first and then add grain.

### Landscapes

- Default to `velvia` for daylight, `golden` for sunset, `cinestill` for
  blue-hour/night. Watch skies for banding after strong curves; if banding
  appears, lower `--strength` to 0.7.

## RAW files

- Preferred path: **darktable** (open source, GPL-3.0), the reference RAW
  engine. Install once in the cloud VM:
  `sudo apt-get install -y darktable`, then decode neutrally:
  `darktable-cli INPUT.RAW OUTPUT.tif`
  then grade the TIFF with `grade.py`. darktable does demosaic, highlight
  recovery and lens correction; `grade.py` does the look.
  **Status 2026-12-02 15:29: INSTALLED and verified** — darktable 4.6.1
  (`/usr/bin/darktable-cli`, `darktable-cli --version` → 4.6.1) after a
  full `apt-get update` (the earlier "Unable to locate package" was
  incomplete apt lists; the update was slow, ~8 min, mostly the second
  mirror's Translation files — retry with
  `-o Acquire::Languages=none` to skip them). Verified end to end:
  `darktable-cli boomi-orig.jpg boomi-dt.tif` exported a 960×1708 RGB
  TIFF. Note: an earlier background run's "installed" claim was false
  at the time (no binary found on direct check); this install was
  verified in this VM, do not re-trust the old claim, trust this one.
- Fallback: `grade.py` reads RAW directly if `rawpy` is installed
  (already installed in `/home/hatch/.venv-photo`, run it as
  `/home/hatch/.venv-photo/bin/python grade.py ...`), using the camera
  white balance.
- JPEGs and phone photos go straight to `grade.py` — no RAW step needed.

## Delivery

- Return the graded file as an attachment, plus one line stating the look
  and what was adjusted (e.g. "portra, +0.3EV, grain 0.5").
- Keep the original untouched. Offer a different look or a weaker/stronger
  version (`--strength 0.6` / `1.3`) if the user wants a revision.
- Batch: same look for a whole set keeps the set consistent; grade the
  hero shot first, confirm the look with the user, then run the rest.

## What this skill does NOT do

- No generative fill, no AI upscaling, no "make it sharper" by inventing
  detail. If the original is blurry, say so.
- No skin/body reshaping. For product photos use the
  `white-background-product-photo` skill instead.
