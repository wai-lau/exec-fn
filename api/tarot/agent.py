import asyncio
import json
from typing import AsyncGenerator

from tarot.state_echo import StateEchoFilter
from tarot.tools import TOOL_FNS, TOOLS


async def _round_text(stream) -> AsyncGenerator[str, None]:
    """One round's text, minus any parroted `[State: ...]` note."""
    echo = StateEchoFilter()
    async for raw in stream.text_stream:
        text = echo.feed(raw)
        if text:
            yield text
    tail = echo.flush()
    if tail:
        yield tail


def _text_evt(text: str) -> str:
    return f"data: {json.dumps({'type': 'text', 'delta': text})}\n\n"


# A round that fails BEFORE it streams any text is retried: Opus answers
# "overloaded" mid-stream often enough that a reading used to stop on it, and
# the SDK's own retries cover only the opening request, not an error event that
# arrives inside the stream. A round that already streamed text is never
# retried -- the page has shown it, and a second copy would follow it.
_ROUND_ATTEMPTS = 3
_RETRY_BACKOFF_S = (1.5, 4.0)


def _error_evt(detail: str) -> str:
    """A failed turn, as its own event. It used to go out as a TEXT delta
    (`[error: ...]`), so the page typed it, the reader SAID it, it was saved into
    the conversation as the reader's words, and a card turned during it counted
    as read. The page now drops the whole turn and offers a retry."""
    return f"data: {json.dumps({'type': 'error', 'detail': detail[:300]})}\n\n"


def _short_error(e: Exception) -> str:
    """What the querent reads in the status bar: the API's own message when it
    has one (`Overloaded`), else the exception class -- never a traceback."""
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        msg = (body.get("error") or {}).get("message")
        if msg:
            return str(msg)
    return str(e) or type(e).__name__


async def stream_chat(messages: list, system: str) -> AsyncGenerator[str, None]:
    import anthropic

    client = anthropic.AsyncAnthropic()
    messages = list(messages)

    had_text = False
    for _ in range(8):
        final = None
        for attempt in range(_ROUND_ATTEMPTS):
            round_started = False
            try:
                async with client.messages.stream(
                    model="claude-opus-4-8",
                    max_tokens=4096,
                    # Static prefix (system + tools) cached: a reading is many turns
                    # reusing the same build_system(spread_type) + TOOLS. ~8.8-13.5K
                    # prefix tokens read at ~0.1x after the first turn. The per-turn
                    # spread context rides in messages, never in system, so the cache
                    # prefix stays byte-stable across the reading.
                    system=[{"type": "text", "text": system,
                             "cache_control": {"type": "ephemeral"}}],
                    tools=TOOLS,
                    messages=messages,
                ) as stream:
                    async for text in _round_text(stream):
                        if not round_started and had_text:
                            yield _text_evt("\n\n")
                        round_started = True
                        had_text = True
                        yield _text_evt(text)
                    final = await stream.get_final_message()
                break
            except Exception as e:
                if round_started or attempt == _ROUND_ATTEMPTS - 1:
                    yield _error_evt(_short_error(e))
                    return
                await asyncio.sleep(_RETRY_BACKOFF_S[attempt])

        assistant_content = [
            {"type": "text", "text": b.text} if b.type == "text"
            else {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
            for b in final.content if b.type in ("text", "tool_use")
        ]
        messages.append({"role": "assistant", "content": assistant_content})

        tool_results = []
        for block in final.content:
            if block.type != "tool_use":
                continue
            fn = TOOL_FNS.get(block.name)
            result = await asyncio.to_thread(fn, block.input) if fn else {"error": "unknown tool"}
            count = result.get("count", 0)
            evt = json.dumps({"type": "tool_call", "name": block.name, "count": count, "input": block.input})
            yield f"data: {evt}\n\n"
            tool_results.append({"type": "tool_result", "tool_use_id": block.id, "content": json.dumps(result)})

        if not tool_results:
            break

        messages.append({"role": "user", "content": tool_results})

    done = json.dumps({"type": "done"})
    yield f"data: {done}\n\n"
