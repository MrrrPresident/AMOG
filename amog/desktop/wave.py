"""The animated entity, taken from the Figma design 'Warm AI Wave Entity' (frames Rest and Talking 01-05, 1440x900).

Sizes are design pixels around the frame centre; draw_entity() scales them.
Tk has no blur or transparency, so every glow is faked by blending colors toward what is behind it."""

import functools
import math
import random

from amog import config
from amog.desktop import theme

WAVE_FILE = config.BASE / "wave_size.txt"  # the size you dragged the wave to, on this computer
WAVE_CLOSE = 28  # dragged smaller than this, the wave closes completely
BG_STOPS = ((0.0, "#3a1a12"), (0.55, "#1f0d0b"), (1.0, theme.BG))  # the design ends on #0e0607; BG hides the seam
HALOS = (
    (380, "#ff8a3d", 0.18, 120),
    (260, "#ffb347", 0.25, 80),
    (150, "#ffd27a", 0.35, 50),
)  # radius, color, alpha, blur
CORES = ((75, "#ffb347", 0.5, 24), (45, "#ffd98a", 0.85, 10), (22, "#fff6e0", 1.0, 4))
# Each wave is amplitude * (1 - x²)^power * sin(cycles·π·x + phase) for x in -1..1 (fitted to the design's paths).
# (cycles, power, edge color, middle color, line width, glow width, Rest amplitude, Talking 01-05 amplitudes)
WAVES = (
    (5.75, 3, "#ff6b3d", "#ffc46b", 3.0, 15.0, 147, (90, 167, 157, 208, 39)),
    (7.00, 4, "#ff9a4d", "#ffe3a3", 2.5, 12.5, 120, (50, 178, 69, 188, 38)),
    (8.50, 4, "#ff5f6d", "#ffb36b", 2.0, 10.0, 91, (57, 120, 86, 167, 25)),
    (10.50, 4, "#ffd27a", "#ff8a5c", 2.0, 10.0, 65, (30, 110, 58, 73, 24)),
    (12.25, 4, "#fff1c9", "#ffb347", 1.5, 7.5, 40, (27, 42, 54, 56, 13)),
    (4.25, 2, "#d9480f", "#ff9e5e", 1.2, 6.0, 175, (67, 238, 130, 310, 36)),
    (15.00, 4, "#ffffff", "#ffd9a0", 1.2, 6.0, 21, (15, 28, 16, 35, 10)),
)
# Variety beyond the design, so the waves don't all look alike:
# (travel direction, mix of a faster second ripple, size of a bulge that slides along the wave)
WAVE_STYLE = (
    (1, 0.0, 0.0),
    (-1, 0.35, 0.0),
    (1, 0.0, 0.45),
    (-1, 0.25, 0.3),
    (1, 0.5, 0.0),
    (-1, 0.0, 0.35),
    (1, 0.3, 0.2),
)
CORE_TALK = (0.8, 1.25, 1.0, 1.4, 0.7)  # core size in Talking 01-05 relative to Rest
ORBITS = ((115, 39, 0.35), (170, 58, 0.18))  # half-width, half-height, opacity; tilted 12° like the design
SPREAD = 1.7  # light reaches this much further than in the design, so the glow fills the wide hero
_rng = random.Random(7)  # sparks are scattered at random like the design's; a fixed seed keeps the pattern
SPARKS = [  # (x, y, size, opacity, color, twinkle phase, drift speed)
    (
        max(-1200, min(1200, _rng.gauss(0, 520))),
        _rng.uniform(-300, 300),
        _rng.uniform(1, 4.5),
        _rng.uniform(0.35, 0.95),
        _rng.choice(("#ff9a5c", "#ffd27a")),
        _rng.uniform(0, 2 * math.pi),
        _rng.uniform(6, 22),
    )
    for _ in range(120)
]
entity = {
    "amps": [w[6] for w in WAVES],
    "core": 1.0,
    "phase": 0.0,
    "size": None,
    "squash": 1.0,
}  # eased toward each state's targets
XS = [i / 32 - 1 for i in range(65)]  # where each wave is sampled, -1..1 across


