"""Original procedural offline vertical background generator using Pillow + math.

Zero external downloads, zero heavy AI models, safe for 8 GB RAM CPU-only machines.
Every generated image is clearly labeled as programmatically generated.
"""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFilter

from core.security import sha256_file

# Rich dark navy / violet / sunrise / teal motivational color palettes.
_MOOD_PALETTES: Dict[str, Tuple[Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int]]] = {
    "reflective": ((12, 18, 38), (34, 42, 86), (124, 92, 255)),
    "tense": ((18, 16, 30), (52, 28, 58), (235, 94, 85)),
    "focused": ((9, 22, 34), (18, 54, 78), (56, 189, 248)),
    "hopeful": ((16, 24, 48), (78, 58, 92), (251, 191, 36)),
    "determined": ((10, 20, 32), (30, 58, 80), (52, 211, 153)),
    "inspiring": ((18, 14, 42), (76, 48, 114), (249, 168, 37)),
    "calm": ((10, 22, 36), (26, 62, 84), (125, 211, 252)),
    "empathetic": ((18, 20, 36), (56, 48, 78), (192, 132, 252)),
}


def _lerp_color(c1: Tuple[int, int, int], c2: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def _draw_vertical_gradient(w: int, h: int, top: Tuple[int, int, int], bottom: Tuple[int, int, int]) -> Image.Image:
    # Draw 1px-wide gradient column and resize efficiently for low RAM / high speed.
    strip = Image.new("RGB", (1, h))
    px = strip.load()
    for y in range(h):
        px[0, y] = _lerp_color(top, bottom, y / max(1, h - 1))
    return strip.resize((w, h), Image.Resampling.NEAREST)


def _draw_glow(base: Image.Image, cx: int, cy: int, radius: int, color: Tuple[int, int, int], alpha: int = 130) -> Image.Image:
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for step in range(8, 0, -1):
        r = int(radius * (step / 8.0))
        a = int(alpha * (1.0 - step / 9.0) * 0.65)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*color, a))
    blurred = overlay.filter(ImageFilter.GaussianBlur(radius=max(6, radius // 8)))
    return Image.alpha_composite(base.convert("RGBA"), blurred)


def _draw_stars_or_particles(draw: ImageDraw.ImageDraw, w: int, h: int, rng: random.Random, accent: Tuple[int, int, int], count: int = 55) -> None:
    for _ in range(count):
        x = rng.randint(0, w)
        y = rng.randint(0, int(h * 0.85))
        r = rng.choice([1, 1, 2, 3])
        alpha = rng.randint(45, 165)
        col = (*_lerp_color((255, 255, 255), accent, rng.random() * 0.5), alpha)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=col)


def _draw_mountains(draw: ImageDraw.ImageDraw, w: int, h: int, base_y: int, layers: int, dark: Tuple[int, int, int], rng: random.Random) -> None:
    for layer in range(layers):
        t = (layer + 1) / layers
        y_offset = base_y + int(layer * h * 0.06)
        pts: List[Tuple[int, int]] = [(0, h)]
        segments = 8
        for i in range(segments + 1):
            px = int(w * (i / segments))
            peak = int(math.sin(i * 1.15 + layer * 1.9 + rng.random() * 0.5) * h * (0.09 - layer * 0.015))
            py = y_offset - abs(peak) - int(rng.randint(10, 45) * (1.1 - t * 0.3))
            pts.append((px, py))
        pts.append((w, h))
        shade = _lerp_color(dark, (8, 10, 20), t * 0.75)
        draw.polygon(pts, fill=(*shade, 255))


def _draw_desk_and_books(draw: ImageDraw.ImageDraw, w: int, h: int, accent: Tuple[int, int, int]) -> None:
    desk_y = int(h * 0.66)
    draw.rectangle((0, desk_y, w, h), fill=(12, 16, 28, 255))
    draw.line((0, desk_y, w, desk_y), fill=(*accent, 110), width=3)
    # Book stack silhouette
    bx, by = int(w * 0.16), desk_y - 24
    draw.rounded_rectangle((bx, by, bx + 180, desk_y), radius=6, fill=(28, 36, 62, 255), outline=(*accent, 130), width=2)
    draw.rounded_rectangle((bx + 18, by - 22, bx + 162, by - 2), radius=5, fill=(38, 46, 78, 255))
    # Minimal study lamp arc
    lx, ly = int(w * 0.76), desk_y
    # Also align lamp shade slightly cleaner
    draw.line((lx, ly, lx + 18, ly - 150), fill=(180, 192, 220, 220), width=6)
    draw.line((lx + 18, ly - 150, lx - 54, ly - 210), fill=(180, 192, 220, 220), width=6)
    draw.polygon([(lx - 90, ly - 190), (lx - 18, ly - 230), (lx - 6, ly - 208), (lx - 64, ly - 170)], fill=(*accent, 235))
    # Soft lamp cone (proper non-crossing trapezoid vertex order)
    draw.polygon(
        [(lx - 86, ly - 190), (lx - 22, ly - 204), (lx - 10, desk_y), (lx - 220, desk_y)],
        fill=(*accent, 34),
    )


def _draw_progress_clock(draw: ImageDraw.ImageDraw, w: int, h: int, accent: Tuple[int, int, int], scene_number: int) -> None:
    cx, cy = w // 2, int(h * 0.36)
    radius = int(w * 0.28)
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=(255, 255, 255, 38), width=4)
    inner_r = int(radius * 0.86)
    progress_end = -90 + min(330, 60 + scene_number * 48)
    draw.arc((cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r), start=-90, end=progress_end, fill=(*accent, 230), width=10)
    # 12 subtle clock ticks
    for tick in range(12):
        ang = math.radians(tick * 30)
        x1 = cx + math.cos(ang) * (radius - 14)
        y1 = cy + math.sin(ang) * (radius - 14)
        x2 = cx + math.cos(ang) * (radius - 4)
        y2 = cy + math.sin(ang) * (radius - 4)
        draw.line((x1, y1, x2, y2), fill=(255, 255, 255, 90), width=3)
    # Clock hands
    draw.line((cx, cy, cx, cy - int(inner_r * 0.56)), fill=(255, 255, 255, 220), width=5)
    hand_ang = math.radians(progress_end)
    draw.line((cx, cy, cx + math.cos(hand_ang) * inner_r * 0.42, cy + math.sin(hand_ang) * inner_r * 0.42), fill=(*accent, 240), width=5)
    draw.ellipse((cx - 8, cy - 8, cx + 8, cy + 8), fill=(255, 255, 255, 240))


def _draw_geometric_focus(draw: ImageDraw.ImageDraw, w: int, h: int, accent: Tuple[int, int, int], rng: random.Random) -> None:
    cx, cy = w // 2, int(h * 0.38)
    for idx in range(5):
        r = 70 + idx * 62
        alpha = max(25, 130 - idx * 22)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(*accent, alpha), width=3)
    for _ in range(12):
        ang = rng.random() * math.tau
        dist = rng.randint(110, 310)
        x = cx + math.cos(ang) * dist
        y = cy + math.sin(ang) * dist
        draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=(255, 255, 255, 140))


