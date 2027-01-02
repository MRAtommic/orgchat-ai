"""
Signature Background Removal & Auto-Crop Service.

Pure Pillow + NumPy implementation (zero heavy CV dependencies) designed to extract
crisp, transparent-background signatures from real-world phone photos under uneven
lighting, shadows, warm/brown paper tint, bright white paper, or digital transparent PNGs.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter, ImageOps


def _otsu_threshold(u8_arr: np.ndarray) -> float:
    """Compute global Otsu threshold on a uint8 array using pure NumPy."""
    hist = np.bincount(u8_arr.ravel(), minlength=256).astype(np.float64)
    total = hist.sum()
    if total <= 0:
        return 30.0
    bins = np.arange(256, dtype=np.float64)
    w0 = np.cumsum(hist)
    w1 = total - w0
    sum_total = (hist * bins).sum()
    sum0 = np.cumsum(hist * bins)
    valid = (w0 > 0) & (w1 > 0)
    m0 = np.zeros(256, dtype=np.float64)
    m1 = np.zeros(256, dtype=np.float64)
    m0[valid] = sum0[valid] / w0[valid]
    m1[valid] = (sum_total - sum0[valid]) / w1[valid]
    var_between = w0 * w1 * (m0 - m1) ** 2
    return float(np.argmax(var_between))


def _tight_crop_rgba(arr: np.ndarray, alpha_threshold: int = 40) -> np.ndarray:
    """Auto-crop RGBA array tightly around visible signature ink with clean padding."""
    ys, xs = np.where(arr[:, :, 3] > alpha_threshold)
    if len(xs) <= 10 or len(ys) <= 10:
        # Fallback to any slightly visible pixel so faint signatures are never lost
        ys, xs = np.where(arr[:, :, 3] > 12)
    if len(xs) <= 4 or len(ys) <= 4:
        return arr

    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    pad_x = max(16, int((x1 - x0) * 0.06))
    pad_y = max(16, int((y1 - y0) * 0.10))
    x0 = max(0, x0 - pad_x)
    y0 = max(0, y0 - pad_y)
    x1 = min(arr.shape[1] - 1, x1 + pad_x)
    y1 = min(arr.shape[0] - 1, y1 + pad_y)
    return arr[y0 : y1 + 1, x0 : x1 + 1]


def remove_signature_background(pil_img: Image.Image) -> Image.Image:
    """
    Remove paper/shadow background from a signature image and return a tight-cropped
    transparent RGBA PIL Image ready for formal documents & PDFs.
    """
    # Respect phone camera EXIF orientation first
    img = ImageOps.exif_transpose(pil_img).convert("RGBA")
    arr = np.array(img)
    h, w = arr.shape[:2]

    # Case A: Image is already a transparent PNG (e.g. digital pad / Procreate / GoodNotes)
    alpha_ch = arr[:, :, 3]
    border = np.concatenate([alpha_ch[0, :], alpha_ch[-1, :], alpha_ch[:, 0], alpha_ch[:, -1]])
    if (border < 30).mean() > 0.35 and (alpha_ch > 128).sum() > 20:
        out = _tight_crop_rgba(arr, alpha_threshold=24)
        res = Image.fromarray(out, "RGBA")
        if res.width > 1000 or res.height > 600:
            res.thumbnail((1000, 600), Image.Resampling.LANCZOS)
        return res

    # Case B: Photo or scan of signature on paper (white, warm, brown, dim, or shadowed)
    max_side = 1600
    if max(h, w) > max_side:
        scale = max_side / float(max(h, w))
        img = img.resize(
            (max(1, int(w * scale)), max(1, int(h * scale))),
            Image.Resampling.LANCZOS,
        )
        h, w = img.height, img.width

    rgb_img = img.convert("RGB")

    # Estimate local paper illumination at 1/4 scale using morphological closing (Max -> Min -> Blur)
    sw, sh = max(32, w // 4), max(32, h // 4)
    small = rgb_img.resize((sw, sh), Image.Resampling.BILINEAR)
    max_allowed_k = max(3, (min(sw, sh) // 2) | 1)
    k_max = max(11, int(min(sw, sh) * 0.065) | 1)
    k_max = min(k_max, 29, max_allowed_k)
    if k_max % 2 == 0:
        k_max = max(3, k_max - 1)
    k_min = max(5, (k_max // 2) | 1)
    k_min = min(k_min, max_allowed_k)
    if k_min % 2 == 0:
        k_min = max(3, k_min - 1)

    bg_small = (
        small.filter(ImageFilter.MaxFilter(size=k_max))
        .filter(ImageFilter.MinFilter(size=k_min))
        .filter(ImageFilter.GaussianBlur(radius=max(3.0, k_max * 0.45)))
    )
    bg_img = bg_small.resize((w, h), Image.Resampling.BICUBIC)

    rgb = np.array(rgb_img, dtype=np.float32)
    bg = np.array(bg_img, dtype=np.float32)

    # Illumination normalization: divides out shadows & warm/brown paper color -> paper becomes pure white
    norm = np.clip((rgb / np.maximum(bg, 1.0)) * 255.0, 0.0, 255.0)

    # Combine luminance and min-RGB so colored pens (blue/red/purple) keep strong contrast
    lum = 0.299 * norm[:, :, 0] + 0.587 * norm[:, :, 1] + 0.114 * norm[:, :, 2]
    min_rgb = norm.min(axis=2)
    ink_strength = 255.0 - (0.5 * lum + 0.5 * min_rgb)

    # Robust noise-floor estimate from paper pixels using Median Absolute Deviation (MAD)
    med = float(np.median(ink_strength))
    mad = float(np.median(np.abs(ink_strength - med))) * 1.4826
    noise_cut = max(18.0, med + max(5.2 * mad, 14.0))

    # Otsu threshold on ink_strength to adapt to ink darkness
    ink_u8 = np.clip(ink_strength, 0, 255).astype(np.uint8)
    otsu_t = _otsu_threshold(ink_u8)

    # Soft anti-aliased alpha ramp so strokes stay smooth (no jagged edges)
    low_t = max(noise_cut, min(otsu_t * 0.65, 52.0))
    high_t = max(low_t + 16.0, min(otsu_t * 1.45, low_t + 50.0))
    alpha_f = np.clip((ink_strength - low_t) / max(high_t - low_t, 1.0), 0.0, 1.0)

    # Two-stage neighborhood density despeckling (removes isolated camera grain/dust while keeping thin strokes)
    pre_ink_pixels = int((alpha_f > 0.18).sum())
    if pre_ink_pixels > 0:
        mask_img = Image.fromarray(((alpha_f > 0.18).astype(np.uint8) * 255), mode="L")
        density = np.array(mask_img.filter(ImageFilter.BoxBlur(radius=6)), dtype=np.float32)
        despeckled = np.where(density >= 12.0, alpha_f, 0.0)

        strong_img = Image.fromarray(((despeckled > 0.35).astype(np.uint8) * 255), mode="L")
        wide_density = np.array(strong_img.filter(ImageFilter.BoxBlur(radius=15)), dtype=np.float32)
        despeckled2 = np.where(wide_density >= 2.5, despeckled, 0.0)

        # Safety guard: never wipe out a tiny/ultra-thin signature completely
        if (despeckled2 > 0.18).sum() >= max(15, int(pre_ink_pixels * 0.08)):
            alpha_f = despeckled2
        elif (despeckled > 0.18).sum() >= max(15, int(pre_ink_pixels * 0.08)):
            alpha_f = despeckled

    # Enrich ink contrast while preserving original pen color hue (blue stays blue, black becomes crisp dark ink)
    ink_rgb = np.clip((norm - 255.0) * 1.6 + 255.0, 0.0, 255.0)

    out = np.zeros((h, w, 4), dtype=np.uint8)
    out[:, :, :3] = ink_rgb.astype(np.uint8)
    out[:, :, 3] = np.clip(alpha_f * 255.0, 0, 255).astype(np.uint8)

    out = _tight_crop_rgba(out, alpha_threshold=40)
    res = Image.fromarray(out, "RGBA")
    if res.width > 1000 or res.height > 600:
        res.thumbnail((1000, 600), Image.Resampling.LANCZOS)
    return res
