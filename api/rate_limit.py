"""What a guest may spend on the chats that call a paid model (tarot, mtg): requests per IP
(RateLimit) and how much history one request may carry (cap_messages).

The limit is in-process: a restart forgets it, which is fine for a one-minute window. Noodle
keeps its own limiters, because an app submodule does not import this one.
"""
from collections import defaultdict, deque
from time import monotonic

from fastapi import HTTPException, Request

from auth import rate_exempt

SWEEP_EVERY = 500
MAX_HISTORY_MESSAGES = 60
MAX_MESSAGE_CHARS = 4000


def _cap_content(content):
    """One message's content within MAX_MESSAGE_CHARS, or None when nothing usable is left."""
    if isinstance(content, str):
        return content[:MAX_MESSAGE_CHARS]
    if not isinstance(content, list):
        return None
    left, blocks = MAX_MESSAGE_CHARS, []
    for b in content:
        text = b.get("text") if isinstance(b, dict) and b.get("type") == "text" else None
        if isinstance(text, str) and text[:left]:
            blocks.append({"type": "text", "text": text[:left]})
            left -= len(blocks[-1]["text"])
    return blocks or None


def cap_messages(messages: list) -> list:
    """Bound the caller-supplied history before it reaches the paid model: the newest
    MAX_HISTORY_MESSAGES, each clamped to MAX_MESSAGE_CHARS in total, whether its content is a
    string or a list of blocks. Both pages send strings; of a list, only text blocks are kept
    (an image, document or tool block is not something either chat takes from a caller)."""
    out = []
    for m in messages[-MAX_HISTORY_MESSAGES:]:
        content = _cap_content(m.get("content"))
        if content is not None:
            out.append({"role": m.get("role"), "content": content})
    # The API refuses a history that opens with an assistant turn, and the newest 60 of an
    # alternating chat that ends on the user's 61st message start with one.
    first_user = next((i for i, m in enumerate(out) if m["role"] == "user"), len(out))
    return out[first_user:]


def client_ip(request: Request) -> str:
    # This app sits behind a single trusted nginx front (bootstrap.sh sets
    # `proxy_set_header X-Real-IP $remote_addr` and appends the real client IP
    # as the LAST hop of X-Forwarded-For via $proxy_add_x_forwarded_for) — any
    # earlier X-Forwarded-For hops are caller-suppliable, so only the last one
    # (or X-Real-IP, which nginx overwrites wholesale) is trustworthy.
    xff = request.headers.get("x-forwarded-for", "")
    return (
        request.headers.get("x-real-ip")
        or (xff.rsplit(",", 1)[-1].strip() if xff else "")
        or (request.client.host if request.client else "unknown")
    )


class RateLimit:
    """At most `max_reqs` requests per IP in any `window_s` seconds; a 429 past that."""

    def __init__(self, max_reqs: int = 20, window_s: float = 60.0):
        self.max_reqs, self.window_s = max_reqs, window_s
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._calls = 0

    def check(self, request: Request) -> None:
        if not rate_exempt(request):
            self.take(client_ip(request))

    def take(self, ip: str) -> None:
        now = monotonic()
        cutoff = now - self.window_s
        bucket = self._buckets[ip]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_reqs:
            raise HTTPException(
                429, f"rate limit: max {self.max_reqs} requests per {int(self.window_s)}s")
        bucket.append(now)

        # Drop callers not seen for a whole window. The test is the age of the NEWEST entry:
        # a bucket only empties when its own IP comes back, and is refilled in the same call,
        # so looking for empty ones never removed anything.
        self._calls += 1
        if self._calls >= SWEEP_EVERY:
            self._calls = 0
            for k in [k for k, v in self._buckets.items() if v[-1] < cutoff]:
                del self._buckets[k]
