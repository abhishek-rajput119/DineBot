"""User I/O for in-process chats: the console, and scripted replies for tests."""

from collections.abc import Iterable
from typing import Protocol


class UserIO(Protocol):
    def show(self, event: dict) -> None: ...   # a message event from the graph (see nodes.py)
    def read(self) -> str: ...                 # the user's next reply


class ConsoleIO:
    def show(self, event: dict) -> None:
        kind = event["type"]
        if kind == "message":
            print(f"\n🤖 {event['text']}")
        elif kind == "message_start":
            print("\n🤖 ", end="", flush=True)
        elif kind == "token":
            print(event["text"], end="", flush=True)
        elif kind == "message_end":
            print()

    def read(self) -> str:
        return input("👤 You: ").strip()


class ScriptedIO:
    """Feeds pre-written user replies; records everything for assertions."""

    def __init__(self, replies: Iterable[str], echo: bool = True) -> None:
        self._replies = list(replies)
        self.echo = echo
        self.transcript: list[tuple[str, str]] = []

    def show(self, event: dict) -> None:
        if event["type"] in ("message", "message_end"):
            self.transcript.append(("agent", event["text"]))
            if self.echo:
                print(f"\n🤖 {event['text']}")

    def read(self) -> str:
        if not self._replies:
            last = self.transcript[-1][1] if self.transcript else ""
            raise RuntimeError(f"ScriptedIO ran out of replies at prompt: {last!r}")
        reply = self._replies.pop(0)
        self.transcript.append(("user", reply))
        if self.echo:
            print(f"👤 You: {reply}")
        return reply
