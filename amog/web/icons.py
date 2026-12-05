"""The home-screen icon: AMOG's waves around its glowing core, drawn here so no image file is needed."""

import io
import math

ICON_SIZES = (64, 180, 192, 512)
BACKGROUND = "#0e0607"
# What a phone needs to make a home-screen app. It holds nothing private, so it's readable before logging in.
MANIFEST = {
    "name": "AMOG",
    "short_name": "AMOG",
    "id": "/",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "background_color": BACKGROUND,
    "theme_color": BACKGROUND,
    "icons": [
        {"src": f"/icon-{size}.png", "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}
        for size in (192, 512)
        for purpose in ("any", "maskable")
    ],
}
ICONS = {}


def icon_png(size):
    """A square PNG. The artwork stays in the middle 80%, because Android may crop an icon to a circle."""
    if size not in ICONS:
        from PIL import Image, ImageChops, ImageDraw, ImageFilter

        big = 1024  # drawn large and shrunk, so the curves come out smooth at every size
        base = Image.new("RGB", (big, big), BACKGROUND)
        glow = Image.new("RGB", (big, big), (0, 0, 0))
        pen = ImageDraw.Draw(glow)
        pen.ellipse((212, 372, 812, 652), fill=(120, 52, 22))
        glow = glow.filter(ImageFilter.GaussianBlur(70))
        lines = Image.new("RGB", (big, big), (0, 0, 0))
        pen = ImageDraw.Draw(lines)
        for cycles, phase, height, color, width in (
            (1.5, 0.3, 225, (214, 80, 42), 13),
            (2.2, 2.0, 165, (245, 130, 60), 13),
            (1.1, 4.3, 125, (255, 179, 71), 15),
        ):
            points = []
            for i in range(241):
                u = i / 120 - 1
                fade = max(math.cos(u * math.pi / 2), 0) ** 1.3
                points.append((512 + u * 400, 512 + math.sin(u * math.pi * 2 * cycles + phase) * height * fade))
            pen.line(points, fill=color, width=width, joint="curve")
        lines = lines.filter(ImageFilter.GaussianBlur(1.2))
        core = Image.new("RGB", (big, big), (0, 0, 0))
        ImageDraw.Draw(core).ellipse((412, 412, 612, 612), fill=(255, 150, 60))
        core = core.filter(ImageFilter.GaussianBlur(42))
        ImageDraw.Draw(core).ellipse((462, 462, 562, 562), fill=(255, 238, 200))
        core = core.filter(ImageFilter.GaussianBlur(11))
        for layer in (glow, lines, core):
            base = ImageChops.add(base, layer)
        buffer = io.BytesIO()
        base.resize((size, size), Image.LANCZOS).save(buffer, "PNG")
        ICONS[size] = buffer.getvalue()
    return ICONS[size]
