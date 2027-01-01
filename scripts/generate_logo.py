"""Generate Sifra brand assets (logo.png + favicon.png) from code.

Run:  python scripts/generate_logo.py
The vector version lives in assets/logo.svg.
"""
from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)

S = 2  # supersampling factor
W = 512 * S
NAVY = (11, 37, 89)
NAVY_DARK = (8, 27, 66)
GOLD = (242, 169, 26)
GOLD_LIGHT = (255, 216, 112)


def font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    candidates = [
        r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def vertical_gradient(w: int, h: int, stops: list[tuple[float, tuple[int, int, int]]]) -> Image.Image:
    """Build a vertical RGB gradient from (position 0..1, color) stops."""
    ys = np.linspace(0.0, 1.0, h)
    positions = [p for p, _ in stops]
    channels = []
    for c in range(3):
        values = [col[c] for _, col in stops]
        channels.append(np.interp(ys, positions, values))
    arr = np.stack(channels, axis=1)  # (h, 3)
    arr = np.repeat(arr[:, None, :], w, axis=1).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def draw_ring(img: Image.Image) -> None:
    """Gold orbit ring with gradient shading."""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx = cy = W // 2
    radius = int(228 * S)
    width = int(15 * S)
    steps = 120
    for i in range(steps):
        a0 = 360.0 * i / steps - 90
        a1 = 360.0 * (i + 1) / steps - 90 + 1.2
        t = (math.sin(math.radians(a0 + 40)) + 1) / 2
        col = tuple(int(GOLD[k] + (GOLD_LIGHT[k] - GOLD[k]) * t) for k in range(3))
        d.arc([cx - radius, cy - radius, cx + radius, cy + radius], a0, a1, fill=col + (255,), width=width)
    img.alpha_composite(layer)


def sphere() -> Image.Image:
    size = int(340 * S)
    grad = vertical_gradient(
        size,
        size,
        [
            (0.0, (255, 255, 255)),
            (0.38, (247, 249, 255)),
            (0.57, (226, 232, 255)),
            (0.615, (126, 138, 255)),
            (0.65, (48, 62, 190)),
            (0.75, (15, 45, 110)),
            (1.0, (6, 22, 60)),
        ],
    ).convert("RGBA")
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(out)

    # Soft specular highlight near the top left.
    hi = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(hi).ellipse([size * 0.16, size * 0.08, size * 0.62, size * 0.34], fill=(255, 255, 255, 95))
    hi = hi.filter(ImageFilter.GaussianBlur(size * 0.06))
    out.alpha_composite(Image.composite(hi, Image.new("RGBA", (size, size), (0, 0, 0, 0)), mask))

    # Purple/blue luminous band.
    band = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bd = ImageDraw.Draw(band)
    y0 = int(size * 0.60)
    bd.rectangle([0, y0 - int(18 * S), size, y0 + int(18 * S)], fill=(84, 92, 255, 170))
    band = band.filter(ImageFilter.GaussianBlur(10 * S))
    out.alpha_composite(Image.composite(band, Image.new("RGBA", (size, size), (0, 0, 0, 0)), mask))
    d = ImageDraw.Draw(out)
    d.arc([int(size * 0.02), y0 - int(22 * S), size - int(size * 0.02), y0 + int(30 * S)],
          12, 168, fill=(255, 255, 255, 235), width=int(5 * S))
    d.arc([int(size * 0.02), y0 - int(10 * S), size - int(size * 0.02), y0 + int(42 * S)],
          12, 168, fill=(120, 132, 255, 200), width=int(4 * S))

    # Dot grid on the upper dome.
    for row in range(4):
        cols = 9 - row if row < 2 else 7
        span = size * (0.58 - row * 0.07)
        y = size * (0.10 + row * 0.045)
        for c in range(cols):
            x = size / 2 - span / 2 + (span * c / max(1, cols - 1))
            r = (3.4 - row * 0.25) * S
            d.ellipse([x - r, y - r, x + r, y + r], fill=NAVY + (255,))
    # Sphere rim
    d.ellipse([0, 0, size - 1, size - 1], outline=NAVY_DARK + (255,), width=int(6 * S))
    return out


def build_logo() -> Image.Image:
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    draw_ring(img)

    cx = cy = W // 2
    # Orbit nodes (gold spheres) drawn behind/around the ring.
    for (x, y, r) in [(cx + int(138 * S), cy - int(168 * S), int(28 * S)),
                      (cx - int(158 * S), cy + int(128 * S), int(20 * S))]:
        node = Image.new("RGBA", (W, W), (0, 0, 0, 0))
        nd = ImageDraw.Draw(node)
        nd.ellipse([x - r, y - r, x + r, y + r], fill=(244, 172, 34, 255))
        nd.ellipse([x - r * 0.55, y - r * 0.6, x + r * 0.1, y - r * 0.05], fill=(255, 226, 130, 220))
        nd.ellipse([x - r * 0.45, y + r * 0.15, x + r * 0.5, y + r * 0.65], fill=(214, 130, 14, 110))
        node = node.filter(ImageFilter.GaussianBlur(S * 0.6))
        img.alpha_composite(node)

    orb = sphere()
    img.alpha_composite(orb, (cx - orb.width // 2, cy - orb.height // 2))

    d = ImageDraw.Draw(img)
    # Wordmark
    word = "Sifra"
    f = font(int(92 * S), bold=True)
    bbox = d.textbbox((0, 0), word, font=f)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = cx - tw / 2
    ty = cy - th / 2 + int(2 * S)
    d.text((tx, ty), word, font=f, fill=NAVY + (255,))
    # Gold dot over the "i".
    i_bbox = d.textbbox((tx, ty), "i", font=f)
    dot_x = tx + (i_bbox[2] - i_bbox[0]) + int(4 * S)
    dot_y = ty + int(2 * S)
    d.ellipse([dot_x - 6 * S, dot_y - 6 * S, dot_x + 6 * S, dot_y + 6 * S], fill=GOLD + (255,))
    return img


def main() -> None:
    logo = build_logo()
    final = logo.resize((512, 512), Image.LANCZOS)
    final.save(ASSETS / "logo.png")
    final.resize((128, 128), Image.LANCZOS).save(ASSETS / "favicon.png")
    # Social/markdown preview helper
    final.resize((256, 256), Image.LANCZOS).save(ASSETS / "logo-256.png")
    print("Wrote", ASSETS / "logo.png")


if __name__ == "__main__":
    main()
