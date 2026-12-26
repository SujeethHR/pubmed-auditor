"""LLM settings, read from environment variables. Nothing about a provider lives in code."""

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Provider:
    base_url: str
    model: str
    max_output_tokens: int  # Includes any hidden reasoning tokens.
    api_key: str = field(repr=False)


def provider_names() -> list[str]:
    return [name.strip() for name in _require("LLM_PROVIDERS").split(",") if name.strip()]


def load_provider(name: str) -> Provider:
    return Provider(
        base_url=_require(f"{name}_BASE_URL"),
        model=_require(f"{name}_MODEL"),
        max_output_tokens=int(_require(f"{name}_MAX_OUTPUT_TOKENS")),
        api_key=_require(f"{name}_API_KEY"),
    )


def _require(variable: str) -> str:
    value = os.environ.get(variable, "").strip()
    if not value:
        raise ValueError(f"{variable} is not set. Add it to your .env file.")
    return value
