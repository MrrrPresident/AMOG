"""Small widgets Tk doesn't draw well by itself."""

import functools
import math
import tkinter as tk

from amog.desktop import theme


# Kept, as well as saved work: Tk drops an image nobody holds on to, and the message box would vanish.
@functools.lru_cache(maxsize=8)
def pill_image(w, h, button_color):
    """The message box as an antialiased image: Tk's canvas draws jagged curves.
    A pill with a 1 px border, and a round send button in its right end."""
    r, bx, br = h / 2, w - h / 2, h / 2 - 8

    def cover(d):
        """How much of a pixel lies inside an edge d px away."""
        return min(1.0, max(0.0, 0.5 - d))

    def rgb(c):
        """Numbers, not hex, for speed per pixel."""
        return [int(c[i : i + 2], 16) for i in (1, 3, 5)]

    bg, edge, panel, button = rgb(theme.BG), rgb(theme.EDGE), rgb(theme.PANEL), rgb(button_color)

    def mix(a, b, t):
        return [p + (q - p) * t for p, q in zip(a, b, strict=False)]

    def pixel(x, y):
        dx = max(r - x, 0.0, x - (w - r))  # distance beyond the straight middle part
        d = math.hypot(dx, y - r) - (r - 0.5)  # signed distance to the outline, negative inside
        c = mix(mix(mix(bg, edge, cover(d)), panel, cover(d + 1)), button, cover(math.hypot(x - bx, y - r) - br))
        return "#{:02x}{:02x}{:02x}".format(*tuple(round(v) for v in c))

    img = tk.PhotoImage(width=w, height=h)
    left, right = math.ceil(r), int(w - 2 * r) - 1  # only the two round ends need per-pixel work
    rows = []
    for py in range(h):
        y = py + 0.5
        row = [pixel(x + 0.5, y) for x in range(left)]
        row += [pixel(left + 0.5, y)] * (right - left)
        row += [pixel(x + 0.5, y) for x in range(right, w)]
        rows.append("{" + " ".join(row) + "}")
    img.put(" ".join(rows))
    return img


def flat_button(parent, text, command, bg=theme.BUTTON, hover=theme.BUTTON_HOVER):
    b = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=theme.TEXT,
        activebackground=hover,
        activeforeground=theme.TEXT,
        relief="flat",
        bd=0,
        padx=12,
        pady=6,
        font=(theme.FONT, 10),
        cursor="hand2",
    )
    b.bind("<Enter>", lambda e: b.config(bg=hover))
    b.bind("<Leave>", lambda e: b.config(bg=bg))
    return b
