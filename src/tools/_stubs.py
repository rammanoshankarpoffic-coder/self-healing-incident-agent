"""Sanitizer hookup.

Person C owns safety.sanitize(text) -> SanitizedText(text, masked_count, injection_flags).
Until it exists we use a STUB that returns the text unchanged. As soon as
`src.safety` exposes a callable `sanitize`, it is picked up automatically.
If the real sanitizer raises, we FAIL CLOSED (content withheld), never return raw text.
"""
from __future__ import annotations

import importlib
import inspect
from typing import Callable

SanitizeFn = Callable[[str], "tuple[str, list[str]]"]
_override: SanitizeFn | None = None
_resolved: tuple[str, SanitizeFn] | None = None


def stub_sanitize(text: str) -> tuple[str, list[str]]:
    return text, []


def set_sanitizer_override(fn: SanitizeFn | None) -> None:
    """Tests / explicit wiring. None = automatic detection."""
    global _override, _resolved
    _override, _resolved = fn, None


def _wrap_real(fn) -> SanitizeFn:
    def run(text: str) -> tuple[str, list[str]]:
        try:
            res = fn(text)
        except Exception:
            return "[content withheld: sanitizer error]", ["sanitizer_error"]
        if isinstance(res, str):
            return res, []
        return str(res.text), [str(f) for f in (getattr(res, "injection_flags", None) or [])]
    return run


def _detect() -> tuple[str, SanitizeFn]:
    try:
        obj = getattr(importlib.import_module("src.safety"), "sanitize", None)
        if inspect.ismodule(obj):
            obj = getattr(obj, "sanitize", None)
        if callable(obj):
            return "src.safety.sanitize", _wrap_real(obj)
    except Exception:
        pass
    return "stub", stub_sanitize


def sanitizer() -> tuple[str, SanitizeFn]:
    """(source_name, fn). source_name == 'stub' means Person C's code is not wired in yet."""
    global _resolved
    if _override is not None:
        return "override", _override
    if _resolved is None:
        _resolved = _detect()
    return _resolved