def gradient(stops, u):
    """Color at u (0..1) along (position, color) stops."""
    for (p0, c0), (p1, c1) in zip(stops, stops[1:], strict=False):
        if u <= p1:
            return theme.lerp_color(c0, c1, (u - p0) / (p1 - p0))
    return stops[-1][1]


def glow_alpha(r, radius, alpha, blur):
    """A radial fade from alpha at the centre to 0, widened by the design's blur."""
    return alpha * max(0.0, 1 - r / (radius + blur / 2))


@functools.lru_cache(maxsize=512)
def _back_color(step):
    r = step * 4
    c = gradient(BG_STOPS, min(r / (720 * SPREAD), 1.0))
    for radius, color, alpha, blur in HALOS:
        c = theme.lerp_color(c, color, glow_alpha(r, radius * SPREAD, alpha, blur * SPREAD))
    return c


def back_color(r):
    """Background plus halos at distance r (design px) from the centre: what waves and sparks sit on."""
    return _back_color(int(r) // 4)  # 4 px steps are invisible and let the colors be cached


HALO_RINGS, BG_RINGS = 28, 12  # the glow is drawn as this many flat rings


def drawn_back(r):
    """The exact ring color draw_entity() paints at distance r, so blended strokes match it (no seams)."""
    halo_edge, bg_edge = 440 * SPREAD, 720 * SPREAD
    if r < halo_edge:
        return back_color(halo_edge * max(1, math.ceil(r / halo_edge * HALO_RINGS)) / HALO_RINGS)
    ring = math.ceil(r / bg_edge * BG_RINGS)
    return gradient(BG_STOPS, ring / BG_RINGS) if ring <= BG_RINGS else theme.BG


# What lies behind each wave piece never changes, so it is worked out once.
XS_BASE = [drawn_back(abs(x) * 680) for x in XS]


def entity_targets(t, state):
    """Wave amplitudes, core size and flow speed the entity moves toward in this state."""
    if state == "speaking":  # glide through the designer's five talking frames, bigger, each wave quivering
        f = t * 4.5
        i, u = int(f) % 5, (1 - math.cos(math.pi * (f % 1))) / 2
        amps = [
            (w[7][i] + (w[7][(i + 1) % 5] - w[7][i]) * u) * 1.3 * (1 + 0.22 * math.sin(6.5 * t + 1.7 * k))
            for k, w in enumerate(WAVES)
        ]
        core = CORE_TALK[i] + (CORE_TALK[(i + 1) % 5] - CORE_TALK[i]) * u
        return amps, 1 + (core - 1) * 1.5 + 0.08 * math.sin(9 * t), 2.6
    if state in ("thinking", "loading"):  # quieter waves flowing fast, a pulsing core
        amps = [w[6] * 0.6 * (1 + 0.15 * math.sin(2.5 * t + k)) for k, w in enumerate(WAVES)]
        return amps, 1 + 0.1 * math.sin(4 * t), 3.2
    amps = [
        w[6] * (0.82 + 0.18 * math.sin(0.9 * t + k)) for k, w in enumerate(WAVES)
    ]  # idle: the Rest frame, breathing
    return amps, 1 + 0.07 * math.sin(1.2 * t), 1.3


def wave_height(saved, window):
    """The wave's height: your dragged size if there is one, else about a third of the window. Never over half."""
    if saved is None:
        return max(170, min(360, int(window * 0.36)))
    height = min(saved, window // 2)
    return height if height >= WAVE_CLOSE else 0


def load_wave():
    try:
        return max(0, int(WAVE_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):  # never dragged, or an unreadable file: use the normal size
        return None


def save_wave(saved):
    try:
        if saved is None:
            WAVE_FILE.unlink(missing_ok=True)
        else:
            WAVE_FILE.write_text(str(saved), encoding="utf-8")
    except OSError:  # the size just isn't remembered next time
        pass


def draw_oval(canvas, view, r, ry, color, *, tag="anim"):
    cx, cy, _ = view
    canvas.create_oval(cx - r, cy - ry, cx + r, cy + ry, fill=color, outline="", tags=tag)


def draw_still_background(canvas, view, h):
    """The background and halos never move, so they're drawn again only on resize."""
    s = view[2]
    canvas.delete("all")
    squash = min(1.0, h / 2 / (450 * SPREAD * s))  # flatten the round glow so the canvas edge never cuts it
    entity["squash"] = squash
    for i in range(BG_RINGS, 0, -1):  # background: the frame's radial gradient
        u = i / BG_RINGS
        color = gradient(BG_STOPS, u)
        draw_oval(canvas, view, 720 * SPREAD * s * u, 450 * SPREAD * s * squash * u, color, tag="still")
    for i in range(HALO_RINGS, 0, -1):  # halos
        r = 440 * SPREAD * i / HALO_RINGS
        draw_oval(canvas, view, r * s, r * s * squash, back_color(r), tag="still")


def draw_aura(canvas, view):
    """Extra light that swells with the waves' energy, between the halos and the waves.

    Returns behind(r, base), the color painted at distance r this frame: the aura's ring there, else the still glow.
    """
    s = view[2]
    energy = sum(entity["amps"]) / sum(w[6] for w in WAVES)
    aura = 260 * (0.7 + 0.5 * energy)
    aura_rings = [  # ring i covers radius up to aura * i / 10
        theme.lerp_color(drawn_back(aura * i / 10), "#ff9a4d", 0.16 * energy * (1 - i / 11)) for i in range(11)
    ]

    def behind(r, base=None):
        if r >= aura:
            return base or drawn_back(r)
        return aura_rings[max(1, math.ceil(10 * r / aura))]

    for i in range(10, 0, -1):
        r = aura * i / 10
        draw_oval(canvas, view, r * s, r * s * entity["squash"], aura_rings[i])
    return behind


def draw_stroke(canvas, pts, bases, look):
    """One wave, in pieces, so the stroke can fade out at both ends like the design."""
    edge, mid, width, glow, s = look
    for is_glow, step in ((True, 8), (False, 4)):
        for j in range(0, 64, step):  # the blurry glow needs only half as many pieces as the line
            u = (XS[j + step // 2] + 1) / 2
            alpha = min(1.0, min(u, 1 - u) / 0.3) ** 2  # squared so the ends, where all waves meet, vanish
            if alpha * (0.3 if is_glow else 1.0) < (0.06 if is_glow else 0.03):
                continue  # invisible anyway, and one flat color over several glow rings would show a band
            color = theme.lerp_color(edge, mid, max(0.0, 1 - abs(u - 0.5) / 0.2))
            base = bases[j + step // 2]
            if is_glow:
                fill, lw = theme.lerp_color(base, color, alpha * 0.3), max(2.0, glow * s * 1.8)
            else:
                fill, lw = theme.lerp_color(base, color, alpha), max(1.0, width * s * 1.2)
            flat = [v for p in pts[j : j + step + 1] for v in p]
            canvas.create_line(*flat, fill=fill, width=lw, capstyle="round", smooth=True, tags="anim")


def draw_waves(canvas, view, limit, behind):
    """Peaks are squeezed softly below `limit`, so the canvas edge never cuts a wave."""
    cx, cy, s = view
    bases = [
        behind(abs(x) * 680, b) for x, b in zip(XS, XS_BASE, strict=False)
    ]  # so faint wave ends match what's behind
    for k, (wave, (direction, ripple, bulge)) in enumerate(zip(WAVES, WAVE_STYLE, strict=False)):
        cycles, power, edge, mid, width, glow, _, _ = wave
        phase = entity["phase"] * (0.7 + 0.12 * k) * direction
        pts = []
        for x in XS:
            shape = math.sin(cycles * math.pi * x + phase) + ripple * math.sin(2 * cycles * math.pi * x - 1.7 * phase)
            shape *= (1 + bulge * math.sin(1.3 * math.pi * x + 0.35 * phase)) / (1 + 0.5 * ripple)
            y = entity["amps"][k] * s * (1 - x * x) ** power * shape
            pts.append((cx + x * 680 * s, cy - limit * math.tanh(y / limit)))
        draw_stroke(canvas, pts, bases, (edge, mid, width, glow, s))


def draw_core(canvas, view, behind):
    """Only its bright middle, so it doesn't hide the waves with dark rings."""
    s = view[2]
    for i in range(8, 0, -1):
        r = 45 * entity["core"] * i / 8
        c = behind(r)
        for radius, color, alpha, blur in CORES:
            c = theme.lerp_color(c, color, glow_alpha(r, radius * entity["core"], alpha, blur * entity["core"]))
        draw_oval(canvas, view, r * s, r * s, c)


def draw_orbits(canvas, view, behind):
    cx, cy, s = view
    tilt = math.radians(-12 + 7 * math.sin(entity["phase"] * 0.25))  # the rings rock gently
    for orbit_x, orbit_y, opacity in ORBITS:
        rx, ry = orbit_x * (0.9 + 0.1 * entity["core"]), orbit_y * (0.9 + 0.1 * entity["core"])
        ring = []
        for i in range(49):
            a = 2 * math.pi * i / 48
            x, y = rx * math.cos(a), ry * math.sin(a)
            ring += [
                cx + (x * math.cos(tilt) - y * math.sin(tilt)) * s,
                cy + (x * math.sin(tilt) + y * math.cos(tilt)) * s,
            ]
        ring_color = theme.lerp_color(behind(rx * 0.8), "#ffcf8a", opacity)
        canvas.create_line(*ring, fill=ring_color, width=1, smooth=True, tags="anim")


def draw_sparks(canvas, view, t, behind):
    """Sparks float upward, sway, and twinkle."""
    cx, cy, s = view
    for spark_x, spark_y, size, opacity, color, ph, drift in SPARKS:
        y = (spark_y + 300 - entity["phase"] * drift) % 600 - 300  # wraps from the top back to the bottom
        x = spark_x + 14 * math.sin(entity["phase"] * 0.4 + ph)
        r = max(0.9, size * s * 0.9)
        twinkle = opacity * (0.55 + 0.45 * math.sin(t * 1.3 + ph)) * min(1.0, (300 - abs(y)) / 70)  # fade at the edges
        px, py = cx + x * s, cy + y * s
        fill = theme.lerp_color(behind(math.hypot(x, y)), color, twinkle)
        canvas.create_oval(px - r, py - r, px + r, py + r, fill=fill, outline="", tags="anim")


def draw_entity(canvas, t, state):
    """Draw one animation frame: background, halos, seven glowing waves, core, orbits and sparks."""
    canvas.delete("anim")
    w, h = canvas.winfo_width(), canvas.winfo_height()
    view = (w / 2, h / 2, min(w / 1440, h / 600))
    amps, core, speed = entity_targets(t, state)
    entity["amps"] = [a + (b - a) * 0.22 for a, b in zip(entity["amps"], amps, strict=False)]  # ease, so states blend
    entity["core"] += (core - entity["core"]) * 0.22
    entity["phase"] += 0.05 * speed
    if entity["size"] != (w, h):
        entity["size"] = (w, h)
        draw_still_background(canvas, view, h)
    behind = draw_aura(canvas, view)
    draw_waves(canvas, view, h / 2 * 0.92, behind)
    draw_core(canvas, view, behind)
    draw_orbits(canvas, view, behind)
    draw_sparks(canvas, view, t, behind)
