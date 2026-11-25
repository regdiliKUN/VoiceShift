"""Renders the VoiceShift app icon (multi-resolution .ico + preview .png).

Concept: a sound-wave equaliser on a violet->cyan squircle. Bars on the left are white
(your own voice), bars on the right turn warm coral/pink (the transformed voice); a small
four-point sparkle marks the AI conversion. Small sizes get a simplified 5-bar glyph so
the icon stays crisp in the taskbar / 16 px explorer view."""
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "assets"
SS = 4  # supersampling


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(len(a)))


def gradient(size, c1, c2):
    """Diagonal gradient (top-left c1 -> bottom-right c2)."""
    import numpy as np
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    t = ((xx * 0.55 + yy) / (size * 1.55))[..., None]
    t = t * t * (3 - 2 * t)  # smoothstep: richer mid-tones
    rgba = np.array(c1, np.float32) * (1 - t) + np.array(c2, np.float32) * t
    return Image.fromarray(rgba.astype(np.uint8), "RGBA")


def squircle_mask(size, radius_frac=0.235, inset=0.0):
    m = Image.new("L", (size, size), 0)
    pad = int(size * inset)
    ImageDraw.Draw(m).rounded_rectangle((pad, pad, size - pad - 1, size - pad - 1),
                                        radius=int(size * radius_frac), fill=255)
    return m


def sparkle(draw, cx, cy, r, fill):
    w = r * 0.28
    pts = [(cx, cy - r), (cx + w, cy - w), (cx + r, cy), (cx + w, cy + w),
           (cx, cy + r), (cx - w, cy + w), (cx - r, cy), (cx - w, cy - w)]
    draw.polygon(pts, fill=fill)


def render(px: int) -> Image.Image:
    S = px * SS
    small = px <= 32
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # background: violet -> indigo -> cyan, with soft top highlight
    bg = gradient(S, (124, 58, 237, 255), (6, 182, 212, 255))
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((-S * 0.2, -S * 0.55, S * 1.2, S * 0.45), fill=(255, 255, 255, 60))
    bg = Image.alpha_composite(bg, glow.filter(ImageFilter.GaussianBlur(S * 0.06)))
    inset = 0.0 if small else 0.04
    img.paste(bg, (0, 0), squircle_mask(S, inset=inset))

    # inner rim light
    if not small:
        rim = Image.new("L", (S, S), 0)
        ImageDraw.Draw(rim).rounded_rectangle(
            (S * inset, S * inset, S * (1 - inset) - 1, S * (1 - inset) - 1),
            radius=int(S * 0.235), outline=255, width=max(2, S // 110))
        rim = ImageChops.multiply(rim, squircle_mask(S, inset=inset))
        img.paste(Image.new("RGBA", (S, S), (255, 255, 255, 70)), (0, 0), rim)

    # equaliser bars
    heights = [0.34, 0.62, 1.0, 0.62, 0.34] if small else [0.22, 0.42, 0.68, 1.0, 0.74, 0.5, 0.28]
    n = len(heights)
    area_w = S * (0.62 if small else 0.60)
    bar_w = area_w / (n * 1.0 + (n - 1) * (0.55 if small else 0.62))
    gap = bar_w * (0.55 if small else 0.62)
    x0 = (S - area_w) / 2
    max_h = S * (0.56 if small else 0.50)
    cy = S * (0.5 if small else 0.53)

    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bars = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ds, db = ImageDraw.Draw(shadow), ImageDraw.Draw(bars)
    white, coral, pink = (255, 255, 255, 255), (255, 176, 120, 255), (255, 102, 196, 255)
    for i, h in enumerate(heights):
        t = i / (n - 1)
        if t <= 0.5:
            col = white
        else:  # right half: white -> coral -> pink  (the "other" voice)
            k = (t - 0.5) / 0.5
            col = lerp(coral, pink, k) if k > 0.3 else lerp(white, coral, k / 0.3)
        x = x0 + i * (bar_w + gap)
        hh = max_h * h
        box = (x, cy - hh / 2, x + bar_w, cy + hh / 2)
        db.rounded_rectangle(box, radius=bar_w / 2, fill=col)
        off = S * 0.012
        ds.rounded_rectangle((box[0], box[1] + off, box[2], box[3] + off * 2),
                             radius=bar_w / 2, fill=(30, 10, 80, 110))
    if not small:
        img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(S * 0.018)))
    img = Image.alpha_composite(img, bars)

    if not small:  # AI sparkle, top-right
        sp = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(sp)
        sparkle(d, S * 0.765, S * 0.235, S * 0.085, (255, 255, 255, 255))
        sparkle(d, S * 0.655, S * 0.165, S * 0.035, (255, 255, 255, 220))
        glow = sp.filter(ImageFilter.GaussianBlur(S * 0.02))
        img = Image.alpha_composite(img, glow)
        img = Image.alpha_composite(img, sp)

    return img.resize((px, px), Image.LANCZOS)


def main():
    OUT.mkdir(exist_ok=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
    frames = {s: render(s) for s in sizes}
    big = render(1024)
    big.save(OUT / "icon.png")
    render(256).save(OUT / "icon_256.png")
    frames[256].save(OUT / "icon.ico", sizes=[(s, s) for s in sizes],
                     append_images=[frames[s] for s in sizes if s != 256])
    # preview sheet for design review
    sheet = Image.new("RGBA", (1100, 300), (32, 33, 40, 255))
    x = 10
    for s in [256, 128, 64, 48, 32, 24, 16]:
        sheet.alpha_composite(frames[s], (x, 20))
        x += s + 20
    sheet.save(OUT / "icon_preview.png")
    print("icon written to", OUT)


if __name__ == "__main__":
    main()
