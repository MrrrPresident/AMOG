"""Talking to Ollama, apart from the streamed chat itself."""

import json

import requests

from amog import config

KEEP_ALIVE = "30m"  # keep the model in VRAM between messages so replies start fast


def strip_leaked_thought(raw, final=False):
    """Gemma sometimes sends its reasoning as "thought...<channel|>" in the reply itself: drop it.

    Returns the text to show, or None while the start of the reply could still turn out to be that.
    """
    text = raw.lstrip().removeprefix("<|channel>")
    if text.startswith("thought\n"):
        before, mark, answer = text.partition("<channel|>")
        if mark:
            return answer.lstrip()
        return text[len("thought\n") :] if final else None
    if not final and ("thought\n".startswith(text) or "<|channel>".startswith(raw.lstrip())):
        return None
    return raw


def complete(messages, schema=None, temperature=None, timeout=300):
    """The model's whole reply in one piece. Raises requests or JSON errors, so each caller decides what a failure
    means."""
    options = dict(config.LOAD_OPTIONS)
    if temperature is not None:
        options["temperature"] = temperature
    payload = {
        "model": config.MODEL,
        "messages": messages,
        "stream": False,
        "think": False,
        "options": options,
        "keep_alive": KEEP_ALIVE,
    }
    if schema:
        payload["format"] = schema
    r = requests.post(config.OLLAMA_URL, timeout=timeout, json=payload)
    r.raise_for_status()
    return r.json()["message"]["content"]


def ask_model_json(prompt, schema, timeout=60):
    """One structured answer from the model, or None if that failed."""
    try:
        return json.loads(complete([{"role": "user", "content": prompt}], schema, temperature=0, timeout=timeout))
    except (requests.RequestException, KeyError, ValueError, TypeError):
        return None


def warm_up():
    """Load the model into the GPU now so the first reply doesn't wait for it."""
    try:
        requests.post(
            config.OLLAMA_URL,
            json={"model": config.MODEL, "messages": [], "options": config.LOAD_OPTIONS, "keep_alive": "30m"},
            timeout=120,
        )
    except requests.RequestException:
        pass  # ask() reports Ollama problems when the user sends a message
