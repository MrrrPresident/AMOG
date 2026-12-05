"""The desktop window's colors and fonts, from the Figma design 'Warm AI Wave Entity'."""

# Warm palette taken from the Figma design "Warm AI Wave Entity".
BG, PANEL, EDGE = "#0e0607", "#1a0e0b", "#331d15"
TEXT, DIM, ACCENT = "#f6e7dc", "#a08474", "#ffb347"
BUTTON, BUTTON_HOVER = "#1f120e", "#352019"
YOU_BUBBLE = "#3a2016"
FONT = "Segoe UI"
CHAT_WIDTH = 820  # the conversation stays a centred column this wide on big windows


def lerp_color(a, b, t):
    """Blend hex color a toward hex color b by t (0..1)."""
    ca = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ca, cb, strict=False))