def generate_background_image(
    output_path: Path,
    *,
    width: int = 720,
    height: int = 1280,
    style: str = "sunrise_horizon",
    mood: str = "reflective",
    scene_number: int = 1,
    seed: int = 42,
) -> dict:
    """Render an original procedural 9:16 PNG frame and return manifest metadata."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed + scene_number * 97)
    top_col, mid_col, accent = _MOOD_PALETTES.get(mood.lower(), _MOOD_PALETTES["reflective"])

    base = _draw_vertical_gradient(width, height, top_col, mid_col)

    # Subtle glowing horizon / sun orb depending on style
    if style in {"sunrise_horizon", "mountain_silhouette"}:
        sun_y = int(height * (0.44 - min(0.08, scene_number * 0.012)))
        canvas = _draw_glow(base, width // 2, sun_y, radius=int(width * 0.42), color=accent, alpha=170)
    elif style == "study_desk_glow":
        canvas = _draw_glow(base, int(width * 0.62), int(height * 0.48), radius=int(width * 0.40), color=accent, alpha=140)
    else:
        canvas = _draw_glow(base, width // 2, int(height * 0.36), radius=int(width * 0.45), color=accent, alpha=130)

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    _draw_stars_or_particles(draw, width, height, rng, accent, count=65)

    if style == "sunrise_horizon":
        sun_r = int(width * 0.14)
        sun_y = int(height * 0.42)
        draw.ellipse((width // 2 - sun_r, sun_y - sun_r, width // 2 + sun_r, sun_y + sun_r), fill=(*accent, 210))
        _draw_mountains(draw, width, height, int(height * 0.54), 3, mid_col, rng)
    elif style == "mountain_silhouette":
        _draw_mountains(draw, width, height, int(height * 0.50), 4, mid_col, rng)
        # Rising stepping path cue
        draw.polygon(
            [(width // 2 - 14, int(height * 0.54)), (width // 2 + 14, int(height * 0.54)),
             (width // 2 + 160, height), (width // 2 - 160, height)],
            fill=(*accent, 32),
        )
    elif style == "study_desk_glow":
        _draw_desk_and_books(draw, width, height, accent)
    elif style == "progress_clock":
        _draw_progress_clock(draw, width, height, accent, scene_number)
    elif style == "geometric_focus":
        _draw_geometric_focus(draw, width, height, accent, rng)
    else:  # particle_gradient
        for i in range(6):
            y = int(height * (0.2 + i * 0.12))
            draw.line((int(width * 0.1), y, int(width * 0.9), y - 28), fill=(*accent, 24 + i * 6), width=3)

    # Dark vignette band in lower-middle for crisp Devanagari subtitle readability
    vignette = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    vd = ImageDraw.Draw(vignette)
    for y in range(int(height * 0.55), height):
        t = (y - height * 0.55) / max(1, height * 0.45)
        alpha = int(min(175, t * 185))
        vd.line((0, y, width, y), fill=(4, 8, 18, alpha))

    # Top subtle brand accent rule
    vd.rectangle((int(width * 0.08), 58, int(width * 0.28), 64), fill=(*accent, 220))

    final_img = Image.alpha_composite(canvas, overlay)
    final_img = Image.alpha_composite(final_img, vignette).convert("RGB")
    final_img.save(output_path, format="PNG", optimize=True)

    return {
        "asset_type": "image",
        "source_provider": "procedural",
        "local_path": str(output_path),
        "file_hash": sha256_file(output_path),
        "title": f"Procedural {style} ({mood})",
        "creator_name": "ShortsPilot AI Procedural Engine",
        "creator_url": "",
        "source_url": "",
        "license_name": "Original (Programmatically Generated)",
        "license_verified": True,
        "width": width,
        "height": height,
    }
