"""One-time guest links. Kept only in memory, so restarting the server ends every guest chat and cancels every link."""

import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass

DURATIONS = (15, 60, 240, 1440)  # minutes a link can last
MAX_ACTIVE = 5  # each guest chat holds memory and competes for the GPU


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class Visit:
    id: str
    invite: str  # hash of the link's token: the link itself is never stored
    until: float
    session: str | None = None  # hash of the guest's cookie, once the link has been used
    chat: object = None


class GuestBook:
    def __init__(self, make_chat):
        self.make_chat = make_chat
        self.lock = threading.Lock()
        self.visits = {}

    def _sweep(self):
        now = time.time()
        self.visits = {key: visit for key, visit in self.visits.items() if visit.until > now}

    def create(self, minutes):
        """A new link: (id, token, until). None if too many are active. The token is shown once, here."""
        token = secrets.token_urlsafe(32)
        with self.lock:
            self._sweep()
            if len(self.visits) >= MAX_ACTIVE:
                return None
            visit = Visit(secrets.token_hex(8), digest(token), time.time() + minutes * 60)
            self.visits[visit.id] = visit
        return visit.id, token, visit.until

    def join(self, token):
        """Use a link: (session token, seconds left), or None if it has ended or was already used. It works exactly
        once."""
        wanted = digest(token)
        with self.lock:
            self._sweep()
            for visit in self.visits.values():
                if hmac.compare_digest(visit.invite, wanted) and visit.session is None:
                    session = secrets.token_urlsafe(32)
                    visit.session = digest(session)
                    visit.chat = self.make_chat()
                    return session, visit.until - time.time()
        return None

    def visit(self, session):
        """The guest's visit for a cookie, or None."""
        if not session:
            return None
        wanted = digest(session)
        with self.lock:
            self._sweep()
            for visit in self.visits.values():
                if visit.session and hmac.compare_digest(visit.session, wanted):
                    return visit
        return None

    def cancel(self, visit_id):
        """End a link or a guest chat straight away. What was said in it is dropped with it."""
        with self.lock:
            return self.visits.pop(visit_id, None) is not None

    def listing(self):
        """For the owner: when each link ends and whether it has been used. Never what a guest said."""
        with self.lock:
            self._sweep()
            return [{"id": v.id, "until": v.until, "used": v.session is not None} for v in self.visits.values()]
