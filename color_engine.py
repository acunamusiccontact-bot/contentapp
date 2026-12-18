import cv2
import numpy as np
from pathlib import Path
from PIL import Image, ImageOps
import pillow_heif

pillow_heif.register_heif_opener()

WATER_TAG_HINTS = ("mar", "playa", "snorkel", "submarino", "buceo", "oceano", "océano", "agua", "rio", "río", "cascada", "cenote", "surf", "alberca", "lago")
WARM_LAND_HINTS = ("vinedo", "viñedo", "campo", "desierto", "carretera", "road", "atardecer", "sunset", "pueblo", "vino", "cafe", "café")

PHOTO_PRESETS = [
    {"id": "ocean_blue_nat", "label": "Ocean Blue Natural", "emoji": "🐬"},
    {"id": "deep_reef", "label": "Deep Reef Anti-Neblina", "emoji": "🐢"},
    {"id": "golden_mood", "label": "Golden Ámbar", "emoji": "🌅"},
    {"id": "kodak_35mm", "label": "Kodak 35mm", "emoji": "🎞️"},
    {"id": "moody_dark", "label": "Moody Cine", "emoji": "🖤"},
    {"id": "teal_amber", "label": "Teal & Amber", "emoji": "🎬"},
    {"id": "sun_bleached", "label": "Playa Vintage", "emoji": "☀️"},
    {"id": "vivid_editorial", "label": "Pop Editorial", "emoji": "✨"},
    {"id": "bw_film", "label": "B&W Cine", "emoji": "📷"},
]

def tags_allow_underwater(tags) -> bool:
    if not tags:
        return False
    for t in tags:
        tl = str(t).lower()
        if any(h in tl for h in WATER_TAG_HINTS):
            return True
    return False

def analyze_rgb_stats(rgb_f32: np.ndarray) -> dict:
    r, g, b = rgb_f32[..., 0], rgb_f32[..., 1], rgb_f32[..., 2]
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
    h = rgb_f32.shape[0]
    top_luma = float(np.mean(luma[: max(1, int(h * 0.30)), :]))
    bot_luma = float(np.mean(luma[int(h * 0.48) :, :]))
    return {
        "mean_r": float(np.mean(r)),
        "mean_g": float(np.mean(g)),
        "mean_b": float(np.mean(b)),
        "p10": float(np.percentile(luma, 10)),
        "p50": float(np.percentile(luma, 50)),
        "p90": float(np.percentile(luma, 90)),
        "top_luma": top_luma,
        "bot_luma": bot_luma,
    }

def choose_auto_preset(stats: dict, env: str = "auto", allow_underwater: bool = None, tags: list = None) -> str:
    if tags is not None and allow_underwater is None:
        allow_underwater = tags_allow_underwater(tags)
    if allow_underwater is False and env == "underwater":
        env = "surface"

    # Solo activar submarino si el entorno es explicitamente underwater (y permitido)
    # O si env == 'auto' con permiso explicito y sin cielo brillante arriba (evita confundir viñedo+cielo)
    if env == "underwater" and allow_underwater is not False:
        if stats["p10"] > 0.14 or stats["mean_g"] > stats["mean_b"] * 1.05:
            return "deep_reef"
        return "ocean_blue_nat"

    if env == "auto" and allow_underwater is True:
        is_uw_rgb = (
            stats["top_luma"] < 0.72
            and (
                (stats["mean_g"] > stats["mean_r"] * 1.26 and stats["mean_b"] > stats["mean_r"] * 1.15)
                or (stats["mean_b"] > stats["mean_r"] * 1.28 and stats["mean_g"] > stats["mean_r"] * 1.10)
            )
        )
        if is_uw_rgb:
            return "deep_reef" if (stats["p10"] > 0.14 or stats["mean_g"] > stats["mean_b"] * 1.05) else "ocean_blue_nat"

    if env == "sunset" or (stats["mean_r"] > stats["mean_b"] * 1.22 and stats["p50"] < 0.62):
        return "golden_mood"

    if tags:
        tl = " ".join(str(t).lower() for t in tags)
        if any(h in tl for h in WARM_LAND_HINTS):
            return "kodak_35mm"
        if any(h in tl for h in ("noche", "fiesta", "concierto", "bar")):
            return "moody_dark"
    return "kodak_35mm"

