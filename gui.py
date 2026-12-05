#!/usr/bin/env python3
"""
Desktop chat window for the local bot: dark sci-fi look, an animated core that reacts to
what the bot is doing, and spoken replies through your speakers (Windows).

Reuses bot.py unchanged: everything the bot prints appears in the window, and every
command from bot.py (/news, /search, /memory, ...) works.

Run:  python gui.py
"""

import functools
import io
import math
import os
import queue
import random
import re
import sys
import tempfile
import threading
import time
import tkinter as tk
import wave
from pathlib import Path
from tkinter import filedialog, ttk

from bot import MODEL, Bot, warm_up

try:
    from PIL import Image, ImageTk  # to show web pictures: Tk alone can't open JPEG or WebP
except ImportError:
    Image = ImageTk = None  # pictures then show as links, like in the terminal

# Warm palette taken from the Figma design "Warm AI Wave Entity".
BG, PANEL, EDGE = "#0e0607", "#1a0e0b", "#331d15"
TEXT, DIM, ACCENT = "#f6e7dc", "#a08474", "#ffb347"
BUTTON, BUTTON_HOVER = "#1f120e", "#352019"
YOU_BUBBLE = "#3a2016"
FONT = "Segoe UI"
CHAT_WIDTH = 820  # the conversation stays a centred column this wide on big windows

VOICES = {  # language -> (Piper voice, speaker name or None); change the English one with PIPER_VOICE
    "en": (os.environ.get("PIPER_VOICE", "en_US-ryan-medium"), None),
    "tr": ("tr_TR-dfki-medium", None),
    "fr": ("fr_FR-upmc-medium", "pierre"),
}
VOICE_DIR = Path(__file__).resolve().parent / "voices"
WAVE_FILE = Path(__file__).resolve().parent / "wave_size.txt"  # the size you dragged the wave to, on this computer
WAVE_CLOSE = 28  # dragged smaller than this, the wave closes completely
SPEECH_PACE = 1.15  # Piper length_scale: 1 is the voice's normal speed, higher is slower and calmer
VOICE_VOLUME = 0.55  # Piper makes every sentence as loud as possible; this scales it down (1 = full)
# Silence after each sentence: a natural breath, and a cushion so the next sentence never clips the last word.
SENTENCE_GAP = 0.45

# Common words used to guess the language of a reply (standard library only, no extra install).
STOPWORDS = {
    "en": set("the and is are you to of in that it for with this what how i my your have can not was be at".split()),
    "fr": set("le la les des une un est et vous je tu il elle nous que qui pas pour dans avec sur ce cette mais ou du au aux comment bonjour merci très".split()),
    "tr": set("bir ve bu için ile çok ben sen sana ne nasıl evet hayır merhaba mi mı mu mü değil var yok daha gibi ama da ki şu olarak kadar her bana benim senin lütfen teşekkürler selam".split()),
}

out = queue.Queue()  # items are (tag, text); safe to fill from the worker thread
loaded_voices = {}  # voice name -> Piper voice, or False if it failed (don't retry)
voice_lock = threading.Lock()
generation = 0  # bumped to cancel speech that is in progress
speaking = False
# Playback of the current reply: clips are (pcm, rate) per sentence, index/offset say where we are.
player = {"clips": [], "index": 0, "offset": 0.0, "paused": False, "done": False, "seq": 0, "started": None}
player_lock = threading.Lock()
last_spoken = ""  # for the Replay button
SOUND_FILES = [Path(tempfile.gettempdir()) / f"amog_voice_{i}.wav" for i in (0, 1)]


# ----------------------------------------------------------------------------
# Small helpers (kept free of Tk so they are easy to test)
# ----------------------------------------------------------------------------
def lerp_color(a, b, t):
    """Blend hex color a toward hex color b by t (0..1)."""
    ca = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ca, cb))


MAX_SENTENCE = 200  # Piper starts babbling ("lblblbl") on sentences much longer than this
# Code the model writes without ``` fences: calls, assignments, braces, `;` at the end, 4-space indentation.
LOOKS_LIKE_CODE = re.compile(r"\w\(|\s=\s|[=!<>]=|=>|->|[{}]|;\s*$|^(\t| {4,})(?![-*+•]\s|\d+[.)]\s)")


