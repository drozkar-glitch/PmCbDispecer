# STAVITEL_WIN_APP: PmCbDispecer
"""Generator prostorove 3D ikony bez textu pro PM CB Dispecer."""

import math
import os
from PIL import Image, ImageDraw, ImageFilter


def generate_icons(base_dir: str | None = None) -> tuple[str, str]:
    root = base_dir or os.path.dirname(os.path.abspath(__file__))
    assets_dir = os.path.join(root, "assets")
    os.makedirs(assets_dir, exist_ok=True)

    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # 1. Meka stinova vrstva pod zaoblenym 3D podkladem
    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow)
    s_draw.rounded_rectangle((44, 54, 468, 478), radius=104, fill=(4, 10, 24, 165))
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    img.alpha_composite(shadow)

    # 2. Tmavomodry kovovy 3D podklad (zaobleny ctverec s gradientem)
    bg = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bg_px = bg.load()
    for y in range(38, 466):
        t = (y - 38) / 428.0
        for x in range(42, 470):
            nx = (x - 256) / 214.0
            ny = (y - 252) / 214.0
            glow = max(0.0, 1.0 - math.hypot(nx * 0.85, (ny + 0.35) * 0.95))
            r = int(min(255, 15 + 18 * (1.0 - t) + 36 * glow))
            g = int(min(255, 25 + 34 * (1.0 - t) + 74 * glow))
            b = int(min(255, 48 + 56 * (1.0 - t) + 115 * glow))
            bg_px[x, y] = (r, g, b, 255)

    mask = Image.new("L", (size, size), 0)
    m_draw = ImageDraw.Draw(mask)
    m_draw.rounded_rectangle((42, 38, 470, 466), radius=102, fill=255)
    bg_masked = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bg_masked.paste(bg, (0, 0), mask)
    img.alpha_composite(bg_masked)

    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        (44, 40, 468, 464), radius=100, outline=(96, 165, 250, 120), width=4
    )

    # 3. Zarici radarovy prstenec (symbol serveroveho dispecinku)
    radar = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    r_draw = ImageDraw.Draw(radar)
    r_draw.ellipse((94, 90, 418, 414), outline=(34, 211, 238, 95), width=10)
    r_draw.arc((78, 74, 434, 430), start=210, end=330, fill=(56, 189, 248, 175), width=7)
    r_draw.arc((78, 74, 434, 430), start=30, end=150, fill=(16, 185, 129, 165), width=7)
    radar_blur = radar.filter(ImageFilter.GaussianBlur(6))
    img.alpha_composite(radar_blur)
    img.alpha_composite(radar)

    # 4. Zkrizene 3D mece za stitem
    swords = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sw_d = ImageDraw.Draw(swords)

    def draw_sword(x1: int, y1: int, x2: int, y2: int) -> None:
        dx = x2 - x1
        dy = y2 - y1
        ln = math.hypot(dx, dy) or 1.0
        px = -dy / ln
        py = dx / ln
        blade = [
            (x1 + px * 11, y1 + py * 11),
            (x2 + px * 7, y2 + py * 7),
            (x2 + dx * 0.08, y2 + dy * 0.08),
            (x2 - px * 7, y2 - py * 7),
            (x1 - px * 11, y1 - py * 11),
        ]
        sw_d.polygon(blade, fill=(226, 232, 240, 255), outline=(71, 85, 105, 255))
        sw_d.line([(x1, y1), (x2 + dx * 0.06, y2 + dy * 0.06)], fill=(255, 255, 255, 220), width=4)
        gx = x1 + dx * 0.16
        gy = y1 + dy * 0.16
        sw_d.line(
            [(gx - px * 32, gy - py * 32), (gx + px * 32, gy + py * 32)],
            fill=(245, 158, 11, 255),
            width=14,
        )
        hx = x1 - dx * 0.07
        hy = y1 - dy * 0.07
        sw_d.line([(gx, gy), (hx, hy)], fill=(180, 83, 9, 255), width=14)
        sw_d.ellipse((hx - 13, hy - 13, hx + 13, hy + 13), fill=(251, 191, 36, 255))

    draw_sword(136, 366, 372, 126)
    draw_sword(376, 366, 140, 126)
    sw_shadow = swords.filter(ImageFilter.GaussianBlur(7))
    img.alpha_composite(sw_shadow)
    img.alpha_composite(swords)

    # 5. Prostorovy erbovy stit uprostred (zlaty ram + smaragdovo-modre jadro)
    shield_outer = [
        (256, 108),
        (366, 144),
        (354, 274),
        (256, 396),
        (158, 274),
        (146, 144),
    ]
    shield_inner = [
        (256, 128),
        (344, 158),
        (334, 266),
        (256, 368),
        (178, 266),
        (168, 158),
    ]
    shield_left = [
        (256, 128),
        (256, 368),
        (178, 266),
        (168, 158),
    ]

    sh_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sh_d = ImageDraw.Draw(sh_layer)
    sh_d.polygon(shield_outer, fill=(245, 158, 11, 255), outline=(254, 243, 199, 235))
    sh_d.polygon(shield_inner, fill=(14, 116, 144, 255))
    sh_d.polygon(shield_left, fill=(6, 182, 212, 235))

    sh_d.ellipse((218, 206, 294, 282), fill=(15, 23, 42, 215))
    sh_d.ellipse((226, 214, 286, 274), fill=(16, 185, 129, 255))
    sh_d.ellipse((238, 224, 262, 246), fill=(167, 243, 208, 235))

    img.alpha_composite(sh_layer)

    icon_256 = img.resize((256, 256), Image.Resampling.LANCZOS)
    png_path = os.path.join(assets_dir, "icon.png")
    ico_path = os.path.join(assets_dir, "app.ico")

    icon_256.save(png_path, format="PNG")
    icon_256.save(
        ico_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    return ico_path, png_path


if __name__ == "__main__":
    generate_icons()