def _hue_weight(h_deg: np.ndarray, center: float, width: float) -> np.ndarray:
    diff = np.abs(((h_deg - center + 180.0) % 360.0) - 180.0)
    return np.clip(1.0 - diff / max(1.0, width), 0.0, 1.0)

def apply_grade_array(rgb: np.ndarray, stats: dict, preset: str = "kodak_35mm", intensity: float = 1.0) -> np.ndarray:
    legacy_map = {
        "surface": "kodak_35mm", "auto": "kodak_35mm", "": "kodak_35mm",
        "editorial_film": "kodak_35mm", "clean_real": "vivid_editorial",
        "underwater": "ocean_blue_nat", "deep_ocean": "ocean_blue_nat", "sunset": "golden_mood",
    }
    preset = legacy_map.get(preset, preset)

    base = np.clip(rgb.astype(np.float32), 0.0, 1.0)
    alpha = float(np.clip(intensity, 0.0, 1.0))
    if alpha <= 0.001:
        return base

    mr, mg, mb = stats["mean_r"], stats["mean_g"], stats["mean_b"]
    p10, p50, p90 = stats["p10"], stats["p50"], stats["p90"]

    if preset == "ocean_blue_nat":
        x = base.copy()
        if mg > mr * 1.15:
            red_def = float(np.clip((0.52 * mg + 0.48 * mb) - mr, 0.02, 0.24))
            x[..., 0] = np.clip(x[..., 0] + red_def * (1.0 - x[..., 0]) * (0.6 * x[..., 1] + 0.4 * x[..., 2]) * 0.95, 0.0, 1.0)
        hsv = cv2.cvtColor(np.ascontiguousarray(x, dtype=np.float32), cv2.COLOR_RGB2HSV)
        H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        w_green = _hue_weight(H, 122.0, 42.0)
        w_aqua = _hue_weight(H, 178.0, 32.0)
        w_blue = _hue_weight(H, 222.0, 35.0)
        w_purple = _hue_weight(H, 285.0, 42.0)
        w_skin = _hue_weight(H, 24.0, 22.0)
        S = S * (1.0 - 0.82 * w_green)
        H = (H + 44.0 * w_green + 32.0 * w_aqua) % 360.0
        S = np.clip(S * (1.0 + 0.16 * w_blue) * (1.0 - 0.88 * w_purple) * (1.0 + 0.10 * w_skin), 0.0, 1.0)
        V = np.clip(V * (1.0 + 0.04 * w_skin), 0.0, 1.0)
        out = cv2.cvtColor(np.stack([H, S, V], axis=-1).astype(np.float32), cv2.COLOR_HSV2RGB)
        gamma = float(np.clip(np.log(0.39) / np.log(max(p50, 0.10)), 0.76, 1.42))
        out = np.clip(out, 0.0, 1.0) ** gamma
        s_curve = out * out * (3.0 - 2.0 * out)
        out = 0.72 * out + 0.28 * s_curve
        return np.clip((1.0 - alpha) * base + alpha * out, 0.0, 1.0)

    if preset == "deep_reef":
        r, g, b = base[..., 0].copy(), base[..., 1].copy(), base[..., 2].copy()
        red_def = float(np.clip((0.55 * mg + 0.45 * mb) - mr, 0.04, 0.32))
        r = np.clip(r * 1.11 + red_def * (1.0 - r) * (0.62 * g + 0.38 * b) * 1.05, 0.0, 1.0)
        g = np.clip(g * 0.87, 0.0, 1.0)
        b = np.clip(b * 1.04, 0.0, 1.0)
        out = np.stack([r, g, b], axis=-1)
        black_floor = float(np.clip(p10 * 0.68, 0.02, 0.15))
        out = np.clip((out - black_floor) / max(0.25, 1.0 - black_floor), 0.0, 1.0)
        gamma = float(np.clip(np.log(0.35) / np.log(max(p50, 0.12)), 0.82, 1.65))
        out = out ** gamma
        hi = np.clip((out - 0.62) / 0.38, 0.0, 1.0)
        out = np.clip(out - 0.14 * (hi ** 1.5), 0.0, 1.0)
        sh = np.clip(1.0 - out / 0.22, 0.0, 1.0)
        out = np.clip(out + 0.032 * sh * (1.0 - out), 0.0, 1.0)
        s_curve = out * out * (3.0 - 2.0 * out)
        out = 0.46 * out + 0.54 * s_curve
        gray = (0.2126 * out[..., 0] + 0.7152 * out[..., 1] + 0.0722 * out[..., 2])[..., None]
        out = np.clip(gray + (out - gray) * 0.88, 0.0, 1.0)
        return np.clip((1.0 - alpha) * base + alpha * out, 0.0, 1.0)

    r, g, b = base[..., 0].copy(), base[..., 1].copy(), base[..., 2].copy()
    target_map = {
        "moody_dark": (0.35, 0.85, 1.45),
        "golden_mood": (0.40, 0.82, 1.38),
        "teal_amber": (0.39, 0.82, 1.38),
        "sun_bleached": (0.47, 0.76, 1.22),
        "vivid_editorial": (0.43, 0.80, 1.32),
        "bw_film": (0.40, 0.82, 1.40),
        "kodak_35mm": (0.42, 0.82, 1.32),
    }
    tp50, gmin, gmax = target_map.get(preset, (0.42, 0.82, 1.32))
    gamma = float(np.clip(np.log(tp50) / np.log(max(p50, 0.10)), gmin, gmax))
    if p90 > 0.89 and p50 > 0.58 and preset != "sun_bleached":
        gamma = min(gamma * 1.10, 1.48)

    out = np.clip(np.stack([r, g, b], axis=-1), 0.0, 1.0) ** gamma
    hi = np.clip((out - 0.72) / 0.28, 0.0, 1.0)
    out = np.clip(out - 0.095 * (hi ** 1.65), 0.0, 1.0)

    s_curve = out * out * (3.0 - 2.0 * out)
    blend_s = {"golden_mood": 0.36, "moody_dark": 0.44, "teal_amber": 0.36, "kodak_35mm": 0.28, "sun_bleached": 0.20, "vivid_editorial": 0.28, "bw_film": 0.48}.get(preset, 0.30)
    out = (1.0 - blend_s) * out + blend_s * s_curve

    if preset in ("golden_mood", "moody_dark", "teal_amber"):
        out = np.clip((out - 0.018) / 0.982, 0.0, 1.0)
    elif preset == "kodak_35mm":
        out = 0.025 + out * 0.955
    elif preset == "sun_bleached":
        out = 0.050 + out * 0.920

    if preset == "bw_film":
        bw = np.clip(0.36 * out[..., 0] + 0.50 * out[..., 1] + 0.14 * out[..., 2], 0.0, 1.0)
        bw = np.clip((bw - 0.02) / 0.98, 0.0, 1.0)
        out = np.clip(np.stack([bw * 1.01, bw, bw * 0.98], axis=-1), 0.0, 1.0)
        return np.clip((1.0 - alpha) * base + alpha * out, 0.0, 1.0)

    rr, gg, bb = out[..., 0], out[..., 1], out[..., 2]
    luma = 0.2126 * rr + 0.7152 * gg + 0.0722 * bb
    sh_m = np.clip(1.0 - luma / 0.44, 0.0, 1.0) ** 1.45
    hl_m = np.clip((luma - 0.35) / 0.65, 0.0, 1.0) ** 1.25
    mid_m = np.clip(1.0 - np.abs(luma - 0.5) * 2.2, 0.0, 1.0)

    green_dom = np.clip((gg - np.maximum(rr, bb)) * 2.5, 0.0, 1.0)
    cyan_dom = np.clip((np.minimum(gg, bb) - rr) * 2.4, 0.0, 1.0)
    blue_dom = np.clip((bb - np.maximum(rr, gg)) * 2.4, 0.0, 1.0)

    if preset == "golden_mood":
        gg = gg * (1.0 - 0.08 * cyan_dom - 0.06 * green_dom)
        rr = rr - 0.024 * sh_m + 0.075 * hl_m + 0.022 * mid_m
        gg = gg - 0.010 * sh_m + 0.030 * hl_m + 0.008 * mid_m
        bb = bb + 0.024 * sh_m - 0.058 * hl_m - 0.014 * mid_m
    elif preset == "kodak_35mm":
        gg = gg * (1.0 - 0.07 * green_dom)
        rr = rr + 0.028 * green_dom * (1.0 - rr) + 0.045 * hl_m + 0.020 * mid_m + 0.010 * sh_m
        gg = gg + 0.020 * hl_m + 0.012 * mid_m - 0.004 * sh_m
        bb = bb - 0.042 * hl_m - 0.016 * mid_m + 0.014 * sh_m
    elif preset == "moody_dark":
        gg = gg * (1.0 - 0.12 * green_dom - 0.08 * cyan_dom)
        rr = rr - 0.024 * sh_m + 0.030 * hl_m
        gg = gg - 0.010 * sh_m + 0.016 * hl_m
        bb = bb + 0.030 * sh_m - 0.018 * hl_m
    elif preset == "teal_amber":
        gg = gg + 0.040 * blue_dom * (1.0 - gg) - 0.08 * green_dom
        bb = bb + 0.032 * sh_m - 0.068 * hl_m
        rr = rr - 0.036 * sh_m + 0.078 * hl_m + 0.020 * mid_m
        gg = gg + 0.010 * sh_m + 0.024 * hl_m
    elif preset == "sun_bleached":
        rr = rr + 0.054 * hl_m + 0.028 * mid_m + 0.015 * sh_m
        gg = gg + 0.030 * hl_m + 0.016 * mid_m + 0.012 * sh_m
        bb = bb - 0.038 * hl_m + 0.010 * sh_m
    elif preset == "vivid_editorial":
        bb = bb + 0.036 * blue_dom * (1.0 - bb) + 0.022 * cyan_dom * (1.0 - bb)
        rr = rr + 0.028 * hl_m + 0.012 * mid_m
        gg = gg + 0.012 * hl_m
        bb = bb - 0.014 * hl_m

    out = np.clip(np.stack([rr, gg, bb], axis=-1), 0.0, 1.0)
    gray = (0.2126 * out[..., 0] + 0.7152 * out[..., 1] + 0.0722 * out[..., 2])[..., None]
    mx, mn = np.max(out, axis=-1), np.min(out, axis=-1)
    cur_sat = (mx - mn) / (mx + 1e-5)
    skin_mask = np.clip((out[..., 0] - out[..., 1]) * 4.0, 0.0, 1.0) * np.clip((out[..., 1] - out[..., 2]) * 4.0, 0.0, 1.0)
    sat_cfg = {"golden_mood": 1.14, "kodak_35mm": 1.08, "moody_dark": 0.86, "teal_amber": 1.16, "sun_bleached": 0.92, "vivid_editorial": 1.20}.get(preset, 1.08)
    fac = (1.0 + (sat_cfg - 1.0) * (1.0 - 0.45 * cur_sat) * (1.0 - 0.65 * skin_mask)) if sat_cfg >= 1.0 else (1.0 - (1.0 - sat_cfg) * (1.0 - 0.55 * skin_mask))
    out = np.clip(gray + (out - gray) * fac[..., None], 0.0, 1.0)
    return np.clip((1.0 - alpha) * base + alpha * out, 0.0, 1.0)

