"""Provider selection.

`sarvam` (default) always tries Sarvam Token Factory first. When GROQ_API_KEY is present and
INFERA_FALLBACK is not `none`, Groq is the automatic backup for provider-side failures within a
turn. `groq` uses Groq only. `scripted` is the explicit offline demo and is never entered
automatically.
"""

from __future__ import annotations

import os

from .conversation import AgentSession
from .failover import FailoverProvider
from .groq_provider import GroqProvider
from .sarvam_provider import SarvamProvider
from .scripted_provider import ScriptedProvider


LIVE_PROVIDERS = {"sarvam": SarvamProvider, "groq": GroqProvider}
PROVIDER_MODES = (*LIVE_PROVIDERS, "scripted")


def validate_mode(mode: str) -> str:
    if mode not in PROVIDER_MODES:
        raise ValueError("INFERA_PROVIDER must be sarvam, groq or scripted")
    return mode


def _has_key(provider) -> bool:
    return bool(os.getenv(provider.key_env))


def fallback_enabled(mode: str) -> bool:
    return (mode == "sarvam" and os.getenv("INFERA_FALLBACK", "groq").lower() != "none"
            and _has_key(GroqProvider))


def provider_configured(mode: str) -> bool:
    if mode == "scripted":
        return True
    return _has_key(LIVE_PROVIDERS[mode]) or fallback_enabled(mode)


def provider_description(mode: str) -> dict:
    if mode == "scripted":
        return {"mode": mode, "label": "Scripted demo", "model": None, "configured": True,
                "natural_language": False, "primary_configured": True, "fallback": None}
    provider = LIVE_PROVIDERS[mode]
    fallback = ({"mode": "groq", "label": GroqProvider.label, "model": GroqProvider.default_model}
                if fallback_enabled(mode) else None)
    return {"mode": mode, "label": provider.label, "model": provider.default_model,
            "configured": provider_configured(mode), "natural_language": True,
            "primary_configured": _has_key(provider), "fallback": fallback}


def make_provider(mode: str, scenario: str, session: AgentSession | None = None):
    validate_mode(mode)
    if mode == "scripted":
        return ScriptedProvider.scenario(scenario, session)
    if not fallback_enabled(mode):
        return LIVE_PROVIDERS[mode]()  # raises ValueError when its key is missing
    primary = SarvamProvider() if _has_key(SarvamProvider) else None
    return FailoverProvider(primary, GroqProvider())
