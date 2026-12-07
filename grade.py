#!/usr/bin/env python3
"""Pixel-level photo retouching v2: analysis + local adjustments + film looks.

No generative AI: every operation is a deterministic per-pixel transform.
The original file is never modified; a new file is written.

Pipeline (same order a retoucher works):
  1. analyze   - histogram, clipping, color cast (printed, drives auto mode)
  2. normalize - exposure + white balance to neutral, levels to full range
  3. light     - highlight recovery, tone zones (shadows/mids/highlights),
                clarity (local contrast), micro-contrast (fur/texture)
  4. color     - film color science via per-channel curves + split-toning
  5. finish    - grain (two-scale), vignette, export JPEG quality 95

Usage:
  grade.py INPUT OUTPUT --look portra [--auto] [--exposure 0.2]
           [--highlights -0.4] [--shadows 0.3] [--clarity 0.3]
           [--strength 1.0] [--quality 95]

Looks: portra, velvia, cinestill, trix, faded, golden, clean
RAW (.dng/.cr2/.cr3/.nef/.arw/.raf) needs rawpy; run with the venv python:
  /home/hatch/.venv-photo/bin/python grade.py ...

Requires: Pillow, numpy (rawpy for RAW).
"""
import argparse
import sys

import numpy as np
from PIL import Image, ImageFilter, ImageOps


# ---------------------------------------------------------------- IO
def load_image(path):
    im = Image.open(path)
    im = ImageOps.exif_transpose(im)
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGB")
    if im.mode == "RGBA":
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[3])
        im = bg
    return np.asarray(im).astype(np.float32) / 255.0


def save_image(arr, path, quality=95):
    arr = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
    Image.fromarray(arr, "RGB").save(path, quality=quality, subsampling=0)


# ---------------------------------------------------------------- basics
def luminance(arr):
    return 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]


def smoothstep(edge0, edge1, x):
    t = np.clip((x - edge0) / (edge1 - edge0), 0, 1)
    return t * t * (3 - 2 * t)


def curve_lut(points):
    xs = np.array([p[0] for p in points], dtype=np.float32)
    ys = np.array([p[1] for p in points], dtype=np.float32)
    return np.interp(np.linspace(0, 1, 256), xs, ys).astype(np.float32)


def apply_curve(arr, lut):
    return lut[(np.clip(arr, 0, 1) * 255).astype(np.uint8)]


def apply_per_channel_curves(arr, luts):
    out = np.empty_like(arr)
    for c in range(3):
        out[..., c] = luts[c][(np.clip(arr[..., c], 0, 1) * 255).astype(np.uint8)]
    return out


def analyze(arr):
    """Print scene stats; returns dict used by --auto."""
    lum = luminance(arr)
    stats = {
        "mean_lum": float(lum.mean()),
        "p1": float(np.percentile(lum, 1)),
        "p99": float(np.percentile(lum, 99)),
        "clip_white": float((lum > 0.98).mean() * 100),
        "clip_black": float((lum < 0.02).mean() * 100),
        "mean_rgb": [float(arr[..., c].mean()) for c in range(3)],
        "mean_sat": float((arr.max(axis=2) - arr.min(axis=2)).mean()),
    }
    print("analyze: mean_lum=%.3f p1=%.3f p99=%.3f clip_white=%.2f%% "
          "clip_black=%.2f%% mean_rgb=%.3f/%.3f/%.3f" % (
              stats["mean_lum"], stats["p1"], stats["p99"],
              stats["clip_white"], stats["clip_black"], *stats["mean_rgb"]))
    return stats


def exposure(arr, ev):
    return arr * (2.0 ** ev)


def white_balance(arr, temp=0.0, tint=0.0):
    out = arr.copy()
    out[..., 0] *= 1.0 + 0.06 * temp
    out[..., 2] *= 1.0 - 0.05 * temp
    out[..., 0] *= 1.0 + 0.02 * tint
    out[..., 2] *= 1.0 + 0.02 * tint
    return out


def auto_white_balance(arr):
    """Gray-world on midtones only (ignores blown highlights/deep shadows)."""
    lum = luminance(arr)
    mask = (lum > 0.15) & (lum < 0.85)
    if mask.mean() < 0.05:
        return arr, 0.0
    means = np.array([arr[..., c][mask].mean() for c in range(3)])
    gray = means.mean()
    gains = gray / np.maximum(means, 1e-6)
    gains = np.clip(gains, 0.85, 1.18)  # never force a big correction
    out = arr * gains[None, None, :]
    temp = float(np.log(gains[0] / gains[2]) / 0.11) if gains[2] > 0 else 0.0
    return out, temp