def generate_clip_cube_lut(stats: dict, env: str, lut_path: Path, size: int = 17, allow_underwater: bool = None, tags: list = None, preset_override: str = None):
    ov = (preset_override or "").strip().lower()
    if ov == "none":
        return None
    if ov == "underwater_auto":
        preset = "deep_reef" if (stats["p10"] > 0.14 or stats["mean_g"] > stats["mean_b"] * 1.05) else "ocean_blue_nat"
    elif ov and ov not in ("auto", "default"):
        preset = ov
    else:
        if allow_underwater is None:
            allow_underwater = (env == "underwater") if tags is None else (env == "underwater" and tags_allow_underwater(tags))
        preset = choose_auto_preset(stats, env, allow_underwater=allow_underwater, tags=tags)

    is_uw = preset in ("ocean_blue_nat", "deep_reef")
    strength = 0.86 if is_uw else 0.64
    grid = np.linspace(0.0, 1.0, size, dtype=np.float32)
    B, G, R = np.meshgrid(grid, grid, grid, indexing="ij")
    pts = np.stack([R.ravel(), G.ravel(), B.ravel()], axis=-1).reshape(size * size, size, 3)
    graded = apply_grade_array(pts, stats, preset=preset, intensity=strength).reshape(-1, 3)
    lines = ['TITLE "DiegoGrade3D"', f"LUT_3D_SIZE {size}", "DOMAIN_MIN 0.0 0.0 0.0", "DOMAIN_MAX 1.0 1.0 1.0"]
    lines.extend(f"{row[0]:.5f} {row[1]:.5f} {row[2]:.5f}" for row in graded)
    lut_path.write_text("\n".join(lines) + "\n")
    return lut_path


