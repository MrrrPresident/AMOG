"""The password and logged-in sessions."""

import hashlib
import hmac
import json
import os
import secrets
import threading
import time

from amog import config

AUTH_FILE = config.BASE / "web_auth.json"
PASSWORD_ROUNDS = 600_000
MIN_PASSWORD = 10
SESSION_SECONDS = 30 * 24 * 3600
MAX_FAILURES = 5  # wrong passwords in a row before logins pause
LOCK_SECONDS = 300


def hash_password(password, salt=None, rounds=PASSWORD_ROUNDS):
    salt = salt or secrets.token_bytes(16)
    return {
        "salt": salt.hex(),
        "rounds": rounds,
        "hash": hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds).hex(),
    }


def save_password(password):
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"use at least {MIN_PASSWORD} characters")
    temporary = AUTH_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(hash_password(password)), encoding="utf-8")
    os.replace(temporary, AUTH_FILE)


def password_matches(password):
    try:
        saved = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
        attempt = hash_password(password, bytes.fromhex(saved["salt"]), saved["rounds"])["hash"]
    except (OSError, ValueError, KeyError, TypeError):
        return False  # no usable password file means nobody gets in
    return hmac.compare_digest(attempt, saved["hash"])


class Guard:
    """Logged-in sessions, and a pause after repeated wrong passwords."""

    def __init__(self):
        self.lock = threading.Lock()
        self.sessions = {}  # token: when it expires; forgotten on restart, which only means logging in again
        self.failures = 0
        self.locked_until = 0.0

    def login(self, password):
        """A new session token; None if the password is wrong, or "locked" while logins are paused."""
        with self.lock:
            if time.time() < self.locked_until:
                return "locked"
        matched = isinstance(password, str) and password_matches(password)
        with self.lock:
            if not matched:
                self.failures += 1
                if self.failures >= MAX_FAILURES:
                    self.locked_until, self.failures = time.time() + LOCK_SECONDS, 0
                return None
            self.failures = 0
            token = secrets.token_urlsafe(32)
            self.sessions[token] = time.time() + SESSION_SECONDS
            return token

    def valid(self, token):
        with self.lock:
            return bool(token) and self.sessions.get(token, 0) > time.time()

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)
