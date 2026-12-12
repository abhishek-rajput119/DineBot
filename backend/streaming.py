"""Turns a chat turn's events into a Server-Sent Events (SSE) stream."""

import json
import logging
from collections.abc import Iterable, Iterator

from .sessions import Session, StateCodec, public_view

log = logging.getLogger(__name__)

ERROR_TEXT = "Sorry, something went wrong on our side. Please send your message again."


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def stream_turn(events: Iterable[dict], codec: StateCodec, turns: int,
                max_orders: int) -> Iterator[str]:
    """Yields SSE frames: message / message_start / token / message_end as the bot speaks,
    then `state` (new signed token + view), then `done`. On a failure it sends `error`
    instead of `state`, so the browser keeps its previous token and can retry."""
    try:
        for event in events:
            if event["type"] == "state":
                state = event["state"]
                token = codec.dump(Session(state=state, turns=turns))
                yield sse("state", {"token": token, "view": public_view(state, max_orders)})
            else:
                yield sse(event["type"], event)
    except Exception:  # LLM/network failure mid-turn
        log.exception("chat turn failed")
        yield sse("error", {"message": ERROR_TEXT})
    yield sse("done", {})
