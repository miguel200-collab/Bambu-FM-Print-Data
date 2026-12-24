"""Fixed cancel/failure reasons stored with a human label.

Machine codes stay stable if the website copy changes. The later blind-audit
label can reuse the same pair of fields on its own row.
"""

from __future__ import annotations

from typing import Optional

CANCEL_REASON_NOTE_MAX = 200

CANCEL_REASONS: tuple[tuple[str, str], ...] = (
    ("spaghetti_detached", "spaghetti/detached"),
    ("warping", "warping"),
    ("adhesion", "adhesion"),
    ("clog_under_extrusion", "clog/under-extrusion"),
    ("layer_shift", "layer shift"),
    ("wrong_settings_file", "wrong settings/file"),
    ("user_changed_mind", "user changed mind"),
    ("other", "other"),
)

ALLOWED_CANCEL_REASONS = frozenset(code for code, _label in CANCEL_REASONS)


class CancelReasonError(ValueError):
    """Raised when a label payload has an unusable cancel reason."""


def parse_cancel_reason(
    outcome: str,
    reason: object,
    text: object,
) -> tuple[Optional[str], Optional[str]]:
    """Return ``(code, note)`` for a failed label, or ``(None, None)`` for success.

    ``note`` is stripped. ``other`` requires a non-empty note of at most
    ``CANCEL_REASON_NOTE_MAX`` characters. A succeeded label may not carry a reason.
    """
    if outcome == "succeeded":
        if reason not in (None, ""):
            raise CancelReasonError("cancel reason is only saved for a failed print")
        if isinstance(text, str) and text.strip():
            raise CancelReasonError("cancel reason is only saved for a failed print")
        if text not in (None, "") and not isinstance(text, str):
            raise CancelReasonError("cancel reason is only saved for a failed print")
        return None, None

    if outcome != "failed":
        raise CancelReasonError("invalid outcome")

    # Legacy path: the deployed site posts failed with no cancel_reason.
    # Accept that until Vercel ships the picker, because the station restarts first.
    if reason is None:
        return None, None

    if not isinstance(reason, str) or reason not in ALLOWED_CANCEL_REASONS:
        raise CancelReasonError("invalid cancel reason")

    if reason != "other":
        return reason, None

    if text is None:
        raise CancelReasonError("other requires a short note")
    if not isinstance(text, str):
        raise CancelReasonError("other requires a short note")
    note = text.strip()
    if not note:
        raise CancelReasonError("other requires a short note")
    if len(note) > CANCEL_REASON_NOTE_MAX:
        raise CancelReasonError("cancel reason text is too long")
    return "other", note


def parse_audit_cancel_reason(
    outcome: str,
    reason: object,
    text: object,
) -> tuple[Optional[str], Optional[str]]:
    """Same eight-reason rules as a student label, but a failed audit label needs a code."""
    if outcome == "failed" and reason is None:
        raise CancelReasonError("invalid cancel reason")
    return parse_cancel_reason(outcome, reason, text)