def crop_to_4x5(pil_img: Image.Image, crop_x: float = 0.5) -> Image.Image:
    w, h = pil_img.size
    target_ratio = 4.0 / 5.0
    cur_ratio = w / max(1.0, float(h))
    cx = float(np.clip(crop_x, 0.0, 1.0))
    if abs(cur_ratio - target_ratio) < 0.015:
        cropped = pil_img
    elif cur_ratio > target_ratio:
        new_w = max(1, int(round(h * target_ratio)))
        left = max(0, min(w - new_w, int(round((w - new_w) * cx))))
        cropped = pil_img.crop((left, 0, left + new_w, h))
    else:
        new_h = max(1, int(round(w / target_ratio)))
        top = max(0, (h - new_h) // 2)
        cropped = pil_img.crop((0, top, w, min(h, top + new_h)))
    return cropped.resize((1200, 1500), Image.Resampling.LANCZOS)

def render_photo_variant(src: Path, dst: Path, preset: str = "auto", env: str = "auto", rot_deg: int = 0, crop_x: float = 0.5, intensity: float = 0.85, is_frozen: bool = False, force_4x5: bool = True, allow_underwater: bool = None, tags: list = None) -> str:
    pil_img = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    rdeg = int(rot_deg) % 360
    if rdeg == 90: pil_img = pil_img.transpose(Image.Transpose.ROTATE_270)
    elif rdeg == 180: pil_img = pil_img.transpose(Image.Transpose.ROTATE_180)
    elif rdeg == 270: pil_img = pil_img.transpose(Image.Transpose.ROTATE_90)
    pil_img = crop_to_4x5(pil_img, crop_x=crop_x) if force_4x5 else pil_img.copy()
    if not force_4x5: pil_img.thumbnail((2000, 2000), Image.Resampling.LANCZOS)

    rgb_orig = np.asarray(pil_img, dtype=np.float32) / 255.0
    if is_frozen:
        u8 = cv2.bilateralFilter((rgb_orig * 255).astype(np.uint8), d=5, sigmaColor=16, sigmaSpace=16)
        rgb_orig = u8.astype(np.float32) / 255.0

    stats = analyze_rgb_stats(rgb_orig)
    used_preset = choose_auto_preset(stats, env, allow_underwater=allow_underwater, tags=tags) if preset in ("auto", "", None) else preset
    alpha = float(np.clip(intensity, 0.0, 1.0))

    work = rgb_orig.copy()
    H, W = work.shape[:2]
    if used_preset not in ("sun_bleached", "ocean_blue_nat", "deep_reef") and stats["top_luma"] > 0.62 and (stats["top_luma"] - stats["bot_luma"]) > 0.14:
        y_grad = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None, None]
        top_mask = np.clip(1.0 - y_grad / 0.56, 0.0, 1.0) ** 1.45
        dark_strength = float(np.clip((stats["top_luma"] - 0.54) * 0.85, 0.14, 0.36))
        work = work * (1.0 - dark_strength * top_mask)
        stats = analyze_rgb_stats(work)

    graded = apply_grade_array(work, stats, preset=used_preset, intensity=1.0)
    clahe_blend = {"deep_reef": 0.38, "ocean_blue_nat": 0.24, "golden_mood": 0.22, "moody_dark": 0.28, "teal_amber": 0.24, "vivid_editorial": 0.22, "bw_film": 0.32, "kodak_35mm": 0.16, "sun_bleached": 0.10}.get(used_preset, 0.18)
    if clahe_blend > 0.0:
        lab = cv2.cvtColor(np.clip(graded * 255.0, 0, 255).astype(np.uint8), cv2.COLOR_RGB2LAB)
        l_eq = cv2.createCLAHE(clipLimit=2.3 if used_preset == "deep_reef" else 1.9, tileGridSize=(8, 8)).apply(lab[..., 0])
        lab[..., 0] = np.clip((1.0 - clahe_blend) * lab[..., 0] + clahe_blend * l_eq, 0, 255).astype(np.uint8)
        graded = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB).astype(np.float32) / 255.0

    if used_preset in ("golden_mood", "kodak_35mm", "teal_amber", "sun_bleached"):
        luma = 0.2126 * graded[..., 0] + 0.7152 * graded[..., 1] + 0.0722 * graded[..., 2]
        hl = np.clip((luma - 0.66) / 0.34, 0.0, 1.0)[..., None] * graded
        sigma = max(8.0, min(W, H) * 0.022)
        glow = cv2.GaussianBlur(hl, (0, 0), sigmaX=sigma, sigmaY=sigma)
        g_amt = 0.22 if used_preset in ("golden_mood", "sun_bleached") else 0.15
        glow_t = np.stack([glow[..., 0] * 1.14, glow[..., 1] * 0.96, glow[..., 2] * 0.72], axis=-1)
        graded = 1.0 - (1.0 - graded) * (1.0 - np.clip(glow_t * g_amt, 0.0, 0.42))

    grain_amt = {"kodak_35mm": 0.016, "bw_film": 0.022, "sun_bleached": 0.014, "golden_mood": 0.010, "moody_dark": 0.012}.get(used_preset, 0.0)
    if grain_amt > 0.0:
        graded = np.clip(graded + np.random.default_rng(42).normal(0.0, grain_amt, size=(H, W, 1)).astype(np.float32), 0.0, 1.0)

    vig_amt = {"moody_dark": 0.24, "golden_mood": 0.20, "deep_reef": 0.16, "ocean_blue_nat": 0.12, "teal_amber": 0.18, "bw_film": 0.24, "kodak_35mm": 0.12}.get(used_preset, 0.10)
    yy, xx = np.ogrid[:H, :W]
    rad = np.sqrt(((xx - W * 0.5) / (W * 0.5)) ** 2 + ((yy - H * 0.5) / (H * 0.5)) ** 2)
    vig = 1.0 - vig_amt * np.clip((rad - 0.52) / 0.85, 0.0, 1.0) ** 1.8
    graded = np.clip(graded * vig[..., None], 0.0, 1.0)

    out = np.clip((1.0 - alpha) * rgb_orig + alpha * graded, 0.0, 1.0)
    u8_final = np.clip(out * 255.0, 0, 255).astype(np.uint8)
    blur = cv2.GaussianBlur(u8_final, (0, 0), sigmaX=1.2)
    sharp_amt = 0.34 if (is_frozen or used_preset == "deep_reef") else (0.16 + 0.12 * alpha)
    Image.fromarray(cv2.addWeighted(u8_final, 1.0 + sharp_amt, blur, -sharp_amt, 0)).save(dst, "JPEG", quality=94, optimize=True)
    return used_preset

