"""Generates assets/pushscribe.ico (dark rounded square, red mic, paper-white stand)."""
from pathlib import Path

from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUT = PROJECT_ROOT / "assets" / "pushscribe.ico"

SIZES = [16, 32, 48, 64, 128, 256]
BASE = 256

img = Image.new("RGBA", (BASE, BASE), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([8, 8, 248, 248], radius=52, fill=(13, 13, 13, 255))
d.rounded_rectangle([98, 52, 158, 150], radius=30, fill=(232, 40, 11, 255))
d.arc([76, 96, 180, 186], start=0, end=180, fill=(240, 237, 232, 255), width=14)
d.rectangle([121, 182, 135, 208], fill=(240, 237, 232, 255))
d.rectangle([94, 204, 162, 218], fill=(240, 237, 232, 255))

OUT.parent.mkdir(exist_ok=True)
img.save(OUT, sizes=[(s, s) for s in SIZES])
print(f"icon written: {OUT}")
