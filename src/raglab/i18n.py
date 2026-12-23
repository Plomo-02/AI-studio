"""Request-scoped UI locale helpers for backend messages, catalogs, and defaults."""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Literal

Locale = Literal["en", "it"]

_current_locale: ContextVar[Locale] = ContextVar("raglab_locale", default="en")


def normalize_locale(raw: str | None, default: Locale = "en") -> Locale:
    """Normalize a locale string (e.g. 'it', 'it-IT', 'en-US') to 'en' or 'it'."""
    if not raw or not isinstance(raw, str):
        return default
    cleaned = raw.strip().lower().replace("_", "-")
    if cleaned == "it" or cleaned.startswith("it-"):
        return "it"
    if cleaned == "en" or cleaned.startswith("en-"):
        return "en"
    return default


def get_locale() -> Locale:
    """Return the active request/context UI locale (defaults to 'en')."""
    return _current_locale.get()


def set_locale(locale: str | None) -> Token[Locale]:
    """Set the active context UI locale and return the reset token."""
    return _current_locale.set(normalize_locale(locale))


def reset_locale(token: Token[Locale]) -> None:
    """Restore the previous context UI locale."""
    _current_locale.reset(token)


def tr(it_text: str, en_text: str, locale: str | None = None) -> str:
    """Select Italian or English text according to explicit or current context locale."""
    resolved = normalize_locale(locale) if locale is not None else get_locale()
    return it_text if resolved == "it" else en_text