def compute_sharpness(img_path: Path) -> float:
    try:
        pil_img = ImageOps.exif_transpose(Image.open(img_path)).convert("L")
        pil_img.thumbnail((720, 720))
        return float(cv2.Laplacian(np.asarray(pil_img, dtype=np.uint8), cv2.CV_64F).var())
    except Exception:
        return 0.0

def image_signature(img_path: Path):
    try:
        pil_img = ImageOps.exif_transpose(Image.open(img_path)).convert("RGB")
        g = np.asarray(pil_img.convert("L").resize((9, 8), Image.Resampling.BILINEAR), dtype=np.float32)
        dhash = (g[:, 1:] > g[:, :-1]).ravel()
        small = np.asarray(pil_img.resize((96, 96), Image.Resampling.BILINEAR), dtype=np.uint8)
        hist = cv2.calcHist([cv2.cvtColor(small, cv2.COLOR_RGB2HSV)], [0, 1], None, [12, 6], [0, 180, 0, 256]).ravel()
        return dhash, hist / (np.sum(hist) + 1e-6)
    except Exception:
        return None, None

def are_photos_too_similar(sig_a, sig_b) -> bool:
    if sig_a[0] is None or sig_b[0] is None: return False
    hamming = int(np.sum(sig_a[0] != sig_b[0]))
    corr = float(cv2.compareHist(sig_a[1].astype(np.float32), sig_b[1].astype(np.float32), cv2.HISTCMP_CORREL))
    return hamming <= 14 or (hamming <= 20 and corr >= 0.88)

def palette_similarity(sig_a, sig_b) -> float:
    if sig_a[1] is None or sig_b[1] is None: return 0.0
    return float(cv2.compareHist(sig_a[1].astype(np.float32), sig_b[1].astype(np.float32), cv2.HISTCMP_CORREL))
