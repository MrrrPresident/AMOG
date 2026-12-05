"""Spoken replies: cleaning text for speech, the Piper voices, and playback."""

import io
import os
import re
import tempfile
import threading
import time
import wave
from pathlib import Path

from amog import config

VOICES = {  # language -> (Piper voice, speaker name or None); change the English one with PIPER_VOICE
    "en": (os.environ.get("PIPER_VOICE", "en_US-ryan-medium"), None),
    "tr": ("tr_TR-dfki-medium", None),
    "fr": ("fr_FR-upmc-medium", "pierre"),
}
VOICE_DIR = config.BASE / "voices"
SPEECH_PACE = 1.15  # Piper length_scale: 1 is the voice's normal speed, higher is slower and calmer
VOICE_VOLUME = 0.55  # Piper makes every sentence as loud as possible; this scales it down (1 = full)
# Silence after each sentence: a natural breath, and a cushion so the next sentence never clips the last word.
SENTENCE_GAP = 0.45
# Common words used to guess the language of a reply (standard library only, no extra install).
STOPWORDS = {
    "en": set(
        [
            "the",
            "and",
            "is",
            "are",
            "you",
            "to",
            "of",
            "in",
            "that",
            "it",
            "for",
            "with",
            "this",
            "what",
            "how",
            "i",
            "my",
            "your",
            "have",
            "can",
            "not",
            "was",
            "be",
            "at",
        ]
    ),
    "fr": set(
        [
            "le",
            "la",
            "les",
            "des",
            "une",
            "un",
            "est",
            "et",
            "vous",
            "je",
            "tu",
            "il",
            "elle",
            "nous",
            "que",
            "qui",
            "pas",
            "pour",
            "dans",
            "avec",
            "sur",
            "ce",
            "cette",
            "mais",
            "ou",
            "du",
            "au",
            "aux",
            "comment",
            "bonjour",
            "merci",
            "très",
        ]
    ),
    "tr": set(
        [
            "bir",
            "ve",
            "bu",
            "için",
            "ile",
            "çok",
            "ben",
            "sen",
            "sana",
            "ne",
            "nasıl",
            "evet",
            "hayır",
            "merhaba",
            "mi",
            "mı",
            "mu",
            "mü",
            "değil",
            "var",
            "yok",
            "daha",
            "gibi",
            "ama",
            "da",
            "ki",
            "şu",
            "olarak",
            "kadar",
            "her",
            "bana",
            "benim",
            "senin",
            "lütfen",
            "teşekkürler",
            "selam",
        ]
    ),
}
loaded_voices = {}  # voice name -> Piper voice, or False if it failed (don't retry)
voice_lock = threading.Lock()
# Playback of the current reply: clips are (pcm, rate) per sentence, index/offset say where we are.
player = {"clips": [], "index": 0, "offset": 0.0, "paused": False, "done": False, "seq": 0, "started": None}
player_lock = threading.Lock()
SOUND_FILES = [Path(tempfile.gettempdir()) / f"amog_voice_{i}.wav" for i in (0, 1)]
MAX_SENTENCE = 200  # Piper starts babbling ("lblblbl") on sentences much longer than this
# Code the model writes without ``` fences: calls, assignments, braces, `;` at the end, 4-space indentation.
LOOKS_LIKE_CODE = re.compile(r"\w\(|\s=\s|[=!<>]=|=>|->|[{}]|;\s*$|^(\t| {4,})(?![-*+•]\s|\d+[.)]\s)")


class Playback:
    """What the voice is doing now, shared between the buttons and the threads that speak."""

    generation = 0  # goes up to tell synthesize() and play_loop() to stop
    speaking = False
    last_spoken = ""


playback = Playback()


def speech_text(text):
    """Turn a reply into short plain sentences Piper can read: no links, code, markdown or symbols."""
    text = re.sub(r"```.*?(```|$)", " ", text, flags=re.S)  # code blocks can't be read aloud
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"`([^`\n]*)`", lambda m: " " if LOOKS_LIKE_CODE.search(m[1]) else m[1], text)  # inline code
    lines = []
    for raw in text.splitlines():  # each line is its own sentence, so lists and tables don't run on
        if re.fullmatch(r"[\s|:-]*", raw) or LOOKS_LIKE_CODE.search(raw):  # blank, table divider or code
            continue
        line = re.sub(r"^\s*(?:[-*+•]|\d+[.)])\s+", "", raw).replace("|", ",")  # list markers, table cells
        line = re.sub(r"[^\w\s.,!?;:'’\"()%&$€£+/…-]|_", " ", line)  # emoji, arrows, math, markdown
        line = re.sub(r"\s+([,.!?;:])", r"\1", re.sub(r"\s+", " ", line)).strip(" ,")
        if line:
            line = line[:1].upper() + line[1:]  # capitalized, or Piper joins it to the line before
            lines.append(line if line[-1] in ".!?…:;" else line + ".")
    sentences = []
    for part in re.split(r"(?<=[.!?…])\s+", " ".join(lines)[:4000]):  # shortcut: speaks only the first 4000 characters
        s = part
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
    for original in re.split(r"(?<=[.!?…:])\s+", text):
        lang = pick_language(original, default=lang)
        # The English voice misreads the name; this spelling follows memory.json.
        sentence = re.sub(r"(?i)\bamog\b", "Ah-m-ohg", original) if lang == "en" else original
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
            print(
                f"(This voice has no speaker '{speaker}'; using the default. Available: "
                f"{', '.join(speakers) or 'none'})"
            )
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
    with player_lock:
        playback.generation += 1  # tells synthesize() and play_loop() to stop
        player.update(clips=[], index=0, offset=0.0, paused=False, done=False, started=None)
        player["seq"] += 1
    playback.speaking = False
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
                    if gen != playback.generation:
                        return
                    rate = voice.config.sample_rate
                    gap = bytes(2 * int(rate * SENTENCE_GAP))  # 16-bit silence
                    player["clips"].append((chunk.audio_int16_bytes + gap, rate))
    except Exception as e:
        print(f"(Voice error: {e})")
    finally:
        with player_lock:
            if gen == playback.generation:
                player["done"] = True


def play_loop(gen):
    """Play clips in order, following the buttons' changes to player (runs on its own thread)."""
    try:
        import winsound  # shortcut: playback is Windows-only, switch to another audio library for Mac/Linux
    except ImportError:
        print("(Spoken replies only work on Windows.)")
        return
    n = 0
    try:
        while gen == playback.generation:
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
            playback.speaking = ready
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
            while time.time() < end and player["seq"] == seq and gen == playback.generation:
                time.sleep(0.03)
            with player_lock:
                if player["seq"] == seq and gen == playback.generation:  # the sentence ended on its own
                    player.update(index=player["index"] + 1, offset=0.0, started=None)
    except Exception as e:
        print(f"(Voice error: {e})")
    finally:
        if gen == playback.generation:
            playback.speaking = False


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
    stop_speech()
    playback.last_spoken = text
    text = speech_text(text)
    if text:
        threading.Thread(target=synthesize, args=(language_runs(text), playback.generation), daemon=True).start()
        threading.Thread(target=play_loop, args=(playback.generation,), daemon=True).start()
