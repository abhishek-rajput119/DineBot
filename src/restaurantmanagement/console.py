"""User I/O abstraction so the graph can run interactively or from a script (tests)."""

from collections.abc import Iterable
from typing import Protocol


class UserIO(Protocol):
    def ask(self, prompt: str) -> str: ...
    def say(self, text: str) -> None: ...


class ConsoleIO:
    def ask(self, prompt: str) -> str:
        return input(f"\n🤖 {prompt}\n👤 You: ").strip()

    def say(self, text: str) -> None:
        print(f"\n🤖 {text}")


class ScriptedIO:
    """Feeds pre-written user replies; records everything for assertions."""

    def __init__(self, replies: Iterable[str], echo: bool = True) -> None:
        self._replies = list(replies)
        self.echo = echo
        self.transcript: list[tuple[str, str]] = []

    def ask(self, prompt: str) -> str:
        if not self._replies:
            raise RuntimeError(f"ScriptedIO ran out of replies at prompt: {prompt!r}")
        reply = self._replies.pop(0)
        self.transcript += [("agent", prompt), ("user", reply)]
        if self.echo:
            print(f"\n🤖 {prompt}\n👤 You: {reply}")
        return reply

    def say(self, text: str) -> None:
        self.transcript.append(("agent", text))
        if self.echo:
            print(f"\n🤖 {text}")
