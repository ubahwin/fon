#!/usr/bin/env python3
"""Regenerate the macOS app icon; requires Pillow and macOS iconutil."""

from pathlib import Path
import shutil
import subprocess

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "packaging" / "macos" / "launcher" / "Fon.app" / "Contents" / "Resources"
ICONSET = ROOT / "packaging" / "Fon.iconset"
RESOURCES.mkdir(parents=True, exist_ok=True)
ICONSET.mkdir(parents=True, exist_ok=True)

base = Image.new("RGBA", (1024, 1024), (16, 20, 18, 255))
draw = ImageDraw.Draw(base)
draw.rounded_rectangle((0, 0, 1023, 1023), radius=235, fill=(24, 30, 27, 255))
for x_ratio, height_ratio in ((0.29, 0.18), (0.43, 0.34), (0.57, 0.48), (0.71, 0.27)):
    x = int(1024 * x_ratio)
    half_height = int(1024 * height_ratio / 2)
    width = 76
    draw.rounded_rectangle(
        (x - width // 2, 512 - half_height, x + width // 2, 512 + half_height),
        radius=width // 2,
        fill=(117, 229, 159, 255),
    )

for size in (16, 32, 128, 256, 512):
    for scale, suffix in ((1, ""), (2, "@2x")):
        pixels = size * scale
        image = base.resize((pixels, pixels), Image.Resampling.LANCZOS)
        image.save(ICONSET / f"icon_{size}x{size}{suffix}.png", optimize=True)
subprocess.run(["iconutil", "-c", "icns", str(ICONSET), "-o", str(RESOURCES / "Fon.icns")], check=True)
shutil.rmtree(ICONSET)
print(f"Иконка сохранена: {RESOURCES / 'Fon.icns'}")
