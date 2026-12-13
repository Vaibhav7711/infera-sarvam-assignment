"""Groq: an explicitly selected, temporary live development provider."""

from __future__ import annotations

from .openai_compatible import OpenAICompatibleProvider


MODEL = "openai/gpt-oss-120b"
BASE_URL = "https://api.groq.com/openai/v1"


class GroqProvider(OpenAICompatibleProvider):
    mode = "groq"
    label = "Groq (development)"
    key_env = "GROQ_API_KEY"
    default_model = MODEL
    default_base_url = BASE_URL
    # gpt-oss reasoning tokens count toward the completion budget.
    max_tokens = 4096
    # Private reasoning is not requested, stored, or shown.
    extra_body = {"include_reasoning": False}
    # Development keys have low per-minute token quotas; wait out a 429 when the provider's
    # retry-after still fits inside the existing per-call deadline.
    max_rate_limit_wait = 20.0
