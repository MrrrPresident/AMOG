"""Settings shared by the whole of AMOG: the model, its load options and fixed limits."""

import os
import re
from pathlib import Path

# 127.0.0.1, not localhost: on Windows "localhost" tries IPv6 first and wastes ~2 s on every request.
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
# Default fits a 12GB GPU (RX 7700 XT). Models for other sizes are in the README.
MODEL = os.environ.get("OLLAMA_MODEL", "gemma4:12b")
# Ollama's default context window is small; news articles plus history need more room.
NUM_CTX = int(os.environ.get("OLLAMA_NUM_CTX", "16384"))
# Searches files by meaning. It runs on the CPU, so it never competes with the chat model for GPU memory.
EMBED_MODEL = os.environ.get("OLLAMA_EMBED_MODEL", "nomic-embed-text")
EMBED_URL = OLLAMA_URL.rsplit("/", 1)[0] + "/embed"
# How close a meaning match must be, from 0 to 1. Measured on test questions, where real matches scored 0.53 to 0.82
# and unrelated ones up to 0.61: strict when files are added unasked, looser when the model chooses to search.
MEANING_MATCH_UNASKED = 0.62
MEANING_MATCH_SEARCH = 0.50
# Load options shared by every request: Ollama reloads the model whenever these change between calls.
# use_mmap off: otherwise Ollama keeps a second copy of the model file in RAM (~6 GB) even when it all sits on the GPU.
LOAD_OPTIONS = {"num_ctx": NUM_CTX, "use_mmap": False}
# Layers kept on the GPU (gemma4:12b has 48); the rest run from RAM on the CPU. Unset = Ollama decides.
if os.environ.get("OLLAMA_NUM_GPU"):
    LOAD_OPTIONS["num_gpu"] = int(os.environ["OLLAMA_NUM_GPU"])
BASE = Path(__file__).resolve().parent.parent
TICKER = re.compile(r"[A-Z0-9^][A-Z0-9.=^-]{0,14}")
USER_AGENT = "Mozilla/5.0 (LocalNewsBot/1.0)"
MAX_IMAGE_BYTES = 8_000_000  # skip huge pictures; they are slow to download and to shrink
# Roughly half of NUM_CTX, leaving room for the conversation; Ollama silently drops whatever doesn't fit.
MAX_DOCUMENT_CHARS = 30_000
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
MAX_TOOL_ROUNDS = 6  # research can take several searches; the last round must answer
SCORE_AFTER_DAYS = 30  # how long a logged /impact prediction gets before /scorecard judges it
MAX_HISTORY = 16  # messages kept in the conversation