def speech_text(text):
    """Turn a reply into short plain sentences Piper can read: no links, code, markdown or symbols."""
    text = re.sub(r"```.*?(```|$)", " ", text, flags=re.S)  # code blocks can't be read aloud
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"`([^`\n]*)`", lambda m: " " if LOOKS_LIKE_CODE.search(m[1]) else m[1], text)  # inline code
    lines = []
    for line in text.splitlines():  # each line is its own sentence, so lists and tables don't run on
        if re.fullmatch(r"[\s|:-]*", line) or LOOKS_LIKE_CODE.search(line):  # blank, table divider or code
            continue
        line = re.sub(r"^\s*(?:[-*+•]|\d+[.)])\s+", "", line).replace("|", ",")  # list markers, table cells
        line = re.sub(r"[^\w\s.,!?;:'’\"()%&$€£+/…-]|_", " ", line)  # emoji, arrows, math, markdown
        line = re.sub(r"\s+([,.!?;:])", r"\1", re.sub(r"\s+", " ", line)).strip(" ,")
        if line:
            line = line[:1].upper() + line[1:]  # capitalized, or Piper joins it to the line before
            lines.append(line if line[-1] in ".!?…:;" else line + ".")
    sentences = []
    for s in re.split(r"(?<=[.!?…])\s+", " ".join(lines)[:4000]):  # shortcut: speaks only the first 4000 characters
        while len(s) > MAX_SENTENCE:  # break a run-on at its last comma (or space) before the limit
            cut = s.rfind(", ", 0, MAX_SENTENCE) + 1 or s.rfind(" ", 0, MAX_SENTENCE)
            cut = cut if cut > 0 else MAX_SENTENCE
            sentences.append(s[:cut].rstrip(",") + ".")
            s = s[cut:].strip()
            s = s[:1].upper() + s[1:]  # Piper only starts a new sentence after a period if the next word is capitalized
        sentences.append(s)
    return " ".join(sentences)


def pick_language(text, default="en"):
    """Guess en / fr / tr from common words and telltale letters; `default` when unsure."""
    low = text.lower()
    words = re.findall(r"[^\W\d_]+", low)
    scores = {lang: sum(w in common for w in words) for lang, common in STOPWORDS.items()}
    scores["tr"] += bool(re.search(r"[ğşı]", low))
    scores["fr"] += bool(re.search(r"[éèêàâùûôîœ]", low))
    best = max(scores, key=scores.get)  # ties go to English, the first entry
    return best if scores[best] > 0 else default


def language_runs(text):
    """Split text into [(lang, text), ...] so each language is read by its own voice."""
    # shortcut: switches voice per sentence only, so a sentence mixing languages gets one voice
    runs = []
    lang = pick_language(text)  # the whole reply's language covers sentences too short to judge
    for sentence in re.split(r"(?<=[.!?…:])\s+", text):
        lang = pick_language(sentence, default=lang)
        if lang == "en":  # the English voice misreads the name; this spelling follows memory.json
            sentence = re.sub(r"(?i)\bamog\b", "Ah-m-ohg", sentence)
        if runs and runs[-1][0] == lang:
            runs[-1] = (lang, runs[-1][1] + " " + sentence)
        else:
            runs.append((lang, sentence))
    return runs


def synth_config(voice, speaker):
    """Piper settings: the calmer pace, plus a named speaker in a multi-speaker voice (None = default)."""
    from piper import SynthesisConfig

    speaker_id = None
    if speaker:
        speakers = getattr(voice.config, "speaker_id_map", None) or {}
        if speaker in speakers:
            speaker_id = speakers[speaker]
        else:
            print(f"(This voice has no speaker '{speaker}'; using the default. Available: {', '.join(speakers) or 'none'})")
    return SynthesisConfig(speaker_id=speaker_id, length_scale=SPEECH_PACE, volume=VOICE_VOLUME)


def wav_bytes(pcm, rate):
    """Wrap Piper's raw 16-bit mono audio in a WAV header so Windows can play it."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def load_voice(name):
    """Load a Piper voice, downloading its file the first time. None if it can't be used."""
    with voice_lock:
        if name in loaded_voices:
            return loaded_voices[name] or None
        loaded_voices[name] = False  # stays False (no retries) unless loading succeeds below
        try:
            from piper import PiperVoice
            from piper.download_voices import download_voice
        except ImportError:
            print("(For spoken replies, install the voice once:  python -m pip install piper-tts  then restart.)")
            loaded_voices.update({n: False for n, _ in VOICES.values()})  # say it once, not per voice
            return None
        path = VOICE_DIR / f"{name}.onnx"
        try:
            if not path.exists():
                print(f"(Downloading the voice '{name}' once...)")
                VOICE_DIR.mkdir(exist_ok=True)
                download_voice(name, VOICE_DIR)
            loaded_voices[name] = PiperVoice.load(path)
        except Exception as e:  # network or file problems must not crash the window
            print(f"(Couldn't load the voice '{name}': {e})")
        return loaded_voices[name] or None


def silence():
    """Cut off the sentence playing now (works because play_loop() plays asynchronously)."""
    try:
        import winsound

        winsound.PlaySound(None, 0)
    except ImportError:
        pass


def stop_speech():
    global generation, speaking
    with player_lock:
        generation += 1  # tells synthesize() and play_loop() to stop
        player.update(clips=[], index=0, offset=0.0, paused=False, done=False, started=None)
        player["seq"] += 1
    speaking = False
    silence()


