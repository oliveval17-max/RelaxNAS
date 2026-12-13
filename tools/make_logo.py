"""Régénère relaxnas/assets/logo.png (wordmark RelaxNAS, Orbitron, 3D léger).

Usage : pip install pillow && python tools/make_logo.py [police.ttf]
Police par défaut : assets/Orbitron.ttf (OFL, Google Fonts).
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

TEXT = "RelaxNAS"
ORANGE = (246, 47, 3, 255)      # #f62f03
LIGHT = (255, 186, 160, 255)    # liseré clair haut-gauche
DARK = (94, 16, 6, 255)         # extrusion 3D
SCALE = 2
DEPTH = 5 * SCALE
PAD = 14 * SCALE


def main() -> None:
    here = Path(__file__).resolve().parent.parent
    font_path = Path(sys.argv[1]) if len(sys.argv) > 1 else here / "relaxnas/assets/Orbitron.ttf"
    font = ImageFont.truetype(str(font_path), 96 * SCALE)
    try:
        font.set_variation_by_name("Bold")
    except Exception:
        pass

    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    box = tmp.textbbox((0, 0), TEXT, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    img = Image.new("RGBA", (w + 2 * PAD + DEPTH, h + 2 * PAD + DEPTH), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x, y = PAD - box[0], PAD - box[1]

    for i in range(DEPTH, 0, -1):
        alpha = 255 - int(90 * i / DEPTH)
        d.text((x + i, y + i), TEXT, font=font, fill=(*DARK[:3], alpha))

    # liseré clair accentué : deux passes décalées de 2 px (à l'échelle)
    d.text((x - 2 * SCALE, y - 2 * SCALE), TEXT, font=font, fill=LIGHT)
    d.text((x - SCALE, y - SCALE), TEXT, font=font, fill=LIGHT)
    d.text((x, y), TEXT, font=font, fill=ORANGE)

    img = img.resize((img.width // SCALE, img.height // SCALE), Image.LANCZOS)
    out = here / "relaxnas/assets/logo.png"
    img.save(out)
    print(f"logo écrit : {out} ({img.size[0]}x{img.size[1]})")


if __name__ == "__main__":
    main()
