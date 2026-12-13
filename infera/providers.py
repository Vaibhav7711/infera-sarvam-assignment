"""Explicit provider selection. There is no automatic fallback between providers."""

from __future__ import annotations

import os

from .conversation import AgentSession
from .groq_provider import GroqProvider
from .sarvam_provider import SarvamProvider
from .scripted_provider import ScriptedProvider


LIVE_PROVIDERS = {"sarvam": SarvamProvider, "groq": GroqProvider}
PROVIDER_MODES = (*LIVE_PROVIDERS, "scripted")


def validate_mode(mode: str) -> str:
    if mode not in PROVIDER_MODES:
        raise ValueError("INFERA_PROVIDER must be sarvam, groq or scripted")
    return mode


def provider_configured(mode: str) -> bool:
    if mode == "scripted":
        return True
    return bool(os.getenv(LIVE_PROVIDERS[mode].key_env))


def provider_description(mode: str) -> dict:
    if mode == "scripted":
        return {"mode": mode, "label": "Scripted demo", "model": None,
                "configured": True, "natural_language": False}
    provider = LIVE_PROVIDERS[mode]
    return {"mode": mode, "label": provider.label, "model": provider.default_model,
            "configured": provider_configured(mode), "natural_language": True}


def make_provider(mode: str, scenario: str, session: AgentSession | None = None):
    validate_mode(mode)
    if mode == "scripted":
        return ScriptedProvider.scenario(scenario, session)
    return LIVE_PROVIDERS[mode]()