def saturation(arr, sat):
    lum = luminance(arr)[..., None]
    return lum + (arr - lum) * sat


def vibrance(arr, amount):
    mx = arr.max(axis=2)
    mn = arr.min(axis=2)
    sat_map = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0)
    boost = 1.0 + amount * (1.0 - sat_map)
    lum = luminance(arr)[..., None]
    return lum + (arr - lum) * boost[..., None]


def split_tone(arr, shadow_color, shadow_amt, highlight_color, highlight_amt):
    lum = luminance(arr)
    s_mask = (1.0 - smoothstep(0.0, 0.55, lum))[..., None]
    h_mask = smoothstep(0.45, 1.0, lum)[..., None]
    out = arr.copy()
    for c in range(3):
        out[..., c] += (shadow_color[c] - 0.5) * shadow_amt * s_mask[..., 0] * 2
        out[..., c] += (highlight_color[c] - 0.5) * highlight_amt * h_mask[..., 0] * 2
    return out


# ---------------------------------------------------------------- light
def highlight_recovery(arr, amount):
    """Soft shoulder above 0.8 + desaturate near-white (film-like rolloff)."""
    if amount <= 0:
        return arr
    lum = luminance(arr)
    over = np.clip((lum - 0.80) / 0.20, 0, 1)
    shoulder = over * over * 0.20 * amount  # pull the top down
    new_lum = lum - shoulder
    scale = np.where(lum > 1e-6, new_lum / np.maximum(lum, 1e-6), 1.0)
    out = arr * scale[..., None]
    # desaturate the hottest highlights so they go warm-white, not yellow
    lum2 = luminance(out)[..., None]
    desat = (smoothstep(0.85, 1.0, lum) * 0.45 * amount)[..., None]
    return lum2 + (out - lum2) * (1.0 - desat)


def tone_zones(arr, blacks=0.0, shadows=0.0, mids=0.0, highlights=0.0, whites=0.0):
    """Per-zone exposure in EV. Zones split by luminance."""
    lum = luminance(arr)
    w_blacks = 1.0 - smoothstep(0.0, 0.18, lum)
    w_shadows = smoothstep(0.05, 0.22, lum) * (1.0 - smoothstep(0.22, 0.45, lum))
    w_mids = smoothstep(0.30, 0.45, lum) * (1.0 - smoothstep(0.55, 0.72, lum))
    w_high = smoothstep(0.60, 0.75, lum) * (1.0 - smoothstep(0.78, 0.92, lum))
    w_whites = smoothstep(0.85, 1.0, lum)
    ev = (w_blacks * blacks + w_shadows * shadows + w_mids * mids
          + w_high * highlights + w_whites * whites)
    return arr * (2.0 ** ev)[..., None]


def _blur_lum(lum, radius):
    im = Image.fromarray((np.clip(lum, 0, 1) * 255).astype(np.uint8), "L")
    im = im.filter(ImageFilter.GaussianBlur(radius))
    return np.asarray(im).astype(np.float32) / 255.0


def clarity(arr, amount, radius_scale=1.0):
    """Large-radius local contrast on luminance (depth without halos)."""
    if amount <= 0:
        return arr
    lum = luminance(arr)
    h, w = lum.shape
    radius = max(8.0, max(h, w) / 55.0 * radius_scale)
    blurred = _blur_lum(lum, radius)
    detail = lum - blurred
    new_lum = np.clip(lum + detail * amount, 0, 1)
    scale = np.where(lum > 1e-4, new_lum / np.maximum(lum, 1e-4), 1.0)
    return arr * scale[..., None]


def micro_contrast(arr, amount):
    """Small-radius texture pop (fur, foliage, fabric)."""
    if amount <= 0:
        return arr
    lum = luminance(arr)
    blurred = _blur_lum(lum, 2.0)
    detail = lum - blurred
    new_lum = np.clip(lum + detail * amount, 0, 1)
    scale = np.where(lum > 1e-4, new_lum / np.maximum(lum, 1e-4), 1.0)
    return arr * scale[..., None]