def synthesize(runs, gen):
    """Turn (lang, text) runs into one audio clip per sentence for play_loop() (runs on its own thread)."""
    try:
        for lang, text in runs:
            name, speaker = VOICES[lang]
            voice = load_voice(name)
            if not voice:
                continue  # skip a language whose voice is missing, keep the rest
            config = synth_config(voice, speaker)
            for chunk in voice.synthesize(text, syn_config=config):  # Piper yields one chunk per sentence
                with player_lock:
                    if gen != generation:
                        return
                    rate = voice.config.sample_rate
                    gap = bytes(2 * int(rate * SENTENCE_GAP))  # 16-bit silence
                    player["clips"].append((chunk.audio_int16_bytes + gap, rate))
    except Exception as e:
        print(f"(Voice error: {e})")
    finally:
        with player_lock:
            if gen == generation:
                player["done"] = True


def play_loop(gen):
    """Play clips in order, following the buttons' changes to player (runs on its own thread)."""
    global speaking
    try:
        import winsound  # shortcut: playback is Windows-only, switch to another audio library for Mac/Linux
    except ImportError:
        print("(Spoken replies only work on Windows.)")
        return
    n = 0
    try:
        while gen == generation:
            with player_lock:
                ready = not player["paused"] and player["index"] < len(player["clips"])
                finished = player["index"] >= len(player["clips"]) and player["done"]
                if ready:
                    pcm, rate = player["clips"][player["index"]]
                    start = int(player["offset"] * rate) * 2  # 2 bytes per 16-bit sample
                    seq = player["seq"]
                    player["started"] = time.time()
            if finished:
                break
            speaking = ready
            if not ready:
                time.sleep(0.05)
                continue
            # Memory sounds can't be played asynchronously, and only async sounds can be cut off,
            # so each sentence goes through a temp file; two names so a stopping file is never rewritten.
            path = SOUND_FILES[n % 2]
            n += 1
            path.write_bytes(wav_bytes(pcm[start:], rate))
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            end = time.time() + (len(pcm) - start) / 2 / rate
            while time.time() < end and player["seq"] == seq and gen == generation:
                time.sleep(0.03)
            with player_lock:
                if player["seq"] == seq and gen == generation:  # the sentence ended on its own
                    player.update(index=player["index"] + 1, offset=0.0, started=None)
    except Exception as e:
        print(f"(Voice error: {e})")
    finally:
        if gen == generation:
            speaking = False


def control(action):
    """Pause/resume, back or skip one sentence; called by the playback buttons."""
    with player_lock:
        if player["started"] is not None:
            player["offset"] += time.time() - player["started"]  # where playback is right now
            player["started"] = None
        if action == "pause":
            player["paused"] = not player["paused"]
        elif action == "back":
            if player["offset"] < 2:  # near the start of a sentence, go to the one before
                player["index"] = max(player["index"] - 1, 0)
            player["offset"] = 0.0
        elif action == "skip":
            player["index"] += 1
            player["offset"] = 0.0
        player["seq"] += 1  # tells play_loop() to drop the clip it is playing
    silence()


def speak(text):
    global last_spoken
    stop_speech()
    last_spoken = text
    text = speech_text(text)
    if text:
        threading.Thread(target=synthesize, args=(language_runs(text), generation), daemon=True).start()
        threading.Thread(target=play_loop, args=(generation,), daemon=True).start()


def new_reply(history, before):
    """The assistant reply added since `before` was the last history entry, or None."""
    last = history[-1] if history else None
    return last["content"] if last is not None and last is not before and last["role"] == "assistant" else None


class QueueWriter:
    """Stands in for sys.stdout so the bot's print() calls land in the window."""

    def write(self, s):
        out.put(("bot", s[5:] if s.startswith("bot> ") else s))

    def flush(self):
        pass


# ----------------------------------------------------------------------------
# The animated entity, taken from the Figma design "Warm AI Wave Entity" (frames Rest and
# Talking 01-05, 1440x900). Sizes are design pixels around the frame centre; draw_entity() scales them.
# Tk has no blur or transparency, so every glow is faked by blending colors toward what is behind it.
# ----------------------------------------------------------------------------
BG_STOPS = ((0.0, "#3a1a12"), (0.55, "#1f0d0b"), (1.0, BG))  # the design ends on #0e0607; BG hides the seam
HALOS = ((380, "#ff8a3d", 0.18, 120), (260, "#ffb347", 0.25, 80), (150, "#ffd27a", 0.35, 50))  # radius, color, alpha, blur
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
WAVE_STYLE = ((1, 0.0, 0.0), (-1, 0.35, 0.0), (1, 0.0, 0.45), (-1, 0.25, 0.3), (1, 0.5, 0.0), (-1, 0.0, 0.35), (1, 0.3, 0.2))
CORE_TALK = (0.8, 1.25, 1.0, 1.4, 0.7)  # core size in Talking 01-05 relative to Rest
ORBITS = ((115, 39, 0.35), (170, 58, 0.18))  # half-width, half-height, opacity; tilted 12° like the design
SPREAD = 1.7  # light reaches this much further than in the design, so the glow fills the wide hero
_rng = random.Random(7)  # sparks are scattered at random like the design's; a fixed seed keeps the pattern
SPARKS = [  # (x, y, size, opacity, color, twinkle phase, drift speed)
    (max(-1200, min(1200, _rng.gauss(0, 520))), _rng.uniform(-300, 300), _rng.uniform(1, 4.5),
     _rng.uniform(0.35, 0.95), _rng.choice(("#ff9a5c", "#ffd27a")), _rng.uniform(0, 2 * math.pi), _rng.uniform(6, 22))
    for _ in range(120)
]
entity = {"amps": [w[6] for w in WAVES], "core": 1.0, "phase": 0.0, "size": None, "squash": 1.0}  # eased toward each state's targets
XS = [i / 32 - 1 for i in range(65)]  # where each wave is sampled, -1..1 across


