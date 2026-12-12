"""Central configuration: API keys, model name and retry/probability settings."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    groq_api_key: str
    groq_model: str = "openai/gpt-oss-120b"
    order_retries: int = 3
    cook_retries: int = 2
    serve_retries: int = 2
    reorder_attempts: int = 3  # unclear replies allowed at "order anything else?" before the chat ends
    max_orders_per_chat: int = 3  # finished orders (completed or not) before the chat ends
    cook_fail_probability: float = 0.4
    serve_fail_probability: float = 0.4

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise ValueError("GROQ_API_KEY environment variable is not set.")
        return cls(groq_api_key=api_key)