# ---------------------------------------------------------------- finish
def add_grain(arr, amount, seed=7):
    """Two-scale monochrome film grain, stronger in shadows."""
    if amount <= 0:
        return arr
    rng = np.random.default_rng(seed)
    lum = luminance(arr)
    h, w = lum.shape
    fine = rng.normal(0, 1, (h, w)).astype(np.float32)
    coarse = rng.normal(0, 1, (max(h // 6, 1), max(w // 6, 1))).astype(np.float32)
    coarse = np.asarray(Image.fromarray(
        ((coarse - coarse.min()) / (np.ptp(coarse) + 1e-6) * 255).astype(np.uint8)
    ).resize((w, h), Image.BILINEAR)).astype(np.float32) / 255.0 * 2 - 1
    strength = amount * 0.030 * (1.0 - 0.45 * lum)
    return arr + (fine * 0.7 + coarse * 0.5)[..., None] * strength[..., None]


def vignette(arr, amount):
    if amount <= 0:
        return arr
    h, w = arr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.sqrt(((xx - w / 2.0) / (w * 0.62)) ** 2 + ((yy - h / 2.0) / (h * 0.62)) ** 2)
    falloff = 1.0 - amount * 0.35 * np.clip(r - 0.55, 0, 1) ** 2
    return arr * falloff[..., None]


# ---------------------------------------------------------------- film color
S_CURVE = [(0, 0), (0.25, 0.20), (0.5, 0.5), (0.75, 0.80), (1, 1)]
SOFT_CURVE = [(0, 0.02), (0.25, 0.24), (0.5, 0.5), (0.75, 0.76), (1, 0.97)]
FADED_CURVE = [(0, 0.06), (0.25, 0.29), (0.5, 0.52), (0.75, 0.74), (1, 0.95)]
STRONG_CURVE = [(0, 0), (0.2, 0.13), (0.5, 0.5), (0.8, 0.86), (1, 1)]


def film_color(arr, look, s):
    """Per-channel film color science. s = strength 0..1.5."""
    if look == "portra":
        # warm highlights, gentle cyan-subtracted shadows, soft pastels
        luts = [curve_lut([(0, 0.01), (0.25, 0.24), (0.5, 0.50), (0.75, 0.77), (1, 0.98)]),
                curve_lut(SOFT_CURVE),
                curve_lut([(0, 0.015), (0.25, 0.235), (0.5, 0.49), (0.75, 0.74), (1, 0.94)])]
        arr = apply_per_channel_curves(arr, luts)
        arr = split_tone(arr, (0.50, 0.52, 0.52), 0.06 * s,
                         (0.62, 0.55, 0.45), 0.12 * s)
        arr = saturation(arr, 1.0 - 0.06 * s)
    elif look == "velvia":
        arr = apply_curve(arr, curve_lut(STRONG_CURVE))
        arr = saturation(arr, 1.0 + 0.25 * s)
        arr = vibrance(arr, 0.25 * s)
    elif look == "cinestill":
        luts = [curve_lut([(0, 0.05), (0.5, 0.50), (1, 0.96)]),
                curve_lut(FADED_CURVE),
                curve_lut([(0, 0.08), (0.5, 0.53), (1, 0.97)])]
        arr = apply_per_channel_curves(arr, luts)
        arr = split_tone(arr, (0.35, 0.55, 0.62), 0.22 * s,
                         (0.65, 0.52, 0.42), 0.18 * s)
        arr = saturation(arr, 1.0 + 0.10 * s)
    elif look == "trix":
        lum = luminance(arr)
        arr = np.repeat(lum[..., None], 3, axis=2)
        arr = apply_curve(arr, curve_lut(STRONG_CURVE))
    elif look == "faded":
        arr = apply_curve(arr, curve_lut(FADED_CURVE))
        arr = white_balance(arr, temp=0.5 * s)
        arr = saturation(arr, 1.0 - 0.18 * s)
    elif look == "golden":
        luts = [curve_lut([(0, 0.02), (0.5, 0.51), (1, 0.99)]),
                curve_lut(SOFT_CURVE),
                curve_lut([(0, 0.03), (0.5, 0.48), (1, 0.92)])]
        arr = apply_per_channel_curves(arr, luts)
        arr = split_tone(arr, (0.45, 0.50, 0.55), 0.05 * s,
                         (0.70, 0.55, 0.35), 0.20 * s)
        arr = saturation(arr, 1.0 + 0.08 * s)
    return arr


LOOK_RECIPES = {
    # highlight_recovery, shadows_ev, highlights_ev, clarity, micro, grain, vignette
    "portra":    dict(hl=0.6, sh=0.35, hi=-0.25, clarity=0.30, micro=0.35, grain=0.5, vig=0.25),
    "velvia":    dict(hl=0.3, sh=0.10, hi=-0.10, clarity=0.45, micro=0.45, grain=0.25, vig=0.15),
    "cinestill": dict(hl=0.5, sh=0.30, hi=-0.20, clarity=0.35, micro=0.25, grain=0.6, vig=0.35),
    "trix":      dict(hl=0.4, sh=0.20, hi=-0.15, clarity=0.50, micro=0.50, grain=1.0, vig=0.30),
    "faded":     dict(hl=0.5, sh=0.45, hi=-0.30, clarity=0.15, micro=0.15, grain=0.6, vig=0.20),
    "golden":    dict(hl=0.5, sh=0.25, hi=-0.20, clarity=0.35, micro=0.30, grain=0.4, vig=0.30),
    "clean":     dict(hl=0.5, sh=0.25, hi=-0.20, clarity=0.25, micro=0.25, grain=0.0, vig=0.0),
}


def retouch(arr, look="portra", strength=1.0, exposure_ev=0.0, temp=0.0,
            highlights_ev=None, shadows_ev=None, clarity_amt=None,
            hl_amt=None, auto=False):
    s = strength
    stats = analyze(arr)
    r = LOOK_RECIPES[look]

    # 1. normalize
    if auto:
        target = 0.52
        ev = float(np.clip(np.log2(target / max(stats["mean_lum"], 0.05)), -1.0, 1.0))
        print(f"auto: exposure {ev:+.2f}EV")
        arr = exposure(arr, ev)
        arr, t = auto_white_balance(arr)
        print(f"auto: white balance temp {t:+.2f}")
    if exposure_ev:
        arr = exposure(arr, exposure_ev)
    if temp:
        arr = white_balance(arr, temp=temp)
    arr = np.clip(arr, 0, 1)

    # 2. light: highlight recovery, tone zones, clarity, micro-contrast
    hl = r["hl"] if hl_amt is None else hl_amt
    arr = highlight_recovery(arr, hl * s)
    sh = r["sh"] if shadows_ev is None else shadows_ev
    hi = r["hi"] if highlights_ev is None else highlights_ev
    arr = tone_zones(arr, shadows=sh * s, highlights=hi * s)
    cl = r["clarity"] if clarity_amt is None else clarity_amt
    arr = clarity(arr, cl * s)
    arr = micro_contrast(arr, r["micro"] * s)
    arr = np.clip(arr, 0, 1)

    # 3. color
    if look != "clean":
        arr = film_color(arr, look, s)
    arr = np.clip(arr, 0, 1)

    # 4. finish
    arr = add_grain(arr, r["grain"] * s)
    arr = vignette(arr, r["vig"] * s)
    return np.clip(arr, 0, 1)


def main():
    ap = argparse.ArgumentParser(description="Pixel-level photo retouching v2")
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--look", default="portra",
                    choices=list(LOOK_RECIPES))
    ap.add_argument("--auto", action="store_true",
                    help="auto exposure + white balance from scene analysis")
    ap.add_argument("--exposure", type=float, default=0.0)
    ap.add_argument("--temp", type=float, default=0.0)
    ap.add_argument("--highlights", type=float, default=None, help="EV")
    ap.add_argument("--shadows", type=float, default=None, help="EV")
    ap.add_argument("--hl", type=float, default=None,
                    help="highlight recovery amount 0..1")
    ap.add_argument("--clarity", type=float, default=None)
    ap.add_argument("--strength", type=float, default=1.0)
    ap.add_argument("--grain", type=float, default=None)
    ap.add_argument("--sharpen", type=float, default=0.0)
    ap.add_argument("--quality", type=int, default=95)
    args = ap.parse_args()

    ext = args.input.lower().rsplit(".", 1)[-1]
    if ext in ("dng", "cr2", "cr3", "nef", "arw", "raf", "rw2", "orf"):
        try:
            import rawpy
        except ImportError:
            sys.exit("RAW input needs rawpy (pip install rawpy) or decode "
                     "with darktable-cli first; see SKILL.md.")
        with rawpy.imread(args.input) as raw:
            rgb = raw.postprocess(use_camera_wb=True, no_auto_bright=True,
                                  output_bps=16)
        arr = rgb.astype(np.float32) / 65535.0
    else:
        arr = load_image(args.input)

    arr = retouch(arr, look=args.look, strength=args.strength,
                  exposure_ev=args.exposure, temp=args.temp,
                  highlights_ev=args.highlights, shadows_ev=args.shadows,
                  clarity_amt=args.clarity, hl_amt=args.hl, auto=args.auto)
    if args.grain is not None:
        arr = add_grain(np.clip(arr, 0, 1), args.grain)
    arr = np.clip(arr, 0, 1)

    save_image(arr, args.output, quality=args.quality)
    if args.sharpen:
        im = Image.open(args.output)
        im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=int(args.sharpen * 100),
                                               threshold=2))
        im.save(args.output, quality=args.quality, subsampling=0)
    print(f"wrote {args.output} (look={args.look}, strength={args.strength})")


if __name__ == "__main__":
    main()
