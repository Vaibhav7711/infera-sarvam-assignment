"""Sarvam Token Factory: the default production provider."""

from __future__ import annotations

from .openai_compatible import OpenAICompatibleProvider
from .provider import ModelReply, ModelToolCall  # noqa: F401  (stable import path for callers)


MODEL = "deepseekv4.1-flash-1017"
BASE_URL = "https://api.sarvam.ai/v2"


class SarvamProvider(OpenAICompatibleProvider):
    mode = "sarvam"
    label = "Sarvam Token Factory"
    key_env = "SARVAM_API_KEY"
    default_model = MODEL
    default_base_url = BASE_URL