def gradient(stops, u):
    """Color at u (0..1) along (position, color) stops."""
    for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
        if u <= p1:
            return lerp_color(c0, c1, (u - p0) / (p1 - p0))
    return stops[-1][1]


def glow_alpha(r, radius, alpha, blur):
    """A radial fade from alpha at the centre to 0, widened by the design's blur."""
    return alpha * max(0.0, 1 - r / (radius + blur / 2))


@functools.lru_cache(maxsize=512)
def _back_color(step):
    r = step * 4
    c = gradient(BG_STOPS, min(r / (720 * SPREAD), 1.0))
    for radius, color, alpha, blur in HALOS:
        c = lerp_color(c, color, glow_alpha(r, radius * SPREAD, alpha, blur * SPREAD))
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
    return gradient(BG_STOPS, ring / BG_RINGS) if ring <= BG_RINGS else BG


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
    amps = [w[6] * (0.82 + 0.18 * math.sin(0.9 * t + k)) for k, w in enumerate(WAVES)]  # idle: the Rest frame, breathing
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


def draw_entity(canvas, t, state):
    """Draw one animation frame: background, halos, seven glowing waves, core, orbits and sparks."""
    canvas.delete("anim")
    w, h = canvas.winfo_width(), canvas.winfo_height()
    cx, cy, s = w / 2, h / 2, min(w / 1440, h / 600)
    amps, core, speed = entity_targets(t, state)
    entity["amps"] = [a + (b - a) * 0.22 for a, b in zip(entity["amps"], amps)]  # ease, so states blend
    entity["core"] += (core - entity["core"]) * 0.22
    entity["phase"] += 0.05 * speed

    def oval(r, ry, color, tag="anim"):
        canvas.create_oval(cx - r, cy - ry, cx + r, cy + ry, fill=color, outline="", tags=tag)

    if entity["size"] != (w, h):  # background and halos never move: draw them again only on resize
        entity["size"] = (w, h)
        canvas.delete("all")
        squash = min(1.0, h / 2 / (450 * SPREAD * s))  # flatten the round glow so the canvas edge never cuts it
        entity["squash"] = squash
        for i in range(BG_RINGS, 0, -1):  # background: the frame's radial gradient
            u = i / BG_RINGS
            oval(720 * SPREAD * s * u, 450 * SPREAD * s * squash * u, gradient(BG_STOPS, u), "still")
        for i in range(HALO_RINGS, 0, -1):  # halos
            r = 440 * SPREAD * i / HALO_RINGS
            oval(r * s, r * s * squash, back_color(r), "still")

    # Aura: extra light that swells with the waves' energy, between the halos and the waves.
    energy = sum(entity["amps"]) / sum(w[6] for w in WAVES)
    aura = 260 * (0.7 + 0.5 * energy)

    aura_rings = [  # ring i covers radius up to aura * i / 10
        lerp_color(drawn_back(aura * i / 10), "#ff9a4d", 0.16 * energy * (1 - i / 11)) for i in range(11)
    ]

    def behind(r, base=None):
        """The color painted at distance r this frame: the aura's ring there, else the still glow."""
        if r >= aura:
            return base or drawn_back(r)
        return aura_rings[max(1, math.ceil(10 * r / aura))]

    for i in range(10, 0, -1):
        r = aura * i / 10
        oval(r * s, r * s * entity["squash"], aura_rings[i])
    bases = [behind(abs(x) * 680, b) for x, b in zip(XS, XS_BASE)]  # so faint wave ends match what's behind

    limit = h / 2 * 0.92  # peaks are squeezed softly below this, so the canvas edge never cuts a wave
    for k, ((cycles, power, edge, mid, width, glow, _, _), (direction, ripple, bulge)) in enumerate(zip(WAVES, WAVE_STYLE)):
        phase = entity["phase"] * (0.7 + 0.12 * k) * direction
        pts = []
        for x in XS:
            shape = math.sin(cycles * math.pi * x + phase) + ripple * math.sin(2 * cycles * math.pi * x - 1.7 * phase)
            shape *= (1 + bulge * math.sin(1.3 * math.pi * x + 0.35 * phase)) / (1 + 0.5 * ripple)
            y = entity["amps"][k] * s * (1 - x * x) ** power * shape
            pts.append((cx + x * 680 * s, cy - limit * math.tanh(y / limit)))
        for is_glow, step in ((True, 8), (False, 4)):  # pieces, so the stroke can fade out at both ends like the design
            for j in range(0, 64, step):  # the blurry glow needs only half as many pieces as the line
                u = (XS[j + step // 2] + 1) / 2
                alpha = min(1.0, min(u, 1 - u) / 0.3) ** 2  # squared so the ends, where all waves meet, vanish
                if alpha * (0.3 if is_glow else 1.0) < (0.06 if is_glow else 0.03):
                    continue  # invisible anyway, and one flat color over several glow rings would show a band
                color = lerp_color(edge, mid, max(0.0, 1 - abs(u - 0.5) / 0.2))
                base = bases[j + step // 2]
                if is_glow:
                    fill, lw = lerp_color(base, color, alpha * 0.3), max(2.0, glow * s * 1.8)
                else:
                    fill, lw = lerp_color(base, color, alpha), max(1.0, width * s * 1.2)
                flat = [v for p in pts[j : j + step + 1] for v in p]
                canvas.create_line(*flat, fill=fill, width=lw, capstyle="round", smooth=True, tags="anim")

    for i in range(8, 0, -1):  # core: only its bright middle, so it doesn't hide the waves with dark rings
        r = 45 * entity["core"] * i / 8
        c = behind(r)
        for radius, color, alpha, blur in CORES:
            c = lerp_color(c, color, glow_alpha(r, radius * entity["core"], alpha, blur * entity["core"]))
        oval(r * s, r * s, c)

    tilt = math.radians(-12 + 7 * math.sin(entity["phase"] * 0.25))  # the rings rock gently
    for rx, ry, opacity in ORBITS:
        rx, ry = rx * (0.9 + 0.1 * entity["core"]), ry * (0.9 + 0.1 * entity["core"])
        ring = []
        for i in range(49):
            a = 2 * math.pi * i / 48
            x, y = rx * math.cos(a), ry * math.sin(a)
            ring += [cx + (x * math.cos(tilt) - y * math.sin(tilt)) * s, cy + (x * math.sin(tilt) + y * math.cos(tilt)) * s]
        ring_color = lerp_color(behind(rx * 0.8), "#ffcf8a", opacity)
        canvas.create_line(*ring, fill=ring_color, width=1, smooth=True, tags="anim")

    for x, y, size, opacity, color, ph, drift in SPARKS:  # sparks float upward, sway, and twinkle
        y = (y + 300 - entity["phase"] * drift) % 600 - 300  # wraps from the top back to the bottom
        x += 14 * math.sin(entity["phase"] * 0.4 + ph)
        r = max(0.9, size * s * 0.9)
        twinkle = opacity * (0.55 + 0.45 * math.sin(t * 1.3 + ph)) * min(1.0, (300 - abs(y)) / 70)  # fade at the edges
        px, py = cx + x * s, cy + y * s
        fill = lerp_color(behind(math.hypot(x, y)), color, twinkle)
        canvas.create_oval(px - r, py - r, px + r, py + r, fill=fill, outline="", tags="anim")


@functools.lru_cache(maxsize=8)
def pill_image(w, h, button_color):
    """The message box as an antialiased image: Tk's canvas draws jagged curves.
    A pill with a 1 px border, and a round send button in its right end."""
    r, bx, br = h / 2, w - h / 2, h / 2 - 8
    cover = lambda d: min(1.0, max(0.0, 0.5 - d))  # how much of a pixel lies inside an edge d px away
    rgb = lambda c: [int(c[i : i + 2], 16) for i in (1, 3, 5)]  # numbers, not hex, for speed per pixel
    bg, edge, panel, button = rgb(BG), rgb(EDGE), rgb(PANEL), rgb(button_color)
    mix = lambda a, b, t: [p + (q - p) * t for p, q in zip(a, b)]

    def pixel(x, y):
        dx = max(r - x, 0.0, x - (w - r))  # distance beyond the straight middle part
        d = math.hypot(dx, y - r) - (r - 0.5)  # signed distance to the outline, negative inside
        c = mix(mix(mix(bg, edge, cover(d)), panel, cover(d + 1)), button, cover(math.hypot(x - bx, y - r) - br))
        return "#%02x%02x%02x" % tuple(round(v) for v in c)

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


def flat_button(parent, text, command, bg=BUTTON, hover=BUTTON_HOVER):
    b = tk.Button(
        parent, text=text, command=command, bg=bg, fg=TEXT, activebackground=hover,
        activeforeground=TEXT, relief="flat", bd=0, padx=12, pady=6,
        font=(FONT, 10), cursor="hand2",
    )
    b.bind("<Enter>", lambda e: b.config(bg=hover))
    b.bind("<Leave>", lambda e: b.config(bg=bg))
    return b


# ----------------------------------------------------------------------------
# The window
# ----------------------------------------------------------------------------
def main():
    sys.stdout = QueueWriter()
    bot = Bot()
    voice = {"on": True}
    loading = {"model": True, "voices": True}  # the loading screen stays up until both are False

    def load(part, job):
        try:
            job()
        finally:
            loading[part] = False  # even on an error, so the window never stays locked

    threading.Thread(target=load, args=("model", warm_up), daemon=True).start()
    # Load every voice now (downloading missing ones) so the first spoken reply isn't delayed.
    voices_job = lambda: [load_voice(name) for name, _ in VOICES.values()]
    threading.Thread(target=load, args=("voices", voices_job), daemon=True).start()

    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on Windows high-DPI screens
    except Exception:
        pass

    root = tk.Tk()
    root.title("AMOG")
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = int(sw * 0.6), int(sh * 0.85)  # start large enough to read, sized to this screen
    root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 3}")
    root.minsize(640, 480)
    root.configure(bg=BG)

    try:
        import ctypes

        root.update()  # the window must exist before Windows can restyle its title bar
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1)), 4)  # dark title bar
    except Exception:
        pass

    # Hero: the animated entity across the top, the name and status centred under it
    orb = tk.Canvas(root, height=300, bg=BG, highlightthickness=0)  # fit_hero() resizes it with the window
    orb.pack(fill="x")
    title = tk.Label(root, text="AMOG", bg=BG, fg=TEXT, font=(FONT, 22, "bold"))
    title.pack()
    status = tk.Label(root, text="", bg=BG, fg=DIM, font=(FONT, 10))
    status.pack(pady=(0, 10))

    # Voice switch and playback buttons for the spoken reply, centred under the status
    controls = tk.Frame(root, bg=BG)
    controls.pack(pady=(0, 4))
    buttons = {}
    for key, label, command in (
        ("voice", "♪ Voice on", lambda: toggle_voice()),
        ("back", "⏪ Back", lambda: control("back")),
        ("pause", "⏸ Pause", lambda: control("pause")),
        ("skip", "⏩ Skip", lambda: control("skip")),
        ("stop", "■ Stop", stop_speech),
        ("replay", "↻ Replay", lambda: speak(last_spoken) if last_spoken else None),
        ("graphs", "▦ Graphs", lambda: run_command("/dashboard")),
    ):
        buttons[key] = flat_button(controls, label, command)
        buttons[key].pack(side="left", padx=3)

    # Drag this bar to resize the wave and give the conversation more or less room
    handle = tk.Canvas(root, height=14, bg=BG, highlightthickness=0, cursor="sb_v_double_arrow", takefocus=1)
    handle.pack(fill="x", pady=(0, 4))

    # Conversation: plain text from AMOG, your messages in warm bubbles on the right
    body = tk.Frame(root, bg=BG)
    style = ttk.Style()
    style.theme_use("clam")
    style.configure(
        "Vertical.TScrollbar", background=PANEL, troughcolor=BG, bordercolor=BG,
        arrowcolor=BG, lightcolor=PANEL, darkcolor=PANEL, gripcount=0, arrowsize=6,
    )
    style.map("Vertical.TScrollbar", background=[("active", EDGE)])
    log = tk.Text(
        body, wrap="word", state="disabled", bg=BG, fg=TEXT, font=(FONT, 11), relief="flat",
        bd=0, padx=8, pady=8, highlightthickness=0, selectbackground=EDGE, spacing2=3,
        height=1,  # ask for little height and grow to fill, so shrinking the window never squeezes it out
    )
    bar = ttk.Scrollbar(body, command=log.yview)
    log.config(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    log.pack(side="left", fill="both", expand=True)
    log.tag_config("you", justify="right", rmargin=4, spacing1=16, spacing3=6)  # holds your message bubbles
    log.tag_config("bot", foreground=TEXT, lmargin1=4, lmargin2=4, rmargin=60, spacing1=8, spacing3=2)
    log.tag_config("you_copy", justify="right", rmargin=8, spacing1=2)
    log.tag_config("bot_copy", lmargin1=4, spacing1=2, spacing3=6)
    log.tag_config("caption", foreground=DIM, font=(FONT, 9), lmargin1=8, lmargin2=8, spacing3=6)
    photos = []  # pictures shown in the conversation

    def add_copy_link(text, tag):
        """A small 'Copy' link on its own line that puts `text` on the clipboard."""
        link = tk.Label(log, text="Copy", bg=BG, fg=DIM, font=(FONT, 9), cursor="hand2")

        def copy(event):
            root.clipboard_clear()
            root.clipboard_append(text)
            link.config(text="Copied ✓", fg=ACCENT)
            link.after(1500, lambda: link.config(text="Copy", fg=DIM))

        link.bind("<Button-1>", copy)
        link.bind("<Enter>", lambda e: link.config(fg=TEXT) if link.cget("text") == "Copy" else None)
        link.bind("<Leave>", lambda e: link.config(fg=DIM) if link.cget("text") == "Copy" else None)
        start = log.index("end-1c")
        log.window_create("end", window=link)
        log.insert("end", "\n")
        log.tag_add(tag, start, "end-1c")

    def show_image(data, title, source):
        """Called by the bot (worker thread) with a downloaded picture: shrink it and queue it for the window."""
        try:
            picture = Image.open(io.BytesIO(data))
            picture.thumbnail((520, 360))  # fit the conversation column
            picture = picture.convert("RGB")
        except Exception:  # not a picture Pillow can read (or a broken file): let the bot try the next one
            return False
        out.put(("image", (picture, f"{title} · {source}")))
        return True

    if Image:
        bot.on_image = show_image

    # Message box: a rounded pill with a round send button inside
    pill = tk.Canvas(root, height=56, bg=BG, highlightthickness=0)
    pill.pack(side="bottom", fill="x", pady=(8, 18))
    # Packed after the message box so that, when space runs out, Tk trims the conversation, not the box.
    body.pack(fill="both", expand=True)
    entry = tk.Entry(
        pill, bg=PANEL, fg=TEXT, insertbackground=ACCENT, relief="flat", bd=0, font=(FONT, 12),
        disabledbackground=PANEL, disabledforeground=DIM,
    )
    entry_item = pill.create_window(0, 28, anchor="w", window=entry)

    def draw_pill(event=None):
        """Lay the pill out again for the current width (runs on every resize)."""
        w, h = pill.winfo_width(), pill.winfo_height()
        gutter = max(18, (root.winfo_width() - CHAT_WIDTH) // 2)
        x1, x2 = gutter, w - gutter
        pill.delete("shape")
        color = ACCENT if entry["state"] == "normal" else EDGE  # the send button dims while AMOG is busy
        pill.create_image(x1, 0, anchor="nw", image=pill_image(x2 - x1, h, color), tags=("shape", "send_bg"))
        pill.send_color = color
        pill.send_center = (x2 - h / 2, h / 2, h / 2 - 8)
        pill.create_text(x2 - h / 2 + 1, h / 2, text="➤", fill=BG, font=(FONT, 13, "bold"), tags="shape")
        pill.add_center = (x1 + h / 2 + 1, h / 2, h / 2 - 8)
        add_color = TEXT if entry["state"] == "normal" else EDGE
        pill.create_text(pill.add_center[0], pill.add_center[1] - 1, text="+", fill=add_color, font=(FONT, 20), tags=("shape", "add"))
        pill.tag_lower("shape")
        pill.coords(entry_item, x1 + h - 4, h / 2)  # the + sits to the left of the text
        pill.itemconfig(entry_item, width=max(50, x2 - x1 - 2 * h + 4))
        body.pack_configure(padx=gutter)  # keep the conversation in the same centred column

    pill.send_center = pill.add_center = (0, 0, 0)  # set properly by draw_pill() once the pill has a size

    def on_send_button(event):
        bx, by, br = pill.send_center
        return math.hypot(event.x - bx, event.y - by) <= br

    pill.bind("<Configure>", draw_pill)
    def on_add_button(event):
        bx, by, br = pill.add_center
        return math.hypot(event.x - bx, event.y - by) <= br

    pill.bind("<Button-1>", lambda e: send() if on_send_button(e) else open_document() if on_add_button(e) else None)
    pill.bind("<Motion>", lambda e: pill.config(cursor="hand2" if on_send_button(e) or on_add_button(e) else ""))

    wave = {"saved": load_wave(), "press": None, "start": 0}

    def fit_wave():
        """Size the wave for the window; at zero, hide it and the title to give the conversation their room."""
        height = wave_height(wave["saved"], root.winfo_height())
        if height and int(orb.cget("height")) != height:
            orb.config(height=height)
        if height and not orb.winfo_manager():
            title.pack(before=status)
            orb.pack(fill="x", before=title)
        elif not height and orb.winfo_manager():
            orb.pack_forget()
            title.pack_forget()

    def set_wave(height):
        wave["saved"] = max(0, min(height, root.winfo_height() // 2))
        fit_wave()

    def press_handle(event):
        wave["press"], wave["start"] = event.y_root, wave_height(wave["saved"], root.winfo_height())

    def drag_handle(event):
        if wave["press"] is not None:  # measured on the screen, because the bar itself moves while dragging
            set_wave(wave["start"] + event.y_root - wave["press"])

    def reset_wave(event=None):
        wave["saved"], wave["press"] = None, None  # also ends the drag, so a wiggle can't undo the reset
        fit_wave()
        save_wave(None)

    def key_wave(height):
        set_wave(height)
        save_wave(wave["saved"])
        return "break"

    def now():
        return wave_height(wave["saved"], root.winfo_height())

    def paint_handle(color):
        w = handle.winfo_width()
        handle.delete("all")
        handle.create_line(w / 2 - 22, 7, w / 2 + 22, 7, fill=color, width=3, capstyle="round")

    handle.bind("<Configure>", lambda e: paint_handle(DIM))
    handle.bind("<Button-1>", press_handle)
    handle.bind("<B1-Motion>", drag_handle)
    handle.bind("<ButtonRelease-1>", lambda e: save_wave(wave["saved"]))
    handle.bind("<Double-Button-1>", reset_wave)
    handle.bind("<Up>", lambda e: key_wave(now() - 20))
    handle.bind("<Down>", lambda e: key_wave(now() + 20))
    handle.bind("<Home>", lambda e: key_wave(0))
    handle.bind("<End>", lambda e: key_wave(root.winfo_height() // 2))
    for event, color in (("<Enter>", ACCENT), ("<Leave>", DIM), ("<FocusIn>", ACCENT), ("<FocusOut>", DIM)):
        handle.bind(event, lambda e, c=color: paint_handle(c))
    root.bind("<Configure>", lambda e: fit_wave() if e.widget is root else None, add="+")
    fit_wave()

    # Loading screen over the conversation; tick() removes it and unlocks the message box when ready.
    splash = tk.Label(body, bg=BG, fg=DIM, font=(FONT, 12), justify="center")
    splash.place(relx=0, rely=0, relwidth=1, relheight=1)
    entry.config(state="disabled")
    ready = [False]

    def toggle_voice():
        voice["on"] = not voice["on"]
        buttons["voice"].config(text="♪ Voice on" if voice["on"] else "♪ Voice off")
        if not voice["on"]:
            stop_speech()

    def pump():
        """Move queued text into the window (runs on the UI thread)."""
        while True:
            try:
                tag, s = out.get_nowait()
            except queue.Empty:
                break
            if tag == "quit":
                close()
                return
            if tag == "done":
                entry.config(state="normal")
                entry.focus()
                continue
            log.config(state="normal")
            if tag == "you":  # a bubble that fits its text, sitting on the right
                start = log.index("end-1c")
                bubble = tk.Label(
                    log, text=s.strip(), bg=YOU_BUBBLE, fg=TEXT, font=(FONT, 11),
                    padx=14, pady=8, wraplength=520, justify="left",
                )
                log.window_create("end", window=bubble)
                log.insert("end", "\n")
                log.tag_add("you", start, "end-1c")
                add_copy_link(s.strip(), "you_copy")
            elif tag == "copy":  # sent by work() once a reply is complete
                add_copy_link(s, "bot_copy")
            elif tag == "image":
                picture, caption = s
                photos.append(ImageTk.PhotoImage(picture))  # Tk drops images nobody keeps a reference to
                log.insert("end", "\n", "bot")
                log.image_create("end", image=photos[-1], padx=4, pady=4)
                log.insert("end", f"\n{caption}\n", "caption")
            else:
                log.insert("end", s, tag)
            log.see("end")
            log.config(state="disabled")
        root.after(50, pump)

    phase = [0.0]

    def tick():
        phase[0] += 0.05
        if not ready[0] and not any(loading.values()):
            ready[0] = True
            splash.place_forget()
            out.put(("done", ""))  # unlocks the message box, same as after a reply
        if not ready[0]:
            state = "loading"
            text = "Waking up AMOG…\n\n" + "\n".join(
                f"{part.capitalize()}: {'loading…' if busy else 'ready ✓'}" for part, busy in loading.items()
            )
            if splash.cget("text") != text:
                splash.config(text=text)
        elif speaking:
            state = "speaking"
        elif entry["state"] == "disabled":
            state = "thinking"
        else:
            state = "idle"
        label = {
            "idle": f"Online", "thinking": "Thinking…", "speaking": "Speaking…", "loading": "Starting up…"
        }[state]
        if status.cget("text") != label:
            status.config(text=label, fg=DIM if state == "idle" else ACCENT)
        pause_label = "▶ Resume" if player["paused"] else "⏸ Pause"
        if buttons["pause"].cget("text") != pause_label:
            buttons["pause"].config(text=pause_label)
        if getattr(pill, "send_color", None) != (ACCENT if entry["state"] == "normal" else EDGE):
            draw_pill()  # repaint the send button in its new color
        if orb.winfo_manager():  # no drawing while the wave is closed
            draw_entity(orb, phase[0], state)
        root.after(33, tick)

    def work(text):
        """Run one bot command off the UI thread so the window never freezes."""
        before = bot.history[-1] if bot.history else None
        try:
            alive = bot.handle(text)
        except Exception as e:  # keep the window usable if a command crashes
            print(f"\nError: {e}")
            alive = True
        reply = new_reply(bot.history, before)
        if reply:
            out.put(("copy", reply))
        if reply and voice["on"]:
            speak(reply)
        out.put(("done" if alive else "quit", ""))

    def send(event=None):
        text = entry.get().strip()
        if not text or entry["state"] == "disabled":
            return
        stop_speech()
        entry.delete(0, "end")
        entry.config(state="disabled")
        out.put(("you", text + "\n"))
        threading.Thread(target=work, args=(text,), daemon=True).start()

    def run_command(command):
        if entry["state"] != "disabled":
            entry.delete(0, "end")
            entry.insert(0, command)
            send()

    def open_document():
        if entry["state"] == "disabled":
            return
        path = filedialog.askopenfilename(
            title="Open a document",
            filetypes=[("Documents", "*.pdf *.docx *.txt *.md *.csv *.json *.log *.png *.jpg *.jpeg *.webp"), ("All files", "*.*")],
        )
        if path:
            run_command(f"/doc {path}")

    def close():
        stop_speech()
        root.destroy()

    entry.bind("<Return>", send)
    root.protocol("WM_DELETE_WINDOW", close)

    print(f"Local bot ready. Type /help for commands.")
    entry.focus()
    pump()
    tick()
    root.mainloop()


if __name__ == "__main__":
    main()