# Film-look photo retouch — pixel math only, no AI generation

`grade.py` retouches photos the way a darkroom does: real pixel math
(curves, white balance, split-toning, grain). It never generates or
re-renders anything. An AI-generated image rewrites every pixel and
blurs fine detail; this tool only transforms the pixels that are
already there — fur, foliage and fabric stay intact.

## Why this exists

I wanted film looks for my own photos (RAW landscapes, pet photos)
without the detail loss of generative "enhance". The first version was
just global curves + tint — basically a filter. v2 rebuilt the light
stage: scene analysis, highlight recovery, per-zone tone, clarity and
micro-contrast. That is the difference between a filter and a retouch.

## Pipeline (same order a colorist works)

1. **Analyze** — histogram, clipping, color cast (printed on every run;
   drives auto mode)
2. **Normalize** — exposure + white balance to neutral
3. **Light** — highlight recovery, tone zones (shadows / mids /
   highlights), clarity (large-radius local contrast), micro-contrast
   (small-radius texture for fur, foliage, fabric)
4. **Color** — film color science via per-channel curves + split-toning
5. **Finish** — two-scale grain, vignette, JPEG quality 95, sRGB

The original file is never modified. A new file is written.

## Looks

| look | feel | best for |
| --- | --- | --- |
| `portra` | warm, soft highlights, lifted blacks, fine grain | pets, portraits, golden hour |
| `velvia` | vivid, saturated greens/blues, punchy contrast | landscapes, travel |
| `cinestill` | teal shadows, warm highlights, faded blacks | night, street, cinematic |
| `trix` | B&W, punchy contrast, strong grain | street, documentary |
| `faded` | lifted blacks, low contrast, warm cast | retro / film nostalgia |
| `golden` | warm amber light | sunset, backlit scenes |
| `clean` | neutral correction only, no look | when you just want it fixed |

## Usage

```sh
python grade.py INPUT OUTPUT --look portra [--auto] [--exposure 0.3]
        [--temp 0.5] [--highlights -0.1] [--shadows 0.35]
        [--clarity 0.3] [--hl 0.3] [--strength 1.0]
        [--grain 0.5] [--sharpen 0.5] [--quality 95]
```

- `--auto` = auto exposure + auto white balance from scene stats. Use
  only when the cast is genuinely wrong — on sunlit photos it cools the
  whites blue and kills the sunlight.
- `--hl` = highlight recovery amount, 0..1.
- White fur / white subjects: keep highlight reduction gentle
  (`--highlights -0.1 --hl 0.3`); the brightness *is* the light.

## Requirements

- Python 3, Pillow, numpy
- `rawpy` for direct RAW reading (`.dng/.cr2/.cr3/.nef/.arw/.raf`);
  otherwise decode RAW to TIFF first (e.g. darktable) and grade the TIFF

## What it does NOT do

- No generative fill, no AI upscaling, no "make it sharper" by
  inventing detail. If the original is blurry, it stays blurry.
- No skin/body reshaping.

## Status

v2, tested on real photos (pet portraits, landscapes). Verified at
100% zoom: fur detail intact, no banding, whites stay bright.

`SKILL.md` in this repo is the agent skill that drives `grade.py`
(workflow, per-look defaults, lessons learned).

## License

MIT.
