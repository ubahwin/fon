#!/usr/bin/env python3
"""Generate simple local extension icons; no external image assets are used."""

from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "apps" / "extension" / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)

for size in (32, 64, 128):
    scale = 4
    side = size * scale
    image = Image.new("RGBA", (side, side), (16, 20, 18, 255))
    draw = ImageDraw.Draw(image)
    radius = int(side * 0.23)
    draw.rounded_rectangle((0, 0, side - 1, side - 1), radius=radius, fill=(24, 30, 27, 255))

    color = (117, 229, 159, 255)
    center_y = side // 2
    bars = [
        (0.29, 0.18),
        (0.43, 0.34),
        (0.57, 0.48),
        (0.71, 0.27),
    ]
    width = int(side * 0.075)
    for x_ratio, height_ratio in bars:
        x = int(side * x_ratio)
        half_height = int(side * height_ratio / 2)
        draw.rounded_rectangle(
            (x - width // 2, center_y - half_height, x + width // 2, center_y + half_height),
            radius=width // 2,
            fill=color,
        )

    image = image.resize((size, size), Image.Resampling.LANCZOS)
    image.save(ASSETS / f"icon-{size}.png", optimize=True)
