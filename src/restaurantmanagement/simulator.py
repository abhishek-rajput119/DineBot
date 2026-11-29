"""Success/failure simulation for the cook and serve steps."""

import random
from collections.abc import Iterable


class OutcomeSimulator:
    """Returns True (success) with probability 1 - fail_probability."""

    def __init__(self, fail_probability: float, seed: int | None = None) -> None:
        self.fail_probability = fail_probability
        self._rng = random.Random(seed)

    def succeeds(self) -> bool:
        return self._rng.random() >= self.fail_probability


class ScriptedSimulator:
    """Deterministic outcomes for tests, e.g. ScriptedSimulator([False, True])."""

    def __init__(self, outcomes: Iterable[bool]) -> None:
        self._outcomes = list(outcomes)

    def succeeds(self) -> bool:
        if not self._outcomes:
            raise RuntimeError("ScriptedSimulator ran out of outcomes")
        return self._outcomes.pop(0)
